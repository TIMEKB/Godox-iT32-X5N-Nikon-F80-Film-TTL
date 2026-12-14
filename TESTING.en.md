[简体中文](TESTING.md) · **English** · [日本語](TESTING.ja.md) · [한국어](TESTING.ko.md)

# iT32 Film TTL · F1.20 validation and limitations

**Prerelease.** Both builds with the glyph fix passed offline replay. The hardware observations below come from the earlier F1.20 Engineering build. Screenshots are firmware renders with sample inputs.

## Changes from stock

| Feature | Stock V1.18 | F1.20 |
| --- | --- | --- |
| Modes | TTL, M, Multi | Retains all three and adds FTTL |
| On camera | Compensation and distance range | X5 N relays F80 cutoff. The screen shows estimated output, gate time and stop reason |
| Off camera | Stock radio control | The first of a matching wireless STOP and a dial-adjustable local limit ends the flash |
| Sync and standby | Stock behavior | Normal sync only in FTTL. Keeping the receiver active draws more power. Check H when returning to other modes |
| Modeling flash | Nikon modeling burst | This entry point is disabled in regular modes too. Multi remains available |

### Full output and the time limit

The F1.18 patch used limits of 1,000 µs on camera and 950 µs off camera. F1.20 keeps the F1.19 timing model. It uses the stock manual 1/1 table and the capacitor reading before each shot. The limit is typically **3,500 µs**, up to **4,272 µs**. The X5 N also waits longer for STOP. Actual gate time includes processing overhead and may run slightly longer. Optical duration requires a separate measurement.

| Early cutoff | Full duration |
| --- | --- |
| ![On camera, 1/1 estimate, 0.1 µs short](assets/en-dock-near-maximum.png) | ![On camera, full duration](assets/en-dock-maximum.png) |
| ![Off camera, wireless STOP](assets/en-rx-radio-stop.png) | ![Off camera, full duration](assets/en-rx-limit.png) |

The top row shows the 1/1 boundary on camera. The lower row shows wireless results. At full duration, **Max duration** takes priority. The raw USB record preserves the stop reason. Radio latency and light placement affect exposure.

### Missing character in the Chinese FTTL OFF message

![Unpaired receiver screen in English](assets/en-rx-pair-x5-n.png)

The 20 px Chinese font now includes 停. Only font data, USB identity and the file checksum changed from the earlier F1.20 test build. Flash control code and the X5 N images are identical. USB identifiers are `4631323005180000` for Photo and `4631323005190100` for Engineering.

## Evidence and known issues

- The [offline report](OFFLINE.json) includes two builds per profile, 104 paired Chinese and English screens, 10 stock screen comparisons, 574 cross-profile cutoff cases, 378 startup combinations and 55 rejected inputs. Historical migration tests use local older samples.
- The earlier Engineering build reported BB19 and six shots, three with 3,528.1 µs gates. On the last shot PA6 was observed 192 µs after X sync. The gate was 110.1 µs. The two clocks start at different events. In wireless use the flash USB connection cannot reconstruct each remote contact waveform.
- **Known issue**　With the F80 powered on and untouched, the X5 N requested a screen wake. No new X sync or flash was recorded for that event. Without the original waveform its cause remains open. A much earlier BB14 RC1 and BB12 pairing fired repeatedly at idle.
- The final files have yet to be installed on hardware. G3 installation, the first battery-only shot after screen sleep, exposure on film in both configurations, battery life and rollback of both units still need testing. Avoid critical shoots.

## Reproduce the build

Use Python 3.12 and LLVM 20.1.8. Point `LLVM_BIN` to that version’s bin directory. Put the stock ZIP at the project root and use an empty output directory. Replay does not access USB.

```sh
python3 -m pip install -r requirements.txt
mkdir verified
python3 -B src/godox_it32_clean_test.py --factory Godox_iT32_V1.18.zip --output verified
python3 fttl.py check verified/iT32_F1.20_Photo.bin --profile photo
python3 fttl.py check verified/iT32_F1.20_Engineering.bin --profile engineering
```

The repository distributes source, patches, documentation and reports. Obtain stock firmware and an installer separately. Generate the BIN locally. [Font license](FONT-LICENSE.txt) · [Home](README.en.md) · [Guide](GUIDE.en.md)
