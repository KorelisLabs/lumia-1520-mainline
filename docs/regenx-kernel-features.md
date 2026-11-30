# RegenX-AE kernel feature check (r210, 2026-11-19)

**Question:** what does the 1520's kernel already give the RegenX-AE layers (concept doc §6-7, substrate v0.5)? What has to change before the PoC (concept doc §12)?

**Method:** run `tools/regenx-kernel-check.sh` on the running r210 kernel (4 CPUs, `#211`). It reads `/proc/config.gz` per layer, runtime state, installed tools, and `tools/regenx-bpf-probe.py`. The probe loads minimal eBPF programs and maps through the raw `bpf(2)` syscall and attaches nothing. Package availability was checked against the cached armv7 APKINDEX. Report on the phone: `/var/log/regenx-kernel-check-20260912T010027Z.txt` (the phone clock is wrong; there is no network time).

## Verdict per layer

| Layer | Today | Blocking for the PoC? |
|---|---|---|
| L0 verified root | dm core built in; `dm-verity` is a **module**; `veritysetup`/`dmsetup` installed. No FEC, root-hash signature, IMA/EVM, fs-verity, module signing or lockdown. | Yes, for criterion 4. Make `DM_VERITY=y` (the initramfs then needs no module). |
| L1 snapshot/heal | btrfs and f2fs built in; overlayfs and dm-thin modules; no dm-snapshot; inotify yes, **fanotify no**; pstore/ramoops yes; **no watchdog driver**. | No. The substrate's LocalCopy store works now. fanotify gives real-time detection instead of polling. |
| L2 telemetry | **eBPF works** (see below). **Audit is off** (`CONFIG_AUDIT` n), so the substrate's `AuditLogWatcher` has no source. The process-events connector is off. | Partly. The polling and eBPF paths work. The audit backend needs `AUDIT`+`AUDITSYSCALL`. |
| L3 network | nftables as modules (ct, log, limit, reject, nat, masq); `nft` installed; WireGuard and TUN modules. No `NFT_SOCKET` (cgroup-v2 matching), NFLOG, ctnetlink, NFQUEUE or `xt_owner`. | No. `block_endpoint` can work now. Per-app egress and the planned NFLOG/conntrack stream need the missing options. |
| L4 sandbox | seccomp-filter, all namespaces and cgroup v2 work. **The only active LSM is `capability`**: AppArmor, SELinux, Landlock and Yama are all off. | Not for criteria 1-4. Yes for the L4 per-app story. |
| L5 data at rest | dm-crypt, XTS and GCM built in, but AES is **`aes-generic` only**. No NEON AES, no Adiantum, no QCE driver. Keyrings yes; encrypted/trusted keys no (no TPM/TEE anyway, concept §3). | Not for the PoC criteria. LUKS would be slow on generic AES. |
| Hardening | stack protector strong, strict RWX, VMAP stack, SW PAN, branch-predictor hardening, dmesg restrict, unprivileged BPF off. Off: hardened usercopy, fortify, slab freelist hardening/random, init-on-alloc, Yama, `STRICT_DEVMEM`. `LEGACY_TIOCSTI` is on. | No. These are cheap upgrades. |

## eBPF on armv7: the concept doc's [Open] question, answered

Every one of these loads on this kernel (as root):
- **Maps:** hash, array, LRU hash, per-CPU hash, perf event array and **ring buffer**.
- **Program types:** socket filter, kprobe, tracepoint, raw tracepoint, perf event, cgroup skb, cgroup sock and **cgroup sock_addr** (inet4 connect).
- **Features:** a tracepoint program calling `bpf_get_current_pid_tgid` then `bpf_ringbuf_output`, and a BPF-to-BPF subprogram call.

Hook points present: kprobes, uprobes, `raw_syscalls/sys_{enter,exit}`, `sched_process_{exec,fork,exit}`, `task_newtask`, `sock/inet_sock_set_state`, and the `tcp_*` events.

Limits, stated plainly:
- **The JIT is built but off.** `net.core.bpf_jit_enable=0`, so every program above ran in the interpreter. That is correct but slower. Turning it on is a sysctl, but the arm32 JIT has not been exercised yet; see next steps.
- **No BTF.** `DEBUG_INFO_BTF` needs `pahole` in the build. Without BTF there is no CO-RE, so programs have to be built against this kernel's headers. That is acceptable for one fixed kernel.
- **No fentry/fexit and no BPF-LSM.** These need the BPF trampoline (`DYNAMIC_FTRACE_WITH_DIRECT_CALLS`), which arm32 does not have. `CONFIG_BPF_LSM=y` is therefore useless here. Enforcement goes through cgroup programs instead: `cgroup_sock_addr` connect hooks give **per-cgroup (per-app) egress blocking without nftables**.
- **No per-syscall tracepoints** (`FTRACE_SYSCALLS` n). `raw_syscalls` covers them with a syscall-number filter.

So the substrate's planned `aya` backend is viable on armv7 for tracepoint, kprobe and cgroup programs. It cannot use LSM or fentry programs on this device. The polling and audit backends remain the fallbacks the concept doc expected.

## Userspace (Alpine armv7 index)

Installed on the phone: `nft`, `cryptsetup`, `veritysetup`, `dmsetup`, `btrfs`.

Available in Alpine but not installed: `audit`, `bpftool`, `bpftrace`, `bcc`, `libbpf`, `bubblewrap`, `flatpak`, `apparmor` and `apparmor-utils`, `wireguard-tools`, `squashfs-tools`, `erofs-utils`, `fsverity-utils`, `ima-evm-utils`, `aide`, `libseccomp`, `iptables`, `rust` and `cargo`. The phone has no internet yet, so these go on via scp'd `.apk` files or after tethering.

**Substrate note:** the README's `auditctl ... -F arch=b64 -S execve` rule is for x86-64. On the 1520 it must be `-F arch=b32` (armeabi).

## Module caveat

The phone's rootfs still carries kernel package **r4** (and device package r4). Boot images are `fastboot boot`ed, so `/lib/modules/6.16.12` is r4's. Those modules load into r210 only because the symbol CRCs (`modversions`) still match; `nf_tables`, `tun` and `qcom_rng` are loaded. Any option newly set to `=m` will be **absent** on the phone until the matching kernel package is installed on the rootfs. Options the PoC depends on should therefore be `=y`, or the kernel package must be installed alongside each test image.

## Proposed r211 "regenx-base" config (not staged)

**PoC-required:**
- `DM_VERITY=y`;
- `AUDIT=y`, `AUDITSYSCALL=y`;
- `CONNECTOR=y`, `PROC_EVENTS=y` (cheap fork/exec/exit events);
- `FANOTIFY=y`, `FANOTIFY_ACCESS_PERMISSIONS=y`;
- `NF_TABLES=y` with `NFT_CT`, `NFT_LOG`, `NFT_REJECT`, `NFT_LIMIT`=y, plus `NFT_SOCKET`, `NFT_FIB_INET`, `NETFILTER_NETLINK_LOG` and `NF_CT_NETLINK` (=y).

**L4/L5:**
- `SECURITY_NETWORK`, `SECURITY_PATH`, `SECURITY_APPARMOR`, `SECURITY_LANDLOCK`, `SECURITY_YAMA`, with `LSM="landlock,lockdown,yama,integrity,apparmor"`;
- `CRYPTO_AES_ARM`, `CRYPTO_AES_ARM_BS` (NEON bit-sliced AES-XTS), `CRYPTO_ADIANTUM`, `CRYPTO_NHPOLY1305_NEON`, `CRYPTO_CHACHA20_NEON=y`. Krait has no AES instructions, and Adiantum was designed for exactly this class of CPU;
- `FS_VERITY=y` (kernel-verified golden-store files for L1).

**Cheap hardening:**
- `HARDENED_USERCOPY`, `FORTIFY_SOURCE`, `SLAB_FREELIST_HARDENED`, `SLAB_FREELIST_RANDOM`, `SHUFFLE_PAGE_ALLOCATOR`, `LIST_HARDENED`, `SCHED_STACK_END_CHECK`, `STRICT_DEVMEM`;
- `LEGACY_TIOCSTI` n.

`STRICT_DEVMEM` still lets the bring-up tools read the parking mailboxes, because they are reserved `no-map`, not System RAM. `IO_STRICT_DEVMEM` would block MMIO peeks and waits.

**Later, each its own test:**
- `WATCHDOG` + `QCOM_WDT`. The DT node `watchdog@f9017000` is enabled, but whether the WP firmware tolerates the kernel driving the APSS watchdog is [Open], and a wrong answer is a reset loop;
- `MODULE_SIG` + lockdown;
- IMA/EVM;
- BTF;
- `CRYPTO_DEV_QCE` (the hardware crypto engine may be TrustZone-owned on WP).

## BPF JIT test (2026-11-19, r210)

Method: `net.core.bpf_jit_enable` set to 1, `regenx-bpf-probe.py` re-run (once fully, then 20 more times), then set back to 0. There were no kernel errors before or after.

- **Compiled:** every program type above JIT-compiles to ARM code (52 bytes for `r0 = 0; exit`). So does the pid_tgid + ring-buffer tracepoint program (252 bytes). All 20 repeats were identical.
- **Not compiled: BPF-to-BPF calls.** They stay in the interpreter. The arm32 JIT has no subprogram support, and with `BPF_JIT_ALWAYS_ON` off the kernel silently falls back. Do **not** set `BPF_JIT_ALWAYS_ON`, or such programs stop loading. RegenX's BPF code should inline its helpers (`__always_inline`) so that it compiles.
- **Execution** (`BPF_PROG_TEST_RUN`, 200000 runs):

  | Program | Result | Interpreter | JIT |
  |---|---|---|---|
  | 64-bit multiply, shift, xor, a carry across the 32-bit register pair, then a 32-bit divide | correct both ways (`0x934780a`) | 527 ns/run | 228 ns/run |
  | subprogram returning 42 | correct | 388 ns/run | 408 ns/run (still interpreted) |

  The run times include `test_run`'s per-run overhead.

Conclusion: turn the JIT on at boot (a sysctl in RegenX's setup), and keep BPF programs free of subprograms.

### JIT on at boot (2026-11-29, r212)

Re-tested on r212 first, because its config differs from r210 and kCFI (strict) checks every indirect call into a JIT image: 10 programs JIT-compiled, 64-bit arithmetic correct at 223 ns/run (jited 156 bytes), the subprogram correct and still interpreted, 20 more repeats with no wrong result, 0 kernel error/CFI lines before and after.

Then installed `tools/regenx/sysctl.d/60-regenx-bpf-jit.conf` as `/etc/sysctl.d/60-regenx-bpf-jit.conf` (root:root 0644, `net.core.bpf_jit_enable = 1`). Checked by setting the JIT back to 0 and restarting `systemd-sysctl`: it came back as 1. `unprivileged_bpf_disabled=1` (Alpine's `00-alpine.conf`) is unchanged, so only root can load programs.

## r211 "regenx-base": staged

All options in the proposal above are now in all three config copies (sha256 `10bf5e7d87acf0b2`). `AUDITSYSCALL` follows from `AUDIT` (`def_bool`). pkgrel 210 -> 211, and all 15 checksums match.

**The module ABI changes, so r211 gets its own release.** `AUDIT` and the LSM options change core structures such as `task_struct`. With `modversions`, every module on the phone would then refuse to load, including the modem, audio, touch and the USB gadget (`libcomposite`, `usb_f_ncm`), which would cut SSH off. So r211 sets `CONFIG_LOCALVERSION="-regenx"`:
- `uname -r` becomes `6.16.12-regenx`, and its modules live in their own `/lib/modules/6.16.12-regenx`;
- this is installed **whole** from the r211 package; the existing `6.16.12` tree is not touched;
- booting r210 again is a full rollback.

`build-wcd9320-kernel.sh` now takes the module directory (`KREL`) from the package instead of assuming `KVER`, and adds `release=` to the artefact manifest. It was checked against the r210 package.

**Not resolved before the build.** There is no clang/flex/bison tree here for `olddefconfig`. Kconfig resolves at build time (it takes defaults for new sub-options, as earlier builds show). After the build, the configuration embedded in the kernel is checked option by option against this list, before any boot.

**Test-boot risks to watch:**
- `FORTIFY_SOURCE` can fail the build, or panic at runtime, on an overflowing `mem*`/`str*` in our patched drivers;
- `HARDENED_USERCOPY` can BUG on a copy to or from a slab object without a usercopy whitelist;
- Yama's default `ptrace_scope=1` blocks `strace -p` and `gdb -p` on non-children (use sudo).

**Runtime, no rebuild:**
- `net.core.bpf_jit_enable=1`, then re-run the BPF probe; every program should report "jited". This needs a go, because it changes a kernel setting;
- `kernel.kptr_restrict=1`;
- a panic/oops policy for self-healing (`panic_on_oops=1`, short `kernel.panic`) belongs to RegenX's L6 policy, not the kernel.

## r211 test boots: the crypto freeze (2026-11-28)

r211 boots, and idles for 5 minutes without trouble. The first use of the new NEON crypto stops the whole phone within seconds: no console, no ramoops record, and with `panic=0` it stays stopped until it is force-reset. Seven debug runs narrowed it down. They used the cmdline-only image `boot-1520-r211-dbg.img` (`ignore_loglevel panic=0`), with `sysctl kernel.panic=0`, because the rootfs sets 120. `dmesg -w` was streamed over SSH.

| Test (AF_ALG unless noted) | Result |
|---|---|
| user-mode VFP/NEON on each of the 4 CPUs | OK |
| `ecb(aes-generic)`, `ecb-aes-neonbs` (16 B to 4 KiB), `ecb(aes-arm)` | OK, identical output |
| `sha256` (NEON) hash, 16 KiB and 1 MiB | matches hashlib |
| `xts(ecb(aes-generic))` and `xts(ecb-aes-neonbs)`, 4 KiB | OK, identical output (`8b15091413196e6d…`) |
| `xts-aes-neonbs`, even one 16-byte block, on CPU0, with device IRQs moved to CPU1 or not | **phone stops** |
| dm-crypt `xts(aes)` (picks neonbs) | **phone stops** |
| `cryptsetup benchmark`: aes-xts, Adiantum | **phone stops** |

These hypotheses were ruled out: NEON on secondary CPUs, the user VFP state save, interrupts during kernel NEON, and the scalar AES code.

**Cause: kCFI.** The config has had `CFI_CLANG=y`, not permissive, since the port began. The arm32 asm entry points `aesbs_ecb_*`, `aesbs_xts_*` (aes-neonbs-core.S) and `nh_neon` (nh-neon-core.S) are plain `ENTRY()` symbols, so they carry no kCFI type id. The C glue calls them through function pointers:
- XTS calls them via `__xts_crypt(..., aesbs_xts_encrypt)`;
- Adiantum's NHPoly1305 passes `nh_neon` as a pointer.

So the first such call traps, with kernel NEON held. ECB most likely survives because its helper is inlined into direct calls. arm64 marks exactly these functions with `SYM_TYPED_FUNC_START`. An audit of every other arm32 crypto asm entry point found no other that an enabled option calls through a pointer. So the bug was latent from the start, and r211's `AES_ARM_BS` and `NHPOLY1305_NEON` exposed it.

**The boot "selftest: passed" lines meant nothing.** `CRYPTO_SELFTESTS` was off, and with it off, the kernel marks every algorithm as passed without testing it.

**Ramoops caught nothing.** pstore registers on r211 (`ramoops: using 0x80000@0x30fc0000`), yet every reset left it empty: lk reports a console size of 0. A duplicate ramoops node also fails with -22. So the crash-capture path is unproven. Never run `fastboot get_staged` while the ramoops console size is 0: it wedged lk's USB.

## r212: staged, then PASS (2026-11-28)

- **New `0012-crypto-arm-kcfi-type-ids-for-indirectly-called-neon-asm.patch`:** `SYM_TYPED_FUNC_START`/`SYM_FUNC_END` on the five functions, plus `#include <linux/cfi_types.h>`. It applies cleanly to 6.16.12. The planned M6 voice patch moves to 0013.
- **`CONFIG_CRYPTO_SELFTESTS=y`** (`_FULL` off), so that every algorithm runs its test vectors when it registers. `CRYPTO_FIPS` stays hidden, because `MODULE_SIG` is off.
- pkgrel 211 -> 212, with 16 sources aligned. The live pmaports tree is byte-identical to the repo mirror.

**Test plan:**
1. Check the embedded config.
2. Boot the image. `AES_ARM_BS` is built in, so if the fix were wrong, the boot self-test itself would now stop the phone before SSH comes up. That outcome would be a clear answer too.
3. Check that `/proc/crypto` and dmesg show real self-test results, with no `alg: ... failed`.
4. Run AF_ALG `xts-aes-neonbs` at 16 B and 4 KiB; its output must equal the generic `8b15091413196e6d…`.
5. Run `xchacha12-arm` with a 32-byte IV (the r211 script wrongly passed 16), then `adiantum`.
6. Do a dm-crypt round trip.
7. Run `cryptsetup benchmark`.
8. Then the r211 tests still pending: the dm-verity tamper test and `msm8974-smp-check.sh --suspend`.

r210 stays the rollback.

### r212 test boot: PASS

The phone ran image `b32c08c24acb68a2` (kernel `#213`, clang 23.1.6) with 4 CPUs.

**Boot self-tests ran for real this time.** `/proc/crypto` reports `selftest: passed` for all 53 algorithms. The NEON and ARM drivers are among them: `xts-aes-neonbs`, `ecb`/`cbc`/`ctr-aes-neonbs`, `nhpoly1305-neon`, `xchacha12-arm`, `xchacha20-arm`, `chacha20-arm`, `aes-arm` and `sha256-arm`. The boot log has no CFI report, no oops and no `alg: ... failed`. The only line from the self-test code is `alg: No test for stdrng (qcom-rng)`, which is informational.

**The paths that froze r211 now pass** (`tools/afalg-roundtrip.py`, which encrypts, then decrypts and compares):

| Test | Output (first 16 bytes) |
|---|---|
| `xts-aes-neonbs`, 16 B and 4 KiB, on CPU 0, 1, 2 and 3 | `8b15091413196e6d…`, identical to `xts(ecb(aes-generic))` and to x86; round trips OK |
| `xchacha12-arm`, 32-byte IV | `351d76e123dc7cbd…`, identical to `xchacha12-generic` |
| `adiantum(xchacha12-arm,aes-arm,nhpoly1305-neon)` | `cbf6334fdc7d91a4…`, identical to the all-generic instance; the default `adiantum(xchacha12,aes)` picks the NEON one |

**dm-crypt round trips (kcryptd workers).** Each test writes 4 MiB, removes the mapping, then reads through a fresh one: aes-xts-plain64 256, aes-xts-plain64 512 and adiantum all came back identical, and the bytes on disk were encrypted. The driver's refcount went from 1 to 2 for each mapping, so `xts-aes-neonbs` and the NEON Adiantum instance were the ones in use.

**`cryptsetup benchmark`** (MiB/s, encrypt / decrypt):

| Cipher | Key | MiB/s |
|---|---|---|
| aes-xts | 256b | 41.0 / 37.3 |
| aes-xts | 512b | 32.2 / 29.0 |
| xchacha12,aes-adiantum | 256b | 77.9 / 77.9 |
| xchacha20,aes-adiantum | 256b | 66.6 / 65.7 |
| aes-cbc-essiv | 256b | 24.0 / 29.5 |

For storage encryption on this SoC, Adiantum is about twice as fast as AES-XTS, so it is the one to use.

**Module tree.** The r212 tree, 529 compressed modules, went into `/usr/lib/modules/6.16.12-regenx`, followed by `depmod`. The r211 tree is saved as `/root/modules-6.16.12-regenx-r211.tar`.
- Extracting with `sudo tar` had kept the build user's uid 1000 as owner. The r211 tree was the same, and so were 11 hand-copied audio modules in the r210 `6.16.12` tree. That let an unprivileged user replace kernel modules. All of them are now `root:root`, with nothing group- or world-writable. Future installs use `tar --no-same-owner`.
- `dmesg_restrict=1` is now in force (r211 hardening), so `dmesg` needs sudo.

**Seen, not crypto:**
- `failed while handling packet from 1:16392`: the modem's QRTR node, also seen during r211 runs 5 and 7.
- The duplicate ramoops node fails with -22. The ramoops capture path is still unproven.
- The phone's clock was at Sep 12, because nothing has synced the time.

### r212 remaining checks (same boot)

All of these ran on the same boot, at uptime 85 to 90 min.

- **SMP with suspend (`msm8974-smp-check.sh --suspend`): PASS.** Speedup 4.2x, with every CPU doing work. One s2idle cycle completed (`suspend_stats` 0 -> 1) and all 4 CPUs came back. After resume, rmtfs and ModemManager were active and the modem was running. The log has 0 oops/BUG/WARNING/usercopy/fortify/CFI lines.
- **dm-verity (tmpfs scratch files, 1 MiB): PASS.**
  - The fresh mapping reads identical to the file.
  - One tampered byte gives an I/O error on read, logged as "data block 122 is corrupted".
  - A wrong root hash still *activates*, but `veritysetup status` says `corrupted` and every read fails ("metadata block 1 is corrupted").
  - So for RegenX: take the root hash from a trusted source, check `status` after opening, and pick a corruption policy (`--restart-on-corruption` or `--panic-on-corruption`). The default only returns EIO.
- **Audio enumeration: as before.** The card `Lumia1520-Q6` and wcd9320 `quietlog-rc1` are present, and both SLIMbus functions are UP (0xca, 0xcb). The two "Failed to get logical address" lines are the usual deferred probes, logged since August. Nothing was played.
- **Kernel feature check:** the active LSMs are capability, landlock, yama and apparmor. `dmesg_restrict=1`, `ptrace_scope=1`, `kptr_restrict=0`, the BPF JIT is still off, and `unprivileged_bpf_disabled=1`. The device-mapper targets are verity, crypt, striped, linear and error. There is no `hwrng` (qcom-rng has no self-test) and no watchdog.
- **Modem cold-boot check: exit 3, because MODEM_FS1 and MODEM_FS2 changed since the 2026-09-10 (phone clock) check.**
  - FS1 went from `e786a33704fe8e05` to `501b3bc1f37a00e0`, and FS2 from `18440a783f7e7822` to `0ac25f74a8e101be`.
  - MODEM_FSC, MODEM_FSG (the golden copy), DPP and SSD are unchanged.
  - Linux cannot have written them. rmtfs runs `-r`, so writes go to an in-memory shadow (modem doc, section 19), and the partitions are not opened for writing.
  - The likely writer is Windows. During the r211 freeze recovery the phone was force-reset several times, and without vol-down it booted toward Windows (the logo stayed up). FS1 and FS2 are the two copies the Windows modem stack syncs.
  - Otherwise the modem came up as on every boot: radio off, NetworkManager WWAN disabled, ModemManager `locked -> failed` (the same in all three reports).
  - The M0 backup is still the restore point. Re-baselining the reference, or diffing against M0 privately, is the user's call.
  - **Decision (2026-11-29): re-baseline.** `tools/msm8974-modem-boot-check.sh` now takes FS1 `501b3bc1f37a00e0` and FS2 `0ac25f74a8e101be` as the reference; the old values stay in a comment there. No diff against M0 was made, so the exact change is unknown. The modem boots and behaves normally from the new contents.
  - This sets up the real test: on boots that never reach Windows, FS1/FS2 must stay at the new values. A change on a Linux-only boot would mean something on Linux writes them, which is a real fault. Hold vol-down on forced resets so the phone goes to fastboot instead of Windows, or the check loses its meaning.

## ramoops: why it never captured anything (2026-11-29)

Found from the r212 boot log, `/proc/iomem` and lk2nd's source (`lk2nd/ramoops/ramoops.c`).

- **lk2nd already provides ramoops.** With `lk2nd.pass-ramoops` it adds `/reserved-memory/ramoops@30f80000` (512 KiB at the end of lk's scratch area): dump records in the first 256 KiB, the console in the last 256 KiB (`0x30fc0000`). The kernel reserves it (`OF: reserved mem: 0x30f80000..0x30ffffff ... ramoops`). lk1st's `fastboot oem ramoops console` reads the console from `0x30fc0000`.
- **The deviceinfo cmdline overrode it** with `ramoops.mem_address=0x30fc0000 ramoops.mem_size=0x80000 ramoops.console_size=0x40000 ramoops.record_size=0x2000`, there since the initial port. Module parameters win (`ramoops: using module parameters`), so the DT node then fails with `already initialized` / `-22`.
- **What that did:**
  - The kernel put its dump records at `0x30fc0000`, exactly where lk1st looks for the console. With no oops, that record is empty, so lk1st reported a console size of 0, and `get_staged` of a 0-byte stage wedged lk's USB.
  - The kernel put its console at `0x31000000`-`0x3103ffff`. That is ordinary System RAM (`10000000-7fffffff`), not reserved. ramoops maps it without taking it from the page allocator, so since July every console line may have overwritten memory that belonged to something else, and anything else could overwrite the log.
- **Fix:** drop the four `ramoops.*` parameters and keep `lk2nd.pass-ramoops`.
  - `pmaports/device-nokia-rm940/deviceinfo` (device pkgrel 9).
  - `tools/build-wcd9320-kernel.sh` also strips them from the built image's cmdline and refuses if one survives or `lk2nd.pass-ramoops` is missing, so an older device package can't bring them back.
  - Test image without a rebuild: `boot-1520-r212-ramoopsfix.img` (sha256 `78a0cc33e25f7e33`), r212 with only the cmdline field changed.
- **Not yet proven:** that the RAM survives the reset path. Test plan: boot the fixed image and check pstore uses `0x30f80000` with no `-22`; set `kernel.panic=10`; `echo c > /proc/sysrq-trigger`; the user holds vol-down through the reboot so it reaches lk1st (a Windows boot scrubs RAM and writes MODEM_FS1/FS2); run `fastboot oem ramoops regions` (information only, safe); boot the fixed image again and read `/sys/fs/pstore/`.

### Result (2026-11-29/30, r213): the region does not survive any reset

Run on r213, which carries the same cmdline fix (r212's modules were already replaced).

- **The kernel side is right now:** `OF: reserved mem: 0x30f80000..0x30ffffff ... ramoops`, `ramoops: using 0x80000@0x30f80000`, no `-22`, module parameters read back as `0x30f80000`/`0x80000`/`0x40000`/`0x2000`.
- **Panic test:** marker in kmsg, `kernel.panic=30`, `echo c > /proc/sysrq-trigger`, caught in lk1st with vol-down. `fastboot oem ramoops regions`: `DUMP:` lists nothing and `CONSOLE: (0x0) 0x0`. The kernel had written a `DBGC` header into every zone at probe, so the signatures reading 0 mean the 512 KiB was zeroed, not merely empty. Rebooting r213: `/sys/fs/pstore` empty.
- **Warm reboot test:** `qcom_wdt` unloaded (so systemd's `RebootWatchdogUSec=10min` could not arm it), `/sys/kernel/reboot/mode` set to `warm` (the default is `cold`), `systemctl reboot --reboot-argument=bootloader` after about 25 h of uptime, so the console zone was full. pm8941-pwrkey's reboot notifier then programs `PON_PS_HOLD_RST_CTL` to WARM_RESET. lk1st: same `CONSOLE: (0x0) 0x0`.
- **Not lk:** lk2nd clears the region only with `lk2nd.pass-ramoops=zap`, and `oem ramoops regions` only reads.
- **Conclusion:** something before lk1st zeroes `0x30f80000` on both warm and cold resets. The likely suspect is the Windows Phone UEFI (memory clearing on reset), which runs on every reset before BootShim. Whether it clears all of RAM or only the memory it uses itself is untested. A cheap way to tell: put the zone in RAM the kernel never maps (`mem=` below the top plus `ramoops.mem_address` up there, `lk2nd.pass-ramoops` off), warm reboot, then read `/sys/fs/pstore` on the next boot.
- **Practical consequence:** RAM crash logs do not work on this phone as booted today. The `ramoops.*` fix still stands (it stopped the kernel writing into unreserved RAM). Panic diagnostics need another route: the persistent journal, or a log streamed to the PC over USB during bring-up.
- **Side findings:**
  - **qcom_wdt** auto-loads from the DT at boot without a fault (identity `qcom_wdt`, state inactive, timeout 30 s, max 31 s, pretimeout 1). So the non-secure side can at least access the watchdog's registers.
  - **systemd** arms `/dev/watchdog0` on every reboot (`RebootWatchdogUSec=10min`) now that a driver exists.
  - **SSH:** the first ssh connection after an idle spell times out (`server not responding`) and the next one works. Warm the link with a throwaway `ssh true` before anything one-shot.

## cpufreq: measured, and set aside as its own project (2026-11-29)

- **All four cores run at about 958 MHz** (PMU cycle counter over a 0.5 s busy loop per CPU, r212), a fixed clock left by the firmware. MSM8974AB peaks at about 2.2 GHz. Idle temperatures are 41 C on the CPU zones.
- **This kernel has no Krait frequency scaling for msm8974:** no `krait-cc`/HFPLL/L2 clock nodes or 8974 HFPLL data, no CPU `clocks` or OPP tables, no SAW/SPM voltage regulator setup. `qcom-cpufreq-nvmem` knows `qcom,msm8974`, but it needs all of those underneath it, plus the PVS/speed-bin fuses.
- **Cost:** several driver and DT pieces plus fuse reading, where a wrong voltage means crashes or heat. That is a project, not an r213 item. At the fixed 958 MHz, nothing overheats and no throttling is needed.

## r213 "freeze recovery": staged (2026-11-29)

Goal: a hang like r211's should end in a panic that ramoops captures, not a dead phone.

- **Config** (both copies, sha512 `f2b559c56321e1e8`):
  - `WATCHDOG=y`, `WATCHDOG_CORE=y`, no `NOWAYOUT`, `WATCHDOG_SYSFS=y`, pretimeout governor `panic` as the default, `QCOM_WDT=m`. The DT node `watchdog@f9017000` (`qcom,kpss-wdt`, bark IRQ SPI 3) is already enabled. As a module, nothing touches the hardware until it is loaded, and the watchdog only runs once something opens `/dev/watchdog`.
  - `SOFTLOCKUP_DETECTOR=y`, `HARDLOCKUP_DETECTOR=y` (the buddy detector: arm32 has no NMI), `DETECT_HUNG_TASK=y` (120 s). None of them panics by default. That is a runtime choice (`kernel.softlockup_panic`, `hardlockup_panic`, `hung_task_panic`, `panic_on_oops`).
- `pkgrel` 212 -> 213.
- **Risk:** Windows' ACPI declares no watchdog (GTDT has no platform timers), so WP never told us whether the non-secure side may use the APSS watchdog. A secure-only block would fault on register access. A bite resets through TZ to an unknown place (maybe Windows, maybe download mode). So the bite test is a separate, deliberate step after the ramoops proof.
- **Test plan:** check the embedded config; load `qcom_wdt`; read `/sys/class/watchdog/watchdog0` (timeout, pretimeout); open it, pet it for 60 s, then close it with the magic `V` (proves control, no reset). Only with a separate go: stop petting -> bark -> panic -> ramoops -> bite.

### r213 watchdog results (2026-11-30)

- **Boot:** all 20 config checks match, 4 CPUs, no CFI/self-test/module errors. r213 needs its own module tree (every module's `__versions` differs from r212's under the same `6.16.12-regenx`), so it was installed with r212's tree tarred to `/root/modules-6.16.12-regenx-r212.tar`. `qcom_wdt` auto-loads from the DT and probes without a fault.
- **Feeding works:** opened, fed every 5 s for 300 s (longer than any bite below), magic-closed, `state=inactive`, no reset.
- **A bite resets the phone**, into lk1st when vol-down is held. **Linux does not set when it bites:**

  | timeout set | reset after last feed |
  |---|---|
  | 30 s | 244-250 s |
  | 10 s | 280 s |
  | 30 s (accidental, untimed) | > 164 s |

  The reset time does not follow the timeout, so the bark/bite times Linux writes are probably ignored and the firmware's own value applies (about 4-5 minutes). The bark (pretimeout panic) never fired. `bootstatus` reads 0 after a bite (the boot chain probably clears `WDT_STS`).
- **MODEM_FS1 changed** across the bites: `501b3bc1f37a00e0` -> `552b3005f2392e55`. FS2, FSC, FSG, DPP and SSD are unchanged.
  - It was still `501b` after the panic reset, the warm reboot and the first (accidental) bite. So it changed at the second or third bite; the boot between them was not checked.
  - All 3072 sectors differ from both the old FS1 and FSG, so it is a complete new image, the way a full EFS sync looks, not damage to a few sectors.
  - rmtfs still runs with `-r`, so the modem's writes stay in memory and Linux did not write it. Something in the boot chain after a watchdog reset is the suspect.
  - The modem boots normally on it (MBA and MPSS decrypted, `running`, ModemManager the same as before).
  - A private copy of the new FS1 is in WSL `~/modem-backup/20261130-fs1-changed/` (device-specific: never commit or upload). No copy of the `501b` content exists; the only backup is the Nov-14 one (`e786a337`).
- **Confirming bite (same day): no reset.** `qcom_wdt` loaded by hand (after the blacklist below), timeout 10 s, opened under `systemd-run`, fed once, then held open unfed: the phone stayed up for the full 360 s and was magic-closed. FS1-FSG unchanged (FS1 still `552b`).
  - So arming the watchdog and not feeding it does not reliably reset the phone: 3 resets (244-280 s), then none in 360 s. Either the bite depends on something the firmware does (TZ feeding the watchdog itself is one possibility), or the earlier resets had another cause that happened while it was armed.
  - The FS1 rewrite is therefore still unexplained; only "Linux did not write it" (rmtfs `-r`) is established.
  - **Verdict:** this watchdog is not dependable freeze recovery. `tools/regenx/modprobe.d/regenx-no-wdt.conf` (`blacklist qcom_wdt`, installed as `/etc/modprobe.d/regenx-no-wdt.conf`) keeps it from loading, so systemd can no longer arm it on reboot. `modprobe qcom_wdt` still works by hand.
- **Test-harness lessons:** systemd stops an ssh session's scope when the session ends and kills everything in it, `sudo setsid -f` included, which twice left the watchdog armed and unfed. Use `systemd-run`. The first ssh after an idle spell fails, so keep one session open for timing.
