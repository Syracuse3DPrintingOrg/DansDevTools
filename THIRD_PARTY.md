# Third-party projects

DDT's own code is under the MIT License. It is built on the work of the projects below, each under its own licence. Thank you to everybody who makes them.

No code under the GPL is part of DDT. Programs under the GPL are installed on a device from Debian or PyPI and run as programs of their own. Libraries under the LGPL and the MPL are used unchanged, and each can be replaced. A module that needs to include code under a licence that does not go with MIT is made and shared separately (see docs/MODULES.md).

## Included in DDT

| Project | Licence | What for |
|---|---|---|
| UIBroker | [MIT](licenses/uibroker.txt) | Themes, page layout and components of every page |
| [tweakcn](https://github.com/jnsahaj/tweakcn) | [Apache-2.0](licenses/tweakcn.txt) | Some of the colour themes, adapted by UIBroker (see NOTICES.md beside uibroker.css) |
| [tanstack-start-dashboard](https://github.com/Kiranism/tanstack-start-dashboard) | [MIT](licenses/tanstack-start-dashboard.txt) | Some of the colour themes, adapted by UIBroker |
| [noVNC](https://github.com/novnc/noVNC) | [MPL-2.0](licenses/novnc.txt) | A device's screen in the console, unchanged |
| [pako](https://github.com/nodeca/pako) | [MIT AND Zlib](licenses/pako.txt) | Compression inside noVNC |
| [uPlot](https://github.com/leeoniya/uPlot) | [MIT](licenses/uplot.txt) | Charts in the tools |
| [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) | [BSD-3-Clause](licenses/maplibre-gl.txt) | The map in Map |
| [PMTiles](https://github.com/protomaps/PMTiles) | [BSD-3-Clause](licenses/pmtiles.txt) | Reading offline maps in Map |
| [Noto Sans](https://github.com/notofonts) | [OFL-1.1](licenses/noto-sans.txt) | Lettering on the map |
| [Inter](https://github.com/rsms/inter) | [OFL-1.1](licenses/inter.txt) | Lettering on Stream Deck keys |
| [Lucide](https://github.com/lucide-icons/lucide) | [ISC](licenses/lucide.txt) | Icons on Stream Deck keys |

## Data included in DDT

| Project | Licence | What for |
|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | ODbL-1.0 | The base map in Map, by the OpenStreetMap contributors, cut from Protomaps' builds |
| [Protomaps](https://github.com/protomaps/basemaps) | ODbL-1.0 (data) | The builds of OpenStreetMap the base map is cut from |
| [GeoNames](https://www.geonames.org) | CC-BY-4.0 | Towns to search in Map |
| [Federal Communications Commission](https://www.fcc.gov/media) | Public domain | Radio and TV stations in Map |
| [IEEE Registration Authority](https://standards-oui.ieee.org) | Public listing | Who made a network device, in Network Tester |
| [usb.ids](http://www.linux-usb.org/usb-ids.html) | [BSD-3-Clause](licenses/usb-ids.txt) | Names of USB devices in USB and Drives |
| [Flipper-IRDB](https://github.com/Lucaslhm/Flipper-IRDB) | CC0-1.0 | The remotes that come with Infrared Remotes (only what was added under CC0) |
| [OBDex](https://github.com/foerbsnavi/OBDex) | CC0-1.0 | Names and causes of trouble codes in Vehicle |
| [NHTSA vPIC](https://vpic.nhtsa.dot.gov/api/) | Public domain | Makers and plants in a VIN, in Vehicle |
| [opendbc](https://github.com/commaai/opendbc) | [MIT](licenses/opendbc.txt) | Where makes put their modules, in Vehicle. Its signal names are fetched when asked for |

## Programs installed on a device

| Project | Licence | What for |
|---|---|---|
| [ESPHome](https://github.com/esphome/esphome) | MIT AND GPL-3.0-only | Updates ESP32 boards over the air (its uploader, which is MIT, runs in the console) |
| [esptool](https://github.com/espressif/esptool) | GPL-2.0-or-later | Writes ESP32 and ESP8266 boards |
| [mpremote (MicroPython)](https://github.com/micropython/micropython) | MIT | Talks to MicroPython boards |
| [AVRDUDE](https://github.com/avrdudes/avrdude) | GPL-2.0-or-later | Writes AVR boards |
| [OpenOCD](https://openocd.org) | GPL-2.0-or-later | SWD and JTAG |
| [dfu-util](https://dfu-util.sourceforge.net) | GPL-2.0-or-later | Boards in USB DFU mode |
| [stm32flash](https://sourceforge.net/projects/stm32flash/) | GPL-2.0-or-later | The STM32 serial bootloader |
| [picotool](https://github.com/raspberrypi/picotool) | BSD-3-Clause | RP2040 and RP2350 boards |
| [flashrom](https://github.com/flashrom/flashrom) | GPL-2.0-or-later | SPI flash chips |
| [picocom](https://github.com/npat-efault/picocom) | GPL-2.0-or-later | A serial console |
| [i2c-tools](https://i2c.wiki.kernel.org/index.php/I2C_Tools) | GPL-2.0-or-later | I2C checks |
| [can-utils](https://github.com/linux-can/can-utils) | GPL-2.0-only OR BSD-3-Clause | CAN checks |
| [usbutils](https://github.com/gregkh/usbutils) | GPL-2.0-or-later | lsusb |
| [sigrok-cli and libsigrok](https://sigrok.org) | GPL-3.0-or-later | Logic analyzers and protocol decoders in Pins and Buses |
| [fx2lafw](https://sigrok.org/wiki/Fx2lafw) | GPL-2.0-or-later | Firmware for USB logic analyzers and oscilloscopes |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | Apache-2.0 | Reads markings in Inspection Camera |
| [iPerf3](https://github.com/esnet/iperf) | BSD-3-Clause | Speed between two devices in Network Tester |
| [tcpdump](https://www.tcpdump.org) | BSD-3-Clause | Capture in Network Tester |
| [ethtool](https://mirrors.edge.kernel.org/pub/software/network/ethtool/) | GPL-2.0-only | Link details in Network Tester |
| [iproute2](https://wiki.linuxfoundation.org/networking/iproute2) | GPL-2.0-only | Test ports in Network Tester |
| [wpa_supplicant](https://w1.fi/wpa_supplicant/) | BSD-3-Clause | 802.1X in Network Tester |
| [XZ Utils](https://tukaani.org/xz/) | 0BSD AND LGPL-2.1-or-later | Unpacks images in USB and Drives |
| [Zstandard](https://github.com/facebook/zstd) | BSD-3-Clause OR GPL-2.0-only | Unpacks images in USB and Drives |
| [pigz](https://zlib.net/pigz/) | Zlib | Packs backups in USB and Drives |
| [dosfstools](https://github.com/dosfstools/dosfstools) | GPL-3.0-or-later | Formats drives in USB and Drives |
| [exfatprogs](https://github.com/exfatprogs/exfatprogs) | GPL-2.0-or-later | Formats drives in USB and Drives |
| [smartmontools](https://www.smartmontools.org) | GPL-2.0-or-later | The health of a disk in USB and Drives |
| [HIDAPI](https://github.com/libusb/hidapi) | BSD-3-Clause OR GPL-3.0-only | Talks to a Stream Deck |
| [DejaVu Fonts](https://dejavu-fonts.github.io) | Bitstream-Vera | Symbols on Stream Deck keys |
| [Chromium](https://www.chromium.org) | BSD-3-Clause | Shows the tools on a device's own screen |
| [Cage](https://github.com/cage-kiosk/cage) | MIT | Runs the browser full screen |
| [seatd](https://sr.ht/~kennylevinsen/seatd/) | MIT | Gives Cage the screen |
| [wayvnc](https://github.com/any1/wayvnc) | ISC | The device's screen in the console |
| [wlr-randr](https://sr.ht/~emersion/wlr-randr/) | MIT | Turns the screen |
| [uv](https://github.com/astral-sh/uv) | MIT OR Apache-2.0 | Installs each tool's Python packages |

## Online services, used when a tool asks them

| Project | Licence | What for |
|---|---|---|
| [National Weather Service](https://www.weather.gov) | Public domain | Forecast and warnings in Map |
| [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu) | Public domain, credit asked for | Radar in the United States in Map |
| [RainViewer](https://www.rainviewer.com/api.html) | Personal and educational use only | Radar elsewhere in Map |
| [Open-Meteo](https://open-meteo.com) | CC-BY-4.0, non-commercial use only | Forecast elsewhere in Map |
| [adsb.lol](https://adsb.lol) | ODbL-1.0 | Aircraft in Map |
| [CelesTrak](https://celestrak.org) | Free to use | Satellite orbits in Map |
| [NOAA Space Weather Prediction Center](https://www.swpc.noaa.gov) | Public domain | Radio conditions in Map |
| [USGS Earthquake Hazards Program](https://earthquake.usgs.gov) | Public domain | Earthquakes in Map |

## Projects DDT works with or learned from

| Project | Licence | What for |
|---|---|---|
| [Home Assistant](https://github.com/home-assistant/core) | Apache-2.0 | Workbench, Media, Power Monitor and the Home Assistant screen |
| [Tasmota](https://github.com/arendst/Tasmota) | GPL-3.0-only | Smart Devices and Board Programmer. Its list of I2C devices was a source for the reference table |
| [WLED](https://github.com/wled/WLED) | EUPL-1.2 | Smart Devices and Board Programmer |
| [Bambuddy](https://github.com/maziggy/bambuddy) | AGPL-3.0-only | The Bambuddy screen shows a server you run |
| [IoTaWatt](https://github.com/boblemaire/IoTaWatt) | GPL-3.0-only | Power Monitor |
| [NanoVNA, NanoVNA-H and tinySA firmware](https://github.com/ttrftech/NanoVNA) | GPL-3.0 | Antenna Analyzer follows their serial commands |
| [canable2-fw and candleLight](https://github.com/normaldotcom/canable2-fw) | MIT and GPL | Vehicle and Bus Monitor follow their serial and USB commands |
| [IRremoteESP8266](https://github.com/crankyoldgit/IRremoteESP8266) | LGPL-2.1 | The names Tasmota has for infrared protocols |
| BodgeHub Modbus profiles | MIT | The layout of DDT's register maps, and a source for the Riden map |
| [KiCad libraries](https://gitlab.com/kicad/libraries) | CC-BY-SA-4.0 with an exception for designs | A source to check pinouts against in Bench Reference |
| [Adafruit I2C address list](https://github.com/adafruit/I2C_Addresses) | MIT | A source for the address table in Bench Reference |
| [Raspberry Pi Imager](https://github.com/raspberrypi/rpi-imager) | Apache-2.0 | Its list of systems, and the first-start files in USB and Drives |
| [Wireshark](https://www.wireshark.org) | GPL-2.0-or-later | Opens what Network Tester captures |

## Python packages

Installed from PyPI at the versions in each `uv.lock`, for the console and the tools named. Each brings its licence with it.

| Package | Version | Licence | Used by |
|---|---|---|---|
| [aioesphomeapi](https://esphome.io/) | 46.12.0 | MIT | console |
| [aiohappyeyeballs](https://github.com/aio-libs/aiohappyeyeballs) | 2.7.1 | PSF-2.0 | console |
| [ajsonrpc](https://github.com/pavlov99/ajsonrpc) | 1.2.0 | MIT | console |
| [annotated-doc](https://github.com/fastapi/annotated-doc) | 0.0.7 | MIT | 21 of DDT's parts |
| [annotated-types](https://github.com/annotated-types/annotated-types) | 0.8.0 | MIT | 21 of DDT's parts |
| [anyio](https://github.com/agronholm/anyio) | 4.16.0 | MIT | 24 of DDT's parts |
| [argcomplete](https://github.com/kislyuk/argcomplete) | 3.9.1 | Apache Software License | console |
| [async-interrupt](https://github.com/bluetooth-devices/async_interrupt) | 1.2.2 | Apache-2.0 | console |
| [bitstring](https://github.com/scott-griffiths/bitstring) | 5.0.0 | MIT | console |
| [bleak](https://github.com/hbldh/bleak) | 3.0.2 | MIT | console |
| [bottle](https://github.com/bottlepy/bottle) | 0.13.5 | MIT | console |
| [brotli](https://github.com/google/brotli) | 1.2.1 | MIT | console |
| [cbor2](https://github.com/agronholm/cbor2) | 6.3.0 | MIT | console |
| [certifi](https://github.com/certifi/python-certifi) | 2026.11.20 | MPL-2.0 | bambuddy, console, home-assistant, map, media, printcorral |
| [cffi](https://github.com/python-cffi/cffi) | 2.1.1 | MIT-0 | console, network |
| [chacha20poly1305-reuseable](https://github.com/bdraco/chacha20poly1305-reuseable) | 0.13.2 | Apache-2.0 OR BSD-3-Clause | console |
| [charset-normalizer](https://github.com/jawah/charset_normalizer/blob/master/CHANGELOG.md) | 3.5.3 | MIT | console |
| [click](https://github.com/pallets/click/) | 8.5.0 | BSD-3-Clause | console |
| [click](https://github.com/pallets/click/) | 8.5.1 | BSD-3-Clause | 23 of DDT's parts |
| [colorama](https://github.com/tartley/colorama) | 0.4.6 | BSD License | console |
| [crcmod](http://crcmod.sourceforge.net/) | 1.7 | MIT | console |
| [cryptography](https://github.com/pyca/cryptography/) | 50.0.2 | Apache-2.0 OR BSD-3-Clause | console |
| [cryptography](https://github.com/pyca/cryptography/) | 51.0.1 | Apache-2.0 OR BSD-3-Clause | network |
| [dbus-fast](https://github.com/bluetooth-devices/dbus-fast) | 5.2.0 | MIT | console |
| [esp-pylib](https://github.com/espressif/esp-pylib/) | 1.2.1 | Apache-2.0 | console |
| [esphome](https://github.com/esphome/esphome) | 2026.10.2 | MIT | console |
| [esphome-glyphsets](https://github.com/esphome/esphome-glyphsets) | 0.2.0 | Apache Software License 2.0 | console |
| [esptool](https://github.com/espressif/esptool/) | 5.4.0 | GPLv2+ | console |
| [fastapi](https://github.com/fastapi/fastapi) | 0.168.0 | MIT | console |
| [fastapi](https://github.com/fastapi/fastapi) | 0.168.3 | MIT | bus-monitor, launcher, power-monitor, stream-deck, workbench |
| [fastapi](https://github.com/fastapi/fastapi) | 0.168.4 | MIT | 15 of DDT's parts |
| [filelock](https://github.com/tox-dev/filelock) | 4.5.3 | MIT | console |
| [freetype-py](https://github.com/rougier/freetype-py) | 2.5.1 | BSD License | console |
| [gpiod](https://git.kernel.org/pub/scm/libs/libgpiod/libgpiod.git) | 2.6.0 | LGPL-2.1-or-later | header, remote |
| [h11](https://github.com/python-hyper/h11) | 0.16.0 | MIT | 24 of DDT's parts |
| [httpcore](https://github.com/encode/httpcore) | 1.0.9 | BSD-3-Clause | bambuddy, console, home-assistant, map, media, printcorral |
| [httptools](https://github.com/MagicStack/httptools) | 0.9.0 | MIT | console |
| [httpx](https://github.com/encode/httpx) | 0.29.0 | BSD-3-Clause | bambuddy, console, home-assistant, map, media, printcorral |
| [idna](https://github.com/kjd/idna) | 3.22 | BSD-3-Clause | 24 of DDT's parts |
| [ifaddr](https://github.com/pydron/ifaddr) | 0.2.0 | MIT | console |
| [inflate64](https://github.com/miurahr/inflate64) | 1.0.4 | LGPL-2.1-or-later | console |
| [intelhex](https://github.com/python-intelhex/intelhex) | 2.3.0 | BSD | console |
| [jinja2](https://github.com/pallets/jinja/) | 3.1.6 | BSD License | console |
| [markdown-it-py](https://github.com/executablebooks/markdown-it-py) | 4.3.0 | MIT License | console |
| [markupsafe](https://github.com/pallets/markupsafe/) | 3.0.4 | BSD-3-Clause | console |
| [marshmallow](https://github.com/marshmallow-code/marshmallow) | 4.4.0 | MIT | console |
| [mdurl](https://github.com/executablebooks/mdurl) | 0.1.2 | MIT License | console |
| [multivolumefile](https://github.com/miurahr/multivolume) | 0.2.3 | LGPL-2.1+ | console |
| [ninja](https://github.com/scikit-build/ninja-python-distributions) | 1.13.2 | Apache-2.0 | console |
| [noiseprotocol](https://github.com/plizonczyk/noiseprotocol) | 0.3.1 | MIT | console |
| [numpy](https://github.com/numpy/numpy) | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | scope, thermal |
| [opentelemetry-api](https://github.com/open-telemetry/opentelemetry-python) | 1.46.1 | Apache-2.0 | console |
| [opentelemetry-api](https://github.com/open-telemetry/opentelemetry-python) | 1.46.2 | Apache-2.0 | 20 of DDT's parts |
| [packaging](https://github.com/pypa/packaging) | 26.4 | Apache-2.0 OR BSD-2-Clause | bus-monitor |
| [paho-mqtt](https://github.com/eclipse-paho/paho.mqtt.python) | 1.6.1 | EPL-2.0 OR BSD-3-Clause | console |
| [paho-mqtt](https://github.com/eclipse-paho/paho.mqtt.python) | 2.2.0 | EPL-2.0 OR BSD-3-Clause | bus-monitor, devices, power-monitor |
| [pillow](https://github.com/python-pillow/Pillow) | 13.0.0 | MIT-CMU | camera, console, launcher, stream-deck |
| [pip](https://github.com/pypa/pip) | 26.3.1 | MIT | console |
| [platformdirs](https://github.com/tox-dev/platformdirs) | 4.12.3 | MIT | console |
| [platformio](https://platformio.org) | 6.2.0 | Apache Software License | console |
| [protobuf](https://developers.google.com/protocol-buffers/) | 7.37.0 | BSD-3-Clause | console |
| [psutil](https://github.com/giampaolo/psutil) | 7.2.2 | BSD-3-Clause | console |
| [puremagic](https://github.com/cdgriffith/puremagic) | 2.2.0 | MIT | console |
| [py7zr](https://github.com/miurahr/py7zr) | 1.1.3 | LGPL-2.1-or-later | console |
| [pybcj](https://github.com/miurahr/pybcj) | 1.0.8 | LGPL-2.1-or-later | console |
| [pycparser](https://github.com/eliben/pycparser) | 3.12 | BSD-3-Clause | console, network |
| [pycryptodomex](https://github.com/Legrandin/pycryptodome/) | 3.24.2 | BSD, Public Domain | console |
| [pydantic](https://github.com/pydantic/pydantic) | 2.14.4 | MIT | 21 of DDT's parts |
| [pydantic-core](https://github.com/pydantic/pydantic/tree/main/pydantic-core) | 2.50.5 | MIT | 21 of DDT's parts |
| [pyelftools](https://github.com/eliben/pyelftools.git) | 0.33 | Public domain | console |
| [pygments](https://github.com/pygments/pygments) | 2.21.0 | BSD-2-Clause | console |
| [pymodbus](https://github.com/pymodbus-dev/pymodbus) | 3.16.3 | BSD-3-Clause | bus-monitor, power-monitor |
| [pyparsing](https://github.com/pyparsing/pyparsing.git) | 3.3.3 | MIT | console |
| [pyppmd](https://github.com/miurahr/pyppmd) | 1.3.3 | LGPL-2.1-or-later | console |
| [pyserial](https://github.com/pyserial/pyserial) | 3.5 | BSD | bus-monitor, console, nfc, power-monitor, vehicle |
| [python-can](https://github.com/hardbyte/python-can) | 4.6.1 | LGPL-3.0-only | bus-monitor |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | 1.2.4 | BSD-3-Clause | console |
| [python-multipart](https://github.com/Kludex/python-multipart) | 0.0.34 | Apache-2.0 | console |
| [pyyaml](https://github.com/yaml/pyyaml) | 6.0.3 | MIT | console |
| [reedsolo](https://github.com/tomerfiliba/reedsolomon) | 1.7.0 | Public Domain | console |
| [requests](https://github.com/psf/requests) | 2.34.2 | Apache-2.0 | console |
| [resvg-py](https://github.com/baseplate-admin/resvg-py) | 0.5.0 | MIT | console, stream-deck |
| [rich](https://github.com/Textualize/rich) | 15.0.0 | MIT | console |
| [rich-click](https://github.com/ewels/rich-click) | 1.9.9 | MIT | console |
| [ruamel-yaml](https://sourceforge.net/p/ruamel-yaml/code/ci/default/tree/) | 0.19.1 | MIT | console |
| [ruamel-yaml-clib](https://sourceforge.net/p/ruamel-yaml-clib/code/ci/default/tree/) | 0.2.15 | MIT | console |
| [semantic-version](https://github.com/rbarrois/python-semanticversion) | 2.10.0 | BSD | console |
| [sgp4](https://github.com/brandon-rhodes/python-sgp4) | 2.27 | MIT | map |
| [smbus2](https://github.com/kplindegaard/smbus2) | 0.6.1 | MIT | bus-monitor, power-monitor |
| [smp](https://github.com/JPHutchins/smp) | 4.2.0 | Apache-2.0 | console |
| [smpclient](https://github.com/intercreate/smpclient.git) | 7.3.0 | Apache-2.0 | console |
| [starlette](https://github.com/Kludex/starlette) | 1.10.0 | BSD-3-Clause | bus-monitor, console, power-monitor |
| [starlette](https://github.com/Kludex/starlette) | 1.11.2 | BSD-3-Clause | 21 of DDT's parts |
| [streamdeck](https://github.com/abcminiuser/python-elgato-streamdeck) | 0.10.0 | MIT | stream-deck |
| [tabulate](https://github.com/astanin/python-tabulate) | 0.10.0 | MIT | console |
| [texttable](https://github.com/foutaise/texttable/) | 1.7.5 | MIT | console |
| [tibs](https://github.com/scott-griffiths/tibs) | 2.0.2 | MIT License | console |
| [typing-extensions](https://github.com/python/typing_extensions) | 4.16.0 | PSF-2.0 | 24 of DDT's parts |
| [typing-inspection](https://github.com/pydantic/typing-inspection) | 0.4.5 | MIT | 21 of DDT's parts |
| [tzdata](https://github.com/python/tzdata) | 2026.6 | Apache-2.0 | console |
| [tzlocal](https://github.com/regebro/tzlocal) | 5.4.4 | MIT | console |
| [urllib3](https://github.com/urllib3/urllib3/blob/main/CHANGES.rst) | 2.8.0 | MIT | console |
| [uvicorn](https://github.com/Kludex/uvicorn) | 0.57.0 | BSD-3-Clause | console |
| [uvicorn](https://github.com/Kludex/uvicorn) | 0.58.0 | BSD-3-Clause | 23 of DDT's parts |
| [uvloop](https://github.com/MagicStack/uvloop) | 0.24.0 | MIT License | console |
| [voluptuous](https://github.com/alecthomas/voluptuous) | 0.16.0 | BSD-3-Clause | console |
| [watchfiles](https://github.com/samuelcolvin/watchfiles) | 1.3.0 | MIT | console |
| [websockets](https://github.com/python-websockets/websockets) | 17.4 | BSD-3-Clause | 7 of DDT's parts |
| [wrapt](https://github.com/GrahamDumpleton/wrapt) | 1.17.3 | BSD | bus-monitor |
| [wsproto](https://github.com/python-hyper/wsproto/) | 1.3.2 | MIT | console |
| [zeroconf](https://github.com/python-zeroconf/python-zeroconf) | 0.151.5 | LGPL-2.1-or-later | console |
| [zxing-cpp](https://github.com/zxing-cpp/zxing-cpp.git) | 3.2.2 | Apache-2.0 | camera |
