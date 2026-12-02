#!/usr/bin/env python3
"""
Instalador de firmware para Macrosilicon MS2107.

Uso facil (Windows): haz doble clic en flash.bat, elige el archivo .bin y
pulsa "Flashear firmware".

Uso por linea de comandos:
    python flash_ms2107.py --check firmware.bin
    python flash_ms2107.py firmware.bin
    python flash_ms2107.py --list
    python flash_ms2107.py --vid 0x534D --pid 0x0021 firmware.bin

Antes de tocar el dispositivo se valida la imagen completa (magic, tamano,
longitud de codigo, checksums y bytes de configuracion USB). Despues se
comprueba que el dispositivo conectado sea un MS2107, se guarda una copia de
seguridad de su EEPROM, se escribe la imagen y se verifica leyendola de nuevo.
Si la verificacion falla, se intenta restaurar automaticamente el backup.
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
except ImportError:  # se permite --check sin la dependencia instalada
    hid = None


APP_NAME = "MS2107 Firmware Flasher"
APP_VERSION = "1.0.0"

EEPROM_SIZE = 2048
CODE_OFFSET = 0x30
MS2107_MAGICS = {0x0816, 0x3264}

# magic -> familia de chip (para explicar por que una imagen no vale)
MAGIC_NAMES = {
    0xA55A: "MS2109/MS9123",
    0x9669: "MS2109/MS9123",
    0x5AA5: "MS2109 D7",
}

# VID:PID conocidos. Los MS2107 usan 0x0002:0xAFA1 de fabrica y
# 0x534D:0x0021 con el firmware de este proyecto.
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
# Errores
# ---------------------------------------------------------------------------

class FlasherError(Exception):
    """Error controlado que se muestra al usuario sin traza."""


class ImageValidationError(FlasherError):
    """La imagen no es una imagen MS2107 valida."""


class DeviceError(FlasherError):
    """No se pudo hablar con el dispositivo HID."""


class DeviceNotFoundError(FlasherError):
    """No hay ningun MS2107 conectado."""


class DeviceMismatchError(FlasherError):
    """Hay un dispositivo conectado, pero no es un MS2107."""


class FlashError(FlasherError):
    """Fallo durante la escritura o la verificacion."""


# ---------------------------------------------------------------------------
# Validacion de la imagen
# ---------------------------------------------------------------------------

@dataclass
class ImageInfo:
    path: Path
    raw_size: int
    data: bytes              # siempre 2048 bytes (rellenado con 0xFF)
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
    """Lee y valida una imagen EEPROM MS2107. Lanza ImageValidationError."""
    p = Path(path)
    if not p.is_file():
        raise ImageValidationError(f"No existe el archivo: {p}")

    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise ImageValidationError(
            f"No se pudo leer el archivo {p}: {exc}") from exc
    if not raw:
        raise ImageValidationError("El archivo esta vacio.")
    if len(raw) < 0x34:
        raise ImageValidationError(
            f"El archivo es demasiado pequeno ({len(raw)} bytes) para ser una "
            "imagen EEPROM MS2107.")
    if len(raw) > EEPROM_SIZE:
        raise ImageValidationError(
            f"El archivo ocupa {len(raw)} bytes, pero la EEPROM del MS2107 es "
            f"de {EEPROM_SIZE} bytes (2 KB).")

    magic = (raw[0] << 8) | raw[1]
    if magic not in MS2107_MAGICS:
        if magic in MAGIC_NAMES:
            raise ImageValidationError(
                f"Esta imagen es para {MAGIC_NAMES[magic]} "
                f"(magic 0x{magic:04X}), no para un MS2107. No se ha escrito nada.")
        extra = ""
        if p.name.lower().endswith("_fw.bin"):
            extra = (" Si has elegido eeprom_fw.bin, usa la imagen completa "
                     "eeprom_image.bin (con cabecera y checksums).")
        raise ImageValidationError(
            f"El archivo no parece una imagen EEPROM MS2107: magic "
            f"0x{magic:04X}, se esperaba 0x0816.{extra}")

    code_length = (raw[2] << 8) | raw[3]
    if code_length == 0:
        raise ImageValidationError(
            "La cabecera declara 0 bytes de codigo; la imagen esta vacia.")

    checksum_offset = CODE_OFFSET + code_length
    if checksum_offset + 4 > EEPROM_SIZE:
        raise ImageValidationError(
            f"La cabecera declara {code_length} bytes de codigo "
            f"(checksums en 0x{checksum_offset:04X}), que no caben en la "
            f"EEPROM de {EEPROM_SIZE} bytes. Imagen no valida.")
    if checksum_offset + 4 > len(raw):
        raise ImageValidationError(
            f"Imagen incompleta o truncada: la cabecera declara "
            f"{code_length} bytes de codigo (checksums en "
            f"0x{checksum_offset:04X}), pero el archivo solo tiene "
            f"{len(raw)} bytes. Vuelve a compilar/descargar la imagen.")

    if all(b == 0xFF for b in raw[CODE_OFFSET:checksum_offset]):
        raise ImageValidationError(
            "La zona de codigo de la imagen esta vacia (todo 0xFF). "
            "No parece un firmware MS2107 valido.")

    header_sum = (sum(raw[0x02:0x0B]) + sum(raw[0x10:0x30])) & 0xFFFF
    code_sum = sum(raw[CODE_OFFSET:checksum_offset]) & 0xFFFF
    stored_header_sum = (raw[checksum_offset] << 8) | raw[checksum_offset + 1]
    stored_code_sum = (raw[checksum_offset + 2] << 8) | raw[checksum_offset + 3]

    if header_sum != stored_header_sum or code_sum != stored_code_sum:
        raise ImageValidationError(
            "Los checksums de la imagen no coinciden:\n"
            f"  Cabecera: calculado 0x{header_sum:04X}, "
            f"guardado 0x{stored_header_sum:04X}\n"
            f"  Codigo:   calculado 0x{code_sum:04X}, "
            f"guardado 0x{stored_code_sum:04X}\n"
            "La imagen esta corrupta o se modifico sin recalcular los "
            "checksums. No se ha escrito nada.")

    # La ROM usa estos bytes para construir los descriptores USB. Si estan a
    # 0xFF el dispositivo puede enumerar mal o no enumerar.
    usb_config = raw[0x0B:0x10]
    if all(b == 0xFF for b in usb_config):
        raise ImageValidationError(
            "La imagen tiene los bytes de configuracion USB (0x0B-0x0F) a "
            "0xFF. La ROM del MS2107 los necesita para enumerar por USB; "
            "probablemente la imagen no sea valida o este incompleta. "
            "No se ha escrito nada.")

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
        f"Archivo:      {info.path}",
        f"Tamano:       {info.raw_size} bytes"
        + (" (se completa a 2 KB con 0xFF)" if info.raw_size < EEPROM_SIZE else ""),
        f"Magic:        0x{info.magic:04X} (MS2107)",
        f"Codigo:       {info.code_length} bytes "
        f"(checksums en 0x{info.checksum_offset:04X})",
        f"Checksums:    cabecera 0x{info.header_sum:04X}, "
        f"codigo 0x{info.code_sum:04X} (correctos)",
    ]
    if info.vid == 0xFFFF and info.pid == 0xFFFF:
        lines.append("VID:PID:      0xFFFF:0xFFFF (identidad por defecto de la ROM)")
    else:
        lines.append(f"VID:PID:      {info.vidpid}")
    lines.append(f"Producto USB: {info.product or '(sin cadena personalizada)'}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Acceso HID / EEPROM
# ---------------------------------------------------------------------------

def _require_hid() -> None:
    if hid is None:
        raise DeviceError(
            "Falta la libreria 'hidapi'. Instalala con:\n"
            "  python -m pip install -r requirements.txt")


class MS2107Device:
    """Acceso de bajo nivel al MS2107 por informes HID de 9 bytes."""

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
            raise DeviceError(f"Error de comunicacion HID: {exc}") from exc
        if sent is not None and sent < 0:
            raise DeviceError("El dispositivo rechazo el informe HID.")

    def _recv(self) -> bytes:
        try:
            resp = self._dev.get_feature_report(0, 9)
        except Exception as exc:
            raise DeviceError(f"Error leyendo del dispositivo HID: {exc}") from exc
        if not resp or len(resp) < 5:
            raise DeviceError(
                "El dispositivo no devolvio una respuesta HID valida "
                "(puede que se haya desconectado).")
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
    return CHIP_NAMES.get(chip_id, f"desconocido (0x{chip_id:02X})")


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
            "No se pudo abrir el dispositivo HID. Comprueba que esta "
            f"conectado y que no lo usa otro programa. ({exc})") from exc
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
        raise DeviceError(f"No se pudo enumerar los dispositivos USB/HID: {exc}") from exc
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
    """Abre, lee la identificacion y cierra. Devuelve None si no responde."""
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
    """Devuelve los dispositivos Macrosilicon conocidos, con su chip ID."""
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

        # Algunos backends no aceptan bien open_path(); se intenta tambien
        # abrir por VID:PID, igual que hace tools/ms_hid.py.
        if winner is None and wrong is None:
            consider(_probe_open(vid=vid, pid=pid))

        if winner is not None:
            found.append(winner)
        elif wrong is not None:
            found.append(wrong)
    return found


def detect_ms2107(vid=None, pid=None, path=None) -> DeviceInfo:
    """Localiza exactamente un MS2107 o lanza un error explicativo."""
    if path is not None:
        d = _open_ms(path=path)
        try:
            info = _info_from_device(d)
        finally:
            d.close()
        if info.chip != CHIP_ID_MS2107:
            raise DeviceMismatchError(
                f"El dispositivo en esa ruta no es un MS2107 "
                f"(chip ID 0x{info.chip:02X}, {info.chip_label}). "
                "Este instalador solo escribe en MS2107.")
        return info

    if vid is not None or pid is not None:
        if vid is None or pid is None:
            raise DeviceError("Debes indicar --vid y --pid juntos.")
        d = _open_ms(vid=vid, pid=pid)
        try:
            info = _info_from_device(d)
        finally:
            d.close()
        if info.chip != CHIP_ID_MS2107:
            raise DeviceMismatchError(
                f"El dispositivo {info.vidpid} no es un MS2107 "
                f"(chip ID 0x{info.chip:02X}, {info.chip_label}).")
        return info

    devices = scan_devices()
    ms2107 = [d for d in devices if d.chip == CHIP_ID_MS2107]
    if not ms2107:
        if devices:
            other = devices[0]
            if (other.vid, other.pid) in MS2107_USB_IDS:
                raise DeviceMismatchError(
                    f"El dispositivo {other.vidpid} usa un VID:PID de MS2107 "
                    f"pero respondio con chip ID 0x{other.chip:02X} "
                    f"({other.chip_label}). Comprueba el cable/conexion o que "
                    "el firmware actual no este danado.")
            raise DeviceMismatchError(
                f"Se ha detectado {other.chip_label} ({other.vidpid}), pero no "
                "un MS2107. Este instalador solo escribe en MS2107.")
        raise DeviceNotFoundError(
            "No se ha detectado ningun MS2107.\n"
            "Comprueba que el dispositivo esta conectado, que el cable sirve "
            "para datos y que no lo esta usando otro programa.\n"
            "Si usa un VID:PID personalizado, indicalo con --vid y --pid "
            "(mira 'python flash_ms2107.py --list').")

    if len(ms2107) > 1:
        ids = ", ".join(d.vidpid for d in ms2107)
        raise DeviceNotFoundError(
            f"Hay {len(ms2107)} MS2107 conectados ({ids}). Deja solo uno "
            "conectado y vuelve a intentarlo.")
    return ms2107[0]


# ---------------------------------------------------------------------------
# Escritura y verificacion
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
            f"No se pudo guardar la copia de seguridad en {directory}: {exc}. "
            "No se ha escrito nada en el dispositivo.") from exc
    return path


def flash_firmware(device_info: DeviceInfo,
                   image_info: ImageInfo,
                   backup_dir: Optional[str] = None,
                   progress: Optional[ProgressCb] = None,
                   log: Optional[LogCb] = None) -> Path:
    """Escribe image_info en el MS2107. Devuelve la ruta del backup.

    Vuelve a comprobar el chip antes de escribir, guarda la EEPROM actual,
    escribe los 2 KB y verifica la lectura. Si la verificacion falla intenta
    restaurar el backup automaticamente.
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
                f"El dispositivo conectado ya no responde como MS2107 "
                f"(chip ID 0x{chip:02X}, {chip_name(chip)}). No se ha escrito nada.")

        _log("Guardando copia de seguridad de la EEPROM actual...")
        backup = d.eeprom_read_block(0, EEPROM_SIZE)
        backup_path = _save_backup(bytes(backup), backup_dir)
        _log(f"Copia guardada en: {backup_path}")

        _log("Escribiendo firmware. No desconectes el dispositivo...")
        total = EEPROM_SIZE
        for i, value in enumerate(image_info.data):
            d.eeprom_write(i, value)
            if progress and (i % 64 == 63 or i == total - 1):
                progress(i + 1, total)

        _log("Verificando la escritura...")
        readback = d.eeprom_read_block(0, EEPROM_SIZE)
        bad = [i for i in range(total) if readback[i] != image_info.data[i]]
        if not bad:
            return backup_path

        _log("La verificacion ha fallado. Restaurando la copia de seguridad...")
        restore_problem = None
        try:
            for i, value in enumerate(backup):
                d.eeprom_write(i, value)
            restored = d.eeprom_read_block(0, EEPROM_SIZE)
            if restored != backup:
                restore_problem = "la lectura de comprobacion no coincide"
        except Exception as exc:
            restore_problem = str(exc)

        first = bad[0]
        if restore_problem:
            raise FlashError(
                f"La verificacion fallo en {len(bad)} bytes (el primero en "
                f"0x{first:03X}) y tampoco se pudo restaurar la EEPROM "
                f"({restore_problem}). Conserva el archivo {backup_path}: "
                "tendras que recuperar el chip con un programador I2C.")
        raise FlashError(
            f"La verificacion fallo en {len(bad)} bytes (el primero en "
            f"0x{first:03X}). Se ha restaurado la EEPROM original; el "
            "dispositivo deberia seguir funcionando. No se ha instalado el "
            "firmware nuevo.")
    finally:
        d.close()


def flash(image: str | os.PathLike[str],
          vid=None, pid=None, path=None,
          backup_dir: Optional[str] = None,
          progress: Optional[ProgressCb] = None,
          log: Optional[LogCb] = None) -> Path:
    """Valida la imagen, localiza el MS2107 y la instala.

    Es la forma mas directa de usar la herramienta desde Python:
        from flash_ms2107 import flash
        backup = flash("firmware.bin")

    Devuelve la ruta del backup de la EEPROM anterior.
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
        raise argparse.ArgumentTypeError(f"numero no valido: {value}") from exc


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="flash_ms2107.py",
        description="Instalador de firmware para Macrosilicon MS2107.")
    ap.add_argument("image", nargs="?",
                    help="imagen EEPROM .bin a instalar")
    ap.add_argument("--check", action="store_true",
                    help="solo validar la imagen, sin tocar el dispositivo")
    ap.add_argument("--list", action="store_true",
                    help="listar los dispositivos Macrosilicon conectados")
    ap.add_argument("--gui", action="store_true",
                    help="abrir la interfaz grafica (por defecto sin imagen)")
    ap.add_argument("--vid", type=_auto_int,
                    help="VID personalizado, p. ej. 0x534D")
    ap.add_argument("--pid", type=_auto_int,
                    help="PID personalizado, p. ej. 0x0021")
    ap.add_argument("--path", help="ruta HID concreta (avanzado)")
    ap.add_argument("--backup-dir",
                    help="carpeta donde guardar el backup de la EEPROM")
    ap.add_argument("-y", "--yes", action="store_true",
                    help="no pedir confirmacion en modo consola")
    ap.add_argument("--version", action="version",
                    version=f"{APP_NAME} {APP_VERSION}")
    args = ap.parse_args(argv)
    if (args.vid is None) != (args.pid is None):
        ap.error("--vid y --pid deben indicarse juntos")
    if args.check and not args.image:
        ap.error("--check necesita un archivo de imagen")
    return args


def _cli_progress(n: int, total: int) -> None:
    pct = n * 100 // total
    print(f"\r  Escrito {pct:3d}%  ({n}/{total} bytes)", end="", flush=True)


def cli_flash(args: argparse.Namespace) -> int:
    # 1) Validar la imagen ANTES de abrir o tocar el dispositivo.
    image = load_image(args.image)
    print(describe_image(image))
    print()

    # 2) Detectar el MS2107.
    device = detect_ms2107(args.vid, args.pid, args.path)
    print(f"Dispositivo:  {device.label}")
    print()

    # 3) Confirmar.
    if not args.yes:
        answer = input(
            f"Se va a escribir {image.raw_size} bytes en la EEPROM del MS2107 "
            f"{device.vidpid}.\n"
            "Se guardara un backup y se verificara la escritura. "
            "No desconectes el dispositivo durante el proceso.\n"
            "¿Continuar? [s/N] ").strip().lower()
        if answer not in ("s", "si", "sí", "y", "yes"):
            print("Cancelado. No se ha escrito nada.")
            return 1

    backup = flash_firmware(
        device, image, backup_dir=args.backup_dir,
        progress=_cli_progress,
        log=lambda msg: print(f"\n{msg}"),
    )
    print()
    print("Firmware instalado y verificado correctamente.")
    print(f"Backup de la EEPROM anterior: {backup}")
    print("Desconecta y vuelve a conectar el dispositivo para cargarlo.")
    return 0


# ---------------------------------------------------------------------------
# GUI (tkinter, sin dependencias extra)
# ---------------------------------------------------------------------------

def gui_main(args: argparse.Namespace) -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        print("ERROR: esta instalacion de Python no incluye tkinter, asi que "
              "no se puede abrir la interfaz grafica.")
        print("Usa el modo consola: python flash_ms2107.py firmware.bin")
        return 2

    try:
        root = tk.Tk()
    except Exception as exc:
        print(f"ERROR: no se pudo abrir la interfaz grafica: {exc}")
        print("Usa el modo consola: python flash_ms2107.py firmware.bin")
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

    # -- construccion de la interfaz --------------------------------------

    def _build(self):
        tk, ttk = self.tk, self.ttk
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)

        title = ttk.Label(outer, text="Instalador de firmware para MS2107",
                          font=("Segoe UI", 16, "bold"))
        title.pack(anchor="w")
        ttk.Label(
            outer,
            text="Conecta el dispositivo, elige una imagen .bin y pulsa "
                 "Flashear. La imagen se comprueba antes de escribir nada.",
            wraplength=730, foreground="#555555",
        ).pack(anchor="w", pady=(2, 12))

        # 1. Dispositivo
        dev_frame = ttk.LabelFrame(outer, text=" 1. Dispositivo ", padding=10)
        dev_frame.pack(fill="x")
        dev_row = ttk.Frame(dev_frame)
        dev_row.pack(fill="x")
        self.device_label = ttk.Label(dev_row, text="Buscando MS2107...",
                                      wraplength=560)
        self.device_label.pack(side="left", fill="x", expand=True)
        self.detect_button = ttk.Button(dev_row, text="Buscar de nuevo",
                                        command=self._start_detect)
        self.detect_button.pack(side="right", padx=(10, 0))

        # 2. Imagen
        file_frame = ttk.LabelFrame(outer, text=" 2. Firmware ", padding=10)
        file_frame.pack(fill="x", pady=(10, 0))
        file_row = ttk.Frame(file_frame)
        file_row.pack(fill="x")
        self.file_var = tk.StringVar()
        self.file_entry = ttk.Entry(file_row, textvariable=self.file_var,
                                    state="readonly")
        self.file_entry.pack(side="left", fill="x", expand=True)
        self.browse_button = ttk.Button(file_row, text="Elegir .bin...",
                                        command=self._select_file)
        self.browse_button.pack(side="right", padx=(10, 0))

        self.info_text = tk.Text(file_frame, height=9, wrap="word",
                                 state="disabled", font=("Consolas", 9),
                                 relief="solid", borderwidth=1)
        self.info_text.pack(fill="both", expand=True, pady=(10, 0))
        self.info_text.tag_configure("ok", foreground="#0a6b0a")
        self.info_text.tag_configure("error", foreground="#b00020")
        self.info_text.tag_configure("info", foreground="#333333")

        # 3. Progreso
        prog_frame = ttk.LabelFrame(outer, text=" 3. Instalacion ", padding=10)
        prog_frame.pack(fill="x", pady=(10, 0))
        self.progress = ttk.Progressbar(prog_frame, maximum=100,
                                        mode="determinate")
        self.progress.pack(fill="x")
        self.status_label = ttk.Label(prog_frame, text="Listo.",
                                      foreground="#555555")
        self.status_label.pack(anchor="w", pady=(6, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(14, 0))
        self.flash_button = ttk.Button(buttons, text="Flashear firmware",
                                       command=self._flash, state="disabled")
        self.flash_button.pack(side="right")
        self.close_button = ttk.Button(buttons, text="Cerrar",
                                       command=self._on_close)
        self.close_button.pack(side="right", padx=(0, 8))
        ttk.Label(buttons,
                  text="Guarda un backup automatico antes de escribir.",
                  foreground="#777777").pack(side="left")

    # -- utilidades de la interfaz ---------------------------------------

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
                "Instalacion en curso",
                "No cierres la aplicacion mientras se escribe el firmware.")
            return
        self.root.destroy()

    # -- deteccion --------------------------------------------------------

    def _start_detect(self) -> None:
        if self.busy:
            return
        self.device = None
        self.device_label.configure(text="Buscando MS2107...",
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

    # -- seleccion / validacion de imagen ---------------------------------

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
                title="Elegir firmware MS2107",
                initialdir=initial_dir,
                filetypes=[("Imagen EEPROM MS2107", "*.bin"),
                           ("Todos los archivos", "*.*")])
        if not path:
            return
        self.file_var.set(str(path))
        try:
            image = load_image(path)
        except ImageValidationError as exc:
            self.image = None
            self._set_info(f"IMAGEN NO VALIDA\n\n{exc}", "error")
            self.status_label.configure(text="La imagen no es valida.",
                                        foreground="#b00020")
            self._update_buttons()
            self.messagebox.showerror("Imagen no valida", str(exc))
            return
        self.image = image
        self._set_info(describe_image(image) + "\n\nImagen valida y lista "
                       "para flashear.", "ok")
        self.status_label.configure(text="Imagen validada. Preparado.",
                                    foreground="#0a6b0a")
        self._update_buttons()

    # -- flasheo ----------------------------------------------------------

    def _flash(self) -> None:
        if self.busy or self.device is None or self.image is None:
            return
        self._update_buttons()
        ok = self.messagebox.askyesno(
            "Confirmar instalacion",
            "Se va a escribir el firmware en el MS2107 "
            f"{self.device.vidpid}.\n\n"
            f"Archivo: {self.image.path.name}\n"
            f"Bytes: {self.image.raw_size}\n\n"
            "Se guardara un backup automatico de la EEPROM actual.\n"
            "No desconectes el dispositivo durante la escritura.\n\n"
            "¿Continuar?")
        if not ok:
            return

        self.busy = True
        self.progress["value"] = 0
        self.status_label.configure(text="Iniciando...", foreground="#555555")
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

    # -- bombeo de eventos del hilo de trabajo ----------------------------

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
                        text=f"Escribiendo... {n * 100 // total}% "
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
            text=f"MS2107 detectado: {info.vidpid}  ROM {info.rom}",
            foreground="#0a6b0a")
        self._append_info(f"Dispositivo detectado: {info.label}", "ok")
        self.status_label.configure(text="Dispositivo listo.",
                                    foreground="#0a6b0a")
        self._update_buttons()

    def _on_device_error(self, message: str) -> None:
        self.device = None
        self.device_label.configure(
            text="MS2107 no detectado. " + message.splitlines()[0],
            foreground="#b00020")
        self._append_info(message, "error")
        self.status_label.configure(text="Conecta un MS2107 para continuar.",
                                    foreground="#b00020")
        self._update_buttons()

    def _on_flash_ok(self, backup: str) -> None:
        self.busy = False
        self.progress["value"] = 100
        self.status_label.configure(
            text="Firmware instalado y verificado. Desconecta y reconecta "
                 "el dispositivo.",
            foreground="#0a6b0a")
        self._append_info(
            f"Firmware instalado y verificado.\nBackup guardado en: {backup}",
            "ok")
        self.device = None
        self.device_label.configure(
            text="Desconecta y vuelve a conectar el MS2107 para cargar el "
                 "firmware nuevo.",
            foreground="#0a6b0a")
        self._update_buttons()
        self.messagebox.showinfo(
            "Firmware instalado",
            "El firmware se ha escrito y verificado correctamente.\n\n"
            f"Backup de la EEPROM anterior:\n{backup}\n\n"
            "Desconecta y vuelve a conectar el dispositivo para cargarlo.")
        self.exit_code = 0

    def _on_flash_error(self, message: str) -> None:
        self.busy = False
        self.progress["value"] = 0
        self.status_label.configure(text="La instalacion ha fallado.",
                                    foreground="#b00020")
        self._append_info("ERROR: " + message, "error")
        self._update_buttons()
        self.messagebox.showerror("Error al flashear", message)
        self.exit_code = 2


# ---------------------------------------------------------------------------
# Entrada
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    args = parse_args(argv)

    try:
        if args.list:
            devices = scan_devices()
            if not devices:
                print("No se ha detectado ningun dispositivo Macrosilicon "
                      "conocido.")
                print("Si usa un VID:PID personalizado, indicalo con "
                      "--vid y --pid.")
                return 1
            for info in devices:
                print(f"{info.vidpid}  {info.chip_label}  ROM {info.rom}  "
                      f"{info.manufacturer} / {info.product}")
            return 0

        if args.check:
            image = load_image(args.image)
            print(describe_image(image))
            print("\nImagen valida para MS2107. No se ha tocado ningun "
                  "dispositivo.")
            return 0

        if args.image is not None and not args.gui:
            return cli_flash(args)

        return gui_main(args)

    except FlasherError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nCancelado.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
