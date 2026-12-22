# NFC Tags

Hold a tag to the reader and see what it is and what is on it, in words. Write
one, or a whole roll of them, and each is read back and compared before it says
PASS.

The screen is at `http://<device>:8900/panel`. `/panel?demo=1` runs all of it
with a made-up reader and a drawer of made-up tags.

## The pages

| Page | What it does |
|---|---|
| Read | What the tag is, how big, what is on it (a web address, text, a Wi-Fi network, a contact, an app, a Home Assistant tag), whether it is locked or has a password, and every byte of its memory. Copy, erase, lock and password are here |
| Write | A web address, a Wi-Fi network, a contact, a phone number, text or a Home Assistant tag, with the room it takes counted as you type |
| Stack | One tag after another without touching the screen: the same on each, a number that counts up (`https://example.com/bin/{n}`), or the rows of a CSV file (`{Bin}`). PASS or FAIL in large letters, with a tone, and a log with each tag's number |
| Tags | Every tag seen, with the names you give them, and every change made |

## The reader

| Part | About | Notes |
|---|---|---|
| PN532 module, Elechouse V3 or V4 or a copy | $8 to $24 | A square board with a printed coil. The RC522, PN5180 and PN7160 are other chips and do not work here |
| USB serial adapter, 3.3 V | $3 to $15 | Only when the header is not to be used |

Prices are for the United States in December 2026.

| Module | On the header | On a USB adapter |
|---|---|---|
| Switches | 1 on, 2 off | both off |
| VCC | pin 1 (3.3 V, never 5 V) | 3.3 V or 5 V |
| GND | pin 6 | GND |
| SDA or TXD | pin 3 | RXD |
| SCL or RXD | pin 5 | TXD |

The screen asks once whether what it found is the reader. On I2C the PN532
answers at 0x24, and so do common I/O expanders (PCF8574, MCP23017, TCA9555):
what a reader is sent would switch their outputs. If such a chip takes the
reader's place later, tap Forget This Reader under More first. On USB, opening
a port restarts many boards. An adapter with a serial number of its own is
found again by itself; a CH340 has none and is asked for each time.

## Which tags

| Kind | Read | Write | Lock | Password |
|---|---|---|---|---|
| NTAG213, 215, 216 | yes | 137, 492, 868 bytes | yes | yes |
| MIFARE Ultralight | yes | yes | yes | no |
| Ultralight EV1 and C, NTAG203 and other NFC Forum Type 2 tags | yes | yes | no | no |
| MIFARE Classic 1K | with the keys NXP publishes | 716 bytes | yes | no |
| Phones, bank cards, FeliCa, Type B | named only | no | no | no |
| 125 kHz cards (T5577, EM4100, HID Prox), ISO 15693 | no | no | no | no |

iPhones and some Android phones cannot read MIFARE Classic. NTAG stickers work
with all of them.

## What it does not do

- It does not look for keys. A MIFARE Classic sector is tried with the factory
  key and the two keys NXP publishes for NFC tags. A card with keys of its own
  is somebody's access card, and is left alone.
- It does not write a card's number (its UID), so a copy is a copy of what is
  on a tag, never of the tag.
- It does not guess passwords. An NTAG can be set to lock itself for ever after
  a few wrong ones, so each is said once, and only when somebody types it.

## Good to know

- **Locking cannot be undone.** On an NTAG21x the lock also shuts its settings,
  unless you turn that off, so that a stranger cannot put a password on the
  locked tag and hide what it says.
- An NTAG's password is four bytes, sent in the open. It keeps honest people
  out.
- A tag that leaves the reader half way reads as empty, not as nonsense, and
  the work goes on when it is put back.
- Two tags on the reader stop any writing: the next sticker on a roll counts.
- A Wi-Fi password on a tag can be read by anybody who holds a phone to it. This
  device's own list does not keep it.

## Setting it up

```
ddt fly nfc <device>
ddt allow-writes nfc <device>
```

I2C has to be on (`dtparam=i2c_arm=on` in `/boot/firmware/config.txt`, and
`i2c-dev` in `/etc/modules-load.d`). The list of tags is in `/var/lib/nfc`.

## The first hour with the reader

The tool was written from NXP's manuals and tested against a chip and tags made
from them, not against the parts. On the day the reader arrives, in this order:

1. With the reader unplugged, open the Read page. It says no reader is connected.
2. Set the switches to 1 on and 2 off, wire it with the device switched off, and
   switch it on. Within three seconds the page asks whether it is the reader.
   If it does not, look at address 0x24 in Pins and Buses.
3. Tap It Is the Reader. Within a second the bar says Reader ready. If it says
   the answers arrive damaged, shorten the wires: a Raspberry Pi's I2C has
   trouble with parts that hold the clock line, and this one does as it wakes.
4. Leave the page open for ten minutes with no tag. The reader stays ready.
5. Hold an NTAG213, an NTAG215 and a MIFARE Classic card to it, one by one. Each
   is named, and its number matches what a phone app shows.
6. Write a web address on the NTAG213 and open it with an Android phone and an
   iPhone. Write the Wi-Fi card and join from it with an Android phone.
7. Write to the MIFARE Classic card and read it with an Android phone. Erase it
   and write it again.
8. Take a tag away in the middle of writing a long text to an NTAG215. The page
   asks for it back, and goes on when it is there.
9. Lay two stickers on the reader. It says so, and writes neither.
10. Set a password on a spare NTAG213, take it away, put it back, open it and
    remove the password. Then set it for reading too, and do it again.
11. Lock one spare sticker, and one spare MIFARE Classic card. Check with a
    phone that both can be read and neither can be written.
12. Write a stack of five with Numbers, and time one tag.
13. Unplug a wire while a tag is on the reader, and put it back.

## For developers

`pn532.py` speaks to the chip, `tags.py` knows the tags, `ndef.py` what is on
them, and `bench.py` is the thread that owns the reader. `pretend.py` imitates
the chip and the tags at the level of their frames and memory. The tests need no
hardware:

```bash
uv run pytest -q
```
