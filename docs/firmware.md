# Firmware (not redistributed here)

The WCNSS (Wi-Fi/BT) radio needs firmware that is proprietary to
Nokia/Microsoft and lives in the device's own stock partitions. **It is not
included in this repository** — its redistribution terms are unknown. This
page documents how to extract it yourself and lists hashes so you can verify
what you produced.

WCNSS works since 2026-12-05 (see [trustzone-quirks.md](trustzone-quirks.md)
§4). It needs two things from the phone itself: the firmware below, and the
phone's own NV and MAC addresses (next section).

## The NV (calibration) and MAC addresses: the DPP partition

`wcnss_ctrl` uploads `/lib/firmware/wlan/prima/WCNSS_qcom_wlan_nv.bin`
before `wcn36xx` can start. The Windows image has no such file: Nokia keeps
it in the FAT `DPP` partition with the rest of the factory data.

| DPP file | Size | What it is |
|---|---|---|
| `QCOM/WLAN_CLPC.PROVISION` | 29 816 | the NV, in Prima's `nvEFSTable` format: validity bitmap `0x41c3f`, then `sNvFields` with `wlanNvRevId` 2; carries this phone's closed-loop power calibration |
| `QCOM/WLAN.PROVISION` | 27 | `01 19`, a count (4), then four 6-byte MACs in forward order |
| `QCOM/BT.PROVISION` | 8 | `01 06`, then the 6-byte Bluetooth address |

The NV's own MAC field is zero, so `wcn36xx` would use a random address.
`tools/wcnss-from-dpp.sh` (run on the phone as root) mounts DPP read-only,
checks both files, installs the NV and writes a systemd `.link` file that
gives the `wcn36xx` interface its factory MAC. `--dry-run` only checks.

NetworkManager's postmarketOS defaults (`wifi.cloned-mac-address=stable`,
`wifi.scan-rand-mac-address=yes`) still replace that MAC with a stable
per-network random one while it manages the interface. Set a connection's
`802-11-wireless.cloned-mac-address` to `preserve` to keep the factory MAC.

Bluetooth needs no firmware file and no address from DPP: lk1st fills the
`local-bd-address` property with a stable address of its own, and
`btqcomsmd` uses it. `BT.PROVISION` holds the factory address if it is ever
wanted (`btmgmt public-addr`).

These are per-device (calibration, MAC addresses): never commit them, never
use another phone's, and never redistribute them.

## The firmware: `qcwcnss8974.mbn`

The stock Windows Phone firmware carries the WCNSS image as
`qcwcnss8974.mbn` (a Qualcomm MBN / signed ELF). Mainline's `qcom-wcnss-pil`
loader expects it split into an MDT header plus `.bNN` segment files. The
split is a mechanical operation on the MBN's ELF program headers — the
standard `pil-squasher`/`mdt` tooling (or a short script over the ELF
phdrs) produces `wcnss.mdt` + `wcnss.b00`..`wcnss.b09`, which go in
`/lib/firmware/` on the device.

Source of the MBN on a live device: `Windows/system32/qcwcnss8974.mbn` in
the `MainOS` partition (mount it read-only). It is SSD-encrypted (the hash
segment `b01` ends in SSD metadata); TrustZone decrypts it during PAS, so it
is used as is. Extract it from your own device; do not obtain it from third
parties.

## Verification hashes (SHA-256)

These are the exact files that were loaded on the reference RM-940 (AT&T).
Yours should match if you extracted from equivalent stock firmware; a
mismatch is expected across different firmware revisions and is not
necessarily wrong.

```
7d4deb9b92d3ad0c19c62d3cd5191fb1d4cf59e56ce8b2d6c342c38756641258  wcnss.mdt
4bcca67fdf7bbfe49ce5163d451f6964f3a99b7f6a44106c8ebf70fe76f7017e  wcnss.b00
e61119b56afcc4df43a5d169a47d82656bb00903bbe34998fc677c6423b7e7dc  wcnss.b01
7a7641b469521ca4d3bac4e1974cd0fe543ea3053555beaa41bf84f391177ae5  wcnss.b02
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  wcnss.b03  (empty segment)
ff72250b797e43fab6da8c9f50a36df8cc279fd243d5b4290706fc45f751094a  wcnss.b04
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  wcnss.b05  (empty segment)
673ecc8bb04307080dd1b45a2cbf98b8af9d4fe502d2fb0914c748b36a5536b9  wcnss.b06
2fe403ee4aa2bf697576ca860c232d11e167432c03fbed19cf821e8960359325  wcnss.b07
c7b5316c9d8578884876093771a600656b2d802f6dcfb26b6cc899bd03bbd645  wcnss.b08
b2c9a7d8eb544c67cfb0a3f426d41f931e37db14788fa16058049f36794b9af1  wcnss.b09
```

(`.b03` and `.b05` are zero-length ELF segments — the identical hash there
is the SHA-256 of the empty input, which is correct.)
