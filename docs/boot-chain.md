# Boot chain

The 1520 has no Android-style `aboot` partition — it boots
SBL → Qualcomm UEFI → Windows Boot Manager. This port chainloads LK
(lk2nd's single-device "lk1st" build) from inside that UEFI environment:

```
SBL → Lumia UEFI → BootShim (as resetphone.efi) → lk1st → fastboot → kernel
```

## Installing the bootloader

Prerequisite: bootloader unlocked with WPInternals (the 1520 is a
supported "Spec B" device). Use WPInternals mass-storage mode to edit the
EFIESP partition:

1. Back up `resetphone.efi`, then replace it with **BootShim.efi** from
   imbushuo's [boot-shim](https://github.com/imbushuo/boot-shim) (build it or
   use a trusted release; not redistributed here).
2. Copy your built `lk_s.elf` to the **root of the same volume**, renamed to
   exactly `emmc_appsboot.mbn`. BootShim looks for that file name, validates
   it as an ARM ELF, copies the load segment to `0x0FF00000` and jumps.
   It must be the ELF (`lk_s.elf`) — the flat `emmc_appsboot.mbn` that the
   lk2nd build also produces will fail BootShim's ELF checks.
3. Trigger the boot path that runs `resetphone.efi`. lk1st starts, exposes
   fastboot over USB, and (built with `DEBUG_FBCON=1`) logs to the panel.

Note: lk1st has no panel driver for the 1520, so after the BootShim text the
screen does not update while in fastboot — the device is alive; check
`fastboot devices`.

## Why the load-address patch is required

lk2nd force-overrides the boot image header addresses
(`ABOOT_FORCE_KERNEL_ADDR`). The stock msm8974 value (`0x00008000`) places
the kernel directly over the UEFI framebuffer, which on this device lives at
physical `0x00400000` (read from the MDP5 `RGB0` pipe registers on live
hardware). The decompressing kernel overwrites the active scanout buffer
(symptom: full-screen noise) and the display is unusable.

`0001-msm8974-raise-forced-load-addresses.patch` moves the kernel to
`0x10008000` and tags/ramdisk to `0x13e00000`/`0x14000000`, clear of both
the framebuffer and lk's fastboot download window at `0x11000000`.

Caveat: the patch changes the *global* msm8974 defaults, which is fine for a
1520-only lk1st build but needs device-scoping before any lk2nd upstreaming.

## Useful lk1st commands

```
fastboot oem log            # stage the LK boot log
fastboot get_staged log.txt # fetch it
fastboot oem ramoops console # previous kernel's ramoops (if it survived)
fastboot oem debug readl <addr> # peek MMIO (how the fb address was found)
```

## Day-to-day boot

Two ways in, both through BootShim (power on **holding vol-down**):

- **Standalone:** release vol-down when the BootShim text appears. lk1st
  boots the kernel installed on the phone through `extlinux.conf`
  (below).
- **Fastboot:** keep holding vol-down for about 3 s. lk1st stays in fastboot,
  and `fastboot boot boot.img` RAM-boots an image from the PC as before.
  Run `tools/check-bootimg.py` against every freshly built image first. It
  catches every mistake we made, so you don't have to repeat them.

By default a plain power-on (no keys) still boots Windows: only the
vol-down path runs `resetphone.efi`, which is BootShim. Do not leave Windows
running on a phone whose `Data` partition now holds Linux (see the README
warning). The next section makes the power button alone boot Linux.

## Power button straight to Linux (optional)

Windows Boot Manager reads `EFIESP\efi\Microsoft\Boot\BCD`. On the RM-940:

| BCD object | What it is |
|---|---|
| `{9dea862c-…}` bootmgr | `DefaultObject` (element `23000003`) = `{7619dcc9-fafe-11d9-b411-000476eba25f}` "Windows Loader"; `24000002` boot sequence = `{01de5a27-…}` "Mobile Startup App" (runs first on every boot) |
| `CustomActionsList` (`27000030`) | scan code `0x48` (vol-up) → `54000001` = `{0ff5f24a-…}` "FFU Loader" (flash mode); `0x50` (vol-down) → `54000002` = `{bd8951c4-eabd-4c6f-aafb-4ddb4eb0469b}` "Reset My Phone Application", `\windows\system32\boot\resetphone.efi`, i.e. BootShim |

Setting `DefaultObject` to `{bd8951c4-eabd-4c6f-aafb-4ddb4eb0469b}` makes a
plain power press run BootShim. lk1st then sees no key and boots extlinux.
Vol-down behaves as before, and vol-up flash mode is untouched, so
WPInternals can always restore the BCD. Windows no longer boots.

Both GUID strings are 38 UTF-16 characters long, so this is an in-place
overwrite of one value's data. Before writing, check that the hive is clean
(the two sequence numbers in the `regf` header, at offsets 4 and 8, are
equal), so the boot manager has no transaction log to replay over the edit.
Keep a copy of the original. `bcdedit /store <copy> /enum all /v` reads a
copy of the store from an elevated Windows shell.

Verified 2026-12-04: power alone boots through BootShim to Linux, with the
same health checks as above.

## Standalone boot (extlinux)

lk2nd can boot without fastboot by scanning ext2 partitions for
`/extlinux/extlinux.conf`. Three lk patches and three rootfs settings make
that work on the 1520.

### lk patches (`lk2nd/0002`–`0005`)

| Patch | Why |
|---|---|
| `0002` link at `0x0ff00000` | BootShim copies the ELF load segment to `0x0ff00000` and jumps there. Required for any lk1st build, standalone or not. |
| `0003` extlinux load base | extlinux boot ignores `ABOOT_FORCE_*` and loads the kernel at `BASE_ADDR + 0x8000` = `0x8000`, under the UEFI framebuffer at `0x00400000`. `LK2ND_BOOT_BASE=0x10000000` uses the same window as fastboot. |
| `0004` vol-down hold window | lk is only reached with vol-down held, so it always saw "vol-down pressed" and went to fastboot. With `LK2ND_FASTBOOT_HOLD_MS=3000`, releasing within 3 s boots normally and holding enters fastboot. lk's log says which: `vol-down released after N ms` / `vol-down held for 3000 ms`. |
| `0005` GPT subpartitions | lk's partition scanner was MBR-only. postmarketOS puts `pmOS_boot` and `pmOS_root` in a **GPT** inside the `Data` partition, which lk saw as one blob ("Bootable file system not found"). It now reads the GPT behind a protective MBR. |

`fastboot continue` also runs the extlinux path, but it stops fastboot
first, so a failed attempt leaves no USB and no log. Test with a real
power-on and read `fastboot oem log` after the fallback instead.

### Rootfs

1. **Install the kernel package** on the phone (`apk add` the
   `linux-postmarketos-qcom-msm8974` apk). `fastboot boot` never touches
   `/boot`, so a phone that has only been RAM-booted still has whatever
   kernel the rootfs was installed with.
2. **Generate `extlinux.conf`** with `/etc/deviceinfo`, which boot-deploy
   sources after the packaged deviceinfo:
   ```
   deviceinfo_generate_extlinux_config="true"
   deviceinfo_kernel_cmdline="console=tty0 cpuidle.off=1 clk_ignore_unused pd_ignore_unused lk2nd.pass-simplefb=relocate lk2nd.pass-ramoops msm.vram=128M loglevel=4"
   ```
   boot-deploy appends `pmos_boot_uuid`/`pmos_root_uuid` from `/etc/fstab`.
   A custom `deviceinfo_kernel_cmdline` replaces the flags postmarketOS
   adds itself. That includes Plymouth's (`/usr/lib/kernel-cmdline.d/20-plymouth.conf`).
   Without `splash`, Plymouth shows text instead of its theme. To keep a
   graphical boot splash, add
   `splash plymouth.ignore-serial-consoles plymouth.prefer-fbcon`.
   With `splash` set, the initramfs starts plymouthd about 0.5 s after the
   kernel. Its busybox init does not run `plymouth update-root-fs` before
   `switch_root`, which empties the initramfs. So a theme that loads images
   after the handover finds nothing. To fix it, add a hook
   `/etc/mkinitfs/hooks-cleanup/10-plymouth-update-root-fs.sh` that runs
   `plymouth update-root-fs --new-root-dir=/sysroot`. If the theme keeps
   its images outside `/usr/share/plymouth`, also list them in
   `/etc/mkinitfs/files-extra/`. For a quiet boot add `quiet loglevel=3
   systemd.show_status=false vt.global_cursor_default=0` (this also hides
   the cursor at the text login).
3. **Put the ADSP firmware in the initramfs.** `QCOM_Q6V5_PAS=y` probes the
   ADSP before switch_root, so `adsp.mdt` must be in the initramfs or the
   ADSP stays offline ("Direct firmware load for adsp.mdt failed with error
   -2"). Create `/etc/mkinitfs/files/10-adsp-firmware.files` listing
   `/usr/lib/firmware/adsp.mdt` and `adsp.b00`–`adsp.b15` (your own
   firmware, split with `tools/pil-split.py`), then run `mkinitfs`.

Never create `extlinux.conf` while an lk1st **without** `0003` is installed:
it would autoboot the kernel over the framebuffer.

### Results (r217, 2026-12-04)

After the ADSP fix, 5 of 6 standalone cold boots came up clean: ADSP and
modem running, 4 CPUs, GPU behind its IOMMU, kmscube on FD330, no faults.
One froze hard during systemd startup (~85 s or later). There was no
hung-task output, the console stopped updating, and USB went away. Its
journal ended at 84 s, after a 15 s stall in `qcom_smgr`'s failing probe
(3 ms on good boots) and a `/boot` mount 20 s late. The cause is unknown and
may be the same as the r216 freeze in
[display-gpu-plan.md](display-gpu-plan.md).
