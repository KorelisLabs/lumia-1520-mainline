# WCD9320 audio bring-up — handoff

State as of 2026-08-23. Everything is on GitHub unless marked otherwise.

## Where things are

| | |
|---|---|
| public repo | `KorelisLabs/lumia-1520-mainline` |
| `main` | audio foundation merged and published; every milestone tag is an ancestor |
| working branch | `research/audio-wcd9320-core-init`, pushed; latest tag **`wcd9320-coldboot-autoload-proven`** |
| pmaports | `~/.local/var/pmbootstrap/cache_git/pmaports`, same branch under `device/testing/linux-postmarketos-qcom-msm8974` — **local only**, origin is upstream postmarketOS and is not writable |
| driver patch | `patches/0002-slimbus-wcd9320-codec-core.patch` — the durable copy |
| driver source | `~/corepatch/new/drivers/slimbus/wcd9320-core.c` (WSL, not in git) |
| pkgrel | **148 built, verified, and run on hardware** |
| last built modules | `asoc-card-rc1` (codec, sha `861d312b…`) and `lumia-card-rc2` (card, sha `3205f07c…`) |
| running on the phone | both, r148; the codec autoloads, **the card does not** — it is modprobed explicitly |

**The scratchpad does not survive a session.** Only `~/corepatch`, pmaports
and this repo do. Regenerate build scripts from the patterns below.

## Proven on hardware

Tags, each with an evidence log in this directory:

- `wcd9320-regmap-readonly-proven`
- `wcd9320-core-bringup-proven`
- `wcd9320-dual-function-proven`
- `wcd9320-irq-parent-idle-validated` — TLMM 72 edge-rising, idle
- `wcd9320-cdc-rco-wake-proven` — CDC core accessible, **no external MCLK**
- `wcd9320-core-init-proven` (`1b18fe7`) — automatic idempotent init:
  cold boot 24/24, adoption 26/26
- **`wcd9320-irq-proven`** — one physical headset insertion through the
  whole chain: MBHC_JACK_SWITCH → GPIO 72 → regmap-irq → nested handler →
  ack → status clear → quiescence. 27/27, three writes to `0x14a`.
- **`wcd9320-coldboot-autoload-proven`** — the driver autoloads from
  `/lib/modules` on a cold restart with no manual insertion available,
  31/31, and the IRQ chain re-proven from that boot, 27/27.
- **`wcd9320-regcache-proven`** — `REGCACHE_MAPLE` with evidence-derived
  tables, certified against the live codec: 460 cacheable registers read
  through the cache and again bypassed, **0 mismatches**, from a cold boot of
  `regcache-rc9`. Cold-boot 31/31, regcache 25/25, IRQ acceptance 27/27 from
  that same boot. Scope and the one open question are in
  `wcd9320-regcache.md`.

  Additional evidence against the same tag, not a new milestone: the
  **adoption regression**, 30/30, staged with `core_reinit` from a clean
  fresh boot. Adopting an already-initialised codec writes nothing — the whole
  dmesg delta is one line — and leaves no cacheable read stale. The tag was
  not moved.

Untagged but validated:

- `core-init-rc1` regression — stage split is behaviour-neutral
- **nested IRQ idle proof, 16/16** (`9544c1d`) — chip registers 29 sources all
  masked on parent irq 87, `/proc/interrupts` shows **0** assertions against
  `msmgpio 72 Edge`, masks `ff ff 3f 7f`, codec health untouched

## The two findings that matter

**1. The dark `0x200`–`0x3bf` region was never an MCLK problem.** The digital
core was held in reset because this port never ran `wcd9xxx_bring_up()` — four
writes downstream performs at `wcd9xxx-core.c:468`, before it even reads the
chip id. It survived every earlier milestone because identity, revision,
regmap and dual-function were all **read-only**.

**2. The core release does the work, not the clock.** Three-stage snapshots:
`0 → 94 → 95` non-zero. The RCO sequence changes **exactly one register in
448** — `0x311`, the gate bit it writes itself. All 16 registers differing
from `__POR` are already at final values after the core release, so they are
reset-state values for this die (consistent with revision-dependent defaults
for minor `0x0001`). See `wcd9320-core-release-vs-clock.md`.

Consequence: `reg_defaults` can be built from the **measured** stage-2 dump —
but only for `0x200`–`0x3bf`, which is what the sentinel covers. **Updated
2026-08-15:** volatility is no longer unmeasured, and that is no longer the
reason `REGCACHE_NONE` stays. It is measured for the MBHC path only, the
analog-region reset state is unattributed, and both reasons are set out in
`wcd9320-volatility-and-defaults.md` below.

## Full-map capture closes the defaults gap — `wcd9320-reg-defaults.md`

**2026-08-15, `wcd9320-fullmap-20260815T154307Z.txt`, 16/16, fresh path.**
`fullmap-rc7` snapshots `0x000`-`0x1ff` at the same three moments as the
sentinel, giving the complete 1024-register map at each stage of core init.

| class | count |
|---|---|
| `matches-por` | 424 |
| `volatile` | 379 |
| `unresolved` (undocumented holes, all zero) | 163 |
| `reset-default` | 50 |
| `driver-write` | 7 |
| `hw-side-effect` | 1 |

**The 27 analog mismatches are attributable.** Each reads identically at
pre-init, after core release and after RCO — stable from reset, never written
by us, differing from `__POR`. Revision-dependent defaults for this die.

**`0x1fd RC_OSC_TUNER` resolved, and not as predicted.** It was already `14` at
reset, so the RCO sequence did not populate it from nothing; but it moved
`14 → 15` with no write from us. Hardware side effect — excluded from defaults
and **must be added to `volatile_reg`**. It is the one place this hardware
contradicts `taiko_volatile()`.

**Eligible for `reg_defaults`: 474**, of which **229 non-zero**. Nothing
hardware-populated, volatile or unresolved is in that set. The 7 driver-write
registers all read their documented `__POR` at pre-init, so they could be
included at that value — a judgement call, not a gap.

**Remaining before `cache_type` changes** — implementation, not evidence: add
`0x1fd` to `volatile_reg`; add `readable_reg` limited to the 673 documented
addresses so the 163 holes are never touched; build the 229-entry table; decide
on the 7.

## Volatility measured; the cache stayed off *at the time* — `wcd9320-volatility-and-defaults.md`

> **SUPERSEDED 2026-08-15.** The cache is now **on**: `REGCACHE_MAPLE`,
> certified on hardware with 0 mismatches across 460 cacheable registers. See
> `wcd9320-regcache.md`. The reasoning below is kept because it is why the
> cache waited, and two of its three objections were answered by measurement
> rather than waived. The third — that most of the volatile predicate rests on
> downstream's authority — is still true and is recorded as a limit of the
> `wcd9320-regcache-proven` tag, not as something the tag resolved.

**2026-08-15, `wcd9320-volatility-20260815T150932Z.txt`.** Six full
1024-register snapshots across idle, detection enable, a physical insertion, a
removal, and detection disable. Four writes, all to `0x14a`, all logged.

| bucket | count |
|---|---|
| observed volatile, downstream agrees | **1** (`0x14b`) |
| observed volatile, downstream does **not** mark | **0** |
| downstream volatile, never exercised by this test | **378** |

`taiko_volatile()` marks 379 of 1024 volatile (37%); 645 cacheable, 237 of
those non-zero, 57 differing from documented `__POR` — of which 6 are this
driver's own rco-wake writes.

**Hardware finding: a masked source does not latch.** `INTR_STATUS`
(`0x098`–`0x09b`) read `00 00 00 00` in all six snapshots across a real
insertion and removal with all 29 sources masked. Masking gates the status
latch itself, not just the interrupt output — which also explains why the first
IRQ acceptance attempt saw `INTR_STATUS` flat while `0x14b` moved. It equally
means this test never exercised those registers; they stay volatile on
downstream's `reg < 0x100` and on regmap-irq having demonstrably dispatched,
not on measurement.

**`REGCACHE_NONE` stayed at the time**, on three grounds: the volatile
predicate verified on 1 register of 379; 28 analog-region defaults
unattributed; and no consumer to benefit.

**Two of those three are now resolved** by the full-map capture above — the 28
are attributed and `0x1fd` is identified as hardware-populated. The volatility
position is unchanged and, per the standard agreed for this work, does not need
to change: a cacheable register needs a defensible reason to be cached, drawn
from measurement where a stimulus exists, register semantics, or downstream
knowledge unless this hardware contradicts it. `0x1fd` is the single
contradiction found so far.

## STEP 4/5 COMPLETE — `wcd9320-irq-proven`

**2026-08-13, `wcd9320-irq-acceptance-20260813T220429Z.txt`, PASS 27/0.**

One physical headset insertion, minimum configuration, whole chain:

| stage | `0x14a` | present | mask | status | parent | child |
|---|---|---|---|---|---|---|
| S0 baseline | `00` | 1 | `ff ff 3f 7f` | `00 00 00 00` | 4 | 0 |
| S1 detection on | `6f` | 1 | `ff ff 3f 7f` | `00 00 00 00` | 4 | 0 |
| S2 armed | `6f` | 1 | **`ff ff 3f 6f`** | `00 00 00 00` | 4 | 4 |
| **S3 inserted** | `6f` | **0** | `ff ff 3f 6f` | `00 00 00 00` | **5** | **5** |
| S4 +5 s | `6f` | - | `ff ff 3f 6f` | `00 00 00 00` | 5 | 5 |
| S5 disarmed | `6f` | - | `ff ff 3f 7f` | - | - | - |
| S6 detection off | `00` | - | `ff ff 3f 7f` | `00 00 00 00` | - | - |

Exactly **+1** parent edge, **+1** nested dispatch, post-ack status
`00 00 00 00`, zero quiescence drift, all 29 sources masked again, `0x14a`
back to reset, no manual recovery. No WARNING, BUG, `nobody cared`, spurious
or regulator complaint. Codec health identical to every prior run.

**The source is `MBHC_JACK_SWITCH` (26), not `MBHC_INSERTION`.** The first
acceptance attempt armed INSERTION and got a clean physical transition with
`INTR_STATUS` still `00 00 00 00` - insert detection does not feed that
source. Downstream's `insert_detect` branch requests
`WCD9320_IRQ_MBHC_JACK_SWITCH`, handled by `wcd9xxx_mech_plug_detect_irq`;
INSERTION belongs to the headset-type state machine that runs afterwards and
is disabled immediately after being requested.

**Total configuration: three writes to one register** (`0x14a`), every value
sourced. No micbias, no `MBHC_EN_CTL`, no MBHC clock, no `HPHL_10K_SW`.

One artifact in that evidence file, corrected here rather than edited out of
it: the `assertions before the event 4` line is not a measurement.
`/proc/interrupts` has no child line until the source is armed, so S1 always
reads 0 and S1->S2 records the counter appearing rather than assertions. The
counter is cumulative for the boot; this run's own delta is the `+1` the gate
used. The script no longer prints that line.

### What this tag does NOT cover

The module was **hand-inserted from `/tmp`**, because
`/lib/modules/.../wcd9320.ko` was **zero bytes** (`e3b0c442...`, the SHA-256 of
an empty file). An empty ELF is rejected early enough to log nothing, which is
the silent `EINVAL`, and it explains why loading from `/tmp` always worked.

**RESOLVED 2026-08-14** — see `wcd9320-coldboot-autoload-proven` below and
`wcd9320-zero-byte-module.md`. Two guesses written here at the time were wrong:
rootfs truncation was **not** the cause (the filesystem measured `clean`, and
the `mounting unchecked fs` warning is about `/boot`, a journal-less ext2
filesystem where it is routine), and neither was zstd decompression. It was a
single zero-length write at install time; the mechanism remains unproven and is
recorded as such.

This tag's scope is unchanged and remains accurate: it asserts the interrupt
chain from a hand-inserted module, and nothing about cold boot.

## COLD BOOT + AUTOLOAD COMPLETE — `wcd9320-coldboot-autoload-proven`

**2026-08-14, `wcd9320-coldboot-autoload-20260814T225740Z.txt`, PASS 31/0**, and
the IRQ chain re-proven from that boot in
`wcd9320-irq-acceptance-20260814T230022Z.txt`, **PASS 27/0**.

This is what `wcd9320-irq-proven` deferred. That tag was earned with the module
hand-inserted from `/tmp`; this one shows the driver comes up on its own.

| gate | measured |
|---|---|
| autoload | `mbhc-switch-rc6`, first driver line **48 s into the boot** |
| no fallback | **no `wcd9320.ko` anywhere outside `/lib/modules`** |
| module integrity | 53264 bytes, sha `c4c772fb…` = the built artefact |
| cold codec | `path=fresh`, `adopted=0`, `power_owned=1`, `nonzero_before=0` |
| core init | ran once, `0 → 94 → 95`, canary `e4`, `core_ready=1` |
| identity | major `0x0102` minor `0x0001`, 0 failures, no stale bus state |
| nested chip | registered, `msmgpio 72`, parent count 0 |
| masks | `ff ff 3f 7f`, nothing asserted |
| errors | `WARNING:`/`BUG:` 0, `_regulator_put` 0, nobody-cared 0, SLIMbus 0 |

Then, from that same autoloaded module, one physical insertion: `0x14b` bit 2
`1 → 0`, parent **+1**, child **+1**, `irq_count=1`, post-ack `00 00 00 00`, no
quiescence drift, everything re-masked and `0x14a` restored. Counters started at
zero for that boot, so the deltas are unambiguous.

### What "cold boot" means here, precisely

There is no state where this SoC is unpowered and reachable — powering off
lands at the Windows boot screen. And the port is **RAM-boot by design**:
`fastboot boot` each time, nothing Android-bootable flashed, so the Windows
chain stays intact (`docs/boot-chain.md`). A cold start is therefore: power off,
restart into the bootloader, `fastboot boot` the matching image.

That exercises the entire autoload path — initramfs, root mount, systemd, udev,
`modprobe`, `/lib/modules` — and skips only fetching the kernel from flash,
which this port never does. **The tag does not claim a flash boot.** Rather than
argue about how cold the restart was, the run measures it: `path=fresh` with
`nonzero_before=0` is the codec's own report that it came up dark.

### The zero-byte module

Root cause written up in `wcd9320-zero-byte-module.md`. In short: the module in
`/lib/modules` was zero bytes, an empty file is not an ELF, and the loader
rejects it early enough to log nothing — hence a silent `EINVAL` that hand-
loading from `/tmp` always sidestepped. The rootfs was **clean**; no repair was
needed or run. Two earlier explanations in this handoff (a zstd decompression
problem, and "autoload is fixed") were wrong and are corrected there.

The mechanism of the single zero-length write is **unproven** and recorded as
such. The durable fix is that install is now verified by size and sha256 against
the built artefact, and the cold-boot gate additionally requires that no module
exists outside `/lib/modules` to mask the fault.

## Superseded: the road to step 4

### What two hardware runs established

**rc1 (r136): FAIL 13/18, inconclusive.** MBHC_INSERTION armed on child virq
88, headset inserted, nothing fired. But with no interrupt there was no handler
line, and every live fact about the mask came from that line — so the run could
not separate "the codec never asserted" from "the unmask never reached the
chip", and the second would have made the whole test vacuous.

**rc2 (r137): FAIL 17/21, and the ambiguity is gone.** `irq_live` reads
INTR_STATUS and INTR_MASK off the chip on demand, so the arming half is
measured before the event window opens:

| check | measured |
|---|---|
| masks quiet before arming | `ff ff 3f 7f` |
| nothing asserted before arming | `00 00 00 00` |
| armed mask (live) | **`bf ff 3f 7f`** — INTR_REG0 bit 6 clear, 28 still set |
| re-masked after disarm (live) | `ff ff 3f 7f` |

So regmap-irq's unmask **does** reach the chip and `free_irq` re-masks it. The
arm/disarm mechanism is proven at the register level.

**And that makes the negative a result:** with the source verifiably unmasked,
live status stayed `00 00 00 00` across an insertion. The WCD9320 does not
assert MBHC_INSERTION with the MBHC block unconfigured — measured, not
inferred. The four remaining FAILs are all the same fact, that no event
occurred.

Evidence files, both **FAIL verdicts** and both worth keeping:
`wcd9320-mbhc-irq-20260812T212820Z.txt` (rc1) and
`...T222527Z.txt` (rc2). The one line that separates them is
`armed mask (live)`: `got=` empty in rc1, `bf ff 3f 7f` in rc2.

### Where the proof stands

- Chain proven: enumeration → regmap → nested chip → mask/unmask → parent idle
- Stimulus proven: three writes to `0x14a` make a physical event visible
- Chain unproven: **dispatch**. Nothing has yet travelled codec → parent → ack.
- Nothing now blocks the acceptance run.

### rc3 (r138) RESULT: NO STIMULUS — conclusive negative, 13/13 valid

**2026-08-12, `wcd9320-mbhc-group-20260812T230939Z.txt`.** All seven MBHC
sources armed and verified unmasked (`81 ff 3f 6f` read live off the chip),
seven named children in `/proc/interrupts`, a physical insertion **and** a
removal, 20 s each. Every counter stayed at 0. Live status never left
`00 00 00 00`. Masks restored to `ff ff 3f 7f` on disarm. Codec healthy
throughout, no warnings, no spurious.

**The WCD9320 raises no MBHC interrupt at all until the MBHC block is
configured.** Every run-validity check passed, so this is a measurement, not a
failed experiment.

Per the settled bar, the answer is **minimal MBHC programming**, not a
driver-triggered source.

### Autoload: NOT fixed — that claim was wrong

r138 probed at t=47.8 s, boot time, and this was written up as autoload having
been restored by installing a plain `.ko`.

**r139 disproved it.** Identical arrangement — uncompressed `.ko` in
`/lib/modules`, sha-verified on the phone, `depmod -a` run — and it did not
autoload. Four minutes up, both SLIMbus functions enumerated, no module. A
manual `modprobe` then failed with the same silent `EINVAL`.

So r138's boot-time load was not proof of a fix; it was one success in a
pattern nobody has explained yet. See the `EINVAL` trap below. Nothing may
claim cold-boot behaviour until this is understood.

### rc5 (r140) RESULT: **PASS 17/17** — minimal insert detection works

**2026-08-13, `wcd9320-mbhc-detect-20260813T205339Z.txt`.** The step's
acceptance — *physical insertion/removal → reproducible status transition* — is
met.

| state | `0x14b` | present bit |
|---|---|---|
| detection off | `0e` | 1 |
| detection on, no jack | `04` | 1 |
| **headset inserted** | `0b` | **0** |
| **headset removed** | `04` | **1** |

Removal returned it to exactly the pre-insertion value. Polled every second, so
the sequence `1 0` then `0 1` is the measured transition, not two endpoints.

**What was written: three writes, one register, nothing else.**

```
write 1  0x14a mask=01 old=00 want=00 -> 00   disable first ("avoid glitch")
write 2  0x14a mask=ff old=00 want=6e -> 6e   0x6C | BIT(1), set up for insertion
write 3  0x14a mask=01 old=6e want=6f -> 6f   re-enable
restore  0x14a mask=ff old=6f want=00 -> 00   back to reset
```

Every value sourced from downstream `wcd9xxx_insert_detect_setup()`; bit 2 of
`0x14b` as the presence bit from `wcd9xxx_swch_level_remove()`. **No micbias, no
`MBHC_EN_CTL`, no MBHC clock** — none of it was needed, which is why measuring
first was worth the extra build.

**Side effects: none in `0x3c0`–`0x3ff`.** Zero bytes changed across all four
transitions, so nothing in the MBHC block moved that we did not write. The only
register that moved at all is `0x14b`, which is the status register and the
point of the exercise.

All 29 interrupt sources stayed masked at `ff ff 3f 7f` before, during and
after. Nothing was armed.

**The stimulus question is now answered, and IRQ arming is unblocked.**

### rc4 (r139) RESULT: NO SIGNAL — detection is off, 12/12 valid

**2026-08-12, `wcd9320-mbhc-probe-20260812T234415Z.txt`.** Read-only. Nothing
written.

| register | baseline | inserted | removed |
|---|---|---|---|
| `0x14b` MBHC_INSERT_DET_STATUS | `0e` | `0e` | `0e` |
| `0x1b3` RX_HPH_L_STATUS | `04` | `04` | `04` |
| `0x1b9` RX_HPH_R_STATUS | `04` | `04` | `04` |
| `0x3c0`–`0x3ff`, 64 registers | 15 non-zero | 15 non-zero | 15 non-zero |

Zero bytes changed in either direction. `insert_det` was polled every second
through both windows, so a transient that settled back would have been caught;
only `0e` was ever seen. RC oscillator alive at `0x18`, so detection's clock
was running and the probe was measuring the right thing.

**Detection is off, not merely ungated.** Micbias and the comparator have to be
brought up before any physical event can be detected at all. That is the larger
of the two possible writes, and this run is why it is necessary rather than
assumed.

### The MBHC block baseline — first read on this hardware

The CDC sentinel stops at `0x3bf`, so `0x3c0`–`0x3ff` had never been read.
15 of 64 non-zero, in five clusters:

| run | registers | values |
|---|---|---|
| `0x3c2`–`0x3c8` | 7 | `06 03 09 1e 45 04 78` |
| `0x3ce`–`0x3cf` | 2 | `c0 5d` |
| `0x3d6`–`0x3d9` | 4 | `ff 07 ff 7f` |
| `0x3db` | 1 | `80` |
| `0x3eb` | 1 | `40` |

This is the state any minimal MBHC configuration starts from, and the baseline
every future MBHC diff is against. It is also consistent with the count of
non-zero-`__POR` registers `wcd9320-register-map.md` predicted for this range.

### rc4 design notes — measure before writing

`wcd9320-register-map.md` already carries the lead, from the 2026-07-31 dump:

| addr | register | `__POR` | read |
|---|---|---|---|
| `0x14b` | `MBHC_INSERT_DET_STATUS` | `00` | **`0e`** |

That register is in the **readable analog** region, outside the dark block, and
was recorded then as reflecting real analog state. The same doc notes MBHC at
`0x3c0`–`0x3ff` reads its defaults correctly *because headset detection is
designed to run off the RC oscillator* — which core init already starts.

So the question "what is the minimum configuration necessary" has a cheaper
prior question, answerable **without writing a single register**:

> Does `MBHC_INSERT_DET_STATUS` (and the MBHC block at `0x3c0`–`0x3ff`) change
> when a headset is physically inserted?

- **If it tracks the jack**, the comparator already works unconfigured and only
  the detection→interrupt path is missing. The minimum configuration is then
  whichever enable gates that path — a small, well-targeted write.
- **If nothing moves**, detection itself is off, and micbias plus the comparator
  have to come up first.

Those are materially different amounts of writing to an analog block this port
has never touched, so measure first. rc4 should be a **read-only** poll of
`0x14b` plus a dump of `0x3c0`–`0x3ff` across an insertion and a removal —
neither is in the sentinel range (`0x200`–`0x3bf`), so neither has ever been
read on this hardware.

### rc3 design notes — `476d468`, pkgrel 138

`arm-group` arms all seven MBHC sources at once, to find out whether the codec
raises *anything* unconfigured. `MBHC_JACK_SWITCH` is the candidate worth the
run: on this family it reflects a mechanical contact in the jack rather than
the detection block, so it may assert with no setup at all.

A correctly armed group reads back **`81 ff 3f 6f`** and the script asserts it.
Each source gets its own dev_id and irqname, so the handler names which source
fired and `/proc/interrupts` shows seven named child lines.

`tools/wcd9320-mbhc-group-evidence.sh` is a **diagnostic, not the gate** — the
acceptance script stays single-source. Its exits: 0 a stimulus exists, 1 valid
run and nothing fired (a conclusive negative, not a driver fault), 2 the run
did not hold up.

If nothing fires, the remaining routes are to program MBHC insert detection, or
to use a driver-triggerable source such as MICBIAS precharge — which
reinterprets what "one physical event" means and should be decided deliberately.

Build script: `~/build-mbhc-irq-rc3.sh` (WSL, survives sessions).

### Exact next actions

1. Commit `wcd9320-mbhc-detect-20260813T205339Z.txt`.
2. **The acceptance run.** Enable insert detection (`echo on >
   mbhc_detect`), arm MBHC_INSERTION alone, then one physical insertion.
   Both halves now exist: a source that asserts, and an arm/disarm
   mechanism proven at the register level.
3. If it passes the bar — finite sequence, status cleared after ack,
   quiescence on both parent and child, no manual recovery — tag
   `wcd9320-irq-proven`.
4. Then the cold-boot regression and the silent-EINVAL investigation,
   before anything builds on the module path.

### The acceptance bar — settled 2026-08-12

> One literal physical headset event, using the minimum hardware configuration
> necessary, causes one known WCD9320 MBHC interrupt source to assert,
> propagate through GPIO 72 and regmap-irq, execute its nested Linux handler,
> ACK successfully, clear its status, and return to a quiescent masked/idle
> state without warnings or repeated assertions.

A source that fires and stays asserted is a FAIL, not a partial pass. The
single-source acceptance script splits this into: status cleared after ack
(live, from the handler's own post-ack line), quiescence resampled 5 s later on
both parent and child, and ≤20 assertions.

**A driver-triggered source is explicitly ruled out.** MICBIAS precharge and
friends would demonstrate the internal IRQ machinery, but the whole point of
this milestone is that a real external event enters *through the codec*.
Proving it synthetically would weaken what `wcd9320-irq-proven` means. If the
group diagnostic comes back empty, the answer is minimal MBHC programming —
the least configuration that makes a physical event detectable — not an easier
stimulus.

"Minimum hardware configuration necessary" is load-bearing in both directions:
enough to make the event detectable, and no more, so that what is proven stays
the interrupt path rather than a pile of setup.

Only after that passes: tag `wcd9320-irq-proven`. **The group diagnostic cannot
earn the tag** — it only finds a stimulus for the run that can. If it does find
one, go straight back to single-source and run the real proof.

## Superseded: step 4 rc1 build details

`ab12c71` adds `mbhc-irq-rc1`: a research hook arming exactly one source,
`WCD9320_IRQ_MBHC_INSERTION`, plus `tools/wcd9320-mbhc-irq-evidence.sh`.

Requesting the child IRQ is the whole mechanism — regmap-irq unmasks on
request, re-masks on free — so no mask register is touched by hand.

### Build: DONE, verified by artifact

r136 is built and staged. Verified, not assumed:

- `linux-postmarketos-qcom-msm8974-6.16.12-r136.apk` exists, and the
  `wcd9320.ko.zst` inside it reports `version=mbhc-irq-rc1`, with `strings`
  finding both `mbhc test: ARMED` and `nested irq chip registered`.
- `check-modpost.sh` clean.
- pmaports patch is byte-identical to `patches/0002-...`, and its sha512
  matches the APKBUILD entry **in position** (`source=` order is config,
  dtsi, rm940.dts, 0001, 0003, 0002).
- `boot-1520-mbhc-irq-rc1.img` carries the known-good cmdline UUIDs and is
  byte-identical to the built `boot.img` apart from the cmdline field.

### The harness bug found before the run was spent — `aa6feac`

Two of the gate's checks could not fail. Both read `irq_observe`, and neither
field is live: `last_status` is written only by the bounded sampler, which
finished during probe with everything masked, and `mask_readback` is written
exactly once at IRQ setup, right after the driver masks everything. They are
frozen at `00 00 00 00` and `ff ff 3f 7f`.

So "status cleared after ack" and "re-masked after disarm" — the two checks
carrying the acceptance bar — would have passed a stuck source, which is
precisely the failure a separate write-1-to-clear register produces.

Both now come from the handler's own live post-ack log line, and the run
gained a real check for "exactly one source armed": the live mask while armed
must read `bf ff 3f 7f`. The evidence file was also never actually written;
it is now, the cold-boot way.

## Build and test loop

**`tools/build-wcd9320-kernel.sh` is the durable recipe.** Every milestone up
to `wcd9320-asoc-component-proven` was built by a script in one developer's
home directory that hardcoded that machine's paths, so the tags were
reproducible only by whoever held that file. This one derives the repo from its
own location, takes pmaports from `$PMB` (default `~/.local/var/pmbootstrap`),
and takes the staging directory as an argument:

```
tools/build-wcd9320-kernel.sh --pkgrel 145 --version asoc-component-rc1 \
                              --stage <dir>
```

`--verify-only` runs the preconditions, the guard strings and the artefact gate
against an existing package and needs **no sudo**, so the published tree can be
checked on a machine that cannot build. It deliberately does not stage the
patch, pkgrel or checksums — it verifies them and refuses, because silently
regenerating a checksum is how a build stops corresponding to its source.

Scripts in `tools/`: `wcd9320-coldboot-evidence.sh`,
`wcd9320-adoption-evidence.sh`, `wcd9320-nested-idle-evidence.sh`,
`wcd9320-mbhc-irq-evidence.sh`, `wcd9320-evidence-lib.sh`,
`wcd9320-evidence-selftest.sh` (offline, 12 cases),
`wcd9320-attribute-stages.py`, `check-modpost.sh`, `patch-cmdline.py`.

Added for the regcache work:

- `wcd9320-regcache-evidence.sh` — the cache/hardware comparison gate. Also
  asserts the 460/209/669 population counts and that regmap's debugfs cache
  files exist, because `mismatches=0` alone is satisfiable by a run that
  checked nothing and by a driver with no cache at all.
- `wcd9320-verify-artifact.py` — the post-build gate. Parses the module's ELF
  directly (the host binutils is x86 and refuses the ARM object) and asserts
  the tables, the classification invariants, and that
  `regcache_cache_bypass` still has exactly 10 call sites. Run it against a
  known-good module first if you ever change it: a gate that cannot fail is
  worse than no gate.
- `wcd9320-install-module.sh` — installs to `/lib/modules` and verifies the
  **installed** copy by sha, removes any `.ko.zst` beside it, runs `depmod`,
  and reports strays. Encodes the two faults that have voided runs.
- `wcd9320-gen-cache-tables.py` — generates the three tables from a full-map
  capture. The tables are generated, not hand-edited.
- `wcd9320-adoption-cache-evidence.sh` — stages a re-entry with `core_reinit`
  and proves adoption leaves no cacheable read stale. Use this rather than
  unbind/rebind: `handoff_on_remove` leaves supplies enabled while devres
  frees the handles, which produces one `_regulator_put` warning per supply.
  Note the scope in its header — `core_reinit` keeps the existing regmap.
- `wcd9320-asoc-component-evidence.sh` — asserts the component against ASoC's
  own list. **Match on the device name, not the driver's `.name`** —
  `snd_soc_component_initialize()` sets `component->name` from
  `fmt_single_name(dev, ...)`, so `wcd9320-codec` never appears in
  `/sys/kernel/debug/asoc/components`; `217:a0:1:0` does. Getting this wrong
  failed a correctly registered component once.

Every run gates on `/sys/module/wcd9320/version` and writes **no evidence file
at all** on mismatch. Exit 0 PASS, 1 FAIL, 2 INVALID.

1. `pmbootstrap build --force linux-postmarketos-qcom-msm8974` — **the agent
   cannot run this**, it needs interactive sudo (`sudo -n` fails). Verify by
   artifact, never by exit code.
2. `install --no-sparse` then `export`, then overwrite the cmdline via
   `tools/patch-cmdline.py`:
   `pmos_boot_uuid=a9d9c6cd-eda8-4246-8a5d-2ff04682aa95`
   `pmos_root_uuid=de214b3a-0811-4b22-a5f7-095ac1f8d676`
   The installer mints fresh ones; using them gives "failed to mount
   subpartitions" on `mmcblk0p28`.
3. **Push the `.ko` to `/lib/modules` separately** and `depmod -a`. This has
   voided two runs. Always check `/sys/module/wcd9320/version`.
4. `fastboot.exe` is Windows-side only and not on PATH — it lives under the
   Android SDK's `platform-tools\`, and PowerShell needs the `&` call
   operator because the path is quoted.

Recovery images, untouched: `boot-1520.img` (pre-audio),
`boot-1520-core-init-rc2.img`, `boot-1520-nested-irq-rc1.img`.

## Traps

- **Never generate shell scripts through a PowerShell pipe.** It adds a BOM and
  CRLF and the script dies with `$'\r': command not found`. Use the Write tool
  or a WSL heredoc. This has bitten twice.
- `abuild` pairs `source=` and `sha512sums=` **by position**; a filename-keyed
  check gives a false pass. A pmaports pre-commit hook validates it and will
  reject a commit after a patch is regenerated.
- `uname -r` build number is a per-chroot counter, **not** `pkgrel`. Identify a
  running build by `MODULE_VERSION`.
- The parent virtual IRQ number **varies per boot** (83 and 87 both seen).
  Assert on `msmgpio 72` and trigger `0x1`, never the number.
- `irq_count`/`irq_spurious`/`irq_acked` in `irq_observe` are **vestigial**
  since regmap-irq took the parent. They read 0 regardless. Use
  `/proc/interrupts`.
- **Module inserts sometimes fail with a silent `EINVAL`, cause unknown.**
  `modprobe` says "Invalid argument" and dmesg says *nothing at all*. When it
  happens, insert from `/tmp` by hand and carry on; it has always worked on a
  later attempt.

  **CORRECTION (2026-08-12):** this was first recorded as a `.ko.zst`
  decompression problem. **That was wrong.** The same silent `EINVAL` then
  happened with an uncompressed `.ko` at r139, so compression is not the
  variable. What was actually observed:

  | build | file | when | result |
  |---|---|---|---|
  | r137 | `.ko.zst` in `/lib/modules` | t≈190 s | EINVAL |
  | r137 | `.ko` in `/tmp` | t≈1052 s | loaded |
  | r138 | `.ko` in `/lib/modules` | boot, t≈47 s | autoloaded |
  | r139 | `.ko` in `/lib/modules` | t≈240 s | EINVAL |
  | r139 | `.ko` in `/tmp` | t≈503 s | loaded |

  Neither compression nor path explains all five. The one pattern that nearly
  fits is **time since boot** — every failure was an early attempt, every
  manual success a later one — and r138's boot-time autoload is the case that
  breaks it.

  The strongest untested lead: a silent `EINVAL` with no kernel log is exactly
  what a module's `init` function returning `-EINVAL` produces. That would
  point at `slim_driver_register()` failing early rather than at the module
  loader, which fits the timing pattern and fits this port's history of late,
  racy NGD registration (see `0001-slimbus-ngd-late-registration-recovery.patch`).
  Not investigated. Do not record a cause until one is measured.
- `last_status` and `mask_readback` in `irq_observe` are **frozen**, not live.
  `last_status` is written only by the bounded sampler, `mask_readback` only
  once at IRQ setup. Anything asserted against them is self-confirming. Read
  interrupt state from the handler's own post-ack log line instead.
- Parent and child both appear in `/proc/interrupts` as `wcd9320*`. Exclude
  `wcd9320-mbhc` by name when counting the parent; do not rely on ordering.
- Editing `~/corepatch/new/...c` does **not** change the repo — only the
  regenerated patch does. `git status` will happily say clean.
- Kconfig dependency errors are invisible to source checks. `CONFIG_REGMAP_IRQ`
  was missing and the build died at modpost with the symbol undefined; run
  `check-modpost.sh`.
- Confirm pushes by `git ls-remote`. Backgrounded git commands have reported a
  commit while leaving the push undone.
- **The `pmaports/` mirror in this repo is deliberately NOT a byte copy of the
  live tree.** It is debranded: the live `APKBUILD` and
  `qcom-msm8974-microsoft-common.dtsi` each carry a private-substrate string
  that must never reach a public repo. Consequently the mirror's `sha512sums`
  for the dtsi legitimately differs from the live tree's, because the
  debranded file is a genuinely different file. Compute each tree's sums
  against **its own** files; syncing live → mirror verbatim would both leak
  the branding and look like a checksum fix.
- **`pmbootstrap` is only on the PATH of a login shell** (`~/.local/bin`, added
  by `.profile`). `wsl -d Ubuntu bash ~/script.sh` is non-login and dies with
  `pmbootstrap: command not found` — after prompting for a password and doing
  all the precondition work. Build scripts should prepend `~/.local/bin`
  themselves and check for the binary before asking for sudo.
- **The PGD and the IFD are different register spaces and need different
  `regmap_config`s.** They share only the `0x800` value-element translation;
  the interface space is SLIMbus port and channel configuration, the control
  space is codec registers. Sharing one config was harmless only while the
  interface regmap went unused — at the first port write it would have cached
  interface `0x180` (RX port 16's multi-channel register) against the
  *codec's* `TAIKO_A_BUCK_MODE_1` default, and `cache_check` structurally
  cannot catch it because it reports "not applicable" for the IFD and never
  walks it. The IFD now has its own config, `max_register 0x1b0`,
  `REGCACHE_NONE`, no defaults. Do not "fix" a future case of this by
  bypassing the codec's cache for a few accesses.
- **Run the cold-boot gate FIRST on a boot, and copy nothing into `/tmp`
  until the evidence set is complete.** It asserts `parent idle = 0` against
  `/proc/interrupts`, which is cumulative for the boot, so any earlier run
  that fires an interrupt makes it fail; and it asserts no module exists
  outside `/lib/modules`, which a post-boot `scp` of the `.ko` into `/tmp`
  breaks. Both cost a run before the ordering was written down. The order
  that works: cold-boot, then the milestone's own run, then regcache, then
  IRQ acceptance last because it is the one that fires an interrupt.
- **`snd-soc-dummy` cannot be a card's sole platform.** Naming it with
  `COMP_PLATFORM("snd-soc-dummy")` is necessary but NOT sufficient:
  `dummy_dma_open()` returns early when the rtd contains `dummy_platform` —
  always true when it *is* the platform — so `runtime->hw` is never installed,
  `.info` stays 0, and `snd_pcm_open()` fails `-EINVAL` from an empty ACCESS
  mask. **Silently**, because ASoC's own open succeeded first. A card needs its
  own platform component that calls `snd_soc_set_runtime_hwparams()`; it still
  need not allocate any buffer. Dynamic debug on `soc-pcm.c` is what found it:
  seeing the constraint intersection printed and *then* `-EINVAL` proves the
  failure is after ASoC's open, not inside it.
- **The machine driver does not autoload.** It creates its own platform device
  in `module_init`, so no alias matches and udev never loads it. Every run must
  `modprobe wcd9320-lumia-card` explicitly and say that it did.
- **The interface function probes more than once per boot** — three times on
  r146, twice on r145 — so anything published from its probe must tolerate
  being republished. The module-scope IFD pointer does: each probe overwrites
  it, and `remove` only clears it when it still points at the instance being
  removed. **Measured in r148 and it is NOT deferral**: both probes return 0
  with an identical `slim_device` pointer and no intervening `remove` — the
  double-bind shape. The count varies by build (3 on r146, 2 on r147/r148),
  which points at a race. Still unexplained.
- **A trailing backslash before a closing quote breaks a pasted path.** A
  Windows destination like `"...\docs\audio\"` is fine in PowerShell but, if
  pasted into a POSIX shell, `\"` escapes the quote and the shell sits at a
  continuation prompt swallowing whatever you type next. Omit the trailing
  separator.

### Traps found during the Q6 service-inventory milestone (2026-08-17)

- **`scp` with MULTIPLE source files silently delivers EMPTY files.** Three
  files sent in one invocation all arrived 0 bytes, with no error at either
  end. Single-file `scp` of the same paths worked immediately. This cost a
  boot: the probe module installed as a 0-byte file, and the evidence script
  was overwritten with a 0-byte copy, which `sh` runs as a no-op producing no
  output and exit 0. **Always transfer one file per `scp`, and verify size and
  sha256 on the phone before installing anything.** `scp -O` is not an
  alternative -- the phone has no `scp` binary, so `-O` fails outright; the
  working path is the SFTP subsystem, one file at a time.
- **A raw `install` bypasses the zero-byte guard.** `wcd9320-install-module.sh`
  refuses an empty source *because this fault voided two earlier runs*. Hand
  writing an `install` command for a different module skips that protection.
  Printing the sha alongside is not the same as checking it.
- ~~**Evidence scripts carry STALE `EXPECT_VERSION` / `EXPECT_SHA`
  defaults**~~ — **FIXED.** Sixteen scripts carried one each, frozen at
  whatever build was current when they were written (`mbhc-switch-rc6`,
  `rx-dai-rc1`, `regcache-rc9`, a `c4c772fb...` module hash), and the shared
  lib carried `core-init-rc2` -- eight milestones stale. They failed loudly
  the day the version moved on, which was luck: the dangerous shape is a stale
  default that still MATCHES, silently validating the wrong artefact and
  leaving every later milestone to inherit the doubt.

  Every hard-coded default is gone. Expectations now resolve **environment ->
  artefact manifest -> fail closed**, with no fourth option.
  `build-wcd9320-kernel.sh` writes `wcd9320-artifact.manifest` into its
  staging directory (version, sha256, size, pkgrel, kernel, build time); copy
  it to the phone beside the tools and every run picks up the right
  expectation with no arguments. An explicit environment value always wins
  over a manifest, so a deliberate override is never silently replaced by a
  file lying around. `wcd9320-install-module.sh` resolves the same way but
  standalone, since it must work as a bare root tool.

  Proven offline by `wcd9320-expectation-selftest.sh` -- 8 cases, 17
  assertions, no hardware: fail-closed with nothing supplied, resolution from
  a manifest, environment beating manifest in both directions, partial
  environment still filling the sha from the manifest, `ARTIFACT_MANIFEST`
  redirection, a version-less manifest still failing closed, and a grep
  asserting no hard-coded default has crept back into `tools/`.
- **The 117-check baseline is coldboot(31) + rx-dai(34) + regcache(25) +
  irq-acceptance(27).** `asoc-callback` (29) is a fifth run, NOT part of it.
  Substituting it silently gives 121 and looks like drift.
- **`rx-dai` must run BEFORE `asoc-callback`**, because it asserts zero sound
  cards and the card module does not autoload.
- **A reporter can die mute.** The evidence block redirects stdout AND stderr
  into the evidence file, so a `set -u` abort inside it kills the script with
  its complaint buried in a file nobody has opened yet and NOTHING on the
  terminal. This happened on the run that answered Question 0 -- the
  measurement was perfect and the report was silent. `REPORT_COMPLETE` is now
  written as the last line inside the block and checked by the caller, which
  turns any future abort into a loud `REPORTER FAILED` with the file tail and
  the debugfs recovery commands. Exit 7.
- **The APKBUILD cannot be copied between the two pmaports trees.** Everything
  in it is common except the `qcom-msm8974-microsoft-common.dtsi` checksum --
  the repo mirror's dtsi is debranded, the live tree's is branded, so they
  hash differently. Copying it either way leaves the receiving tree asserting
  the other's sum, and abuild fails at fetch time after a full chroot setup,
  where it reads as a mysterious download error. Re-derive the dtsi sum from
  the LIVE file after copying; never overwrite the repo's debranded sum.
  `build-wcd9320-kernel.sh` now hashes every staged source as a precondition.
- ~~**`q6core` can never autoload.**~~ **WRONG, corrected 2026-08-22 on boot
  #155.** All eight q6 modules autoloaded unaided once they were present in
  `/lib/modules`, and all four APR services bound. `apr_uevent()` calls
  `of_device_uevent_modalias()` FIRST and only falls back to
  `MODALIAS=apr:<name>` when the device has no `of_node` -- which never
  happens for a DT-declared service. I read `apr.c:399` without reading the
  line above it. The observed symptom was fully explained by the module simply
  not being in `/lib/modules` (the `fastboot boot` trap below); there was
  never a second cause.
- **`fastboot boot` never updates `/lib/modules`.** Any module a config change
  newly builds stays in the package until copied by hand.
  `build-wcd9320-kernel.sh --extra-module <path>` now stages them, and fails
  if a named module is absent from the package.
- **Long pasted commands wrap and get chopped** in this terminal, producing
  half-executed lines like `.../q6_inventory/stat`. Keep device commands short.
- **A trailing `\` before a closing quote escapes it.** `scp ... "C:\dir\"`
  fails with `open local "C:/dir""`. Give a full destination filename instead.

### The IFD double-probe, explained (2026-08-18, r151)

**It is a deferred-probe retry, not a double bind.** `slim_device_probe()`
calls our probe, then calls `slim_get_logical_addr()` and returns
`-EPROBE_DEFER` when the device has not enumerated yet -- discarding our 0.
`really_probe()` rolls the bind back through `device_unbind_cleanup()`
(`devres_release_all()` + `dev_set_drvdata(NULL)`) and the deferred-probe
worker retries. The retry count varies with how long enumeration takes: three
on r146, two on r145 and r151.

**It exposed a real latent defect.** `wcd9320_ifd_instance` is left pointing at
the `devm_kzalloc`'d struct that `devres_release_all()` just freed, because the
driver's `remove()` is never called on the probe-failure path. Dangling for
~530 ms per boot. Never reached, because the only dereference is the RX port
path from `hw_params` or the research hook, both far later -- luck, not design.
NOT FIXED: measuring and fixing in one build would make the result
unattributable. Candidates and the full evidence are in
`wcd9320-ifd-double-probe.md`.

**RESOLVED, and worse than assumed (r152, boot #153):** the control function
has NO structural protection. It exits probe with `laddr_valid=0` exactly like
the interface function -- its 80 ms of regulator and reset work earns it
nothing. `slim_get_logical_addr()` does not read the cached flag; it sends a
synchronous `SLIM_USR_MC_ADDR_QUERY` to the ADSP-side manager and fails only
when that manager does not yet know the enumeration address. The control
function survives because the manager happened to have its address ready, not
because of anything it does. It is exposed to the identical rollback, and its
unwind would drop supplies and re-assert reset mid-bring-up via the
`wcd9320_power_release` devres action. A shared lifetime design defect, mapped
in `wcd9320-probe-lifetime.md`.

**RCU expedited stall: not ours.** It repeated on r152 with `dump_stack()`
removed, so it is not instrumentation-induced -- but it is not adjacent to the
codec either. The codec probes at 47.6 s; the stalls fall at 31.0 s (zram/swap
setup) and 59.0 s (just after the ext4 mount). On the r151 trace boot one
landed just before probe #1, which is what made it look related. This port
boots `nosmp maxcpus=1` and both reports are 3 jiffies. Recorded, unexplained,
not attributed to the audio work.

### `wcd9320-probe-lifetime-safe` — PROVEN, boot #154 (r153)

The published interface pointer no longer outlives its object.
`devm_add_action_or_reset()` with an identity guard, registered immediately
after publication so devres LIFO withdraws it before the regmap and the
allocation it refers to are torn down. It carries no knowledge of
`-EPROBE_DEFER`: it is correct for probe unwind, for a deferral after our
probe returned success, for ordinary remove, and for any error path added
later.

Proof: `probe #2 before: ifd_instance=00000000` (was a freed pointer) and
`replaced=0` (was 1), with the deferral still occurring and the retry
republishing a live, different instance that then drove the RX port path to
hardware. 16/16. Regression 117/117 on the same boot.

The gate refuses to pass vacuously: a boot without an observed deferral exits
3 INVALID, because with no unwind there is nothing to withdraw and every check
would pass while proving nothing.

Still open: the control function publishes nothing globally so it needs no
action, but it survives probe on the ADSP manager's timing, not structure. If
it is ever seen to defer, verify that devres power teardown plus retry
performs a complete clean bring-up.

### The QDSP6 playback control plane — PROVEN, r155

Full detail in [msm8974-q6-playback-control-plane.md](msm8974-q6-playback-control-plane.md). In short: the card instantiates from
DT with the predicted FE/BE split, and an ordinary open + hw_params + prepare
drives ASM map/open, ADM open/matrix, and AFE config/start -- every one
observed as an actual call by kprobe, and all acknowledged, since prepare()
returns the DSP status and returned 0. **23/23 from a cold boot**, card bound at
51 s by udev autoload with no manual insertion.

SLIMBUS_0_RX with channel map 144 was a *provisional* apq8096-derived guess in
the Branch A map, flagged as the likeliest thing to be wrong. It accepted the
configuration, so the endpoint is now hardware evidence.

The boundary holds: `q6asm_run_nowait` observed **zero** times, no
`slim_stream_*`, no sample moved, nothing audible.

Splitting this into two builds paid for the extra boot exactly as intended.
Build 1 proved the DT/service graph; build 2 proved the control plane. Had
they been one build, the zero-byte module failure below would have been
indistinguishable from "QDSP6 does not work".

**The zero-byte scp trap recurred and cost a full diagnostic cycle.** Two
modules arrived as 0 bytes; `depmod` and `modprobe` both said `Invalid
argument`; the gate reported 17 "ADSP failures" that were one fact. Note that
`ENOEXEC`/"Invalid module format" means a vermagic mismatch, while `EINVAL`
here meant an unparseable ELF. The gate now names the cause and exits 2
instead of producing a verdict about the DSP.

`tools/alsa-setctl.c` was added because the device has no amixer, tinymix or
alsactl and no DNS to install them. Control plane only, audited before
compilation, reads back every value it writes.

### The codec SLIMbus RX stream -- PROVEN, r156 (Branch B1)

Full detail in [msm8974-slim-rx-stream.md](msm8974-slim-rx-stream.md).
Slave port 16 connected to channel 144 and activated on the ADSP bus:
CONNECT_SINK and DEF_ACT_CHAN each reached the manager, and the NGD hook
RETURNED 0 -- the ADSP own answer, not merely evidence that we asked.
31/31 from a cold boot, one bring-up and one teardown.

The design map claim that slim_stream_disable() is a no-op here is now
MEASURED: sliced by ftrace timestamp, the disable window shows ZERO
transaction IDs allocated against FOUR xfer_msg calls. It was called, and the
controller dropped it -- which is not the same as never calling it, and the
two are asserted as separate checks because they fail for opposite reasons.

Still transport only. No PCM, no ASM RUN, no sample moved, nothing audible --
this driver has no RX interpolator and no output path, so audio could not have
been produced under any circumstances.

Two gate defects were found on hardware and are worth remembering. dmesg was
snapshotted during SETUP, before the sequence, so seven checks failed against
hardware that had worked. And because dmesg is cumulative, a boot that had
already run one cycle reported PROGRAMMED : 2 and still passed every ">= 1"
check while describing two bring-ups; the gate now refuses a contaminated boot
as an invalid setup rather than a driver fault.

### The QDSP6 data plane -- PROVEN, r160 (Branch B2)

Full detail in [msm8974-q6-data-plane.md](msm8974-q6-data-plane.md). ASM RUN is
issued and acknowledged, and the WRITE/WRITE_DONE loop sustains 48684 frames/s
with hw_ptr advancing exactly 155 x 960 frames and no xruns. 29/29, with B1
still 31/31 on the same cold boot.

THE NEGATIVE CONTROL IS THE IMPORTANT PART, and it weakened the claim. Running
the identical path with the codec doing no slim_stream_prepare and no
slim_stream_enable gave 48677.1 fps against the positive run 48684.3 -- 0.015%
apart, identical pointer advance. Period progression is therefore a property of
the DSP consuming its own mapped buffer and says NOTHING about SLIMbus.

So B2 may claim: RUN acknowledged, DSP consuming at real time, and
concurrently a correctly established codec stream. It may NOT claim those bytes
reached the WCD9320. That needs a receiver-side counter or loopback, which this
hardware does not have.

Also fixed a real defect: the ASoC default TRIGGER_PRE is backwards for a
playback FE at both ends, costing 20 ms of samples pushed at an unconnected
channel on each of start and stop. Every mainline Qualcomm board carries it.
TRIGGER_POST on our own FE link corrects both.

Unexplained: the rate is 1.4-1.5% fast across six runs, reproducible to 0.02%,
and UNCHANGED in the negative control -- so whatever paces the loop is not the
SLIMbus side.

## WHERE WORK RESUMES (Branch C, the codec RX/analog path)

Branch A (QDSP6 control plane) and Branch B (data plane) are closed and
tagged. Branch C is bringing up the WCD9320 receive path. Read these, in order,
before touching anything:

1. [wcd9320-rx1-digital-chain.md](wcd9320-rx1-digital-chain.md) -- TAGGED
   `wcd9320-rx1-digital-chain-proven`. Five registers, RX1 mux/interpolator/chain.
2. [wcd9320-comp1-observable.md](wcd9320-comp1-observable.md) -- compander 1
   works; 0x376 is an enable flag only. No digital receiver-side observable
   exists on this part, so byte arrival cannot be proven before the analog path.
3. [wcd9320-clsh-reversibility.md](wcd9320-clsh-reversibility.md) -- C2a, 82/82,
   deliberately UNTAGGED. The class-H power state is reversible; the DAC
   milestone inherits a teardown already proven on hardware.
4. [wcd9320-hphl-dac-c2b-mapping.md](wcd9320-hphl-dac-c2b-mapping.md) plus
   [wcd9320-buck-voltage.md](wcd9320-buck-voltage.md) -- C2b is MAPPED but NOT
   BUILT. This is the next code.
5. [wcd9320-rco-mclk-switch-mapping.md](wcd9320-rco-mclk-switch-mapping.md) --
   r168/r169, the codec-side RCO -> MCLK switch. **CLOSED, frozen at r169.**
   Read the banner at the top and section 10a; do not reopen it.
6. [wcd9320-refused-registers-audit.md](wcd9320-refused-registers-audit.md) --
   sections 18 and 19 are r174 and the D1 result. C2b is FROZEN there.
7. [wcd9320-hphl-pa-c3-mapping.md](wcd9320-hphl-pa-c3-mapping.md) --
   **READ THIS FIRST if you are picking the work up now.** The C3 mapping is
   complete and frozen; section 26 is the harness facts, section 27 is r175 as
   built. This is where the work is.

### THE LIVE STATE, IN ONE PARAGRAPH

D1 is frozen at `8239a20`: the HPHL DAC widget powers and `0x1b1` reads `0xC0`,
chip-verified, twice, reversibly, PA off. **`wcd9320-hphl-dac-path-proven` is
deliberately NOT awarded** -- a powered widget above two unobservable clock
registers is a control-path result, not a conversion one. Software-only
observability is exhausted. **r175 `pa-rc1` is STAGED and NOT BUILT**: it adds
the left headphone PA, an autonomous button-driven runner for a run that has no
ssh, and the fences that bound the first two writes this project has ever made
to `0x1ab`. Everything offline passes. Nothing has touched hardware.

**THE HPHL DC CONTRACT IS MEASURED and WITHIN, on-chip** (r178 to r181,
re-confirmed on r182). No scope was needed; the MBHC voltmeter did it.
- **r178 `vm-rc1`:** the MBHC voltmeter (`hphl_vm`, gate
  `tools/wcd9320-hphl-vm-evidence.sh`, 57/0). It reads in counts; the HPH mux
  has its own offset, so the micbias calibration does not give the scale.
- **r179 `zdet-rc1`:** faithful downstream impedance detection on both channels
  (`hphl_zdet`, gate `tools/wcd9320-hphl-zdet-evidence.sh`, 34/0). It supplies
  the HPH scale (50 mV ramp / count delta). **|Von - Voff| = 14.5 mV against
  50; drift 1.5 mV against 10.** Zl 51.6 ohm, Zr 56.1 ohm, repeatable across
  r179/r180/r181.
- **r180 / r181:** the regcache fixes zdet and the class-H path exposed
  (RX1/RX2_B6 bit 3 is chip-set status; `CLSH_K_ADDR`/`K_DATA` are volatile).
  `cache_check` stays at 0 mismatches through RX, DAC, class-H and zdet
  (`tools/wcd9320-rxb6-trace.sh`).
- Write-ups: [wcd9320-hphl-dc-vm-mapping.md](wcd9320-hphl-dc-vm-mapping.md)
  and [wcd9320-hph-zdet-mapping.md](wcd9320-hph-zdet-mapping.md) section 9.
- **`wcd9320-hphl-electrical-proven` AWARDED (2026-11-07, on `a58c3d4`),
  qualified as on-chip.** |Voff| <= 100 mV rests on argument, not a reading.
  The tag does not claim a scope measurement, HPHR as an output, or MCLK
  bring-up inside the driver.

**r188 `lineout-rc1` + `q6-card-rc7`: THE LINE OUTS ARE SILENT TOO; NO CODEC OUTPUT REACHES THE SPEAKER OR EARPIECE
(2026-11-09, [wcd9320-r188-lineout-mapping.md](wcd9320-r188-lineout-mapping.md) section 6).**
This is the current build. It installs and runs, and plays as before through
the headphones.
- **Gates:** verify 580/0, digital gate 67/0, mclk-own 90/0, vm 57/0. zdet
  is owed on the next boot, headset in.
- **Probe L:** all four LINEOUTs in LIQUID's differential layout were live on
  the chip on every stream, up to -20 dBFS at full gain (declared): 73/0
  each, no clip, clean teardown. They are silent to the operator and to the
  mic (covered at -30 dBFS).
- **The headphones are unaffected:** the HPH stream after the line outs was
  34 dB over the floor, as in r187. Class-H LO restores what it changes.
- **Every WCD9320 analog output is now probed**, and only HPH sounds.
- **Next:** re-plan by searching for the amplifier enable (or a separate
  amp) on the running phone, before any new driver code.
- **Results:** [r188-acoustic-analysis.txt](r188-acoustic-analysis.txt).
- **Tooling fixes:**
  - the digital gate polls the PCM to `RUNNING` and snapshots in one read,
    with both ends checked;
  - the listen runner's class-H LO no-trace check is now for `OUTPUT=lo`
    only.

**r187 `outputs-rc1` + `q6-card-rc6`: THE SPEAKER AND THE EARPIECE ARE NOT ON SPK_OUT OR EAR
(2026-11-08, [wcd9320-r187-speaker-earpiece-mapping.md](wcd9320-r187-speaker-earpiece-mapping.md) section 6).**
The proven build before r188.
- **Regressions:** the HPH regression passes (69/0, analyser at 33.9 dB),
  the digital gate passes 56/0, and so do mclk-own, vm and zdet.
- **The speaker and earpiece paths work on the chip:** each PA is live,
  there is no clip, and teardown is clean.
- **Acoustically, both are silent** up to -20 dBFS at full gain, the tone
  helper's compiled ceiling, by a declared escalation.
- **Next is r188:** map the four `LINEOUT`s, and probe them the same way.
- **Results:** [r187-acoustic-analysis.txt](r187-acoustic-analysis.txt).
- **The listen runner now:**
  - reads `out_state` after the volume restore;
  - gates -30 and -20 dBFS behind `ESCALATE=declared`.

**r186 `stereo-vol-jack-rc2` + `q6-card-rc5`: STEREO, VOLUME AND JACK DETECTION ON HARDWARE (2026-11-08,
[wcd9320-r185-stereo-volume-jack-mapping.md](wcd9320-r185-stereo-volume-jack-mapping.md) section 10).**
The proven build before r187. Install the codec `.ko`, the card `.ko` and
r186's `pcm-tone` together.

- **One fresh boot, every step passed:**
  - jack gate 52/0 (a headset plugged in at boot is detected; removal
    detection works);
  - digital gate 36/0;
  - mclk-own 90/0, vm 57/0, zdet 34/0;
  - **HPHR DC ≈ 13.5 mV of 50, WITHIN** (+50 counts at about 268 µV per
    count);
  - listen 169/0 with the analyser 4/4: the left alone, the right alone, the
    right at HPHR Volume 16, the right at -6 dB digital, all heard.
- **r185 found two defects outside the analog path:** the jack level was read
  before arming, and `pcm-tone`'s ACCESS mask made stereo writes `EINVAL`.
  r186 fixes both, plus the C3a runner's missing `snap_dmesg()`, which had
  dropped every C3a report's verdict line since August.
- **Open:** the analog volume step size (hand-held mic placement swamps it,
  so there is no TLV yet); channel separation, judged by ear only.
- **To play:**
  ```
  alsa-setctl --set "SLIMBUS_0_RX Audio Mixer MultiMedia1" 1
  alsa-setctl --set "HPHL Volume" 20
  alsa-setctl --set "HPHR Volume" 20
  ```
  Then play with the headset plugged in; the jack turns the pin on. The
  volumes boot at 0, the quietest.

**r185 `stereo-vol-jack-rc1` + `q6-card-rc5`: superseded by r186
(2026-11-08, [wcd9320-r185-stereo-volume-jack-mapping.md](wcd9320-r185-stereo-volume-jack-mapping.md)).**

- **What it adds:** the right channel, volume controls, and jack detection
  driving the Headphones pin. Operator decisions: the jack drives the pin;
  analog plus digital volume, with digital capped at 0 dB; HPHR DC measured
  before any stereo listening.
- **DAPM** is nine ordered supplies (MCLK, prep, prereq, RX1, RX2, HPHL DAC,
  HPHR DAC, HPHL PA, HPHR PA) into an event-less `HPH` PGA. The full mask is
  `1ff`, and one stream issues 6 forced writes. The back end is always two
  channels (ports 16 + 17, channels 144 + 145).
- **Controls:**
  - `HPHL/HPHR Volume` (0..20, boot 0 = minimum);
  - `RX1/RX2 Digital Volume` (0..84 = -84..0 dB, boot 84);
  - `Headphone Jack`, plus the `Headphones Switch` override.
- **Research hooks:** `hphr_test`, `hphr_state` and `jack_detect`; the
  voltmeter takes `measure-r` / `window-r`. The forced-write ring holds 64.
- **Install** the codec `.ko` with the card `.ko` (`q6-card-rc5`) and the
  new `pcm-tone` (`--side`). The DAPM gates refuse an older card.
- **Hardware order, one fresh boot** (map section 7):
  1. `wcd9320-jack-evidence.sh` (unplug, replug);
  2. the digital gate;
  3. mclk-own, vm, zdet;
  4. HPHR DC: `C3A_INSTRUMENT=onchip C3A_STEREO=1 C3A_VM_CH=r`, 2 cycles;
  5. the listen run, four streams `L:20:84,R:20:84,R:16:84,R:20:78`.
- **The class-H baseline moves once stereo has run.** HPHR's join clears
  CLSH_B1 bit 2 for the rest of the boot. So HPHL-only C3a regressions belong
  before the first stereo stream, or need `C3A_STEREO=1`.

**r184 `dapm-hphl-rc1`: PLAIN PLAYBACK MAKES SOUND THROUGH DAPM (2026-11-08,
[wcd9320-dapm-hphl-mapping.md](wcd9320-dapm-hphl-mapping.md) sections 4a
and 4b).** The proven build before r185. Install the codec `.ko` together with
the card `snd-soc-lumia1520-q6.ko` (`q6-card-rc4`).

- **How it works.** The codec has eight SND_SOC_NOPM widgets. Five ordered
  supplies call the proven C3a functions: MCLK, prep, prereq, RX1, DAC. The
  HPHL PGA calls the PA path.
- **The gate.** The card adds a "Headphones Switch" pin, which is off at
  boot. With it off, nothing on the codec powers.
- **To play:**
  ```
  alsa-setctl --set "SLIMBUS_0_RX Audio Mixer MultiMedia1" 1
  alsa-setctl --set "Headphones Switch" 1
  ```
  Then play. The gain is whatever `hphl_pa_gain` holds: 14 (minimum) at
  boot, and 00 for listening.
- **Results on a fresh boot:**
  - digital gate (pin off) 31/0;
  - mclk-own 90/0, vm 57/0, zdet 34/0 (14.4 mV);
  - DAPM listen run: two streams, heard, analyser PASS 2/2 (+28 dB at
    1000.0 Hz), end-of-run checks 41/0.
- **Timing.** The path is up 62 ms after prepare, and the SLIMbus channel 4 ms
  after the trigger. One stream costs 4 forced writes, the same as a C3a cycle.
- **Not in r184:** HPHR, a volume control, and jack detection driving the pin.
- **Runners:** `wcd9320-dapm-evidence.sh` is the digital gate.
  `wcd9320-dapm-listen.sh` is the acoustic gate; its approval gates are
  `dapm-c<n>`. `wcd9320-dapm-postcheck.sh` holds the end-of-run checks. The
  C3a runner now refuses while the pin is on.

**r181 STILL MAKES SOUND (2026-11-07, zdet map section 9c).** Fresh boot,
listening run first: PASS 2/2, heard, -63/-66 dBFS. Same boot after the vm
and zdet gates: heard, 1 kHz +34 dB at -68 dBFS (analyser REJECT on a
coincident thump at the mic, not on the tone). An earlier run on a boot that
had already run vm, zdet and the trace was lost to a fan heater (floor -75
dBFS), not to the driver.

**r182 `mclk-own-rc1` RAN AND PASSES (2026-11-07, map section 7):**
- mclk-own gate 88/0, vm 57/0, zdet 34/0, `cache_check` 0.
- C3a heard on both cycles through the driver-owned MCLK.
- RPM leaves the ÷2 factor alone across vote transitions, though it does
  toggle `EN_CTL`.
- **r183 `mclkpin-rc1`** (superseded by r184): r182 plus gpio15 at HIGH
  strength with no pull, as downstream and the Lumia's ACPI configure it.
  It passes mclk-own 90/0 and C3a 2/2 (map section 7b).

**0x314/0x30d on MCLK (r182 forced journal, map section 7a).** All 12 forced
writes read back 00 with the codec on MCLK and CHIP_CTL `0a`, including the
heard run. The r174 classification stands.

MCLK ownership moves into the driver. The PM8941 divider is board state applied at probe, and one
refcounted `wcd9320_mclk_get/_put` holds the RPM vote around the unchanged
r169 switch (`clk_source_test` `mclk`/`rco`). `mclk_test` and `mclk_div_test`
are gone. New gate: `tools/wcd9320-mclk-own-evidence.sh`. Map and as-staged
notes: [wcd9320-mclk-ownership-mapping.md](wcd9320-mclk-ownership-mapping.md).

**Forced-write budget:** the forced log holds 16 entries per boot. A C3a
listening cycle uses 4; vm plus zdet together 4; the rxb6 trace 4; the r182
mclk-own gate 0 (measured).
Plan runs per boot around that, or the last run is refused.

**C3a ACOUSTIC: PASS, 4/4 -- SOUND, ON THE 9.6 MHz MCLK (2026-11-07).** With
the codec switched to the external PM8941 clock and 9.6 MHz declared in
`CHIP_CTL` (`C3A_CLOCK=mclk`, the r169 switch), all four cycles were heard by
the operator and passed the analyser. Each was 1000.00 Hz at −67 to −68 dBFS
at the mic, with about 30 dB contrast, and `0x1b3` read `08` during every
tone (`04` on the RC oscillator). **Every earlier C3a run was on the RC
oscillator, and that is why they were silent.** The final driver must run the
codec on MCLK. Full write-up:
[wcd9320-rx-port-flow-mapping.md](wcd9320-rx-port-flow-mapping.md), section
"SOUND". The DC contract (below) is still open.

**Earlier the same week: silence, and a lead (2026-11-06).** Three
acoustic runs heard nothing, the last at maximum gain with the earcup sealed:
at least about 28 dB below the PC-headset level, or nothing at all. Read-only
afterwards, the codec's SLIMbus RX port 16 had **OVERFLOW** latched
(interface `0x034 = 01`, `0x060 = 05`) with every port interrupt enable at
`00`. That is the first receiver-side observable this project has had: it
suggests the bytes arrive and the RX path never takes them out. **r177
`port-flow-rc1` is STAGED**: one attribute, `slim_port_status` (read, plus
`clear` = one write to `0x038`), and a six-row digital-only gate,
`tools/wcd9320-port-flow-evidence.sh`, with the PA never enabled. Design,
predictions and the meaning of each outcome:
[wcd9320-rx-port-flow-mapping.md](wcd9320-rx-port-flow-mapping.md).

**Do not reopen the MCLK branch** (closed at r169) and **do not reintroduce
readback expectations for `0x314` or `0x30d`** (they are permanently
write-effect-unverifiable, inverse-write-mandatory).

### Where C2b actually got to

C2b is BUILT and runs. On hardware it reaches stage 6 of 7 and stops:

```
0x3b0 mask 30 want 10 -> chip 10   CLASS_H_DSM MUX = DSM_HPHL_RX1
0x3b0 mask 0c want 04 -> chip 14   ZOH, derived from the source select
0x1a2 mask 80 want 80 -> chip 80   RX bias on (refs 0 -> 1)
0x30d mask 02 want 02 -> chip 00   HPHL RDAC clock on   <-- REFUSED
```

The compander now runs at its 48 kHz operating point rather than the discharge
transient it was parked on, `0x373` bit 7 is clear for this 2.15 V board, and
the gain handoff moves and comes back. The teardown unwinds cleanly and leaves
nothing powered.

**The refusal was only visible because every write is verified with
`regmap_read_bypassed()`.** All of these registers are non-volatile in our
regmap; a cached readback would have reported `02`, the DAC would have powered
with no reconstruction clock, and the milestone would have looked clean.

### The blocker: two registers refuse writes

| accepts | refuses |
|---|---|
| `0x309` `0x310` compander clocks/reset | **`0x30d`** RDAC clock enable |
| `0x370`-`0x373` `0x377` compander block | **`0x314`** CDC clock power |
| `0x1ae` `0x1b4` HPH gain source | |
| `0x3b0` DSM mux, `0x1a2` RX bias | |
| class-H buck/NCP (C2a, 82/82) | |

r165 tried downstream's `CDC_CLK_POWER_CTL = 0x03` as the prerequisite and
found **0x314 refuses too**, so that hypothesis is neither proven nor refuted --
the independent variable never moved. Eliminated by measurement, not argument:
the RX1 chain does reach silicon (`0x2b5` moved `hw=88 -> a8`), class-H being
fully established changes nothing (`0x320 = a7`, `0x30d` still `00`), and no
DAPM supply on the route was omitted.

### The current lead, and how far it has been taken

[wcd9320-mclk-mapping.md](wcd9320-mclk-mapping.md) -- the board-level clock the
port has never provided. Sections **2b and later** are the live ones; everything
before them is superseded.

**r166 was a BOOT REGRESSION and yields no conclusion.** A
`qcom,spmi-clkdiv` provider at `0x5b00` registers CCF clocks named
`div_clk1..N`, and MSM8974's RPM already exports `div_clk1`; the duplicate
registration failed `-EEXIST`, took the RPM clock controller down, and the eMMC
lost regulator support. The architecture was right and the namespace collision
was the defect. **Before adding any provider or resource, ask whether the
platform already models it.**

Ownership is now settled from a shipping MSM8974 + WCD9320 board (Nexus 5): RPM
owns the **enable vote**, AP kernel software owns the **divide factor**, and
pinctrl owns the **routing**. `clk_get_rate()` is evidence of nothing -- it
reports RPM's fixed nominal 19.2 MHz and never reads `DIV_CTL1`.

**r167 returned M2.** The external path is established as far as the PMIC pad:
`DIV_CTL1 = 2`, gpio15 on `func1` = DIV_CLK, the RPM enable vote held, and all
of it re-read *after* the vote transition so RPM had not clobbered it. `0x314`
and `0x30d[1]` still refused while the codec remained RCO-selected. So
PMIC-side configuration alone is insufficient *while the codec is not selecting
that clock*.

NOT established: that the pad physically reaches the codec's MCLK input.
Nothing in software observes it.

### r169: THE MCLK LEAD IS CLOSED. THE CLOCK ARRIVES; THE REGISTERS STILL REFUSE.

**M2', 25/0, VERDICT PASS.** Artefact verified 75/0 first. Evidence:
[wcd9320-clk-source-20260826T210612Z.txt](wcd9320-clk-source-20260826T210612Z.txt).

**A clock physically reaches the codec's MCLK pin.** The RC oscillator was
disabled and chip-verified off (`0x1fa` `c6 -> 46`, bit 7 clear),
`CLK_BUFF_EN1` bit 3 clear with the external source selected, and the CDC
digital block kept answering `0x2b4=78 0x370=30 0x373=37`. A digital core
cannot run without a clock and there was no RCO, so **PM8941 gpio15 does reach
the WCD9320 MCLK pad on RM-940** -- the one thing no amount of PMIC-side
verification could establish, now settled by the codec acting as its own clock
detector. Not a waveform: this shows *a* usable clock arrives, not that it is
9.6 MHz.

**And all three registers still refuse on it.**

| register | on RCO | on MCLK |
|---|---|---|
| `0x314` CDC_CLK_POWER_CTL | refused | **refused** |
| `0x30d[1]` RDAC clock enable | refused | **refused** |
| `0x001` CHIP_CTL rate bits | refused | **refused** |

So the r168 MCLK-domain hypothesis is **refuted by measurement**. Being on MCLK
is not the unlock for any of them, and the next question is not about the
clock. One constraint that survives and narrows it: this is **not a page-level
lock** -- `0x311` CDC_CLK_MCLK_CTL sits in the same neighbourhood as `0x30d`
and `0x314` and accepts writes throughout.

**The restore is now proven on hardware**, exercised three times identically:
block-off 3/3, rco-restore 11/11, codec back on RCO, positive control intact.
The codec survives losing its clock entirely and being brought back.

### MCLK IS CLOSED. Do not reopen it.

**Frozen at r169.** Do not reopen the MCLK branch because `0x314` or `0x30d`
still read zero -- that is the expected state, and it has been tested against a
live external clock with the RC oscillator physically off. No further PMIC or
MCLK changes.

### A DEFECT FOUND IN THE AUDIT: `CHIP_CTL` is `0x000`, not `0x001`

Our driver defines `WCD9320_A_CHIP_CTL` as `0x001`. **`0x001` is
`CHIP_STATUS`.** Three downstream generations agree the real CHIP_CTL is
`0x000`, and our own low dump decodes correctly only that way: `0x000` reads
`08`, `0x004`-`0x007` give the chip id, `0x008` reads `20` = CHIP_VERSION POR.

So r168's "CHIP_CTL refuses" and r169's "still refuses on MCLK" were writing a
status register. **Every CHIP_CTL claim is void, there are two refusing
registers rather than three, and the 9.6 MHz rate has never actually been
declared.** The MCLK result is unaffected: `0x30d` and `0x314` were addressed
correctly throughout.

The source has deliberately **not** been changed, so the deployed r169 artefact
and the staged r169 patch still correspond. Fixing the constant is the first
line of r170.

### The next question, and what it is NOT

Full audit:
[wcd9320-refused-registers-audit.md](wcd9320-refused-registers-audit.md).
Not the clock. Not the DAC, and not the PA.

**Eliminated, with evidence:** silicon revision (the part is Taiko 2.0 --
id_minor `0x0001` selects the `wcd9xxx_codecs[]` row with `.version = 2`, and
neither register is revision-conditional anywhere); reset domain (`CDC_CTL`
measured `03` on the chip, digital core released); write-protect, secure mode,
QFUSE, register aliasing (no such mechanism exists in any generation of the
map); page lock (`0x311` accepts, in the same block).

**Established and load-bearing:** downstream marks `0x30d`/`0x314`
non-volatile, so `taiko_read()` returns the ASoC cache and **downstream never
reads either register back from silicon, on any board.** "It works downstream"
is therefore not evidence that these registers read back anywhere.

**Ranked candidates:**

1. **`CDC_CLK_POWER_CTL` needs the rate declaration in the real `CHIP_CTL`
   first.** Downstream writes `CHIP_CTL = 0x02` then `CDC_CLK_POWER_CTL = 0x03`
   as the first two entries of `taiko_reg_defaults[]`, adjacent, under one
   `/* set MCLk to 9.6 */` comment, and nowhere else in the driver. We have
   never satisfied it, because of the address defect above. Direct source
   support, and the cheapest to test -- on RCO, no PMIC, no DAC, no PA.
2. **`0x30d[1]` is interlocked with the analog DAC power state.** Would explain
   `0x30d` but not `0x314`.
3. **Both are write-only on this silicon.** Weak -- downstream's readable table
   marks them readable, and only `INTR_CLEAR0..3` are write-only -- but if true,
   C2b has been stopping on a verification artefact rather than a hardware
   failure.

### r168 RAN AND WAS BLOCKED (CORRECTED -- there is no third register)

> **Superseded by the audit.** The register r168 could not write was `0x001` =
> `CHIP_STATUS`, not CHIP_CTL. Its refusal is expected and says nothing about
> the silicon, and the "three MCLK-domain registers" grouping below is wrong.
> There are **two**: `0x30d[1]` and `0x314`. Kept because the run's other
> observations stand.

**Result S, no MCLK conclusion.** The write r168 made conditional on declaring
the 9.6 MHz rate was refused, so the switch aborted before the clock block was
touched. Artefact was verified 75/0
first, and nothing was disturbed: PA at `80`, DAC dark, `0x314`/`0x30d` at POR,
positive control `78/30/37` throughout.

What survives from the run: the downstream observation that
`taiko_reg_defaults[]` opens with `CHIP_CTL = 0x02` and
`CDC_CLK_POWER_CTL = 0x03`, adjacent, under one "set MCLk to 9.6" comment, on a
board whose MCLK is running by then. That pairing is now candidate 1 above --
but it points at `0x000`, which r168 never wrote.

### r170 RESULT: CHIP_CTL WRITES, 0x314 STILL REFUSES

**R2, 15/0, VERDICT PASS.** Artefact 79/0. Evidence:
[wcd9320-chip-ctl-20260826T215943Z.txt](wcd9320-chip-ctl-20260826T215943Z.txt),
full reading in section 10 of
[wcd9320-refused-registers-audit.md](wcd9320-refused-registers-audit.md).

`0x000` went `08 -> 0a` and back, chip-verified both ways, bit 3 preserved,
prediction derived independently by the driver and the gate and agreed. **The
top-level control register is writable and the 9.6 MHz rate can be declared.**
Five builds of "CHIP_CTL refuses" were entirely an artefact of writing `0x001`.

`0x314 <- 03` still read back `00`, immediately after the declaration and
identically to immediately before it in the same run. `0x30d` was not retried,
because the C2b path correctly refuses when `0x314` does not read `0x03`, so
r170 says nothing new about the RDAC clock.

**Refuted, precisely:** the rate declaration *alone*, on the RC oscillator,
unlocks `0x314`. Downstream's adjacency is not a sufficient explanation.

### THE GAP: the conjunction has never been tested

| run | MCLK selected | rate declared | 0x314 |
|---|---|---|---|
| r167 | no | no | refused |
| r169 | **yes** | no | refused |
| r170 | no | **yes** | refused |
| — | **yes** | **yes** | **NEVER TESTED** |

Every run moved one half. The conjunction is exactly downstream's state.
Declaring 9.6 MHz while running from the RC oscillator is an *inconsistent*
configuration, and a register that powers a clock tree may refuse when the
declared rate and the actual source disagree.

**This is not grounds to reopen the MCLK investigation** -- those questions are
answered and stay answered. It would be *using* the r169 switch, proven and
reversible three times, as a precondition for a different question. That needs
a decision before anything is built.

### r171 RESULT: W0 -- nothing latches, in either register

**W0, 12/0, VERDICT PASS.** Artefact 79/0. Evidence:
[wcd9320-writability-20260826T231758Z.txt](wcd9320-writability-20260826T231758Z.txt),
full reading in section 13 of
[wcd9320-refused-registers-audit.md](wcd9320-refused-registers-audit.md).

Six documented bits attempted independently, from a pristine RCO baseline, and
not one held: `0x314` bits 0, 1 and 0+1; `0x30d` bits 1, 2 and 1+2.

**Eliminated:** per-bit gating (`0x314` bits behave identically), per-path
gating (`0x30d` bit 2 / HPHR, never written here before, refuses **identically**
to bit 1 / HPHL), and combination effects. It is a **whole-register** condition
on both, and both are in the same condition -- they are one phenomenon, not
two. It is *not* an address-block condition either: `0x309`, `0x30f`, `0x310`
and `0x311` in the same block all accept and read back.

**Not settled:** write-only versus refused. Both produce exactly this pattern,
and telling them apart needs an observable rather than a readback.

### Two live hypotheses, and nothing else

1. **The conjunction** -- MCLK selected AND the rate declared. W0 makes this
   *more* attractive: a whole-register condition affecting two clock-related
   registers identically is what a clock-domain prerequisite looks like. It is
   the last untested cell of the matrix. Needs the r169 switch as a
   precondition, which is a decision, not a reopening of the MCLK questions.
2. **Write-only / read-as-zero** -- undiminished by r171. If true, C2b has been
   stopping on a verification artefact, and our own `wcd9320_c2b_write()`
   turning a refusal into `-EIO` is what blocks the sequence.

### A candidate observable for hypothesis 2

`RX_HPH_L_STATUS` (`0x1b3`) and `RX_HPH_R_STATUS` (`0x1b9`) are per-channel
status registers that downstream marks **volatile** and therefore reads from
the chip. On our part both read `04` against a POR of `00`.

`0x30d` bit 1 is HPHL and bit 2 is HPHR, so the two are independently
addressable against two independent status registers. If `0x1b3` moves when
bit 1 is written while `0x30d` itself still reads `00`, the write is landing
and the register is write-only -- with no DAC, no PA and no MCLK involved.
A *left*-channel write moving only the *left* status register would be hard to
explain any other way.

Candidate, not conclusion: bit 2 of those status registers is undescribed in
any header we hold and may reflect something unrelated.

### r174 RESULT: D1 -- the HPHL DAC widget powers

**D1, 132/0, VERDICT PASS.** Artefact 82/0. Evidence:
[wcd9320-hphl-dac-20260827T130229Z.txt](wcd9320-hphl-dac-20260827T130229Z.txt),
full reading in section 19 of
[wcd9320-refused-registers-audit.md](wcd9320-refused-registers-audit.md).

```
predicted   0x1b1  00 -> c0 -> 00   and   0x3b0  00 -> 14 -> 00
observed    0x1b1  00 -> c0 -> 00   and   0x3b0  00 -> 14 -> 00
cycle 2     0x1b1  00 -> c0 -> 00   and   0x3b0  00 -> 14 -> 00
```

`0x1b1` reached `0xC0` in both cycles, chip-verified. `0x3b0` derived not
assumed. Class-H reproduced C2a (`a7` live, `a6` after). One ASM RUN and one
`slim_stream_enable` per cycle, 155 completions each. Cycle 2 matched cycle 1.
**PA off at every stage boundary**, guard never tripped.

`0x314` and `0x30d[1]` were **issued** four times each across two cycles, both
directions, every operation journalled and checked entry by entry. Their
effective state remains unobservable.

**`wcd9320-hphl-dac-path-proven` is NOT awarded**, and must not be: a powered
widget above two unobservable clock registers is a control-path result, not a
conversion one. `0x314` effective state, `0x30d` effective state, the
reconstruction clock, D/A conversion, analog output and audible sound all
remain open.

### The state of the branch

**Software-only observability is exhausted.** Everything that can be
established by reading registers has been. The control path is built,
reversible and repeatable; the two registers it rests on cannot be observed by
any means this codec offers to software.

- r171 W0 -- every documented bit of both registers reads back zero.
- r172 S0 -- inconclusive; the observable was one downstream never uses that way.
- r173 C2 -- the MCLK/rate matrix is exhausted.
- r174 D1 -- the widget powers anyway, under forced writes, reversibly, twice.

None of these establishes that the bus writes had no effect, and none
establishes that they had one.

### C2b IS FROZEN AT D1. Do not change it further.

r174 D1 is frozen at `8239a20`. **`wcd9320-hphl-dac-path-proven` is not
awarded and is not to be awarded.** Software-only observability is exhausted.

### The next task, precisely

**C3 IS OPEN AS RESEARCH, AND THE MAPPING IS DONE.** See
[wcd9320-hphl-pa-c3-mapping.md](wcd9320-hphl-pa-c3-mapping.md).

The milestone is **not audible sound**. It is an **electrical** HPHL output
proof on a scope, with a controlled PA enable.

**NO CODE IS WRITTEN AND NOTHING IS STAGED**, because section 12 of the mapping
carries one decision that is the operator's:

> **Compander 1 ON or OFF for C3a?** D1 was proven with it ON, but the
> compander's `PRE_PMU` clears `0x1ae` bit 5 and takes gain away from the
> register -- so "minimum mapped gain" is not achievable with it on. The
> recommendation is **OFF**, which makes gain deterministic and minimum, uses
> the probe-default pop/click set, and gives the longer 13 ms PA settle; the
> cost is re-establishing the DAC path without the compander first.

Three things from the mapping worth knowing before reading it:

1. **The gain control is INVERTED.** `SOC_SINGLE_TLV(..., max 20, invert 1)`
   means the register holds `20 - volume`, and `0x1ae` POR is `0x00` -- so the
   **reset state is maximum output level**. The safe setting is `0x1ae[4:0] =
   0x14`, written explicitly before the PA is ever enabled.
2. **Pop/click settings are paired with the compander state**, not fixed:
   wavegen timing, chopper, OCP bias and the PA settle (3 ms vs 13 ms) all
   move together. C2b has never applied the compander-ON half, because it never
   enabled the PA.
3. **OCP is an interrupt, not a poll** -- `WCD9XXX_IRQ_HPH_PA_OCPL_FAULT`, with
   a re-arm toggle on `0x1aa` bit 4. It is the abort condition that matters,
   and downstream does **not** require a load: OCP guards the opposite failure,
   so a high-impedance scope is the safe direction.

**PASS is an observed waveform**, not a completed register sequence. Sequencing
the PA correctly earns **no tag** -- that is the same class of evidence as D1.
Only a sine at the HPHL pin that tracks the digital content, twice, would
justify `wcd9320-hphl-electrical-proven`, and even that is electrical rather
than audible.

Boundaries carried forward unchanged: `0x314`/`0x30d` stay
write-effect-unverifiable with forced forward and inverse writes and no
readback expectations; the PA guard stays armed except at the single mapped
PA-enable step; HPHR, EAR, speaker and lineout remain off-limits.

### Rules this branch has been run under

- Map from downstream source BEFORE writing; never infer an inverse by
  reversing the enable path -- find the real teardown routine.
- DERIVE expectations, never record what the hardware did. Every gate error
  in Branch C was caught only because expectations were derived first.
- Expectations are BASELINE-RELATIVE: 0x180-0x1e4 is fuse-loaded and does not
  reset to the header POR.
- Power vs configuration is PER-BIT, not per-register: B1_CTL and BUCK_MODE_1
  carry both.
- Downstream GPL source is cached at `~/.cache/wcd9320-downstream/` for
  analysis and is NEVER checked in.
- Before adding any provider or resource, ask whether the platform ALREADY
  MODELS IT. That omission is what broke r166.
- **When a checker reports many failures, suspect the checker.** Several gates
  here have been wrong in the direction of failing correct builds, and each was
  found by verifying one failure by hand before acting on the batch. r168 found
  the opposite kind: an artefact-gate check that PASSED vacuously because it
  could not see writes made through `wcd9320_c2b_write()` or through a
  `wcd9320_wake_step` table. It now counts both.

### Build/deploy state

- **r174 `dacpower-rc1`** is built (artefact 82/0), installed and run
  (D1, 132/0). The phone is up on it, RAM-booted. No newer build is staged.
- **The phone's clock runs ~2 days slow**, so evidence filenames carry an
  earlier date than the day of the run. Do not read staleness into them.
- Two cross-toolchain hazards, both hit in one session: the Bash tool's
  `python3` is WINDOWS Python, so it defaults to cp1252 and writes CRLF.
  Editing a repo file with it and with WSL `python3` leaves invalid UTF-8, and
  rewriting a script with it puts a `\r` in the shebang -- which made the
  artefact gate exit silently with `env: 'python3\r': No such file`. Repair
  encoding per-sequence, never with a blanket cp1252 decode: the files are
  MIXED and a blanket decode corrupts the em dashes that were already valid.
- The artefact gate defaults `--bootimg` to `./boot-1520-<version>.img`, so
  pass `--bootimg <stage>/boot-1520-<version>.img` or its last check fails on
  a perfectly good build.
- `check_sequence_complete()` counts step lines across the whole of dmesg, so a
  SECOND run on one boot double-counts and fails itself. Every gate that
  asserts on sequences must set `DMESG_MARKER` to a line the driver logs once
  per run; the clock-source gate uses `clk-src: CHIP_CTL measured`.
- `tools/wcd9320-stage-patch.sh` now does the staging half -- patch
  regeneration, pkgrel, and both APKBUILD checksum sets -- which used to
  live in whatever commands a session happened to run. `--check` verifies
  without touching anything.
- **Push with Windows `git.exe`, not WSL git.** Only the Windows side has
  credentials; a push from WSL hangs silently waiting for a username.
- Driver source (WSL, not in git): `~/corepatch/new/drivers/slimbus/wcd9320-core.c`
- Card source: `~/q6card/new/sound/soc/qcom/lumia1520-q6.c`
- Staging scripts regenerate patches 0002/0005 from those trees, bump pkgrel
  and fix both APKBUILD checksums. The build refuses if they are stale.
- The phone now has key-based ssh (`ssh lumia`) and passwordless sudo, so the
  agent can deploy, run gates and pull evidence unattended. Builds still need
  an interactive sudo, and the boot chain still needs a physical power cycle.

## Sequence from here

1. ~~Minimal MBHC configuration~~ — done
2. ~~Single-source physical-event acceptance~~ — `wcd9320-irq-proven`
3. ~~Module integrity and cold boot~~ — `wcd9320-coldboot-autoload-proven`
4. ~~Merge the research branch to `main`~~ — done, `fabe7e2`
5. ~~Measure volatility~~ — done; the cache stayed off *then*, see
   `wcd9320-volatility-and-defaults.md` (superseded by step 7)
6. ~~Full-map post-reset snapshot~~ — done, `fullmap-rc7`/r142; defaults
   gap closed, see `wcd9320-reg-defaults.md`
7. ~~Enable the register cache~~ — done, `regcache-rc9`/r144,
   `wcd9320-regcache-proven`, see `wcd9320-regcache.md`
8. Provoked runs per volatile family — digital gain, clip-detect, VBAT, IIR
   and ANC windows are all still unexercised. This is now the largest
   unmeasured assumption under the cache.
9. ~~Minimal ASoC component~~ — done, `asoc-component-rc1`/r145, zero DAIs,
   see `wcd9320-asoc-component.md`
10. ~~RX DAI and IFD port programming~~ — done, `rx-dai-rc1`/r146, one RX DAI
    and the IFD port path proven reversible, see `wcd9320-rx-dai-mapping.md`.
    The IFD now has its **own** regmap config; see the trap below.
11. ~~Minimal card, so ASoC invokes the real callback~~ — done, r148,
    `asoc-card-rc1` + `lumia-card-rc2`. ASoC entered the production
    `hw_params()` and produced a delta byte-identical to the manual path.
    See `wcd9320-asoc-callback.md`.
11. ~~Machine driver~~ — done, r155, `q6-card-rc1`; the QDSP6 card
    registers from DT with a real FE/BE split
12. External MCLK / AFE clock work
13. First 48 kHz playback route — the **control plane** half is proven (r155);
    what remains is the data plane: `slim_stream_*` allocation, then ASM RUN

The pmaports recipe is now mirrored at pkgrel 144 under `pmaports/`, checksums
rebuilt positionally against the repo's own files, so the build no longer
exists on one machine only.

## Standing constraints

- Public repo: **generic port only, no private-project branding or content.** Ordinary
  upstream-style kernel work only.
- Never redistribute Nokia/Microsoft firmware blobs or ACPI dumps — extraction
  instructions and hashes only.
- No downstream GPL source checked in; `wcd9320-regmap-derive.py` fetches its
  own headers.
- Evidence discipline: do not tag on evidence that needs explaining, and
  correct published docs when a hypothesis is disproven. Several docs here
  carry correction headers for that reason.
