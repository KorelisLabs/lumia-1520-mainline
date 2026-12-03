# Display (MDP5/DSI) and GPU (Adreno 330): scoping and plan (2026-12-01)

Today the screen runs on `simpledrm`: the UEFI leaves the panel on and MDP5
scanning out a framebuffer at `0x00400000`, and Linux only writes pixels into
it. Linux cannot put the panel to sleep (only the PM8941 WLED backlight can go
off), and the Adreno 330 is unused, so every pixel is drawn by the CPU.
This page collects what is known before any build. Everything here was read,
nothing was changed.

Sources: [ACPI] the phone's DSDT (`GPU0`: the `_ROM` panel configuration,
`_CRS`, and its PEP power states) — analysis only, never committed;
[LIVE] r213 on the phone, read-only (`tools/mmio-read.py`, debugfs);
[KSRC] linux 6.16.12-msm8974.

## The panel

[ACPI] Codename "Smokey": 1080x1920, 24 bpp, 60 Hz, MIPI DSI on 4 lanes,
virtual channel 0. Active area 75 x 132 mm. Timings: hfp 16, hbp 10,
hsync 26, vfp 0, vbp 0, vsync 2; reported pixel clock 65.6 MHz. Tearing-effect
signal on a dedicated pin; Windows leaves the TE check off.

**Command mode**, confirmed on the running phone [LIVE]:
- `DSI0_CTRL` = `0x1f5`: enabled, CMD_MODE_EN, lanes 0-3, clock enabled.
- MDP5 `CTL0` top = `0x00020020`: command mode, output to interface 1 (DSI0);
  `DISP_INTF_SEL` = `0x100` (interface 1 is DSI). Every INTF timing engine
  and ping-pong tear check reads 0, as expected in command mode.
- `DSI0_CMD_CFG0` = `0x00100008` (RGB888), `CMD_CFG1` = `0x00013c2c`
  (write_memory_start `0x2c`, continue `0x3c`).

Init sequence [ACPI] (present in the panel configuration but commented out:
Windows relies on the UEFI having switched the panel on): exit sleep `0x11`,
wait 120 ms, `0x36 = 0xd4` (address mode), `0x53 = 0x2c` (display control),
`0x51 = 0x32` (brightness), `0x55 = 0x03` (CABC), display on `0x29`.
Off sequence: `0x10` (enter sleep), wait 120 ms, `0x28` (display off),
`0x53 = 0x00`, `0x51 = 0x00`. Reset: hold 10 ms.

Open: whether the UEFI sends more than this (manufacturer registers). If the
short sequence leaves the panel dark, the next source is the UEFI's own
display driver, read from the `UEFI` partition (read-only, analysis only).

## Power, reset, TE

| Signal | Source | State now [LIVE] |
|---|---|---|
| PM8941 **L2**, 1.2 V, 4.16 mA | [ACPI] GPU0 power state D0 | on, 1.2 V (our DT) |
| PM8941 **L12**, 1.8 V, 13 mA | [ACPI] same | on, fixed 1.8 V, always-on (our DT) |
| **PM8941 GPIO19** = panel reset | [ACPI] GPU0 `_CRS`: `\_SB.PM01` pin `0x690` (pin = `0x5F8 + 8n`, decoding from `docs/audio/r191-visa-amp-mapping.md`) | output **high** (reset released) |
| **TLMM GPIO12** = TE | [ACPI] the PEP muxes GPIO12 when the display is on; on msm8974 GPIO12 function 1 is `mdp_vsync` | input, function 0 (the UEFI does not use TE) |

The supplies are already at Windows' voltages and constrained to them in our
DT, so the bring-up changes no voltage. Panel commands are standard DCS.

## Display controller and GPU in mainline

- [LIVE] `MDP_HW_VERSION` = `0x10020000` (MDP5 rev 2, mainline's
  `msm8x74v2_config`); `DSI0` version `0x10010000` (6G v1.1).
- [KSRC] `qcom-msm8974.dtsi` has `mdss`, `mdp`, `mdss_dsi0`, `mdss_dsi0_phy`
  (28 nm HPM), `gpu` (`qcom,adreno-330.1`) and OCMEM, all disabled by default.
  Six msm8974 boards in this tree enable MDSS and the GPU (Nexus 5,
  Galaxy S4, Xperia Z3 / Z3 Compact, Fairphone 2, OnePlus One).
- **No IOMMU** is used for MDP or GPU on msm8974 in mainline
  (`// iommus = <&gpu_iommu 0>`): buffers come from a contiguous carveout
  (`msm.vram=`; one 1080x1920x32 frame is 7.9 MiB, so the 16 MiB default is
  too small for double buffering).
- Kernel config already has `DRM_MSM`, `DRM_MSM_MDP5`, `DRM_MSM_DSI`,
  `DRM_MSM_DSI_28NM_PHY`, `QCOM_OCMEM`, `DRM_MIPI_DSI` (all `=y`).
- Userspace: Mesa 26.1.1 on the phone already includes freedreno
  (`msm_dri.so`). Missing: the GPU microcode `qcom/a330_pm4.fw` and
  `qcom/a330_pfp.fw` (linux-firmware, redistributable; Alpine only ships them
  inside `linux-firmware-qcom`, 210 MiB installed).
- The A330 keeps its GMEM in OCMEM, which mainline locks through SCM calls
  (`qcom_scm_ocmem_lock`, `restore_sec_cfg`). Legacy SCM calls and PAS work on
  this firmware (`docs/trustzone-quirks.md`); the OCMEM calls are untested.

## Plan

1. **Display (screen sleep, real DRM).** DT: enable `mdss`/`mdp`/`dsi0`/
   `dsi0_phy` with L2 and L12, a panel node (reset = PM8941 GPIO19 active low,
   TE = GPIO12 `mdp_vsync`), WLED as the panel's backlight; `msm.vram=64M`.
   A small `panel-nokia-rm940` (or "Smokey") DSI driver with the sequences
   above. Check: msm takes over from simpledrm, the panel re-initialises,
   picture correct (orientation from `0x36 = 0xd4`), DPMS off/on puts the
   panel to sleep and wakes it.
2. **GPU.** Enable `gpu`, install the two a330 microcode files, confirm OCMEM
   allocation (the SCM calls), then `kmscube` and a GL benchmark on freedreno.
3. **UI on top**: Phosh (or the chosen shell) on the GPU; boot splash.

Risks: the short init sequence may not be enough (then: UEFI driver
analysis); the OCMEM SCM calls may be refused by this TrustZone (then: GPU
blocked until a workaround, display unaffected — steps 1 and 2 are
independent). Failure modes are a dark screen with USB SSH still up; r213
stays the rollback. No step changes a voltage.

## r214 "display": staged (2026-12-01)

- `patches/0014-drm-panel-add-nokia-rm940-panel.patch`: `panel-nokia-rm940`
  (`nokia,rm940-panel`), `CONFIG_DRM_PANEL_NOKIA_RM940=y`. 0013 stays reserved
  for the M6 voice patch. Prepare: reset (10 ms low, 20 ms settle), LPM, the
  firmware's on-sequence plus `set_tear_on` (MDP5 command mode paces frames
  on TE), display on. Unprepare: display off, tear off, sleep in, 120 ms,
  reset held. Flags: non-continuous clock (live `LANE_CTRL` = 0), no EoT
  (firmware `DSIDisableEoTAfterHSXfer`). `prepare_prev_first` so the DSI host
  is up before the DCS commands.
- Link rate: the live DSI PLL runs at VCO 429.9 MHz, byte clock 107.5 MHz,
  **860 Mbit/s per lane** (pixel 143.3 MHz). The mode is set to exactly 60 Hz
  (130.5 MHz pixel clock, 783 Mbit/s per lane), just under what the firmware
  already drives.
- DT (`qcom-msm8974-microsoft-rm940.dts`): `mdss`, `mdss_dsi0` (vdda L2, vddio
  L12), `mdss_dsi0_phy` (vddio L12), panel with reset PM8941 GPIO19 active
  low, WLED backlight, TE pin GPIO12 `mdp_vsync`. `simple-framebuffer` stays
  for the early console. The DTB compiles against 6.16.12 with all patches.
- `msm.vram=128M` in deviceinfo (device pkgrel 10), and added by the build
  script if missing.
- Kernel pkgrel 214, 16 local checksums OK; the live pmaports tree matches
  (the live device package keeps its own branding, edited in place).
- The module release is `6.16.12-lumia` from this build on (the
  `CONFIG_LOCALVERSION` rename), so the whole module tree must be installed
  before the first boot, or USB networking and SSH have no modules.

**Test plan:** install the r214 module tree; boot r214 with `fastboot boot`.
Expect simpledrm to hand over to `msm` (`[drm] Initialized msm`), the panel
to blank briefly and come back with the console. Check `dmesg` for
`panel-nokia-rm940`, DSI and `pp done` timeouts; picture orientation
(`0x36 = 0xd4`); `/sys/class/drm` shows the DSI connector; then DPMS off/on
(`echo 1 > /sys/class/graphics/fb0/blank`, then `0`) to prove the panel sleeps
and wakes. Failure is a dark panel with USB SSH still up; r213 is the
rollback.

## r214 result: PASS (2026-12-02)

Booted with `fastboot boot` (image sha256 `1a72077b…8b44`), module tree
`6.16.12-lumia` installed beforehand (530 modules).

- `msm` binds MDP5 v1.2 + DSI0 at 3.7 s (`using 128M VRAM carveout`, `no
  IOMMU, fallback to phys contig buffers`), `fb0` becomes `msmdrmfb`;
  `card1-DSI-1` connected, 1080x1920. The panel visibly re-initialises (one
  flicker) and the console comes back **the right way up**: `0x36 = 0xd4` is
  correct.
- TE: TLMM GPIO12 in function 1, sampled read-only at the pad: **60 Hz**
  (30 edges per 250 ms) while the panel is on, 0 while it sleeps, and back
  at 60 Hz in the first 250 ms after wake.
- DPMS: `echo 1 > /sys/class/graphics/fb0/blank` takes 0.34 s, the panel
  goes black with the backlight off (`bl_power` 4, connector `dpms` Off);
  `echo 0` brings it back in 0.34 s with the console intact. Observed on the
  phone twice.
- No panel init errors; USB gadget, SSH and the codec modules load as on r213.

Open (cosmetic or later):
- `pp done time out, lm=0`: one at the first frame after every enable (the
  panel is still waking), about five while blanking (frames queued as TE
  stops). The first wake of the boot also produced a ~10 s burst (about 10
  per second) with TE healthy afterwards; it did not repeat on the second
  cycle. Watch for it under a GPU-drawn UI.
- simpledrm WARNs at boot: `mdss_byte0_clk` / `mdss_pclk0_clk` "status stuck
  at 'off'" because the `simple-framebuffer` node lists the DSI byte and
  pixel clocks, whose parent (the DSI PLL) is not registered yet.
  `clk_ignore_unused` already keeps them running, so the fix is to drop
  those two clocks from the node.
- `sys_imageblit/sys_fillrect: framebuffer is not in virtual address space`:
  a once-only fbdev notice; drawing works.

## r215 "gpu": staged (2026-12-02)

- DT: `&gpu { status = "okay"; }` (as the Nexus 5, FP2 and the other
  msm8974 boards do). The compiled node is `gpu@fdb00000`,
  `qcom,adreno-330.1`, `sram` pointing at OCMEM. `simple-framebuffer` drops
  `MDSS_BYTE0_CLK` and `MDSS_PCLK0_CLK` (the r214 WARNs).
- Kernel pkgrel 215; config unchanged, so the r214 module tree
  (`6.16.12-lumia`) stays valid.
- Microcode on the phone, by hand for now (no package owns them yet):
  `/lib/firmware/qcom/a330_pm4.fw` (9220 bytes, sha256 `2057bff3…b000`) and
  `a330_pfp.fw` (2212 bytes, `e4ee76b2…b5de`), from the linux-firmware
  repository (GitLab mirror). The kernel loads them on the first open of the
  DRM device, not at boot, so the initramfs does not need them.
- What happens at boot [KSRC]: `adreno_bind` → `a3xx_gpu_init` →
  `ocmem_allocate(1 MiB)`, which calls `qcom_scm_ocmem_lock` when TrustZone
  reports the call available (otherwise it programs the GFX MPU registers
  directly). A refused lock logs `could not lock` and fails the GPU init, and
  because the GPU is a component of the msm bind, the whole msm driver then
  fails and simpledrm keeps the console (the r213 state). r214 is the
  rollback.

### r215 first boots (2026-12-02)

- Boot 1 (quiet console): **hung** on the lk2nd screen with a striped bar at
  the top, no USB. Not reproduced.
- Boot 2, same image with `ignore_loglevel` and
  `dyndbg="file ocmem.c +p; ..."`: booted. Findings:
  - **OCMEM through TrustZone works**: `qcom_scm: convention: smc legacy`,
    `ocmem: configuring scm` (restore_sec_cfg), then `using 1024K of OCMEM at
    0x00000000 for client 0` — the SCM lock was accepted.
  - The GPU stops at `a3xx_gpu_init: No memory protection without IOMMU`
    (-ENXIO): mainline refuses an A3xx without an IOMMU unless
    `msm.allow_vram_carveout=1`. msm8974's GPU IOMMU node is commented out
    in mainline (`// iommus = <&gpu_iommu 0>`).
  - As predicted, the failed GPU bind takes the whole msm bind down
    (`adev bind failed: -6`, `panel-nokia-rm940: Failed to attach to DSI
    host: -6`) and simpledrm keeps the console (`card0-Unknown-1`).
  - Also: `Couldn't initialize GPU devfreq` (no OPP table; fixed clock).
  - Boot 1's hang most likely sits on this failure/unwind path (msm teardown
    or the OCMEM unlock after the GPU init fails); it disappears once the
    bind succeeds, but note it.
- The choice: `msm.allow_vram_carveout=1` (GPU works, but GPU command
  streams can reach all physical memory — no isolation between GPU users and
  the kernel) versus bringing up the GPU IOMMU (`qcom_iommu`,
  `qcom,msm-iommu-v1`, which needs a TrustZone secure page-table init call,
  untested here like OCMEM was).

### r215 + `msm.allow_vram_carveout=1` (dev test only): GPU PASS

- Boot 3 (quiet console, cmdline patched with `tools/patch-cmdline.py`):
  booted. `bound fdb00000.gpu (ops a3xx_ops)`, OCMEM locked again, msm
  takes over as on r214, `/dev/dri/renderD128` appears.
- The fbdev client opens the GPU at 18.7 s, before the rootfs is mounted:
  `failed to load a330_pm4.fw` (-2). Harmless: the next open retries and
  logs `loaded qcom/a330_pm4.fw` / `a330_pfp.fw`.
- `kmscube -D /dev/dri/card1`: freedreno **FD330, OpenGL ES 3.0, Mesa
  26.1.1**; 30 s of rendering, no GPU fault or hang, zero `pp done`
  timeouts. Seen on the phone: two flickers (the panel re-initialised on the
  modeset when kmscube takes the screen), then a clean, colourful,
  spinning cube. Note: over ssh kmscube exits at once ("user interrupted!")
  because it watches stdin; run it as `sleep 40 | timeout -s INT 30 kmscube`.
- Boot 3 was slow (msm at 18.4 s instead of 3.7 s; SSH after ~90 s): the
  `tsl2772` light/proximity sensor on I2C bus 2 (0x39) blocked its probe for
  15.3 s and failed with -110 (timeout), holding up everything probed after
  it, eMMC included. Not display related; intermittent (r214 and boot 2 did
  not stall).
- Also seen: `qcom_icc_rpm_smd_send mas/slv ... error -6` when OCMEM and the
  GPU cast their interconnect votes (the RPM rejects those nodes), and `GPU
  devfreq` missing (no OPP table). Both mean the GPU runs at whatever bus and
  core clocks the firmware left; check performance before tuning.
- Security note: without an IOMMU the GPU can reach all physical memory, and
  `/dev/dri/renderD128` is mode 0666. Acceptable on the dev phone only; the
  GPU IOMMU comes next.

## GPU IOMMU: scoping (2026-12-02)

[ACPI] Windows drives the GPU's SMMU itself (`\_SB.MMU3`, `_HID` QCOM2400,
GUID `9833c712-...`): registers `0xFDB10000`, length `0xB000`; interrupts
SPI 38 (global) and SPI 240/241/242; two context entries (`CTX1`/`CTX2`)
and per-context stream-to-context tables (`S2C1`/`S2C2`), i.e. the OS, not
TrustZone, programs the stream mapping. `XPUE` = 1. MMU0-MMU4 cover the
other multimedia SMMUs (MMU4 at `0xFDC84000`).

[KSRC] 6.16.12: `qcom_iommu` (`qcom,msm-iommu-v1`) exists but only for the
msm8916 family and assumes TrustZone programs the global space
(`restore_sec_cfg`, secure page-table init) and LPAE page tables. No
msm8974 IOMMU node exists (`// iommus = <&gpu_iommu 0>`).
`CONFIG_QCOM_IOMMU`, `ARM_SMMU`, `IOMMU_IO_PGTABLE_LPAE` are all off.

Upstream: Dmitry Baryshkov, "iommu: qcom_iommu: implement support for
instances on MSM8974", 12 patches, posted 2026-08-09 (linux-arm-msm, thread
on ratatoskr.run `17388798`; depends on an msm8974 mmcc fix). Per its
patches: per-instance compatibles (`qcom,msm8974-gpu-iommu`, `-mdp-iommu`,
`-venus-iommu`); the **GPU IOMMU is OS-managed** (no `qcom,iommu-secure-id`,
no `restore_sec_cfg`: the driver resets and programs SMR/S2CR/CBAR/sCR0
itself), matching the Windows tables; **short-descriptor (ARMv7S) page
tables**, since this SMMU does not walk LPAE; context state restored after
GDSC power collapse; faults terminate instead of stall. Reported working:
APQ8074 dragonboard (GPU, kmscube) and Moto X 2014 (MSM8974PRO-AC, display
and GPU); on MSM8974PRO-AA kmscube rebooted the device (open in the thread;
suggestions: `GENPD_FLAG_NO_STAY_ON` on the Oxili GDSCs, a manual VDDGFX
vote). Merge status unconfirmed; based on 7.x, so it needs a backport to
6.16.12.

Plan: fetch the series and the mmcc fix; backport into the compile-check
tree and build-check there; enable `QCOM_IOMMU` + `IOMMU_IO_PGTABLE_ARMV7S`;
DT: the GPU IOMMU node only (MDP stays on the carveout for now: scanout is
read-only and its IOMMU is TrustZone-secured); `iommus` on the GPU node;
drop `msm.allow_vram_carveout`. Test: GPU binds without the override,
kmscube, then a deliberate out-of-range GPU access must fault and be
terminated (proves isolation). Known risk: the PRO-AA reboot.

## r216 "gpu-iommu": staged (2026-12-02)

- **Patch 0015**: a backport of the series above (patches 01-11) plus
  "drm/msm: detach the ARM DMA mapping before attaching our own domain"
  (v2 3/3 of "Fix GPU and display on ARM32", same author, Reviewed-by
  Konrad Dybcio). On ARM32 the DMA layer attaches its own IOMMU mapping to
  every device behind an IOMMU, and msm's attach then fails with -EBUSY;
  the patch detaches it first. Three hunks needed hand-porting to 6.16.12
  (written up in the patch header). Compile-tested at W=1 (`qcom_iommu.o`,
  `io-pgtable-arm-v7s.o`, `msm_iommu.o`); the patch dry-runs clean on
  pristine 6.16.12.
- Not taken: patch 12 (the SoC dtsi) and the msm8974 mmcc fix, which the
  cover letter needs only for display through the MDP IOMMU.
- Config: `CONFIG_QCOM_IOMMU=y` and `CONFIG_IOMMU_IO_PGTABLE_LPAE=y`
  (`ARMV7S` was already on). It selects `ARM_DMA_USE_IOMMU`, `IOMMU_API` and
  `OF_IOMMU`; the build's syncconfig fills those in.
- DT, GPU instance only: `gpu_iommu: iommu@fdb10000`
  (`qcom,msm8974-gpu-iommu`, global space `0xfdb10000`+`0x2600`, context
  banks at `0xfdb18000`; clocks OXILICX_AHB/AXI + OXILI_GFX3D as
  iface/bus/tbu; OXILICX GDSC; `iommu-ctx@0` GFX3D_USER and `@1000`
  GFX3D_PRIV, both SPI 241), and `iommus = <&gpu_iommu 0>` on `&gpu`. dtc:
  no new warnings; the compiled `gpu@fdb00000` carries the phandle.
- Why the MDP stays off: its instance is TrustZone-programmed (secure id 1),
  and it is not needed for isolation. [KSRC] `msm_use_mmu()` looks only at
  the MDP/MDSS device, so with a GPU-only IOMMU every GEM buffer still comes
  from the `msm.vram` carveout (contiguous, so scanout works unchanged). The
  GPU, however, gets an address space, reaches those buffers only through
  its own page tables, and `a3xx_gpu_init` no longer needs
  `msm.allow_vram_carveout`. Costs that remain: GEM is capped at the 128M
  carveout, and dma-buf import from *other* devices is refused (same-device
  sharing between a compositor and its clients is unaffected).
- Kernel pkgrel 216. msm and the IOMMU driver are built in, so the fix
  itself is in the zImage; but the config changed, so install this build's
  module tree before booting (as for r214) to keep modules and kernel from
  the same configuration.

**Test plan (r216):**
1. Boot **without** `msm.allow_vram_carveout`. Expect `qcom-iommu`
   probing `fdb10000.iommu`, `bound fdb00000.gpu`, no `No memory protection
   without IOMMU`, `card1-DSI-1` and `renderD128` present.
2. `kmscube` 30 s: no `context fault`/`fsr` lines, no hang, no reboot (the
   PRO-AA failure; fallback is `GENPD_FLAG_NO_STAY_ON` on the Oxili GDSC).
3. Isolation: a GPU access to an unmapped address must produce an IOMMU
   context fault that is terminated (the GPU recovers or the job is killed),
   not a silent write to RAM.
4. Blank/unblank and a second kmscube run (the GDSC collapses between runs,
   so this exercises the context-bank restore).

### r216 first boot (2026-12-02): frozen ~45 s in

- Verbose-console image, no `allow_vram_carveout`. The IOMMU probed
  (`qcom-iommu-ctx fdb18000.iommu-ctx: found asid 0`, `@fdb19000 asid 1`,
  `fdb00000.gpu: Adding to iommu group 0`) and the GPU bound **without**
  "No memory protection" — the IOMMU path itself came up. The GPU never ran
  (the fbdev client's microcode load failed in the initramfs, as on r215).
- Then the boot slowed and froze: the journal on disk stops ~45 s after
  the kernel started; no SSH, no USB device at all. At 368 s the console
  showed hung-task reports: systemd-journal and plymouthd stuck in ext4
  writes (eMMC I/O stopped); rmtfs, starting the modem
  (`q6v5_load` → `qcom_scm_ssd_parse_md` → `qcom_scm_clk_disable`), stuck
  on the clock prepare lock, held by a deferred-probe kworker that was
  itself stuck in `clk_smd_rpm_prepare` → `qcom_rpm_smd_write` on the RPM
  channel mutex. Nothing in the saved log after the probe.
- Reading: one CPU stalled for good. That freezes whatever task held the
  RPM mutex, and the interrupts the eMMC and RPM acks need; everything else
  piles up behind it. The suspect in the new code: `qcom_iommu_fault` reads
  the context bank's FSR unconditionally, but these instances gate their
  clocks (and collapse with the Oxili GDSC) while runtime suspended, and a
  read from an unclocked MMSS block stalls the CPU on the bus with
  interrupts off. r215 had no handler on SPI 241, so it was immune.
- Recovery without a rebuild: r216's kernel with its DTB edited (GPU
  `iommus` removed, IOMMU node disabled) plus `msm.allow_vram_carveout=1`
  — boots normally (SSH at ~88 s). The r216 config is therefore fine; the
  freeze needs the IOMMU active. r215's kernel must not be booted over the
  r216 module tree: `ARM_DMA_USE_IOMMU` changes `struct dev_archdata`, so
  `struct device` layouts differ.

## r217: fault handler guard (staged 2026-12-02)

- **Patch 0016**: `qcom_iommu_fault` touches the hardware only while the
  instance is runtime active (`pm_runtime_get_if_active`); otherwise it logs
  `fault IRQ while the IOMMU is suspended, ignored` (ratelimited) and
  returns `IRQ_NONE`, so a stuck line ends in the kernel's
  `irq 241: nobody cared` instead of a frozen CPU. Either message proves the
  diagnosis. msm8916-style (TZ-managed) instances are unchanged.
  Compile-tested at W=1; dry-runs on top of 0015.
- Kernel pkgrel 217; config unchanged from r216, so the installed r216
  module tree stays valid.
- If r217 still freezes: boot it with `loglevel=5` (warnings only on the
  console, so the first RCU-stall / lockup report stays on screen).

### r217 result: GPU behind its IOMMU — PASS (2026-12-02)

Boot with `loglevel=5`, no `allow_vram_carveout`:
- Booted normally (SSH at ~80 s); the modem, ADSP, rmtfs and ModemManager
  came up; no hung tasks. `fdb00000.gpu` is in IOMMU group 0; the IOMMU
  sits runtime-suspended while the GPU is idle. The fault interrupt (SPI
  241 = GIC 273) did **not** fire during boot, and the new guard message
  never appeared — so this boot did not exercise the r216 failure path,
  and the r216 freeze's cause is still unconfirmed (it may be intermittent,
  like r215's unreproduced first-boot hang). The guard stays: reading an
  unclocked instance from the handler is wrong regardless.
- `kmscube`: freedreno **FD330, OpenGL ES 3.0, Mesa 26.1.1**, 30 s,
  no IOMMU faults, no GPU hang, no `pp done` timeouts. Microcode loaded on
  first open, as on r215.
- **Isolation** (`tools/gpu-iommu-isolation-test.py`, raw msm ioctls,
  CP_MEM_WRITE packets):
  1. write into our own buffer: landed;
  2. write to GPU address `0xdead0000` (nothing mapped): `*** fault:
     iova=dead0000` and `qcom-iommu-ctx fdb18000.iommu-ctx: Unhandled
     context fault: fsr=0x2, iova=0x00000000dead0000, fsynr=0x591, cb=0`
     (translation fault, terminated); the stalled GPU was caught by
     hangcheck ~1.6 s later, `recover_worker` reset it and named the
     offending task (`python3`); fault IRQ count 0 → 1;
  3. write into our own buffer again: landed — the GPU recovered.
  The IOMMU had runtime-suspended between kmscube and this test, so step 1
  also shows the context banks are restored after power collapse.
- Blank/unblank (`bl_power` 4 → 0), then a second kmscube: renders, no
  faults. Ten `pp done time out, lm=0` in 0.6 s around the blank/unblank:
  the display-side issue open since r214 (the MDP has no IOMMU), not the
  GPU.
- Security: GPU command streams can now reach only buffers mapped into
  the GPU's IOMMU domain. The render node stays 0666 (normal for Mesa).

**r217 cold boots (2026-12-02): 3/3 PASS.** Each a full power cycle (power
held 15-20 s), same image (`loglevel=5`, GPU IOMMU on): SSH up, ADSP and
modem running, rmtfs + ModemManager active, GPU in IOMMU group 0, zero
hung-task / RCU-stall / guard / context-fault / hangcheck lines, fault IRQ
count 0 through boot, and a 10 s kmscube on FD330 each time. (Before the
first one, the boot chain wedged twice at BootShim's "Jump to address" —
the known warm-reset issue in BootShim/lk1st, cleared by a full power
cycle; the kernel never ran.) The r216 freeze did not recur; its cause
stays unconfirmed.

Open: package the a330 microcode; the `pp done` timeouts; GPU devfreq (OPP table exists
in the dtsi but `msm_devfreq_init` fails) and the `icc_rpm` -6 votes.

**Test plan (r215):** boot r215; `dmesg` for `ocmem`, `a3xx`, `adreno`, `could not
lock`; `/sys/class/drm` should still show `card1-DSI-1`; then open the GPU
(first open loads the microcode; `kmscube` once installed) and look for
`a3xx` hang or `CP` errors.
