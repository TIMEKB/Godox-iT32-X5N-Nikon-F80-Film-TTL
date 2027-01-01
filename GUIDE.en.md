[简体中文](GUIDE.md) · **English** · [日本語](GUIDE.ja.md) · [한국어](GUIDE.ko.md)

# Godox iT32 / iT32R Film TTL · F1.0 guide

Use a **rectangular iT32 with stock V1.18** or a **round iT32R with stock V1.02**, paired with an X5 N and a Nikon F80. Both display F1.0. Their firmware files are model-specific. This unofficial prerelease has only been tested in simulation. Read the [known issues](TESTING.en.md) first.

## Choose a build

| Build | X5 N | USB readout |
| --- | --- | --- |
| Photo | BB18 | Latest shot, on-camera reference, wireless output limit and X5 N status |
| Engineering | BB19 | Last eight shots, wireless timing, on-camera contact events and screen capture |

Both profiles have the same shooting controls. Changing profiles may update the X5 N. Check its revision separately after restoring the flash to stock.

## Build the firmware

Extract the [F1.0 source and patches](https://github.com/TIMEKB/Godox-iT32-X5N-Nikon-F80-Film-TTL/releases/tag/F1.0). Download the matching stock ZIP or BIN from [Godox](https://www.godox.com/firmware-flash/) and put it in the project root. Use Python 3.12 and choose the example for your flash. `build` reads the stock file and `check` verifies the generated BIN. Both detect the model from the input. You can also specify `--model it32` or `--model it32r`.

**Rectangular iT32 · Photo**

```sh
python3 fttl.py build Godox_iT32_V1.18.zip --profile photo
python3 fttl.py check iT32_F1.0_Photo.bin --profile photo
```

**Round iT32R · Engineering**

```sh
python3 fttl.py build Godox_Firmware_iT32R_V1.02.zip --model it32r --profile engineering
python3 fttl.py check iT32R_F1.0_Engineering.bin --model it32r --profile engineering
```

To switch profiles, change `--profile` in both commands and the filename passed to `check`. The other outputs are `iT32_F1.0_Engineering.bin` and `iT32R_F1.0_Photo.bin`. The builder uses the Python standard library and checks SHA-256 for the stock file, embedded X5 N image and final BIN. Stop if verification fails. Stock firmware and the installer are separate downloads.

## Install and verify

1. Charge the units. With power off, remove the assembly from the camera. Keep the X5 N attached. Point the flash at a blank wall away from people. Hold SET while connecting USB to enter update mode.
2. Check the [stock instructions for your model](https://www.godox.com/firmware-flash/) for the required [Godox G3](https://www.godox.com.cn/firmware-G3/) version. Confirm the model on your generated file. Installation of this patch via G3 remains unverified. Stop if the tool rejects the file. Keep power and USB connected during writing.
3. After writing, unplug USB and hold the power button to start the flash. Let any X5 N update finish. Device information should show **F1.0**. The update file retains the original model label.
4. Observe the first startup without firing. If you see unexpected flashes, notice unusual heat or smell anything unusual, switch off, unplug and stop using the unit. For a read-only check, install PyUSB and libusb, reconnect USB and run the command below.

The two lines below cover iT32 Photo and iT32R Engineering respectively. Run only the matching line and set the installed profile. Include `--it32r` for the round model.

```sh
python3 it32_clean_read.py --profile Photo --verify --fresh --seconds 180
python3 it32_clean_read.py --it32r --profile Engineering --verify --fresh --seconds 180
```

Confirm the X5 N revision from its reply. A progress bar alone only shows that an update started.

## Control the modeling LED with SET

| iT32R on camera | Modeling LED |
| --- | --- |
| ![Film display](assets/round-dock.png) | ![Modeling light and flash blanking](assets/round-led.png) |

These shortcuts work on both models from the on-camera and RX home screens. The examples are offline renders from the iT32R.

1. Briefly press SET on the **FTTL home screen**. The LED turns on at its previous brightness. Turn the dial to adjust levels 1–10. When the battery is low, the shortcut opens the page without turning on the LED.
2. Tap either large button to toggle the modeling light or flash blanking. Orange means on. You can also adjust the brightness slider by touch.
3. Press SET again **on the LED page** to switch off the light and return home. This also works after touching the slider.

**A half-press or shot can return you to the home screen while preserving the LED setting and brightness.** A half-press must produce a new metering signal from the X5 N. Repeated half-presses while metering is active may produce no new signal. Returning after a shot requires a newly completed flash record. A shutter release alone may leave the page open. The stock flash blanking option still governs LED behavior during firing. If the LED is on when you return home, press SET to reopen the controls.

Half-press and shooting behavior still need hardware confirmation. The shooting examples below use the rectangular iT32.

## Shoot

Mount and lock the assembly with both devices off. Power up. Select **Wi-Off**, swipe down and tap the mode tile to cycle through **TTL → M → Multi → FTTL**. Start with the F80 in M, spot metering, 1/60 s and the film ISO. [The F80 sync limit is 1/125 s](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=89). Use test film. An empty camera cannot confirm film exposure.

| On camera | Off camera |
| --- | --- |
| ![Camera stop](assets/en-dock-camera.png) | ![On-camera reference retained](assets/en-rx-locked.png) |
| Set flash compensation on the camera. Take a reference shot. | Leave the X5 N on the camera and detach the flash for RX. Turn the dial to adjust the limit in steps of about 1/3 stop. |
| ![Timer cutoff example](assets/en-dock-limit.png) | ![Wireless output target reached](assets/en-rx-local.png) |

- **Camera stop** means the wired sync line released early or a valid wireless STOP arrived. **Power reached** means the wireless shot reached its lower local target first.
- **Max duration** takes priority when the output estimate is 1/1 and the recorded gate time reaches that shot’s full limit. Other timer cutoffs display **Flash timer cutoff**. These labels cannot establish correct exposure.
- Each on-camera FTTL shot replaces the reference, including a shot that timed out. Wireless shots leave it intact. With no reference, wireless STOP still works. The dial is unavailable and output can run to the full limit.
- Normal shutdown saves the mode and reference. The wireless adjustment resets on power-off or the next on-camera FTTL shot. A factory reset clears the reference.
- For **FTTL OFF**, follow the heading to attach the X5 N, check its firmware or turn off high-speed sync. For **PROFILE ERROR**, choose regular TTL in the swipe-down menu, confirm the X5 N, then select FTTL again.

<details>
<summary>An extra use for the dial on camera</summary>

![Wooden fish counter](assets/en-dock-merit-total.png)

Turn past ten clicks in five seconds. Counting starts on click eleven. Five seconds of inactivity, a touch, a button, X sync or a detected metering wake event closes the counter. It leaves flash output unchanged and resets at power-off.

</details>

## Flash timing

TTL stands for through-the-lens metering. Timing and contact signals vary by system.

![Film TTL and digital i-TTL metering](assets/ttl-timing-en.png)

**Standard film TTL on the F80** measures light during exposure. The X contact triggers the main flash. The camera integrates the light reflected from the film and sends STOP when it has enough. The attached X5 N then releases the sync line. The flash can respond without receiving the lens focal length, aperture or ISO. [Nikon film metering example](https://nij.nikon.com/products/lineup/slr/fm3a/features.html) · [F80 specifications](https://nij.nikon.com/products/lineup/slr/f80df80s/spec.html)

**Nikon digital i-TTL** measures a preflash and calculates the main output in advance. The F80 can also use preflashes for 3D balanced fill with compatible equipment, so a preflash alone cannot identify the system. [Nikon i-TTL](https://onlinemanual.nikonimglib.com/d7500/en/18_flash_photography_02.html) · [F80 manual, pp. 80, 88–89](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=80)

**Going from f/4 to f/8** takes roughly four times as much flash energy if flash dominates and other conditions stay fixed. The F80 can send STOP later. Output does not scale linearly with duration. Radio adds delay, so the flash also enforces a local limit. Reusing an f/4 reference at f/8 can cause underexposure. Refresh the reference after changing aperture, distance or light placement.

[Home](README.en.md) · [Tests and limitations](TESTING.en.md)
