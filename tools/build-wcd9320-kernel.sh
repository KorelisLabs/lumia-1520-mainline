#!/bin/bash
#
# Build, verify and stage a WCD9320 kernel package, reproducibly, from a
# checkout of this repository.
#
# WHY THIS EXISTS
#
# Every milestone through wcd9320-asoc-component-proven was built by a script
# that lived in one developer's home directory and hardcoded that machine's
# paths. The tags were therefore reproducible only by the person holding that
# file. This is the same recipe with the machine taken out of it: paths are
# derived from the checkout or passed in, and nothing about one workstation is
# assumed.
#
# WHAT IT DOES NOT DO
#
# It does not stage the patch, the pkgrel or the checksums -- those live in
# pmaports and in patches/ and are expected to be correct before this runs. It
# checks them and refuses rather than fixing them, because silently
# regenerating a checksum is how a build stops corresponding to its source.
#
# VERIFICATION IS BY ARTEFACT, NEVER BY EXIT CODE
#
# pmbootstrap has reported success while producing no package, and returns
# non-zero when a post-run umount fails despite a good build. So every claim
# here is checked against the file that was produced.
#
# USAGE
#
#   build-wcd9320-kernel.sh --pkgrel 145 --version asoc-component-rc1 \
#                           --stage /path/to/staging
#
#   --pkgrel N        the pkgrel staged in pmaports; must already match
#   --version STR     the MODULE_VERSION the built module must report
#   --stage DIR       where the image and module are written
#   --module-dir DIR  module destination if different from --stage
#   --extra-module P  stage another module from the package, by path relative
#                     to .../lib/modules/<ver>/kernel/ (repeatable). Needed
#                     because "fastboot boot" never updates /lib/modules, so
#                     any module a config change newly builds is left in the
#                     package unless it is staged and installed by hand.
#   --guard STR       an extra string that must appear in the built module;
#                     repeatable, on top of the always-required set
#   --verify-only     run the checks against an existing package and exit;
#                     needs no sudo, so it is safe in CI or on a workstation
#                     that cannot build
#   --force-build     rebuild even if a matching package already exists
#   --debug-console   keep deviceinfo's ignore_loglevel. By default the cmdline
#                     step swaps it for loglevel=4: with ignore_loglevel every
#                     driver info line is drawn synchronously on fbcon, which
#                     made playback start take 2.8 s instead of 0.2 s
#                     (docs/audio/wcd9320-duplex-mapping.md, section 10). The
#                     full log is still in dmesg either way.
#
# Environment overrides, all with sane defaults:
#
#   PMB          pmbootstrap work dir      (default ~/.local/var/pmbootstrap)
#   PKG          package name              (default linux-postmarketos-qcom-msm8974)
#   KVER         kernel version            (default 6.16.12)
#   ARCH         package arch              (default armv7)
#   DEVICE       pmbootstrap device        (default nokia-rm940)
#   BOOT_UUID    boot partition UUID       (see below)
#   ROOT_UUID    root partition UUID       (see below)
#
# THE PARTITION UUIDs
#
# pmbootstrap's installer mints fresh partition UUIDs on every run, but the
# eMMC keeps its originals, so an image carrying the minted pair fails in the
# initramfs with "failed to mount subpartitions" on mmcblk0p28. The defaults
# below are this device's actual UUIDs, already documented in
# docs/audio/HANDOFF.md. Override them for a different handset.
#
# Exit: 0 everything verified, non-zero with a reason otherwise.

set -u

PKG="${PKG:-linux-postmarketos-qcom-msm8974}"
KVER="${KVER:-6.16.12}"
ARCH="${ARCH:-armv7}"
DEVICE="${DEVICE:-nokia-rm940}"
PMB="${PMB:-$HOME/.local/var/pmbootstrap}"
BOOT_UUID="${BOOT_UUID:-a9d9c6cd-eda8-4246-8a5d-2ff04682aa95}"
ROOT_UUID="${ROOT_UUID:-de214b3a-0811-4b22-a5f7-095ac1f8d676}"

PKGREL=""
VERSION=""
STAGE=""
EXTRA_MODULES=""
MODULE_DIR=""
VERIFY_ONLY=0
FORCE_BUILD=0
EXTRA_GUARDS=""
EXPECT_ASOC=0
EXPECT_DAIS=""
DEBUG_CONSOLE=0

die()  { printf '\nFAILED: %s\n' "$*" >&2; exit 1; }
step() { printf '\n=== %s ===\n' "$*"; }

usage() { sed -n '2,/^# Exit:/p' "$0" | sed 's/^#\{1,2\} \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
	case "$1" in
	--pkgrel)     PKGREL="${2:-}"; shift 2 ;;
	--version)    VERSION="${2:-}"; shift 2 ;;
	--stage)      STAGE="${2:-}"; shift 2 ;;
	--module-dir) MODULE_DIR="${2:-}"; shift 2 ;;
	--extra-module) EXTRA_MODULES="$EXTRA_MODULES
${2:-}"; shift 2 ;;
	--guard)      EXTRA_GUARDS="$EXTRA_GUARDS
${2:-}"; shift 2 ;;
	--verify-only) VERIFY_ONLY=1; shift ;;
	--force-build) FORCE_BUILD=1; shift ;;
	--expect-asoc) EXPECT_ASOC=1; shift ;;
	--expect-dais) EXPECT_DAIS="${2:-}"; shift 2 ;;
	--debug-console) DEBUG_CONSOLE=1; shift ;;
	-h|--help)    usage 0 ;;
	*) printf 'unknown argument: %s\n' "$1" >&2; usage 1 ;;
	esac
done

[ -n "$PKGREL" ]  || die "--pkgrel is required"
[ -n "$VERSION" ] || die "--version is required"

# The repo is wherever this script lives, so a checkout anywhere works.
REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PATCH="$REPO/patches/0002-slimbus-wcd9320-codec-core.patch"
APKBUILD="$PMB/cache_git/pmaports/device/testing/$PKG/APKBUILD"
STAGED_PATCH="$PMB/cache_git/pmaports/device/testing/$PKG/0002-slimbus-wcd9320-codec-core.patch"
APK="$PMB/packages/edge/$ARCH/$PKG-$KVER-r$PKGREL.apk"

if [ "$VERIFY_ONLY" = "0" ]; then
	[ -n "$STAGE" ] || die "--stage is required (or pass --verify-only)"
fi
[ -n "$MODULE_DIR" ] || MODULE_DIR="$STAGE"
OUTIMG="${STAGE:+$STAGE/boot-1520-$VERSION.img}"

# --- PATH ---------------------------------------------------------------
#
# pmbootstrap installs to ~/.local/bin, which only a login shell adds. Invoked
# as `bash script.sh` from a non-login shell it is simply absent, and the
# failure lands after the password prompt and all the precondition work.
step "environment"
for d in "$HOME/.local/bin" "$HOME/.cargo/bin"; do
	case ":$PATH:" in
	*":$d:"*) ;;
	*) [ -d "$d" ] && PATH="$d:$PATH" ;;
	esac
done
export PATH
echo "repo      : $REPO"
echo "pmaports  : $(dirname "$APKBUILD")"
echo "package   : $APK"
[ -n "$STAGE" ] && echo "stage     : $STAGE"
if [ "$VERIFY_ONLY" = "0" ]; then
	command -v pmbootstrap >/dev/null 2>&1 ||
		die "pmbootstrap not found on PATH (looked in ~/.local/bin).
       Install it, or re-run with --verify-only to check an existing package."
	echo "pmbootstrap: $(command -v pmbootstrap) ($(pmbootstrap --version 2>/dev/null || echo '?'))"
fi

# --- preconditions -------------------------------------------------------
step "preconditions"
[ -f "$APKBUILD" ] || die "no APKBUILD at $APKBUILD -- is pmaports checked out?"
[ -f "$PATCH" ]    || die "no patch at $PATCH"
grep -q "^pkgrel=$PKGREL\$" "$APKBUILD" ||
	die "APKBUILD is not at pkgrel=$PKGREL (found: $(sed -n 's/^pkgrel=//p' "$APKBUILD"))"
grep -q "MODULE_VERSION(\"$VERSION\")" "$PATCH" ||
	die "the repo's patch does not carry MODULE_VERSION(\"$VERSION\")"
if [ -f "$STAGED_PATCH" ]; then
	cmp -s "$STAGED_PATCH" "$PATCH" ||
		die "the patch staged in pmaports differs from $PATCH.
       Re-sync before building, or the artefact will not correspond to the
       source this repository publishes."
	echo "staged patch is byte-identical to the repo's copy"
fi
echo "pkgrel $PKGREL, patch carries $VERSION"

# abuild pairs source= and sha512sums= BY POSITION. A filename-keyed check
# gives a false pass, which is why this walks both lists in order.
python3 - "$APKBUILD" <<'PY' || die "source= and sha512sums= are misaligned"
import re, sys
t = open(sys.argv[1]).read()
src = re.search(r'^source="\n(.*?)^"$', t, re.M | re.S).group(1).split()
sums = re.search(r'^sha512sums="\n(.*?)^"$', t, re.M | re.S).group(1).split()
names = sums[1::2]
if len(src) != len(names):
    sys.exit(f"{len(src)} sources vs {len(names)} sums")
for i, (a, b) in enumerate(zip(src, names)):
    a = a.rsplit("/", 1)[-1]
    if "$" not in a and a != b:
        sys.exit(f"position {i}: {a} != {b}")
print(f"{len(src)} sources aligned with {len(names)} sums")
PY

# Alignment is not enough: the sums must match the FILES IN THIS TREE. The two
# pmaports trees carry different qcom-msm8974-microsoft-common.dtsi files -- the
# repo mirror's is debranded -- so copying an APKBUILD between them leaves it
# asserting the other tree's dtsi checksum. That failed a build inside abuild
# after a full chroot setup, where it reads as a mysterious fetch error. Caught
# here it costs a second and names the file.
python3 - "$APKBUILD" <<'PY' || die "a staged source does not match its sha512sum"
import hashlib, os, re, sys
d = os.path.dirname(os.path.abspath(sys.argv[1]))
t = open(sys.argv[1]).read()
sums = re.search(r'^sha512sums="\n(.*?)^"$', t, re.M | re.S).group(1).strip().split("\n")
bad = []
checked = 0
for line in sums:
    want, name = line.split(None, 1)
    name = name.strip()
    p = os.path.join(d, name)
    if not os.path.exists(p):          # the upstream tarball lives in the cache
        continue
    got = hashlib.sha512(open(p, "rb").read()).hexdigest()
    checked += 1
    if got != want:
        bad.append(name)
for n in bad:
    print(f"CHECKSUM MISMATCH: {n}", file=sys.stderr)
if bad:
    sys.exit(1)
print(f"{checked} staged source(s) match their sha512sums")
PY

# --- module extraction helper -------------------------------------------
extract_module() {	# extract_module <apk> <destdir> -> echoes the codec module's path
	_w="$1_x"
	rm -rf "$_w"; mkdir -p "$_w"
	( cd "$_w" && tar -xzf "$2" 2>/dev/null )
	#
	# The module directory is the kernel release, which is KVER plus any
	# CONFIG_LOCALVERSION (r211 on: a suffix, now 6.16.12-lumia), so take it from the
	# package rather than assuming KVER. Exactly one must exist.
	#
	set -- "$_w"/usr/lib/modules/*/kernel
	[ "$#" = 1 ] && [ -d "$1" ] || return 1
	_root="$1"
	_d="$_root/drivers/slimbus"
	#
	# Decompress EVERY wcd9320* module, not only the codec: the machine
	# driver is a separate module and the staging step needs it too.
	# Modules ship .zst, and the device is handed uncompressed ones -- see
	# the staging comment for why.
	#
	for _z in "$_d"/wcd9320*.ko.zst; do
		[ -e "$_z" ] || continue
		zstd -dqf "$_z" -o "${_z%.zst}" 2>/dev/null || return 1
	done
	#
	# Same treatment for anything named by --extra-module. These live
	# outside drivers/slimbus (a q6 diagnostic sits in sound/soc/qcom/qdsp6)
	# so they are addressed relative to the module root. Writes land on disk
	# and survive this function running in a command substitution.
	#
	printf '%s\n' "$EXTRA_MODULES" | while IFS= read -r _rel; do
		[ -n "$_rel" ] || continue
		[ -e "$_root/$_rel.zst" ] || continue
		zstd -dqf "$_root/$_rel.zst" -o "$_root/$_rel" 2>/dev/null || :
	done

	_k="$_d/wcd9320.ko"
	[ -f "$_k" ] || return 1
	printf '%s\n' "$_k"
}

# --- build ---------------------------------------------------------------
#
# Resumable: a run interrupted after the build should not cost a second one.
# A package is reused only when it exists AND the module inside reports the
# version being asked for -- anything less is not good enough to trust.
if [ "$VERIFY_ONLY" = "0" ]; then
	step "build"
	REUSE=0
	if [ "$FORCE_BUILD" = "0" ] && [ -f "$APK" ]; then
		_t=$(mktemp -d)
		if _k=$(extract_module "$_t/m" "$APK" 2>/dev/null) &&
		   strings "$_k" | grep -q "^version=$VERSION$"; then
			REUSE=1
		fi
		rm -rf "$_t"
	fi
	if [ "$REUSE" = "1" ]; then
		echo "r$PKGREL already built and reports $VERSION -- reusing (--force-build overrides)"
	else
		echo "pmbootstrap needs an interactive sudo; enter it once and the rest runs clean."
		sudo -v || die "sudo authentication failed -- nothing was built"
		( while kill -0 "$$" 2>/dev/null; do sudo -n true 2>/dev/null; sleep 60; done ) &
		KEEPALIVE=$!
		trap 'if [ -n "${KEEPALIVE:-}" ]; then kill "$KEEPALIVE" 2>/dev/null; fi' EXIT
		rm -f "$APK"
		pmbootstrap build --force "$PKG"
	fi
fi

# --- verify the package by artefact --------------------------------------
step "verify the package"
[ -f "$APK" ] || {
	sh "$REPO/tools/check-modpost.sh" 2>/dev/null
	die "no package at r$PKGREL"
}
ls -l "$APK"
sh "$REPO/tools/check-modpost.sh" || die "unresolved symbols at modpost"

WORK=$(mktemp -d)
# Guard the kill: "${KEEPALIVE:-0}" would expand to 0 in --verify-only, where
# no keepalive was ever started, and `kill 0` signals the whole process group
# -- which SIGTERMs this script and turns a clean verification into exit 15.
cleanup() {
	_rc=$?
	rm -rf "$WORK"
	[ -n "${KEEPALIVE:-}" ] && kill "$KEEPALIVE" 2>/dev/null
	return "$_rc"
}
trap cleanup EXIT
KO=$(extract_module "$WORK/m" "$APK") || die "no wcd9320.ko in the package"
# The kernel release the package was built as (its module directory name).
KREL=${KO%/kernel/drivers/slimbus/wcd9320.ko}
KREL=${KREL##*/}
[ -n "$KREL" ] || die "could not read the kernel release from $KO"
echo "kernel release: $KREL"

GOT=$(strings "$KO" | sed -n 's/^version=//p' | head -n1)
[ "$GOT" = "$VERSION" ] || die "module reports '$GOT', wanted '$VERSION'"
echo "MODULE_VERSION: $GOT"

# Guard strings: features whose absence would mean a build that dropped
# something without failing. The always-required set is what every milestone
# from the interrupt work onward depends on.
GUARDS="nested irq chip registered
irq_live
low_before
low_after
cache_check
cacheable_checked=
first_mismatch$EXTRA_GUARDS"
printf '%s\n' "$GUARDS" | while IFS= read -r s; do
	[ -n "$s" ] || continue
	strings "$KO" | grep -q "$s" || { echo "GUARD MISSING: $s" >&2; exit 1; }
	echo "guard present: $s"
done || die "a guard string is missing from the built module"

# --- stage ---------------------------------------------------------------
#
# The module ships UNCOMPRESSED. The kernel's in-tree zstd decompressor once
# rejected a .ko.zst with a silent -EINVAL -- module_decompress() returns it
# without logging -- while the identical bytes decompressed fine in userspace.
# Until that is understood, do not hand the device a file it may refuse.
if [ "$VERIFY_ONLY" = "0" ]; then
	step "stage"
	mkdir -p "$MODULE_DIR" "$STAGE" || die "cannot create staging directories"

	#
	# Stage EVERY wcd9320* module the package contains, not just the codec.
	# The machine driver is deliberately a separate module, and staging only
	# wcd9320.ko would leave the device running a new codec against no card
	# -- a difference that would show up as a confusing absence rather than
	# an error.
	#
	MODDIR=$(dirname "$KO")
	STAGED=0
	for m in "$MODDIR"/wcd9320*.ko; do
		[ -e "$m" ] || continue
		b=$(basename "$m")
		cp "$m" "$MODULE_DIR/$b" || die "could not stage $b"
		[ -s "$MODULE_DIR/$b" ] || die "staged $b is empty"
		printf '  %-28s %8s bytes  %s\n' "$b" \
			"$(stat -c%s "$MODULE_DIR/$b")" \
			"$(sha256sum "$MODULE_DIR/$b" | cut -d' ' -f1)"
		STAGED=$((STAGED + 1))
	done
	[ "$STAGED" -gt 0 ] || die "no wcd9320 modules staged"

	#
	# Extra modules, named explicitly rather than globbed: a module that was
	# asked for and is missing from the package is a build that silently did
	# not do what was intended, so it fails here rather than on the phone.
	#
	# Derived from the codec's own path, never rebuilt by hand: extract_module
	# unpacks into "$1_x", so reconstructing this from $WORK silently pointed
	# at a directory that never existed and every extra module read as absent.
	MODROOT="${KO%/drivers/slimbus/wcd9320.ko}"
	printf '%s\n' "$EXTRA_MODULES" | while IFS= read -r rel; do
		[ -n "$rel" ] || continue
		[ -f "$MODROOT/$rel" ] ||
			die "--extra-module $rel is not in the package"
		b=$(basename "$rel")
		cp "$MODROOT/$rel" "$MODULE_DIR/$b" || die "could not stage $b"
		[ -s "$MODULE_DIR/$b" ] || die "staged $b is empty"
		printf '  %-28s %8s bytes  %s\n' "$b" \
			"$(stat -c%s "$MODULE_DIR/$b")" \
			"$(sha256sum "$MODULE_DIR/$b" | cut -d' ' -f1)"
	done || die "an --extra-module could not be staged"

	echo "staged $STAGED wcd9320 module(s) into $MODULE_DIR"

	#
	# THE ARTEFACT MANIFEST. Every evidence script used to carry its own
	# hard-coded EXPECT_VERSION, frozen at whatever build was current when it
	# was written -- mbhc-switch-rc6, rx-dai-rc1, regcache-rc9, core-init-rc2
	# in the lib itself. They failed loudly the day the version moved on,
	# which was luck: a stale default that still MATCHES quietly validates the
	# wrong artefact, and every milestone after it inherits the doubt.
	#
	# The build is the only thing that actually knows what it produced, so it
	# writes that down here and the scripts read it. Copy this file to the
	# phone beside the tools and every run picks up the right expectation with
	# no arguments at all.
	#
	MANIFEST="$MODULE_DIR/wcd9320-artifact.manifest"
	{
		echo "# wcd9320 artefact manifest -- generated by build-wcd9320-kernel.sh"
		echo "# Do not hand-edit: it describes a build, not an intention."
		echo "version=$VERSION"
		echo "sha256=$(sha256sum "$MODULE_DIR/wcd9320.ko" | cut -d' ' -f1)"
		echo "size=$(stat -c%s "$MODULE_DIR/wcd9320.ko")"
		echo "pkgrel=$PKGREL"
		echo "kernel=$KVER"
		echo "release=$KREL"
		echo "built=$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
	} > "$MANIFEST" || die "could not write $MANIFEST"
	echo "manifest  : $MANIFEST"
	sed 's/^/  /' "$MANIFEST"

	# --- install, export, image ---------------------------------------
	step "install and export (interactive sudo)"
	sudo -v || die "sudo authentication failed"
	# Build any outdated package (the device package after a pkgrel bump)
	# BEFORE install. If install has to build one itself, pmbootstrap's
	# strict-mode zap runs mid-install, deletes chroot_native, and install
	# then dies with "cannot change root directory to .../chroot_native"
	# (r213, 2026-11-29). A non-forced build is a no-op when it is current.
	pmbootstrap build "device-$DEVICE" || die "device package build failed"
	pmbootstrap install --no-sparse || die "install failed"
	pmbootstrap export || die "export failed"

	BUILT="$PMB/chroot_rootfs_$DEVICE/boot/boot.img"
	[ -f "$BUILT" ] || die "no boot.img at $BUILT"

	step "cmdline"
	CUR=$(python3 -c "
import sys
d = open(sys.argv[1], 'rb').read(576)
print(d[64:576].rstrip(b'\0').decode())
" "$BUILT")
	NEW=$(printf '%s' "$CUR" |
		sed "s/pmos_boot_uuid=[0-9a-f-]*/pmos_boot_uuid=$BOOT_UUID/;
		     s/pmos_root_uuid=[0-9a-f-]*/pmos_root_uuid=$ROOT_UUID/")
	case "$NEW" in
	*"$BOOT_UUID"*) ;;
	*) die "boot UUID substitution did not take" ;;
	esac
	case "$NEW" in
	*"$ROOT_UUID"*) ;;
	*) die "root UUID substitution did not take" ;;
	esac
	# ramoops: lk2nd.pass-ramoops already adds a reserved DT node at the end of
	# lk's scratch area, laid out the way lk1st's "fastboot oem ramoops" reads it.
	# The old ramoops.* module params override that node with a region 256 KiB
	# higher, whose console zone is unreserved RAM (docs/kernel-features.md,
	# "ramoops"). Drop them even if an older device package still carries them.
	NEW=$(printf ' %s ' "$NEW" | sed -E 's/ ramoops\.[a-z_]+=[^ ]*//g; s/  +/ /g;
		s/^ //; s/ $//')
	case " $NEW " in
	*" ramoops."*) die "a ramoops.* param survived" ;;
	esac
	case " $NEW " in
	*" lk2nd.pass-ramoops "*) ;;
	*) die "lk2nd.pass-ramoops is missing from the cmdline" ;;
	esac
	# msm.vram: with no IOMMU on msm8974 every MDP5 (and later GPU) buffer
	# comes from this carveout, and the 16 MiB default holds less than two
	# 1080x1920 frames (docs/display-gpu-plan.md). Add it if an older device
	# package lacks it.
	case " $NEW " in
	*" msm.vram="*) ;;
	*) NEW="$NEW msm.vram=128M" ;;
	esac
	# The console: quiet unless --debug-console (see the usage above).
	if [ "$DEBUG_CONSOLE" = "0" ]; then
		NEW=$(printf ' %s ' "$NEW" | sed 's/ ignore_loglevel / /g; s/ loglevel=[0-9]* / /g;
			s/^ *//; s/ *$//')
		NEW="$NEW loglevel=4"
		case " $NEW " in
		*" ignore_loglevel "*) die "ignore_loglevel survived the quiet-console step" ;;
		*" loglevel=4 "*) ;;
		*) die "the quiet-console step did not take" ;;
		esac
		echo "console: quiet (loglevel=4; --debug-console keeps ignore_loglevel)"
	else
		echo "console: debug (deviceinfo's cmdline, ignore_loglevel kept)"
	fi
	python3 "$REPO/tools/patch-cmdline.py" "$BUILT" "$OUTIMG" = "$NEW" ||
		die "cmdline patch failed"

	step "verify the image"
	python3 - "$BUILT" "$OUTIMG" <<'PY' || die "image differs outside the cmdline field"
import sys
a = open(sys.argv[1], "rb").read()
b = open(sys.argv[2], "rb").read()
if len(a) != len(b):
    sys.exit(f"size mismatch {len(a)} vs {len(b)}")
bad = [i for i in range(len(a)) if a[i] != b[i] and not (64 <= i < 576)]
if bad:
    sys.exit(f"{len(bad)} differing bytes outside the cmdline, first at {bad[0]}")
print("identical to the built boot.img apart from the cmdline field")
PY
	python3 "$REPO/tools/check-bootimg.py" "$OUTIMG" | tail -3
fi

# --- the artefact gate ---------------------------------------------------
#
# Everything above is the build's own sanity checking. This is the acceptance
# gate: it re-reads the module's ELF and asserts the register tables, the
# classification invariants and the bypass call sites, so a build that quietly
# produced different tables cannot reach the device.
step "artefact gate"
#
# The gate's expectations are STATED, not inferred from the version string.
# Inferring them was a real bug: a `asoc-*` glob matched `asoc-card-rc1` and
# asserted zero DAIs against a build that has one, failing a good artefact.
# Acceptance semantics are the caller's intent and must be written down.
GATE_ARGS="--pkgrel $PKGREL --expect-version $VERSION"
[ "$EXPECT_ASOC" = "1" ] && GATE_ARGS="$GATE_ARGS --expect-asoc"
[ -n "$EXPECT_DAIS" ] && GATE_ARGS="$GATE_ARGS --expect-dais $EXPECT_DAIS"
#
# The image path is passed as its own quoted argument, never folded into
# GATE_ARGS. A staging directory containing a space would otherwise word-split
# when GATE_ARGS is expanded unquoted, and the gate would reject the tail of
# the path as an unrecognised option -- failing a build that was fine.
# shellcheck disable=SC2086
if [ "$VERIFY_ONLY" = "1" ] || [ -z "${OUTIMG:-}" ]; then
	python3 "$REPO/tools/wcd9320-verify-artifact.py" $GATE_ARGS \
		--skip-bootimg ||
		die "artefact verification failed -- do NOT flash this"
else
	python3 "$REPO/tools/wcd9320-verify-artifact.py" $GATE_ARGS \
		--bootimg "$OUTIMG" ||
		die "artefact verification failed -- do NOT flash this"
fi

step "done"
if [ "$VERIFY_ONLY" = "1" ]; then
	echo "verified an existing r$PKGREL package; nothing was built or staged."
else
	echo "image  : $OUTIMG"
	echo "module : $MODULE_DIR/wcd9320.ko  ($VERSION, uncompressed)"
	echo
	echo "Next: install the module with tools/wcd9320-install-module.sh, remove"
	echo "      any stray copy, cold restart, fastboot boot the image, then run"
	echo "      the evidence scripts."
fi
