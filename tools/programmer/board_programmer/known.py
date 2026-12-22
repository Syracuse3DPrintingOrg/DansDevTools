"""What is what: USB ids of boards, adapters, probes and boot modes, and the chips' names.

Each entry says what a person would call the thing, its kind (which decides what can be done
with it, see flows.py) and, where the USB id alone tells it, the chip. Ids come from the
kernel's drivers, the vendors' own files and usb-ids.
"""

from __future__ import annotations

# Kinds:
#   uart     a USB serial adapter: the board behind it is not known until it is asked
#   esp      an Espressif chip on its own USB port
#   avr      an Arduino with an AVR and a serial bootloader
#   isp      an AVR programmer (USBasp and the like)
#   pico     an RP2040 or RP2350 in BOOTSEL mode
#   picorun  the same, running its firmware
#   dfu      an STM32 in its own USB bootloader
#   probe    a debug probe: ST-Link, J-Link, CMSIS-DAP
#   uf2      a bootloader that shows up as a small drive
#   spi      a programmer for flash chips
#   named    known by name only: this tool cannot program it, and says what does
KINDS = ("uart", "esp", "avr", "isp", "pico", "picorun", "dfu", "probe", "uf2", "spi", "named")

UNO = {"part": "m328p", "programmer": "arduino", "baud": 115200}
MEGA = {"part": "m2560", "programmer": "wiring", "baud": 115200}
LEO = {"part": "m32u4", "programmer": "avr109", "baud": 57600, "touch": True}   # 1200 baud opens its bootloader

# (vendor, product or None for any): (name, kind, extra)
USB: dict[tuple[int, int | None], tuple[str, str, dict]] = {
    # USB serial adapters
    (0x10C4, 0xEA60): ("CP210x USB serial adapter", "uart", {}),
    (0x10C4, 0xEA70): ("CP2105 USB serial adapter (two ports)", "uart", {}),
    (0x10C4, 0xEA71): ("CP2108 USB serial adapter (four ports)", "uart", {}),
    (0x1A86, 0x7523): ("CH340 USB serial adapter", "uart", {}),
    (0x1A86, 0x7522): ("CH340K USB serial adapter", "uart", {}),
    (0x1A86, 0x5523): ("CH341 USB serial adapter", "uart", {}),
    (0x1A86, 0x55D3): ("CH343 USB serial adapter", "uart", {}),
    (0x1A86, 0x55D4): ("CH9102 USB serial adapter", "uart", {}),
    (0x1A86, 0x55D2): ("CH342 USB serial adapter (two ports)", "uart", {}),
    (0x1A86, 0x55D5): ("CH344 USB serial adapter (four ports)", "uart", {}),
    (0x0403, 0x6001): ("FTDI FT232R USB serial adapter", "uart", {}),
    (0x0403, 0x6010): ("FTDI FT2232 serial and JTAG adapter", "uart", {}),
    (0x0403, 0x6011): ("FTDI FT4232 USB serial adapter (four ports)", "uart", {}),
    (0x0403, 0x6014): ("FTDI FT232H serial and JTAG adapter", "uart", {}),
    (0x0403, 0x6015): ("FTDI FT231X USB serial adapter", "uart", {}),
    (0x0403, None): ("FTDI USB serial adapter", "uart", {}),
    (0x067B, 0x2303): ("PL2303 USB serial adapter", "uart", {}),
    (0x067B, None): ("Prolific USB serial adapter", "uart", {}),
    (0x04D8, 0x00DD): ("MCP2221 USB serial adapter", "uart", {}),
    # Espressif
    (0x303A, 0x1001): ("Espressif board on its own USB port", "esp", {"jtag": True}),
    (0x303A, 0x0002): ("ESP32-S2 in its bootloader", "esp", {"chips": ["ESP32-S2"]}),
    (0x303A, 0x1002): ("ESP USB Bridge", "uart", {}),
    (0x303A, None): ("Espressif board on its own USB port", "esp", {}),
    # Raspberry Pi
    (0x2E8A, 0x0003): ("Raspberry Pi RP2040 in BOOTSEL mode", "pico", {"chips": ["RP2040"]}),
    (0x2E8A, 0x000F): ("Raspberry Pi RP2350 in BOOTSEL mode", "pico", {"chips": ["RP2350"]}),
    (0x2E8A, 0x0004): ("Picoprobe (a Pico as a debug probe)", "probe", {"interface": "cmsis-dap"}),
    (0x2E8A, 0x000C): ("Raspberry Pi Debug Probe", "probe", {"interface": "cmsis-dap"}),
    (0x2E8A, 0x0005): ("Raspberry Pi Pico running MicroPython", "picorun", {}),
    (0x2E8A, None): ("Raspberry Pi Pico running its firmware", "picorun", {}),
    # Arduino and the boards that copy it
    (0x2341, 0x0043): ("Arduino Uno", "avr", {"avr": UNO, "chips": ["ATmega328P"]}),
    (0x2341, 0x0001): ("Arduino Uno", "avr", {"avr": UNO, "chips": ["ATmega328P"]}),
    (0x2341, 0x0243): ("Arduino Uno (Genuino)", "avr", {"avr": UNO, "chips": ["ATmega328P"]}),
    (0x2A03, 0x0043): ("Arduino Uno", "avr", {"avr": UNO, "chips": ["ATmega328P"]}),
    (0x2341, 0x0042): ("Arduino Mega 2560", "avr", {"avr": MEGA, "chips": ["ATmega2560"]}),
    (0x2341, 0x0010): ("Arduino Mega 2560", "avr", {"avr": MEGA, "chips": ["ATmega2560"]}),
    (0x2A03, 0x0042): ("Arduino Mega 2560", "avr", {"avr": MEGA, "chips": ["ATmega2560"]}),
    (0x2341, 0x8036): ("Arduino Leonardo", "avr", {"avr": LEO, "chips": ["ATmega32U4"]}),
    (0x2341, 0x0036): ("Arduino Leonardo in its bootloader", "avr", {"avr": {**LEO, "touch": False}, "chips": ["ATmega32U4"]}),
    (0x2341, 0x8037): ("Arduino Micro", "avr", {"avr": LEO, "chips": ["ATmega32U4"]}),
    (0x2341, 0x0037): ("Arduino Micro in its bootloader", "avr", {"avr": {**LEO, "touch": False}, "chips": ["ATmega32U4"]}),
    (0x1B4F, 0x9206): ("SparkFun Pro Micro", "avr", {"avr": LEO, "chips": ["ATmega32U4"]}),
    (0x1B4F, 0x9205): ("SparkFun Pro Micro in its bootloader", "avr", {"avr": {**LEO, "touch": False}, "chips": ["ATmega32U4"]}),
    (0x2341, 0x0058): ("Arduino Nano Every", "named", {"with": "the Arduino IDE"}),
    (0x2341, None): ("Arduino board", "named", {"with": "the Arduino IDE"}),
    (0x2A03, None): ("Arduino board", "named", {"with": "the Arduino IDE"}),
    # AVR programmers
    (0x16C0, 0x05DC): ("USBasp AVR programmer", "isp", {"programmer": "usbasp"}),
    (0x1781, 0x0C9F): ("USBtinyISP AVR programmer", "isp", {"programmer": "usbtiny"}),
    (0x03EB, 0x2104): ("AVRISP mkII AVR programmer", "isp", {"programmer": "avrispmkII"}),
    # STM32
    (0x0483, 0xDF11): ("STM32 in its USB bootloader (DFU)", "dfu", {}),
    (0x0483, 0x3744): ("ST-Link V1", "named", {"with": "a newer ST-Link: the V1 is not supported"}),
    (0x0483, 0x3748): ("ST-Link V2", "probe", {"interface": "stlink"}),
    (0x0483, 0x374B): ("ST-Link V2-1", "probe", {"interface": "stlink"}),
    (0x0483, 0x3752): ("ST-Link V2-1", "probe", {"interface": "stlink"}),
    (0x0483, 0x374D): ("ST-Link V3 in its bootloader", "named", {"with": "ST's updater"}),
    (0x0483, 0x374E): ("ST-Link V3", "probe", {"interface": "stlink"}),
    (0x0483, 0x374F): ("ST-Link V3", "probe", {"interface": "stlink"}),
    (0x0483, 0x3753): ("ST-Link V3", "probe", {"interface": "stlink"}),
    (0x0483, 0x3754): ("ST-Link V3", "probe", {"interface": "stlink"}),
    (0x0483, 0x5740): ("STM32 board running its firmware", "named", {"with": "its bootloader: hold BOOT0, tap RESET, and it shows up again"}),
    # Other probes
    (0x1366, None): ("SEGGER J-Link", "probe", {"interface": "jlink"}),
    (0x0D28, 0x0204): ("Arm DAPLink debug probe", "probe", {"interface": "cmsis-dap"}),
    (0x1A86, 0x8011): ("WCH-Link in CMSIS-DAP mode", "probe", {"interface": "cmsis-dap"}),
    (0x1A86, 0x8012): ("WCH-Link in CMSIS-DAP mode", "probe", {"interface": "cmsis-dap"}),
    (0x1A86, 0x8010): ("WCH-Link in RISC-V mode", "named", {"with": "wlink, or hold its button to change it to CMSIS-DAP mode"}),
    (0x1A86, 0x55E0): ("CH32 or CH55x in its bootloader", "named", {"with": "wchisp"}),
    (0x4348, 0x55E0): ("CH32 or CH55x in its bootloader", "named", {"with": "wchisp"}),
    # Flash chips
    (0x1A86, 0x5512): ("CH341A flash chip programmer", "spi", {"programmer": "ch341a_spi"}),
    # Others, by name
    (0x16C0, 0x0478): ("Teensy in its bootloader", "named", {"with": "Teensy Loader"}),
    (0x16C0, 0x0483): ("Teensy running its firmware", "named", {"with": "Teensy Loader"}),
    (0x1915, 0x521F): ("Nordic nRF52 in its bootloader (DFU)", "named", {"with": "nRF Connect or nrfutil"}),
    (0x1915, None): ("Nordic Semiconductor board", "named", {"with": "nRF Connect or nrfutil"}),
    (0x2B04, None): ("Particle board", "named", {"with": "the Particle command line"}),
    (0x03EB, 0x6124): ("Atmel SAM in its bootloader (SAM-BA)", "named", {"with": "BOSSA"}),
}

# Vendors whose bootloader is a small drive that takes UF2 files. Adafruit's convention, which
# most copy: the bootloader's product id has its top bit clear, the running board's has it set.
UF2_VENDORS = {0x239A: "Adafruit", 0x2886: "Seeed Studio", 0x1209: "Community", 0x303A: "Espressif", 0x2341: "Arduino"}

# What Espressif's image headers call each chip, and what esptool's --chip takes.
ESP_IDS = {0: "ESP32", 2: "ESP32-S2", 5: "ESP32-C3", 9: "ESP32-S3", 12: "ESP32-C2", 13: "ESP32-C6", 16: "ESP32-H2",
           18: "ESP32-P4", 20: "ESP32-C61", 23: "ESP32-C5", 25: "ESP32-H21", 28: "ESP32-H4", 32: "ESP32-S31"}
ESP_CHIPS = ("ESP8266", *ESP_IDS.values())
# Where the second stage bootloader sits. Everything not here has it at the very start.
ESP_BOOT_AT = {"ESP32": 0x1000, "ESP32-S2": 0x1000, "ESP32-P4": 0x2000, "ESP32-C5": 0x2000, "ESP32-S31": 0x2000, "ESP32-H4": 0x2000}

UF2_FAMILIES = {
    0xE48BFF56: ["RP2040"], 0xE48BFF59: ["RP2350"], 0xE48BFF5A: ["RP2350"], 0xE48BFF5B: ["RP2350"],
    0x68ED2B88: ["SAMD21"], 0x55114460: ["SAMD51"], 0x1851780A: ["SAML21"], 0xADA52840: ["nRF52840"], 0x621E937A: ["nRF52833"],
    0xBFDD4EEE: ["ESP32-S2"], 0xC47E5767: ["ESP32-S3"], 0xD42BA06C: ["ESP32-C3"], 0x1C5F21B0: ["ESP32"], 0x540DDF62: ["ESP32-C6"],
    0x57755A57: ["STM32F4"], 0x5EE21072: ["STM32F1"], 0x6B846188: ["STM32F3"], 0x53B80F00: ["STM32F7"],
}

# AVR signatures, and avrdude's name for each part.
AVR = {
    "1e950f": ("ATmega328P", "m328p", 32768), "1e9514": ("ATmega328", "m328", 32768), "1e9516": ("ATmega328PB", "m328pb", 32768),
    "1e9406": ("ATmega168", "m168", 16384), "1e940b": ("ATmega168P", "m168p", 16384), "1e9307": ("ATmega8", "m8", 8192),
    "1e930a": ("ATmega88", "m88", 8192), "1e930f": ("ATmega88P", "m88p", 8192),
    "1e9801": ("ATmega2560", "m2560", 262144), "1e9703": ("ATmega1280", "m1280", 131072), "1e9705": ("ATmega1284P", "m1284p", 131072),
    "1e9587": ("ATmega32U4", "m32u4", 32768), "1e9488": ("ATmega16U4", "m16u4", 16384), "1e9502": ("ATmega32", "m32", 32768),
    "1e930b": ("ATtiny85", "t85", 8192), "1e9206": ("ATtiny45", "t45", 4096), "1e9108": ("ATtiny25", "t25", 2048),
    "1e930c": ("ATtiny84", "t84", 8192), "1e9007": ("ATtiny13", "t13", 1024), "1e910a": ("ATtiny2313", "t2313", 2048),
}
AVR_PART = {name: (part, size) for name, part, size in AVR.values()}

# STM32 by the low 12 bits of DBGMCU_IDCODE: (family, OpenOCD target, address of the flash size in kB).
STM32 = {
    0x410: ("STM32F1", "stm32f1x", 0x1FFFF7E0), 0x412: ("STM32F1", "stm32f1x", 0x1FFFF7E0), 0x414: ("STM32F1", "stm32f1x", 0x1FFFF7E0),
    0x418: ("STM32F1", "stm32f1x", 0x1FFFF7E0), 0x420: ("STM32F1", "stm32f1x", 0x1FFFF7E0), 0x430: ("STM32F1", "stm32f1x", 0x1FFFF7E0),
    0x440: ("STM32F0", "stm32f0x", 0x1FFFF7CC), 0x442: ("STM32F0", "stm32f0x", 0x1FFFF7CC), 0x444: ("STM32F0", "stm32f0x", 0x1FFFF7CC),
    0x445: ("STM32F0", "stm32f0x", 0x1FFFF7CC), 0x448: ("STM32F0", "stm32f0x", 0x1FFFF7CC),
    0x422: ("STM32F3", "stm32f3x", 0x1FFFF7CC), 0x438: ("STM32F3", "stm32f3x", 0x1FFFF7CC), 0x446: ("STM32F3", "stm32f3x", 0x1FFFF7CC),
    0x413: ("STM32F4", "stm32f4x", 0x1FFF7A22), 0x419: ("STM32F4", "stm32f4x", 0x1FFF7A22), 0x421: ("STM32F4", "stm32f4x", 0x1FFF7A22),
    0x423: ("STM32F4", "stm32f4x", 0x1FFF7A22), 0x431: ("STM32F4", "stm32f4x", 0x1FFF7A22), 0x433: ("STM32F4", "stm32f4x", 0x1FFF7A22),
    0x441: ("STM32F4", "stm32f4x", 0x1FFF7A22), 0x411: ("STM32F2", "stm32f2x", 0x1FFF7A22),
    0x449: ("STM32F7", "stm32f7x", 0x1FF0F442), 0x451: ("STM32F7", "stm32f7x", 0x1FF0F442), 0x452: ("STM32F7", "stm32f7x", 0x1FF07A22),
    0x450: ("STM32H7", "stm32h7x", 0x1FF1E880), 0x480: ("STM32H7", "stm32h7x", 0x08FFF80C), 0x483: ("STM32H7", "stm32h7x", 0x1FF1E880),
    0x460: ("STM32G0", "stm32g0x", 0x1FFF75E0), 0x466: ("STM32G0", "stm32g0x", 0x1FFF75E0), 0x467: ("STM32G0", "stm32g0x", 0x1FFF75E0),
    0x468: ("STM32G4", "stm32g4x", 0x1FFF75E0), 0x469: ("STM32G4", "stm32g4x", 0x1FFF75E0), 0x479: ("STM32G4", "stm32g4x", 0x1FFF75E0),
    0x415: ("STM32L4", "stm32l4x", 0x1FFF75E0), 0x435: ("STM32L4", "stm32l4x", 0x1FFF75E0), 0x461: ("STM32L4", "stm32l4x", 0x1FFF75E0),
    0x462: ("STM32L4", "stm32l4x", 0x1FFF75E0), 0x464: ("STM32L4", "stm32l4x", 0x1FFF75E0), 0x470: ("STM32L4", "stm32l4x", 0x1FFF75E0),
}
# Where that code can be, by core. A read that a chip does not allow simply fails.
STM32_ID_AT = (0xE0042000, 0x40015800, 0x5C001000, 0xE0044000)
STM32_FAMILIES = sorted({v[0] for v in STM32.values()})
STM32_FLASH = 0x08000000

FAMILY = {**{c: "Espressif" for c in ESP_CHIPS}, "RP2040": "Raspberry Pi", "RP2350": "Raspberry Pi",
          **{v[0]: "AVR" for v in AVR.values()}, **{f: "STM32" for f in STM32_FAMILIES}, "STM32": "STM32",
          "nRF52840": "Nordic", "nRF52833": "Nordic", "nRF52832": "Nordic", "SAMD21": "SAMD", "SAMD51": "SAMD", "SAML21": "SAMD",
          "SPI flash": "Flash chip"}


def esp_arg(chip: str) -> str:
    """ESP32-S3 as esptool's --chip wants it."""
    return chip.lower().replace("-", "")


def usb(vid: int, pid: int) -> tuple[str, str, dict] | None:
    return USB.get((vid, pid)) or USB.get((vid, None))


def same_family(chips: list[str], chip: str) -> bool:
    """Whether firmware for chips runs on chip. 'STM32' on either side stands for a family nobody has told yet."""
    if not chips or chip in chips:
        return chip in chips
    return FAMILY.get(chip) == "STM32" and ("STM32" in chips or chip == "STM32" and any(FAMILY.get(c) == "STM32" for c in chips))
