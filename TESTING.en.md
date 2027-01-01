[简体中文](TESTING.md) · **English** · [日本語](TESTING.ja.md) · [한국어](TESTING.ko.md)

# iT32 / iT32R Film TTL · F1.0 validation and limitations

**Prerelease.** F1.0 replaces the previous F1.20 name on both models. The rectangular iT32 uses stock V1.18 and the round iT32R uses stock V1.02. Testing for both profiles on both models is limited to simulation. The examples below are offline renders of the rectangular iT32 with sample values. Exposure on film remains unverified.

## Changes from stock

| Feature | Stock V1.18 / V1.02 | F1.0 |
| --- | --- | --- |
| Modes | TTL, M, Multi | Retains all three and adds FTTL |
| On camera | Compensation and distance range | X5 N relays F80 cutoff. The screen shows estimated output, gate time and stop reason |
| Off camera | Stock radio control | The first of a matching wireless STOP and a dial-adjustable local limit ends the flash |
| Sync and standby | Stock behavior | Normal sync only in FTTL. Keeping the receiver active draws more power. Check H when returning to other modes |
| Modeling flash | Nikon modeling burst | This entry point is disabled in regular modes too. Multi remains available |

### Full output and the time limit

On the rectangular iT32, the stock manual 1/1 table and the capacitor reading before each shot set the limit. It is typically **3,500 µs**, up to **4,272 µs**. Actual gate time includes processing overhead and may run slightly longer. Optical duration requires a separate measurement.

| Early cutoff | Full duration |
| --- | --- |
| ![On camera, 1/1 estimate, 0.1 µs short](assets/en-dock-near-maximum.png) | ![On camera, full duration](assets/en-dock-maximum.png) |
| ![Off camera, wireless STOP](assets/en-rx-radio-stop.png) | ![Off camera, full duration](assets/en-rx-limit.png) |

The top row shows the 1/1 boundary on camera. The lower row shows wireless results. At full duration, **Max duration** takes priority. The raw USB record preserves the stop reason. Radio latency and light placement affect exposure.

### USB identities · F1.0

| USB | Photo · BB18 | Engineering · BB19 |
| --- | --- | --- |
| iT32 · F100 | `4631303005180000` | `4631303005190100` |
| iT32R · R100 | `5231303001180000` | `5231303001190100` |

Both profiles support the LED shortcut. Engineering also supports screen capture over USB.

## Evidence and known issues

- **F1.0 offline reports** · [Rectangular iT32](OFFLINE.json) · [Round iT32R](OFFLINE-iT32R.json). Check the file and replay results for your model. The USB identifier distinguishes the flash and profile. Confirm the X5 N revision from its own reply.
- **Earlier iT32R hardware test** · F1.20 Film LED2 Engineering with an X5 N reporting BB19. A short SET press opened the LED page from FTTL, the dial adjusted brightness and a second short press turned off the light and returned home. The flash count stayed at zero.
- **Hardware tests pending for F1.0** · Both models need checks of page dismissal and LED retention after a half-press or shot. A half-press needs a fresh X5 N metering signal, which may be absent during ongoing metering. A shot needs a completed flash record. Stock flash blanking remains independent. G3 installation, the first battery-only shot after screen sleep, on-camera and wireless exposure on film, battery life and rollback of both units also remain unverified.
- **Earlier iT32 issue**　With the F80 powered on and untouched, the X5 N requested a screen wake. No new X sync or flash was recorded for that event. Without the original waveform its cause remains open. A much earlier BB14 RC1 and BB12 pairing fired repeatedly at idle.

## Reproduce the build

Use Python 3.12 and LLVM 20.1.8. Point `LLVM_BIN` at that version’s bin directory. Place both stock ZIPs in the project root. The tests require existing empty output directories `square` and `round`. Replay does not access USB.

```sh
python3 -m pip install -r requirements.txt
python3 src/godox_fttl_package_test.py --it32 Godox_iT32_V1.18.zip --it32r Godox_Firmware_iT32R_V1.02.zip
mkdir square round
python3 src/godox_it32_clean_test.py --factory Godox_iT32_V1.18.zip --output square
python3 src/godox_it32r_fttl_test.py --stock Godox_Firmware_iT32R_V1.02.zip --output round
python3 fttl.py check square/iT32_F1.0_Photo.bin --profile photo
python3 fttl.py check square/iT32_F1.0_Engineering.bin --profile engineering
python3 fttl.py check round/iT32R_F1.0_Photo.bin --profile photo
python3 fttl.py check round/iT32R_F1.0_Engineering.bin --profile engineering
```

The repository distributes source, patches, documentation and reports. Obtain stock firmware and an installer separately. Generate the BIN locally. [Font license](FONT-LICENSE.txt) · [Home](README.en.md) · [Guide](GUIDE.en.md)
