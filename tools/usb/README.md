# USB and Drives

Plug anything into the device's USB sockets and know what it is and whether
it is any good. For memory cards, sticks and disks it is also a tester, an
imager and a copier.

The screen is at `http://<device>:8880/panel`. `/panel?demo=1` runs all of it
on made-up drives, sixty times faster than life.

## The pages

| Page | What it answers |
|---|---|
| USB | What is in each socket, drawn as the sockets are: what it is, how fast it runs against how fast it could, the power it asks for, its driver, and which tool is using it. A device that does not start, drops out or draws too much shows in red, with what to do |
| Drives | Every stick, card and disk: size, what is on it, one large word from its last test, and its own health report where it has one. Look inside, copy files, erase, eject |
| Test | Is it real, is it healthy, is it fast |
| Write | An image onto a drive, read back and compared, with the first-start settings of Raspberry Pi OS |
| Copy | A drive into an image file, an image back onto a drive, or one drive onto another |
| Log | What came and went, the kernel's USB errors in words, and every test and image with its result |

## The tests

| Test | What it does | Changes the drive |
|---|---|---|
| Quick Test | Writes marked blocks over the whole claimed size and reads them back. Finds a fake, and says how much it really holds. Minutes | Erases it |
| Full Test | Writes and reads every block, draws the speed over the drive and shows the bad places. Hours for a big card | Erases it |
| Check Without Changes | Reads every block | No |
| Speed Test | Steady writing and reading, and 4 KiB at random places, against Class 10, U1, U3, V30, V60, V90, A1 and A2 | Erases it |

A card with less memory than it claims either wraps round or loses what is
written past its end. The quick test writes the first W blocks without a gap
and one block at every multiple of W, where W is about the square root of the
number of blocks. Wherever the real end is, one of the later blocks lands on
one of the first, and the number written in it says how far off it is. So a
wrap shows at any size, not only at powers of two.

The classes are what was measured through this socket and reader, not a
certificate. A card reader on USB 2 tops out near 40 MB/s.

## Images

They come from the list Raspberry Pi Imager uses, Home Assistant's releases,
Debian's and Ubuntu's installers, the device's Files, or another drive.
`.img`, `.iso`, `.xz`, `.gz`, `.zst` and `.zip` are unpacked as they are
written.

- A download counts once it matches the SHA-256 its project publishes, of the
  file or of what it unpacks to. It then stays on the device for the next card.
- Every byte is read back from the drive and compared.
- The beginning of the drive is blanked first and written last, so one that
  was stopped or pulled half way looks empty instead of starting halfway.

First-start settings (host name, user, SSH key, Wi-Fi, time zone, keyboard)
are stored the way each image takes them, as its list says: cloud-init files
for Raspberry Pi OS from Debian 13 on, `firstrun.sh` for the Legacy ones.
Passwords are kept in memory for the next card and never written to the
device. As with Raspberry Pi Imager, the Wi-Fi password is on the card as
typed.

## Backups

A backup is a packed image of the drive as far as its last partition, on
another drive or on the device. How big it will be is worked out from samples
first. When it is done it is unpacked and compared. Places that cannot be
read are gone round, filled with zeros and counted, so a failing card can
still be saved. A drive with a GPT is taken whole.

## What can never be written to

The page opens no drive. A root service with a fixed set of commands does, and
it decides again each time:

1. The drive is a whole disk whose place in the kernel's device tree is on USB.
   The service's unit may open SCSI disks only, so the card slot, built-in
   storage and NVMe are out of reach altogether.
2. The device does not run from it: not its root, boot or swap, not through an
   overlay or a mapped disk. If the root cannot be told, nothing is written.
3. Nothing on it is mounted, by any service. The drive is opened so that the
   kernel refuses as well (`O_EXCL`).
4. It is the drive that was chosen: size, serial number, model and the number
   the kernel gives each disk every time one appears. A swapped stick is
   refused.

All of it is asked of the open descriptor the data then goes through.

A drive that Files on the home screen has open is left alone, and the page
says so. Take it out, put it back in, and use it here first.

## Setting it up

```
ddt fly usb <device>
ddt allow-writes usb <device>    # a Dev device only
```

Without writes it shows what is plugged in, checks without changing, looks
inside, backs up to the device and ejects.

Which of the kernel's ports is which socket is not something a Raspberry Pi
says. The picture starts with the usual numbers for a Raspberry Pi 4 and says
that they are not checked. **Check the Sockets** on the USB page settles it: plug
any device into each socket once.

## Not from here

- Partitions are not resized: a backup leaves out the empty end of a card, not
  the empty space inside its last partition.
- Drives of more than 2 TB are tested, written and erased, but not formatted.
- Images have to fit on the device before they are written, with 512 MB to
  spare. A bigger one can be written from a second drive.

## For developers

`usb_drives/root/` runs as root, on the standard library: `guard.py` decides
which drive, `engine.py` tests, `imaging.py` writes and copies, `fat.py` stores
the first-start files, `helper.py` is the service. `pretend.py` has drives that
are fake, worn, slow or pulled, and `demo.py` puts the whole tool on them. The
tests need no drive and no network:

```bash
uv run pytest -q
```

## Notices

`usb_drives/usb_ids.tsv.gz` is made from usb.ids (http://www.linux-usb.org/usb.ids),
maintained by Stephen J. Gowdy and its contributors, used under the 3-clause
BSD licence. The first-start files follow those of Raspberry Pi Imager
(Apache-2.0).
