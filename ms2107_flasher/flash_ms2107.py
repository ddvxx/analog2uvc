#!/usr/bin/env python3
"""
Firmware installer for the Macrosilicon MS2107.

Easy mode (Windows): double-click flash.bat, pick the .bin file and press
"Flash firmware".

Command line:
    python flash_ms2107.py --check firmware.bin
    python flash_ms2107.py firmware.bin
    python flash_ms2107.py --list
    python flash_ms2107.py --vid 0x534D --pid 0x0021 firmware.bin

Before touching the device the whole image is validated (magic, size, code
length, checksums and USB configuration bytes). Then it checks that the
connected device is an MS2107, saves a backup of its EEPROM, writes the image
and verifies it by reading it back. If verification fails it automatically
tries to restore the backup.
"""

from __future__ import annotations

import argparse
import os
import queue
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

try:
    import hid
except ImportError:  # --check is allowed without the dependency installed
    hid = None


APP_NAME = "MS2107 Firmware Flasher"
APP_VERSION = "1.0.0"

EEPROM_SIZE = 2048
CODE_OFFSET = 0x30
MS2107_MAGICS = {0x0816, 0x3264}

# magic -> chip family (to explain why an image is not valid)
MAGIC_NAMES = {
    0xA55A: "MS2109/MS9123",
    0x9669: "MS2109/MS9123",
    0x5AA5: "MS2109 D7",
}

# Known VID:PIDs. MS2107 boards use 0x0002:0xAFA1 from the factory and
# 0x534D:0x0021 with this project's firmware.
KNOWN_USB_IDS = {
    (0x534D, 0x2109): "MS2109",
    (0x345F, 0x2109): "MS2109",
    (0x534D, 0x6021): "MS9123",
    (0x534D, 0x0021): "MS2107",
    (0x0002, 0xAFA1): "MS2107",
}
MS2107_USB_IDS = {k for k, v in KNOWN_USB_IDS.items() if v == "MS2107"}

CHIP_ID_MS2107 = 0xFF
CHIP_NAMES = {
    0xFF: "MS2107",
    0xA7: "MS2109",
    0xD7: "MS2109 (ROM D7)",
    0x00: "MS9123",
}

ProgressCb = Callable[[int, int], None]
LogCb = Callable[[str], None]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class FlasherError(Exception):
    """Handled error shown to the user without a traceback."""


class ImageValidationError(FlasherError):
    """The image is not a valid MS2107 image."""


class DeviceError(FlasherError):
    """Could not talk to the HID device."""


class DeviceNotFoundError(FlasherError):
    """No MS2107 is connected."""


class DeviceMismatchError(FlasherError):
    """A device is connected, but it is not an MS2107."""


class FlashError(FlasherError):
    """Failure while writing or verifying."""


# ---------------------------------------------------------------------------
# Image validation
# ---------------------------------------------------------------------------

@dataclass
class ImageInfo:
    path: Path
    raw_size: int
    data: bytes              # always 2048 bytes (padded with 0xFF)
    magic: int
    code_length: int
    checksum_offset: int
    header_sum: int
    code_sum: int
    stored_header_sum: int
    stored_code_sum: int
    vid: int
    pid: int
    product: Optional[str]

    @property
    def vidpid(self) -> str:
        return f"0x{self.vid:04X}:0x{self.pid:04X}"


def _decode_usb_string(data: bytes, offset: int) -> Optional[str]:
    length = data[offset]
    if length < 2 or length > 16:
        return None
    raw = data[offset + 1:offset + length]
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return None
    if not all(32 <= ord(c) < 127 for c in text):
        return None
    return text


def load_image(path: str | os.PathLike[str]) -> ImageInfo:
    """Read and validate an MS2107 EEPROM image. Raises ImageValidationError."""
    p = Path(path)
    if not p.is_file():
        raise ImageValidationError(f"File not found: {p}")

    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise ImageValidationError(
            f"Could not read file {p}: {exc}") from exc
    if not raw:
        raise ImageValidationError("The file is empty.")
    if len(raw) < 0x34:
        raise ImageValidationError(
            f"The file is too small ({len(raw)} bytes) to be an "
            "MS2107 EEPROM image.")
    if len(raw) > EEPROM_SIZE:
        raise ImageValidationError(
            f"The file is {len(raw)} bytes, but the MS2107 EEPROM is "
            f"{EEPROM_SIZE} bytes (2 KB).")

    magic = (raw[0] << 8) | raw[1]
    if magic not in MS2107_MAGICS:
        if magic in MAGIC_NAMES:
            raise ImageValidationError(
                f"This image is for {MAGIC_NAMES[magic]} "
                f"(magic 0x{magic:04X}), not for an MS2107. Nothing has been written.")
        extra = ""
        if p.name.lower().endswith("_fw.bin"):
            extra = (" If you picked eeprom_fw.bin, use the complete image "
                     "eeprom_image.bin (with header and checksums).")
        raise ImageValidationError(
            f"The file does not look like an MS2107 EEPROM image: magic "
            f"0x{magic:04X}, expected 0x0816.{extra}")

    code_length = (raw[2] << 8) | raw[3]
    if code_length == 0:
        raise ImageValidationError(
            "The header declares 0 code bytes; the image is empty.")

    checksum_offset = CODE_OFFSET + code_length
    if checksum_offset + 4 > EEPROM_SIZE:
        raise ImageValidationError(
            f"The header declares {code_length} code bytes "
            f"(checksums at 0x{checksum_offset:04X}), which do not fit in the "
            f"{EEPROM_SIZE}-byte EEPROM. Invalid image.")
    if checksum_offset + 4 > len(raw):
        raise ImageValidationError(
            f"Incomplete or truncated image: the header declares "
            f"{code_length} code bytes (checksums at "
            f"0x{checksum_offset:04X}), but the file only has "
            f"{len(raw)} bytes. Rebuild or re-download the image.")

    if all(b == 0xFF for b in raw[CODE_OFFSET:checksum_offset]):
        raise ImageValidationError(
            "The image code area is empty (all 0xFF). "
            "This does not look like valid MS2107 firmware.")

    header_sum = (sum(raw[0x02:0x0B]) + sum(raw[0x10:0x30])) & 0xFFFF
    code_sum = sum(raw[CODE_OFFSET:checksum_offset]) & 0xFFFF
    stored_header_sum = (raw[checksum_offset] << 8) | raw[checksum_offset + 1]
    stored_code_sum = (raw[checksum_offset + 2] << 8) | raw[checksum_offset + 3]

    if header_sum != stored_header_sum or code_sum != stored_code_sum:
        raise ImageValidationError(
            "The image checksums do not match:\n"
            f"  Header: computed 0x{header_sum:04X}, "
            f"stored 0x{stored_header_sum:04X}\n"
            f"  Code:   computed 0x{code_sum:04X}, "
            f"stored 0x{stored_code_sum:04X}\n"
            "The image is corrupt or was modified without recalculating the "
            "checksums. Nothing has been written.")

    # The ROM uses these bytes to build the USB descriptors. If they are
    # 0xFF the device may enumerate badly or not at all.
    usb_config = raw[0x0B:0x10]
    if all(b == 0xFF for b in usb_config):
        raise ImageValidationError(
            "The image has the USB configuration bytes (0x0B-0x0F) set to "
            "0xFF. The MS2107 ROM needs them to enumerate over USB; the image "
            "is probably invalid or incomplete. "
            "Nothing has been written.")

    data = raw + b"\xFF" * (EEPROM_SIZE - len(raw))
    return ImageInfo(
        path=p,
        raw_size=len(raw),
        data=data,
        magic=magic,
        code_length=code_length,
        checksum_offset=checksum_offset,
        header_sum=header_sum,
        code_sum=code_sum,
        stored_header_sum=stored_header_sum,
        stored_code_sum=stored_code_sum,
        vid=(raw[4] << 8) | raw[5],
        pid=(raw[6] << 8) | raw[7],
        product=_decode_usb_string(raw, 0x10),
    )


def describe_image(info: ImageInfo) -> str:
    lines = [
        f"File:         {info.path}",
        f"Size:         {info.raw_size} bytes"
        + (" (padded to 2 KB with 0xFF)" if info.raw_size < EEPROM_SIZE else ""),
        f"Magic:        0x{info.magic:04X} (MS2107)",
        f"Code:         {info.code_length} bytes "
        f"(checksums at 0x{info.checksum_offset:04X})",
        f"Checksums:    header 0x{info.header_sum:04X}, "
        f"code 0x{info.code_sum:04X} (OK)",
    ]
    if info.vid == 0xFFFF and info.pid == 0xFFFF:
        lines.append("VID:PID:      0xFFFF:0xFFFF (default ROM identity)")
    else:
        lines.append(f"VID:PID:      {info.vidpid}")
    lines.append(f"USB product:  {info.product or '(no custom string)'}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# HID / EEPROM access
# ---------------------------------------------------------------------------

def _require_hid() -> None:
    if hid is None:
        raise DeviceError(
            "The 'hidapi' library is missing. Install it with:\n"
            "  python -m pip install -r requirements.txt")


class MS2107Device:
    """Low-level access to the MS2107 through 9-byte HID reports."""

    def __init__(self, dev, vid=None, pid=None, path=None):
        self._dev = dev
        self.vid = vid
        self.pid = pid
        self.path = path

    def close(self) -> None:
        try:
            self._dev.close()
        except Exception:
            pass

    def _send(self, cmd: int, addr: int, value: int = 0) -> None:
        report = [0x00, cmd, (addr >> 8) & 0xFF, addr & 0xFF,
                  value & 0xFF, 0x00, 0x00, 0x00, 0x00]
        try:
            sent = self._dev.send_feature_report(report)
        except Exception as exc:
            raise DeviceError(f"HID communication error: {exc}") from exc
        if sent is not None and sent < 0:
            raise DeviceError("The device rejected the HID report.")

    def _recv(self) -> bytes:
        try:
            resp = self._dev.get_feature_report(0, 9)
        except Exception as exc:
            raise DeviceError(f"Error reading from the HID device: {exc}") from exc
        if not resp or len(resp) < 5:
            raise DeviceError(
                "The device did not return a valid HID response "
                "(it may have been disconnected).")
        return resp

    def xdata_read(self, addr: int) -> int:
        self._send(0xB5, addr)
        return self._recv()[4]

    def eeprom_read(self, addr: int) -> int:
        self._send(0xE5, addr)
        return self._recv()[4]

    def eeprom_write(self, addr: int, value: int, delay: float = 0.01) -> None:
        self._send(0xE6, addr, value)
        time.sleep(delay)

    def eeprom_read_block(self, addr: int, length: int) -> bytearray:
        return bytearray(self.eeprom_read(addr + i) for i in range(length))

    def chip_id(self) -> int:
        return self.xdata_read(0xF800)

    def chip_version(self) -> str:
        return ".".join(f"{self.xdata_read(0xF800 + i):02X}" for i in range(3))

    def strings(self) -> tuple[str, str]:
        def _get(fn):
            try:
                return fn() or ""
            except Exception:
                return ""
        return (_get(self._dev.get_manufacturer_string),
                _get(self._dev.get_product_string))


def chip_name(chip_id: int) -> str:
    return CHIP_NAMES.get(chip_id, f"unknown (0x{chip_id:02X})")


def _open_ms(vid=None, pid=None, path=None) -> MS2107Device:
    _require_hid()
    dev = hid.device()
    try:
        if path is not None:
            p = os.fsencode(path) if isinstance(path, str) else path
            dev.open_path(p)
        else:
            dev.open(vid, pid)
    except Exception as exc:
        try:
            dev.close()
        except Exception:
            pass
        raise DeviceError(
            "Could not open the HID device. Check that it is connected and "
            f"not in use by another program. ({exc})") from exc
    if path is not None:
        path = os.fsencode(path) if isinstance(path, str) else path
    return MS2107Device(dev, vid=vid, pid=pid, path=path)


@dataclass
class DeviceInfo:
    vid: int
    pid: int
    path: Optional[bytes]
    chip: int
    rom: str
    manufacturer: str
    product: str

    @property
    def vidpid(self) -> str:
        return f"{self.vid:04X}:{self.pid:04X}"

    @property
    def chip_label(self) -> str:
        return chip_name(self.chip)

    @property
    def label(self) -> str:
        maker = self.manufacturer.strip()
        prod = self.product.strip()
        text = " / ".join(x for x in (maker, prod) if x)
        return f"MS2107  VID:PID {self.vidpid}  ROM {self.rom}" + (
            f"  ({text})" if text else "")


def _info_from_device(d: MS2107Device) -> DeviceInfo:
    chip = d.chip_id()
    rom = d.chip_version()
    manufacturer, product = d.strings()
    return DeviceInfo(
        vid=d.vid if d.vid is not None else 0,
        pid=d.pid if d.pid is not None else 0,
        path=d.path,
        chip=chip,
        rom=rom,
        manufacturer=manufacturer,
        product=product,
    )


def _is_candidate(entry: dict) -> bool:
    key = (entry.get("vendor_id"), entry.get("product_id"))
    if key in KNOWN_USB_IDS:
        return True
    text = " ".join(str(entry.get(k) or "") for k in
                    ("manufacturer_string", "product_string")).lower()
    return any(token in text for token in
               ("macrosilicon", "ms2107", "afn_cap"))


def _candidate_groups() -> dict[tuple[int, int], list[bytes]]:
    _require_hid()
    groups: dict[tuple[int, int], list[bytes]] = {}
    try:
        entries = hid.enumerate()
    except Exception as exc:
        raise DeviceError(f"Could not enumerate USB/HID devices: {exc}") from exc
    for entry in entries:
        if not _is_candidate(entry):
            continue
        key = (entry.get("vendor_id"), entry.get("product_id"))
        path = entry.get("path")
        if key[0] is None or key[1] is None or path is None:
            continue
        paths = groups.setdefault(key, [])
        if path not in paths:
            paths.append(path)
    return groups


def _probe_open(**kwargs) -> Optional[DeviceInfo]:
    """Open, read the identification and close. Returns None if no response."""
    try:
        d = _open_ms(**kwargs)
    except Exception:
        return None
    try:
        return _info_from_device(d)
    except Exception:
        return None
    finally:
        d.close()


def scan_devices() -> list[DeviceInfo]:
    """Return the known Macrosilicon devices, with their chip ID."""
    found: list[DeviceInfo] = []
    for (vid, pid), paths in _candidate_groups().items():
        winner: Optional[DeviceInfo] = None
        wrong: Optional[DeviceInfo] = None

        def consider(info: Optional[DeviceInfo]) -> bool:
            nonlocal winner, wrong
            if info is None:
                return False
            if info.chip == CHIP_ID_MS2107:
                winner = info
                return True
            if wrong is None:
                wrong = info
            return False

        for path in paths:
            if consider(_probe_open(vid=vid, pid=pid, path=path)):
                break

        # Some backends do not handle open_path() well; also try opening by
        # VID:PID, the same way tools/ms_hid.py does.
        if winner is None and wrong is None:
            consider(_probe_open(vid=vid, pid=pid))

        if winner is not None:
            found.append(winner)
        elif wrong is not None:
            found.append(wrong)
    return found


def detect_ms2107(vid=None, pid=None, path=None) -> DeviceInfo:
    """Find exactly one MS2107 or raise an explanatory error."""
    if path is not None:
        d = _open_ms(path=path)
        try:
            info = _info_from_device(d)
        finally:
            d.close()
        if info.chip != CHIP_ID_MS2107:
            raise DeviceMismatchError(
                f"The device at that path is not an MS2107 "
                f"(chip ID 0x{info.chip:02X}, {info.chip_label}). "
                "This installer only writes to MS2107.")
        return info

    if vid is not None or pid is not None:
        if vid is None or pid is None:
            raise DeviceError("You must pass --vid and --pid together.")
        d = _open_ms(vid=vid, pid=pid)
        try:
            info = _info_from_device(d)
        finally:
            d.close()
        if info.chip != CHIP_ID_MS2107:
            raise DeviceMismatchError(
                f"The device {info.vidpid} is not an MS2107 "
                f"(chip ID 0x{info.chip:02X}, {info.chip_label}).")
        return info

    devices = scan_devices()
    ms2107 = [d for d in devices if d.chip == CHIP_ID_MS2107]
    if not ms2107:
        if devices:
            other = devices[0]
            if (other.vid, other.pid) in MS2107_USB_IDS:
                raise DeviceMismatchError(
                    f"The device {other.vidpid} uses an MS2107 VID:PID "
                    f"but replied with chip ID 0x{other.chip:02X} "
                    f"({other.chip_label}). Check the cable/connection or "
                    "whether the current firmware is damaged.")
            raise DeviceMismatchError(
                f"Detected {other.chip_label} ({other.vidpid}), but no "
                "MS2107. This installer only writes to MS2107.")
        raise DeviceNotFoundError(
            "No MS2107 detected.\n"
            "Check that the device is connected, that the cable supports "
            "data and that no other program is using it.\n"
            "If it uses a custom VID:PID, pass it with --vid and --pid "
            "(see 'python flash_ms2107.py --list').")

    if len(ms2107) > 1:
        ids = ", ".join(d.vidpid for d in ms2107)
        raise DeviceNotFoundError(
            f"There are {len(ms2107)} MS2107 devices connected ({ids}). "
            "Leave only one connected and try again.")
    return ms2107[0]


# ---------------------------------------------------------------------------
# Writing and verification
# ---------------------------------------------------------------------------

def _backup_directory(backup_dir: Optional[str]) -> Path:
    if backup_dir:
        return Path(backup_dir)
    return Path(__file__).resolve().parent / "backups"


def _save_backup(data: bytes, backup_dir: Optional[str]) -> Path:
    directory = _backup_directory(backup_dir)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = directory / f"eeprom_backup_{stamp}.bin"
    suffix = 1
    while path.exists():
        path = directory / f"eeprom_backup_{stamp}_{suffix}.bin"
        suffix += 1
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as exc:
        raise FlashError(
            f"Could not save the backup to {directory}: {exc}. "
            "Nothing has been written to the device.") from exc
    return path


def flash_firmware(device_info: DeviceInfo,
                   image_info: ImageInfo,
                   backup_dir: Optional[str] = None,
                   progress: Optional[ProgressCb] = None,
                   log: Optional[LogCb] = None) -> Path:
    """Write image_info to the MS2107. Returns the backup path.

    Re-checks the chip before writing, saves the current EEPROM, writes the
    2 KB and verifies the readback. If verification fails it tries to restore
    the backup automatically.
    """
    _require_hid()

    def _log(msg: str) -> None:
        if log:
            log(msg)

    d = _open_ms(vid=device_info.vid, pid=device_info.pid,
                 path=device_info.path)
    try:
        chip = d.chip_id()
        if chip != CHIP_ID_MS2107:
            raise DeviceMismatchError(
                f"The connected device no longer responds as an MS2107 "
                f"(chip ID 0x{chip:02X}, {chip_name(chip)}). Nothing has been written.")

        _log("Saving a backup of the current EEPROM...")
        backup = d.eeprom_read_block(0, EEPROM_SIZE)
        backup_path = _save_backup(bytes(backup), backup_dir)
        _log(f"Backup saved to: {backup_path}")

        _log("Writing firmware. Do not disconnect the device...")
        total = EEPROM_SIZE
        for i, value in enumerate(image_info.data):
            d.eeprom_write(i, value)
            if progress and (i % 64 == 63 or i == total - 1):
                progress(i + 1, total)

        _log("Verifying the write...")
        readback = d.eeprom_read_block(0, EEPROM_SIZE)
        bad = [i for i in range(total) if readback[i] != image_info.data[i]]
        if not bad:
            return backup_path

        _log("Verification failed. Restoring the backup...")
        restore_problem = None
        try:
            for i, value in enumerate(backup):
                d.eeprom_write(i, value)
            restored = d.eeprom_read_block(0, EEPROM_SIZE)
            if restored != backup:
                restore_problem = "the verification readback does not match"
        except Exception as exc:
            restore_problem = str(exc)

        first = bad[0]
        if restore_problem:
            raise FlashError(
                f"Verification failed on {len(bad)} bytes (the first at "
                f"0x{first:03X}) and the EEPROM could not be restored "
                f"({restore_problem}). Keep the file {backup_path}: "
                "you will have to recover the chip with an I2C programmer.")
        raise FlashError(
            f"Verification failed on {len(bad)} bytes (the first at "
            f"0x{first:03X}). The original EEPROM has been restored; the "
            "device should keep working. The new firmware was not installed.")
    finally:
        d.close()


def flash(image: str | os.PathLike[str],
          vid=None, pid=None, path=None,
          backup_dir: Optional[str] = None,
          progress: Optional[ProgressCb] = None,
          log: Optional[LogCb] = None) -> Path:
    """Validate the image, find the MS2107 and install it.

    This is the most direct way to use the tool from Python:
        from flash_ms2107 import flash
        backup = flash("firmware.bin")

    Returns the path of the backup of the previous EEPROM.
    """
    image_info = load_image(image)
    device = detect_ms2107(vid, pid, path)
    return flash_firmware(device, image_info, backup_dir=backup_dir,
                          progress=progress, log=log)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _auto_int(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid number: {value}") from exc


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="flash_ms2107.py",
        description="Firmware installer for the Macrosilicon MS2107.")
    ap.add_argument("image", nargs="?",
                    help=".bin EEPROM image to install")
    ap.add_argument("--check", action="store_true",
                    help="only validate the image, without touching the device")
    ap.add_argument("--list", action="store_true",
                    help="list the connected Macrosilicon devices")
    ap.add_argument("--gui", action="store_true",
                    help="open the graphical interface (default when no image)")
    ap.add_argument("--vid", type=_auto_int,
                    help="custom VID, e.g. 0x534D")
    ap.add_argument("--pid", type=_auto_int,
                    help="custom PID, e.g. 0x0021")
    ap.add_argument("--path", help="specific HID path (advanced)")
    ap.add_argument("--backup-dir",
                    help="folder where the EEPROM backup is saved")
    ap.add_argument("-y", "--yes", action="store_true",
                    help="do not ask for confirmation in console mode")
    ap.add_argument("--version", action="version",
                    version=f"{APP_NAME} {APP_VERSION}")
    args = ap.parse_args(argv)
    if (args.vid is None) != (args.pid is None):
        ap.error("--vid and --pid must be passed together")
    if args.check and not args.image:
        ap.error("--check needs an image file")
    return args


def _cli_progress(n: int, total: int) -> None:
    pct = n * 100 // total
    print(f"\r  Written {pct:3d}%  ({n}/{total} bytes)", end="", flush=True)


def cli_flash(args: argparse.Namespace) -> int:
    # 1) Validate the image BEFORE opening or touching the device.
    image = load_image(args.image)
    print(describe_image(image))
    print()

    # 2) Detect the MS2107.
    device = detect_ms2107(args.vid, args.pid, args.path)
    print(f"Device:       {device.label}")
    print()

    # 3) Confirm.
    if not args.yes:
        answer = input(
            f"{image.raw_size} bytes will be written to the EEPROM of the "
            f"MS2107 {device.vidpid}.\n"
            "A backup will be saved and the write will be verified. "
            "Do not disconnect the device during the process.\n"
            "Continue? [y/N] ").strip().lower()
        if answer not in ("y", "yes", "s", "si"):
            print("Cancelled. Nothing has been written.")
            return 1

    backup = flash_firmware(
        device, image, backup_dir=args.backup_dir,
        progress=_cli_progress,
        log=lambda msg: print(f"\n{msg}"),
    )
    print()
    print("Firmware installed and verified successfully.")
    print(f"Backup of the previous EEPROM: {backup}")
    print("Unplug and replug the device to load it.")
    return 0


# ---------------------------------------------------------------------------
# GUI (tkinter, no extra dependencies)
# ---------------------------------------------------------------------------

def gui_main(args: argparse.Namespace) -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        print("ERROR: this Python installation does not include tkinter, so "
              "the graphical interface cannot be opened.")
        print("Use console mode: python flash_ms2107.py firmware.bin")
        return 2

    try:
        root = tk.Tk()
    except Exception as exc:
        print(f"ERROR: could not open the graphical interface: {exc}")
        print("Use console mode: python flash_ms2107.py firmware.bin")
        return 2

    win = FlasherGUI(root, args, tk, ttk, filedialog, messagebox)
    root.mainloop()
    return win.exit_code


class FlasherGUI:
    def __init__(self, root, args, tk, ttk, filedialog, messagebox):
        self.root = root
        self.args = args
        self.tk = tk
        self.ttk = ttk
        self.filedialog = filedialog
        self.messagebox = messagebox

        self.events: queue.Queue = queue.Queue()
        self.device: Optional[DeviceInfo] = None
        self.image: Optional[ImageInfo] = None
        self.busy = False
        self.exit_code = 0

        root.title(f"{APP_NAME} {APP_VERSION}")
        root.geometry("780x600")
        root.minsize(700, 540)
        try:
            root.iconname("MS2107")
        except Exception:
            pass

        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.after(100, self._pump)
        root.after(150, self._start_detect)
        if args.image:
            root.after(250, lambda: self._select_file(args.image))

    # -- interface construction -------------------------------------------

    def _build(self):
        tk, ttk = self.tk, self.ttk
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)

        title = ttk.Label(outer, text="MS2107 Firmware Installer",
                          font=("Segoe UI", 16, "bold"))
        title.pack(anchor="w")
        ttk.Label(
            outer,
            text="Connect the device, choose a .bin image and click Flash. "
                 "The image is checked before anything is written.",
            wraplength=730, foreground="#555555",
        ).pack(anchor="w", pady=(2, 12))

        # 1. Device
        dev_frame = ttk.LabelFrame(outer, text=" 1. Device ", padding=10)
        dev_frame.pack(fill="x")
        dev_row = ttk.Frame(dev_frame)
        dev_row.pack(fill="x")
        self.device_label = ttk.Label(dev_row, text="Searching for MS2107...",
                                      wraplength=560)
        self.device_label.pack(side="left", fill="x", expand=True)
        self.detect_button = ttk.Button(dev_row, text="Rescan",
                                        command=self._start_detect)
        self.detect_button.pack(side="right", padx=(10, 0))

        # 2. Image
        file_frame = ttk.LabelFrame(outer, text=" 2. Firmware ", padding=10)
        file_frame.pack(fill="x", pady=(10, 0))
        file_row = ttk.Frame(file_frame)
        file_row.pack(fill="x")
        self.file_var = tk.StringVar()
        self.file_entry = ttk.Entry(file_row, textvariable=self.file_var,
                                    state="readonly")
        self.file_entry.pack(side="left", fill="x", expand=True)
        self.browse_button = ttk.Button(file_row, text="Choose .bin...",
                                        command=self._select_file)
        self.browse_button.pack(side="right", padx=(10, 0))

        self.info_text = tk.Text(file_frame, height=9, wrap="word",
                                 state="disabled", font=("Consolas", 9),
                                 relief="solid", borderwidth=1)
        self.info_text.pack(fill="both", expand=True, pady=(10, 0))
        self.info_text.tag_configure("ok", foreground="#0a6b0a")
        self.info_text.tag_configure("error", foreground="#b00020")
        self.info_text.tag_configure("info", foreground="#333333")

        # 3. Progress
        prog_frame = ttk.LabelFrame(outer, text=" 3. Installation ", padding=10)
        prog_frame.pack(fill="x", pady=(10, 0))
        self.progress = ttk.Progressbar(prog_frame, maximum=100,
                                        mode="determinate")
        self.progress.pack(fill="x")
        self.status_label = ttk.Label(prog_frame, text="Ready.",
                                      foreground="#555555")
        self.status_label.pack(anchor="w", pady=(6, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(14, 0))
        self.flash_button = ttk.Button(buttons, text="Flash firmware",
                                       command=self._flash, state="disabled")
        self.flash_button.pack(side="right")
        self.close_button = ttk.Button(buttons, text="Close",
                                       command=self._on_close)
        self.close_button.pack(side="right", padx=(0, 8))
        ttk.Label(buttons,
                  text="An automatic backup is saved before writing.",
                  foreground="#777777").pack(side="left")

    # -- interface helpers ------------------------------------------------

    def _set_info(self, text: str, tag: str = "info") -> None:
        self.info_text.configure(state="normal")
        self.info_text.delete("1.0", "end")
        self.info_text.insert("1.0", text, tag)
        self.info_text.configure(state="disabled")

    def _append_info(self, text: str, tag: str = "info") -> None:
        self.info_text.configure(state="normal")
        if self.info_text.get("1.0", "end").strip():
            self.info_text.insert("end", "\n")
        self.info_text.insert("end", text, tag)
        self.info_text.see("end")
        self.info_text.configure(state="disabled")

    def _update_buttons(self) -> None:
        ready = (not self.busy and self.device is not None
                 and self.image is not None)
        self.flash_button.configure(state="normal" if ready else "disabled")
        self.detect_button.configure(
            state="disabled" if self.busy else "normal")
        self.browse_button.configure(
            state="disabled" if self.busy else "normal")

    def _on_close(self) -> None:
        if self.busy:
            self.messagebox.showwarning(
                "Installation in progress",
                "Do not close the application while the firmware is being "
                "written.")
            return
        self.root.destroy()

    # -- detection --------------------------------------------------------

    def _start_detect(self) -> None:
        if self.busy:
            return
        self.device = None
        self.device_label.configure(text="Searching for MS2107...",
                                    foreground="#555555")
        self.detect_button.configure(state="disabled")
        self._update_buttons()
        threading.Thread(target=self._detect_worker, daemon=True).start()

    def _detect_worker(self) -> None:
        try:
            info = detect_ms2107(self.args.vid, self.args.pid, self.args.path)
            self.events.put(("device", info))
        except Exception as exc:
            self.events.put(("device_error", str(exc)))

    # -- image selection / validation -------------------------------------

    def _select_file(self, path=None) -> None:
        if self.busy:
            return
        if path is None:
            initial_dir = None
            project_image_dir = (Path(__file__).resolve().parent.parent
                                 / "ms2107" / "eeprom")
            if project_image_dir.is_dir():
                initial_dir = str(project_image_dir)
            path = self.filedialog.askopenfilename(
                title="Choose MS2107 firmware",
                initialdir=initial_dir,
                filetypes=[("MS2107 EEPROM image", "*.bin"),
                           ("All files", "*.*")])
        if not path:
            return
        self.file_var.set(str(path))
        try:
            image = load_image(path)
        except ImageValidationError as exc:
            self.image = None
            self._set_info(f"INVALID IMAGE\n\n{exc}", "error")
            self.status_label.configure(text="The image is not valid.",
                                        foreground="#b00020")
            self._update_buttons()
            self.messagebox.showerror("Invalid image", str(exc))
            return
        self.image = image
        self._set_info(describe_image(image) + "\n\nImage valid and ready "
                       "to flash.", "ok")
        self.status_label.configure(text="Image validated. Ready.",
                                    foreground="#0a6b0a")
        self._update_buttons()

    # -- flashing ---------------------------------------------------------

    def _flash(self) -> None:
        if self.busy or self.device is None or self.image is None:
            return
        self._update_buttons()
        ok = self.messagebox.askyesno(
            "Confirm installation",
            "The firmware will be written to the MS2107 "
            f"{self.device.vidpid}.\n\n"
            f"File: {self.image.path.name}\n"
            f"Bytes: {self.image.raw_size}\n\n"
            "An automatic backup of the current EEPROM will be saved.\n"
            "Do not disconnect the device while it is being written.\n\n"
            "Continue?")
        if not ok:
            return

        self.busy = True
        self.progress["value"] = 0
        self.status_label.configure(text="Starting...", foreground="#555555")
        self._update_buttons()
        threading.Thread(target=self._flash_worker,
                         args=(self.device, self.image), daemon=True).start()

    def _flash_worker(self, device: DeviceInfo, image: ImageInfo) -> None:
        try:
            backup = flash_firmware(
                device, image,
                backup_dir=self.args.backup_dir,
                progress=lambda n, t: self.events.put(("progress", n, t)),
                log=lambda msg: self.events.put(("log", msg)),
            )
            self.events.put(("flash_ok", str(backup)))
        except Exception as exc:
            self.events.put(("flash_error", str(exc)))

    # -- pumping events from the worker thread ----------------------------

    def _pump(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "device":
                    self._on_device(event[1])
                elif kind == "device_error":
                    self._on_device_error(event[1])
                elif kind == "progress":
                    _, n, total = event
                    self.progress["value"] = n * 100 / total
                    self.status_label.configure(
                        text=f"Writing... {n * 100 // total}% "
                             f"({n}/{total} bytes)",
                        foreground="#555555")
                elif kind == "log":
                    self._append_info(event[1], "info")
                elif kind == "flash_ok":
                    self._on_flash_ok(event[1])
                elif kind == "flash_error":
                    self._on_flash_error(event[1])
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    def _on_device(self, info: DeviceInfo) -> None:
        self.device = info
        self.device_label.configure(
            text=f"MS2107 detected: {info.vidpid}  ROM {info.rom}",
            foreground="#0a6b0a")
        self._append_info(f"Device detected: {info.label}", "ok")
        self.status_label.configure(text="Device ready.",
                                    foreground="#0a6b0a")
        self._update_buttons()

    def _on_device_error(self, message: str) -> None:
        self.device = None
        self.device_label.configure(
            text="MS2107 not detected. " + message.splitlines()[0],
            foreground="#b00020")
        self._append_info(message, "error")
        self.status_label.configure(text="Connect an MS2107 to continue.",
                                    foreground="#b00020")
        self._update_buttons()

    def _on_flash_ok(self, backup: str) -> None:
        self.busy = False
        self.progress["value"] = 100
        self.status_label.configure(
            text="Firmware installed and verified. Unplug and replug "
                 "the device.",
            foreground="#0a6b0a")
        self._append_info(
            f"Firmware installed and verified.\nBackup saved to: {backup}",
            "ok")
        self.device = None
        self.device_label.configure(
            text="Unplug and replug the MS2107 to load the new firmware.",
            foreground="#0a6b0a")
        self._update_buttons()
        self.messagebox.showinfo(
            "Firmware installed",
            "The firmware was written and verified successfully.\n\n"
            f"Backup of the previous EEPROM:\n{backup}\n\n"
            "Unplug and replug the device to load it.")
        self.exit_code = 0

    def _on_flash_error(self, message: str) -> None:
        self.busy = False
        self.progress["value"] = 0
        self.status_label.configure(text="Installation failed.",
                                    foreground="#b00020")
        self._append_info("ERROR: " + message, "error")
        self._update_buttons()
        self.messagebox.showerror("Flashing error", message)
        self.exit_code = 2


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    args = parse_args(argv)

    try:
        if args.list:
            devices = scan_devices()
            if not devices:
                print("No known Macrosilicon devices detected.")
                print("If it uses a custom VID:PID, pass it with "
                      "--vid and --pid.")
                return 1
            for info in devices:
                print(f"{info.vidpid}  {info.chip_label}  ROM {info.rom}  "
                      f"{info.manufacturer} / {info.product}")
            return 0

        if args.check:
            image = load_image(args.image)
            print(describe_image(image))
            print("\nImage valid for MS2107. No device has been touched.")
            return 0

        if args.image is not None and not args.gui:
            return cli_flash(args)

        return gui_main(args)

    except FlasherError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
