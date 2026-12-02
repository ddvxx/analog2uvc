# Instalador de firmware para MS2107

Herramienta independiente para instalar un firmware en un chip
Macrosilicon **MS2107** (capturadora CVBS/S-Video a USB) por el propio USB,
sin programador externo.

La idea es simple:

1. Conectar el dispositivo.
2. Elegir la imagen `.bin`.
3. Pulsar **Flashear firmware**.

Antes de escribir nada, el programa comprueba que la imagen sea realmente
para un MS2107 y que el dispositivo conectado sea un MS2107. Después guarda
una copia de seguridad de la EEPROM y verifica la escritura leyendo de nuevo
el chip.

---

## Uso rápido (Windows)

1. Instala **Python 3.9 o superior** desde
   <https://www.python.org/downloads/>. Marca la opción
   **“Add Python to PATH”**.
2. Haz doble clic en **`flash.bat`**.
   La primera vez crea un entorno `.venv` e instala `hidapi` automáticamente.
3. Conecta el MS2107 por USB.
4. Pulsa **“Elegir .bin…”** y selecciona la imagen de firmware.
5. Revisa la información que muestra y pulsa **“Flashear firmware”**.
6. Espera a que termine (unos 20–30 segundos) y **no desconectes** el
   dispositivo durante la escritura.
7. Cuando termine, desconecta y vuelve a conectar el dispositivo.

También puedes arrastrar un archivo `.bin` encima de `flash.bat`, pero en ese
caso se usa el modo consola y pide confirmación por teclado.

## Uso por consola

```bash
# Solo comprobar la imagen, sin dispositivo conectado
python flash_ms2107.py --check firmware.bin

# Ver qué dispositivos Macrosilicon hay conectados
python flash_ms2107.py --list

# Flashear (pide confirmación)
python flash_ms2107.py firmware.bin

# Sin confirmación (para scripts)
python flash_ms2107.py -y firmware.bin
```

En Linux/macOS usa `bash flash.sh` en lugar de `flash.bat` (necesita
permisos para acceder al USB/HID; en Linux suele hacer falta una regla udev o
ejecutar con permisos adecuados).

## Uso desde Python

Si quieres integrarlo en otro script, la función `flash()` hace todo:

```python
from flash_ms2107 import flash

backup = flash("firmware.bin")   # valida, detecta y flashea
print("Backup:", backup)
```

También puedes validar por separado:

```python
from flash_ms2107 import load_image, detect_ms2107, flash_firmware

image = load_image("firmware.bin")   # lanza ImageValidationError si no vale
device = detect_ms2107()             # lanza DeviceNotFoundError si no hay MS2107
flash_firmware(device, image)
```

## Qué comprueba la imagen

Antes de abrir el dispositivo, `flash_ms2107.py` valida el archivo:

- Que exista, no esté vacío y no supere los 2 KB de la EEPROM.
- **Magic** `0x0816` (o `0x3264`), el que carga la ROM del MS2107.
  Si la imagen es de MS2109, MS9123 o MS2109 D7, se rechaza con un mensaje
  claro.
- **Longitud de código** coherente y que los checksums quepan en la imagen.
- Que la zona de código no esté vacía.
- **Checksums** de cabecera y de código (variante MS2107).
- Que los bytes de configuración USB `0x0B–0x0F` no estén todos a `0xFF`
  (la ROM los necesita para enumerar correctamente).

Si algo falla, el programa termina y **no escribe nada**.

## Qué comprueba el dispositivo

- Que haya exactamente un MS2107 conectado.
- Que el chip ID leído en XDATA `0xF800` sea `0xFF` (MS2107).
- Si hay otro chip Macrosilicon, se detiene y lo indica.
- Si el dispositivo no aparece, muestra un error con sugerencias.

## Seguridad durante el flasheo

Antes de escribir:

- Guarda la EEPROM actual en `backups/eeprom_backup_<fecha>.bin`.
  **Conserva ese archivo**: es la forma de volver al firmware anterior.
- Escribe los 2 KB de la EEPROM.
- Verifica leyendo de nuevo todo el contenido.
- Si la verificación falla, intenta restaurar automáticamente el backup y
  avisa del resultado.

La escritura es byte a byte y tarda aproximadamente 20–30 segundos. No
desconectes el dispositivo ni cierres el programa durante el proceso.

## Si el MS2107 no se detecta

Comprueba:

- Que el cable USB sirve para datos (no solo carga).
- Que el dispositivo aparece en el Administrador de dispositivos.
- Que ningún otro programa lo está usando.
- Que no hay más de un MS2107 conectado.

Puedes ejecutar `python flash_ms2107.py --list` para ver los dispositivos
Macrosilicon detectados.

Si el dispositivo usa un VID:PID personalizado que no está en la lista
conocida, indícalo a mano:

```bash
python flash_ms2107.py --vid 0x1234 --pid 0x5678 firmware.bin
```

## Si el dispositivo deja de enumerar

Este instalador necesita que el MS2107 enumere por USB. Si un firmware
incorrecto lo deja sin enumerar, hay que reescribir la EEPROM con un
programador I2C externo (por ejemplo un ESP32, Bus Pirate o CH341):

- EEPROM **24C16** (2 KB), direcciones `0x50–0x57`.
- Alimentación de la EEPROM a **2,5 V** aproximadamente y USB del MS2107
  desconectado.
- Restaura el archivo de `backups/` o una imagen MS2107 válida.

En el README principal del proyecto hay instrucciones detalladas de
recuperación con ESP32 y con otros programadores.

## Cómo obtener una imagen de firmware

Este instalador no incluye firmware. Puedes usar:

- La imagen ya compilada del proyecto:
  `../ms2107/eeprom/eeprom_image.bin`
- O compilarla tú mismo:

  ```bash
  cd ../ms2107/eeprom
  make
  python build_eeprom.py eeprom_fw.bin eeprom_image.bin
  ```

Asegúrate de usar `eeprom_image.bin` (la imagen completa con cabecera y
checksums), no `eeprom_fw.bin` (solo el código).

## Archivos de esta carpeta

| Archivo | Descripción |
|---|---|
| `flash_ms2107.py` | Herramienta completa: validación, detección, backup, escritura, verificación y GUI. |
| `flash.bat` | Lanzador para Windows con instalación automática de dependencias. |
| `flash.sh` | Lanzador para Linux/macOS. |
| `requirements.txt` | Dependencia `hidapi`. |
| `backups/` | Se crea al flashear; contiene las copias de la EEPROM original. |

## Notas

- Solo escribe en **MS2107**. No intenta flashear MS2109, MS9123 ni MS2109 D7.
- No “arregla” checksums automáticamente: si una imagen está corrupta, es
  mejor volver a generarla que forzar la escritura.
- El firmware se carga al arrancar, así que hay que desconectar y reconectar
  el dispositivo después de flashear.
