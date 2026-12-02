# analog2uvc

Turn analog FPV video into a digital USB signal with the **lowest latency possible**, using an off‑the‑shelf **MS2107** capture board. IF THE VIDEO IS BLACK AND WHITE, RECONNECT THE MODULE WITH THE DRONE ON (will fix it in a future).

> [!WARNING]
> **Ongoing project.** The firmware has known issues syncing the video when the drone loses signal: when RSSI drops too low, the video can go **black instead of showing the usual analog noise**. It is mostly fixed right now, but not 100 %. Keep this in mind before you build it.

|  |  |
|---|---|
| **In** | CVBS / AV analog video (FPV receiver, diversity module…) |
| **Out** | UVC video over USB 2.0 (headset, phone, PC…) |
| **Brain** | Macrosilicon **MS2107** (video + audio ADC → USB) |
| **Latency** | As low as the analog → USB path allows |

<a href="https://paypal.me/davexpert"><img src="https://img.shields.io/badge/Donate-PayPal-00457C?logo=paypal&logoColor=white" alt="Donate with PayPal" height="50"></a>

---

## 🛒 What you need

| # | Item | Details |
|---|---|---|
| 1 | **MS2107 capture board** | Ready‑made PCB, no soldering or tricky mounting. Get it here: [CVBS To USB Capture AV CVBS (MS2107)](https://a.aliexpress.com/_EyIIVRu). I bought the USB‑C version, but any version works — the 3D‑printed case fits both. If the link is dead, search for another store selling the same board. |
| 2 | **1×9 header pin** (or 3 jumper wires) | To connect the external FPV diversity module. |
| 3 | **Short cable / adapter** | To connect the board to your headset or device. A long cable is uncomfortable and can add latency — use the shortest one you can find, e.g. [90° USB‑C to USB‑C](https://es.aliexpress.com/item/1005005371248824.html). |
| 4 | **3D‑printed parts** | Case + cover. Mount it wherever you like. |
| 5 | *(Optional)* **Slim heatsink** | The MS2107 gets quite hot after a while. A small heatsink inside the case helps — you can even cut one from a soda can. |

<table>
<tr>
<td width="50%"><img alt="MS2107 CVBS to USB capture board" src="https://github.com/user-attachments/assets/8f516727-706e-4e30-8fd9-63946cf6eb88" /></td>
<td width="50%"><img alt="1x9 header pin" src="https://github.com/user-attachments/assets/172e548e-2cd6-418b-a0a5-44525884551b" /></td>
</tr>
</table>

**3D‑printed parts:**

<table>
<tr>
<td width="50%"><img alt="3D printed case" src="https://github.com/user-attachments/assets/9bf81b8c-2381-4ab6-91f4-aa2ce290463d" /></td>
<td width="50%"><img alt="3D printed cover" src="https://github.com/user-attachments/assets/2df8a715-bc8c-45fe-85ee-603cdee358c3" /></td>
</tr>
</table>

> [!TIP]
> **Using a Quest headset?** You can try a USB‑C splitter to separate data and charging when you use an external battery or strap — something like [USB‑C to USB‑A (data) + USB‑C (power)](https://a.aliexpress.com/_ExuUcmE). I haven't tested it myself, so buy at your own risk. With that splitter, get the **USB‑A (normal USB)** MS2107 board.

---

## 🔧 Build it

### 1. Solder the header pins

Pass the module cables through the header pin hole in the printed case and solder them as shown below. The pinout on diversity modules is usually universal, but **check that yours matches**. If the module sits too high once connected, bend the header pins. Red is 5 volts, Black is ground and yellow is video, you can also connect white which is audio, but personally, I removed it.

<img width="1920" height="2560" alt="Soldering the header pins" src="https://github.com/user-attachments/assets/0c8ef276-e291-4554-865d-937080fd9958" />

### 2. Assemble the case

Connect the MS2107 board to the cables, slide it into the case, plug in the diversity module and close the cover.

<table>
<tr>
<td width="50%"><img alt="Board inside the case" src="https://github.com/user-attachments/assets/b74cbf97-b2eb-4306-b807-6b2e3bdf2ef5" /></td>
<td width="50%"><img alt="Module and cover mounted" src="https://github.com/user-attachments/assets/e242f135-65d9-48fd-b973-7e14e1146cd0" /></td>
</tr>
</table>

---

## ⚡ Flash the firmware (the easy way)

The ready‑to‑flash image is already in this folder: **`MS2107_desync_fix_v1.bin`**. You don't need to compile anything.

1. **Install Python 3.9 or newer** from <https://www.python.org/downloads/> and tick **“Add Python to PATH”**.
2. **Connect the MS2107** to your PC with a **data** USB cable.
3. **Double‑click `flash.bat`.**
   The first run creates a `.venv` folder and installs `hidapi` automatically (internet needed once).
4. In the window, click **“Choose .bin...”** and pick **`MS2107_desync_fix_v1.bin`** from this folder.
5. Check the detected device info, then click **“Flash firmware”**.
6. **Wait ~20–30 seconds.** Do **not** unplug the device or close the app while it writes.
7. When it says the firmware was installed and verified, **unplug and replug** the MS2107 to load it.

> [!IMPORTANT]
> A backup of your original EEPROM is saved automatically to `backups/eeprom_backup_<date>.bin`. **Keep that file** — it's your way back to the previous firmware.

That's it. The app is in English; these are the buttons you'll use:

| Button | Meaning |
|---|---|
| **Rescan** | Scan for the device again |
| **Choose .bin...** | Choose the `.bin` image |
| **Flash firmware** | Flash the firmware |
| **Close** | Close the app |

> Also works by **dragging** `MS2107_desync_fix_v1.bin` onto `flash.bat`, but that opens the console mode and asks for confirmation in the terminal.

---

## 🎮 Use it

Connect the MS2107 to a UVC app on your device. I usually pick **800 × 600 @ 60 fps in MJPEG**.

On **Meta Quest**, install **HDMILink** from the Meta Store and use it as your main UVC app.

<img width="2560" height="1920" alt="UVC app preview" src="https://github.com/user-attachments/assets/b7b50034-de03-45c7-b410-39ebb6988fee" />

**Enjoy!** 🎉

---

# MS2107 Firmware Installer

Standalone tool to install firmware on a Macrosilicon **MS2107** chip (CVBS/S‑Video → USB capture) **over USB itself**, with no external programmer.

The idea is simple:

1. Connect the device.
2. Pick the `.bin` image.
3. Press **Flash firmware**.

Before writing anything, the tool checks that the image really is for an MS2107 and that the connected device is an MS2107. Then it saves a backup of the EEPROM and verifies the write by reading the chip back.

---

## Quick start (Windows)

1. Install **Python 3.9+** from <https://www.python.org/downloads/>. Tick **“Add Python to PATH”**.
2. Double‑click **`flash.bat`**. The first run creates a `.venv` environment and installs `hidapi` automatically.
3. Connect the MS2107 over USB.
4. Click **“Choose .bin...”** and select the firmware image (`MS2107_desync_fix_v1.bin`).
5. Review the info shown and click **“Flash firmware”**.
6. Wait for it to finish (~20–30 seconds) and **do not unplug** the device while it writes.
7. When done, unplug and replug the device.

You can also drag a `.bin` file onto `flash.bat`, but that uses console mode and asks for confirmation from the keyboard.

## Command line

```bash
# Only validate the image, no device needed
python flash_ms2107.py --check firmware.bin

# List connected Macrosilicon devices
python flash_ms2107.py --list

# Flash (asks for confirmation)
python flash_ms2107.py firmware.bin

# No confirmation (for scripts)
python flash_ms2107.py -y firmware.bin
```

On Linux/macOS use `bash flash.sh` instead of `flash.bat` (it needs permission to access USB/HID; on Linux you usually need a udev rule or to run with the right permissions).

## Using it from Python

If you want to integrate it into another script, `flash()` does everything:

```python
from flash_ms2107 import flash

backup = flash("firmware.bin")   # validate, detect and flash
print("Backup:", backup)
```

You can also validate step by step:

```python
from flash_ms2107 import load_image, detect_ms2107, flash_firmware

image = load_image("firmware.bin")   # raises ImageValidationError if invalid
device = detect_ms2107()             # raises DeviceNotFoundError if no MS2107
flash_firmware(device, image)
```

## What the image is checked for

Before opening the device, `flash_ms2107.py` validates the file:

- It exists, is not empty and does not exceed the 2 KB EEPROM.
- **Magic** `0x0816` (or `0x3264`), the one the MS2107 ROM loads.
  Images for MS2109, MS9123 or MS2109 D7 are rejected with a clear message.
- **Code length** is coherent and the checksums fit inside the image.
- The code area is not empty.
- Header and code **checksums** (MS2107 variant).
- The USB configuration bytes `0x0B–0x0F` are not all `0xFF` (the ROM needs them to enumerate correctly).

If anything fails, the tool stops and **writes nothing**.

## What the device is checked for

- Exactly one MS2107 is connected.
- The chip ID read from XDATA `0xF800` is `0xFF` (MS2107).
- If another Macrosilicon chip is present, it stops and says so.
- If the device doesn't show up, it reports an error with suggestions.

## Safety while flashing

Before writing:

- Saves the current EEPROM to `backups/eeprom_backup_<date>.bin`.
  **Keep that file**: it's the way back to the previous firmware.
- Writes the 2 KB EEPROM.
- Verifies by reading the whole content back.
- If verification fails, it tries to restore the backup automatically and reports the result.

Writing is byte by byte and takes about 20–30 seconds. Do not unplug the device or close the program during the process.

## If the MS2107 is not detected

Check:

- The USB cable supports data (not charge only).
- The device shows up in Device Manager.
- No other program is using it.
- There is no more than one MS2107 connected.

You can run `python flash_ms2107.py --list` to see the detected Macrosilicon devices.

If the device uses a custom VID:PID that isn't in the known list, pass it manually:

```bash
python flash_ms2107.py --vid 0x1234 --pid 0x5678 firmware.bin
```

## If the device stops enumerating

This installer needs the MS2107 to enumerate over USB. If a bad firmware leaves it unable to enumerate, the EEPROM has to be rewritten with an external I2C programmer (for example an ESP32, Bus Pirate or CH341):

- **24C16** EEPROM (2 KB), addresses `0x50–0x57`.
- EEPROM supply at about **2.5 V**, with the MS2107 USB disconnected.
- Restore the file from `backups/` or a valid MS2107 image.

The main analog2uvc README has detailed recovery instructions for ESP32 and other programmers.

## Where the firmware image comes from

This installer's code doesn't include firmware, but the ready‑to‑flash image ships in this folder:

- **`MS2107_desync_fix_v1.bin`** ← the one you should flash.

Or build it yourself:

```bash
cd ../ms2107/eeprom
make
python build_eeprom.py eeprom_fw.bin eeprom_image.bin
```

Make sure you use `eeprom_image.bin` (the full image with header and checksums), not `eeprom_fw.bin` (code only).

## Files in this folder

| File | Description |
|---|---|
| `MS2107_desync_fix_v1.bin` | **Ready‑to‑flash firmware image** — use this one. |
| `flash_ms2107.py` | Complete tool: validation, detection, backup, writing, verification and GUI. |
| `flash.bat` | Windows launcher with automatic dependency install. |
| `flash.sh` | Linux/macOS launcher. |
| `requirements.txt` | `hidapi` dependency. |
| `backups/` | Created when flashing; contains copies of the original EEPROM. |

## Notes

- It only writes to **MS2107**. It will not try to flash MS2109, MS9123 or MS2109 D7.
- It does not “fix” checksums automatically: if an image is corrupt, regenerate it instead of forcing the write.
- Firmware is loaded at boot, so unplug and replug the device after flashing.
