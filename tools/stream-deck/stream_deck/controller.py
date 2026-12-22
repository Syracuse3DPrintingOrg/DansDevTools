"""The only module that talks to the deck (python-elgato-streamdeck).

One thread drives the deck: it opens it (and waits, without exiting, while
none is plugged in), follows the launcher's screen, draws the faces that
changed and handles presses. The library's reader thread only queues key
events; HTTP runs in a worker, so a slow tool never freezes the keys.

The traps it keeps clear of are in the Skills Library's streamdeck-pi
skill: paint only inside `with deck:`; close a deck that opened but failed
to reset; reset a deck at the USB level after three failed opens; stop
between images, never in the middle of one; and a watchdog that exits 70
when a HID write hangs, for systemd to restart.
"""

from __future__ import annotations

import faulthandler
import fcntl
import logging
import os
import queue
import threading
import time
from pathlib import Path

from . import layout, render
from .icons import Icons
from .settings import Settings, Status
from .world import World

log = logging.getLogger("stream_deck")

HOLD_SECONDS = 1.5
NOTE_SECONDS = 2.0
SPIN_AFTER = 0.3             # a press that is answered sooner never shows that it was waited for
SPIN_FPS = 8
PRESS_MOST = 25.0
WATCHDOG_SECONDS = 30.0
USBDEVFS_RESET = 0x5514


def usb_reset() -> bool:
    """Reset every Elgato device at the USB level (plugdev may open the node). True if one was reset."""
    done = False
    for dev in Path("/sys/bus/usb/devices").glob("*"):
        try:
            if (dev / "idVendor").read_text().strip() != "0fd9":
                continue
            bus, num = int((dev / "busnum").read_text()), int((dev / "devnum").read_text())
            with open(f"/dev/bus/usb/{bus:03d}/{num:03d}", "wb") as node:
                fcntl.ioctl(node, USBDEVFS_RESET, 0)
            done = True
        except (OSError, ValueError):
            continue
    return done


class Controller(threading.Thread):
    def __init__(self, settings: Settings, status: Status, world: World, layouts: layout.Layouts, icons: Icons) -> None:
        super().__init__(name="deck", daemon=True)
        self.settings, self.status, self.world, self.layouts, self.icons = settings, status, world, layouts, icons
        self.stopping = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.stamp = time.monotonic()
        self.driving = False
        self.failed_opens = 0
        self.last_reset = 0.0

    # Running ------------------------------------------------------------------

    def stop(self) -> None:
        self.stopping.set()
        self.join(timeout=5)

    def run(self) -> None:
        threading.Thread(target=self._watchdog, name="deck-watchdog", daemon=True).start()
        wait = 2.0
        while not self.stopping.is_set():
            self.stamp = time.monotonic()
            deck = self._open()
            if deck is None:
                self.stopping.wait(wait)
                wait = min(wait * 1.5, 10.0)
                continue
            wait = 2.0
            try:
                self._drive(deck)
            except Exception as err:  # the deck went away, or a write failed
                log.warning("deck stopped: %s", err)
                self.status.set(problem=f"The deck stopped: {err}")
            finally:
                self.driving = False
                self._close(deck)
                self.status.set(deck=None)

    def _watchdog(self) -> None:
        while not self.stopping.wait(5):
            if self.driving and time.monotonic() - self.stamp > WATCHDOG_SECONDS:
                log.error("the deck has not answered for %.0f s; exiting for a restart", WATCHDOG_SECONDS)
                faulthandler.dump_traceback(all_threads=True)
                os._exit(70)

    def _open(self):
        try:
            from StreamDeck.DeviceManager import DeviceManager
            decks = [d for d in DeviceManager().enumerate() if d.is_visual()]
        except Exception as err:  # no libhidapi, or USB unreadable
            self.status.set(problem=f"Cannot look for a deck: {err}")
            return None
        if not decks:
            self.status.set(deck=None, problem="")
            return None
        deck = decks[0]
        try:
            deck.open()
        except Exception as err:
            return self._open_failed(err)
        try:
            deck.reset()
            deck.set_brightness(self.settings.get()["brightness"])
            info = {"type": deck.deck_type(), "keys": deck.key_count(), "layout": list(deck.key_layout()),
                    "serial": _safe(deck.get_serial_number), "firmware": _safe(deck.get_firmware_version),
                    "size": deck.key_image_format()["size"][0]}
        except Exception as err:
            # Close it, or the open handle keeps the interface claimed for good.
            self._close(deck)
            return self._open_failed(err)
        self.failed_opens = 0
        log.info("opened %s (%d keys)", info["type"], info["keys"])
        self.status.set(deck=info, problem="")
        return deck

    def _open_failed(self, err):
        self.failed_opens += 1
        self.status.set(problem=f"The deck would not open: {err}")
        if self.failed_opens >= 3 and time.monotonic() - self.last_reset > 60:
            self.last_reset = time.monotonic()
            if usb_reset():
                log.warning("reset the deck at the USB level after %d failed opens", self.failed_opens)
            self.failed_opens = 0
        return None

    @staticmethod
    def _close(deck) -> None:
        try:
            with deck:
                deck.close()
        except Exception:
            pass

    # Driving one deck -----------------------------------------------------------

    def _drive(self, deck) -> None:
        from StreamDeck.ImageHelpers import PILHelper

        slots, size = deck.key_count(), deck.key_image_format()["size"][0]
        world, layouts = self.world, self.layouts
        deck.set_key_callback(lambda _d, key, pressed: self.events.put((key, pressed, time.monotonic())))
        place, page = "home", 0
        drawn: dict[int, tuple] = {}
        notes: dict[int, tuple[str, float]] = {}
        held: dict[int, tuple[float, tuple]] = {}
        out: dict = {}                       # the press that a tool has not answered yet: {"slot", "action", "since"}
        seen = None                          # the launcher's screen, as it was last
        settings_version = self.settings.version
        last_press, dimmed = time.monotonic(), False
        self.driving = True

        def fire(slot: int, action: tuple):
            """Do what a key asks, away from this thread: a tool may take seconds, and the other keys go on."""
            mine = out["press"] = {"slot": slot, "action": action, "since": time.monotonic()}

            def job():
                try:
                    note = self.device_press(action[1]) if action[0] == "device" else world.press(action[1], action[2])
                except Exception:
                    log.exception("while pressing a key")
                    note = "Did not work"
                if note:
                    notes[slot] = (note, time.monotonic())
                if out.get("press") is mine:
                    out.pop("press")
            threading.Thread(target=job, name="deck-press", daemon=True).start()

        while not self.stopping.is_set():
            now = self.stamp = time.monotonic()
            reader = getattr(deck, "_read_thread", None)
            if not deck.connected() or (reader is not None and not reader.is_alive()):
                raise RuntimeError("the deck was unplugged")
            cfg, device = self.settings.get(), world.now()

            # The screen moved on, by a touch or by a key here: the deck shows that tool's keys, if it has any.
            if world.screen != seen:
                if seen is not None and world.screen:
                    place, page = f"tool:{device.open}" if device.open else "home", 0
                seen = world.screen
            world.want(layouts.tools_on(slots, place))
            showing = place if layouts.exists(slots, place, device) else "home"
            if showing == "home" and place != "home":
                world.want(layouts.tools_on(slots, "home"))
            pages = layouts.pages(slots)
            kept, asked, _ = layouts.page(slots, showing, device)
            keys, page, _ = layout.lay(showing, kept, slots, page, device, pages, self.icons, asked)
            press = out.get("press")
            if press and now - press["since"] > PRESS_MOST:
                out.pop("press", None)
                press = None

            # Presses
            while True:
                try:
                    phys, pressed, at = self.events.get_nowait()
                except queue.Empty:
                    break
                slot = layout.physical(phys, slots, cfg["turned"])
                if not pressed:
                    held.pop(slot, None)
                    continue
                last_press = now
                if dimmed:
                    continue                 # the first press only wakes the deck
                key = keys[slot] if slot < len(keys) else layout.Key()
                act = key.action
                if not act:
                    continue
                if act[0] == "open":
                    place, page = f"tool:{act[1]}", 0
                    world.want([act[1]])
                    self.world.pool.submit(world.device.show, act[1])
                    break                    # what is pressed next is for the new keys
                if act[0] == "go":
                    if act[1] == "home" and device.open:
                        self.world.pool.submit(world.device.show, "")
                    place, page = act[1], 0
                    break
                if act[0] == "more":
                    page = act[1]
                    break
                if act == ("device", "sleep"):
                    last_press = -1e9
                elif press or out.get("press"):
                    if out["press"]["slot"] != slot:
                        notes[slot] = ("Wait", now)
                elif key.look.hold:
                    held[slot] = (at, act)
                else:
                    fire(slot, act)

            for slot, (started, act) in list(held.items()):
                if (keys[slot].action if slot < len(keys) else ()) != act:
                    held.pop(slot)           # it is another key now
                elif now - started >= HOLD_SECONDS:
                    held.pop(slot)
                    if not out.get("press"):
                        fire(slot, act)

            # Brightness and dimming
            if self.settings.version != settings_version:
                settings_version = self.settings.version
                drawn.clear()
                dimmed = False
                with deck:
                    deck.set_brightness(cfg["brightness"])
            asleep = last_press < 0
            idle = asleep or cfg["dim_after"] and now - last_press > cfg["dim_after"] * 60
            if idle and not dimmed:
                dimmed = True
                with deck:
                    deck.set_brightness(0 if asleep else cfg["dim_to"])
            elif dimmed and not idle:
                dimmed = False
                with deck:
                    deck.set_brightness(cfg["brightness"])

            # Faces that changed
            for slot in range(slots):
                key = keys[slot] if slot < len(keys) else layout.Key()
                note, at = notes.get(slot, ("", 0.0))
                if note and now - at > NOTE_SECONDS:
                    notes.pop(slot, None)
                    note = ""
                fill = round(min(1.0, (now - held[slot][0]) / HOLD_SECONDS), 1) or 0.1 if slot in held else 0.0
                busy = -1
                if press and press["slot"] == slot and press["action"] == key.action and now - press["since"] > SPIN_AFTER:
                    busy = int(now * SPIN_FPS) % render.BUSY_FRAMES
                look = (key.look, note, fill, busy, cfg["turned"])
                if drawn.get(slot) == look:
                    continue
                img = render.face(key.look, size, self.icons, fill=fill, note=note, busy=busy)
                if cfg["turned"]:
                    img = img.rotate(180)
                native = PILHelper.to_native_key_format(deck, img)
                with deck:
                    deck.set_key_image(layout.physical(slot, slots, cfg["turned"]), native)
                drawn[slot] = look
            self.status.set(place=showing, page=page)
            world.changed.wait(0.05)
            world.changed.clear()
        # A planned stop: leave the keys lit until the next start paints them.

    def device_press(self, what: str) -> str:
        """What the device itself does at a key."""
        from .links import LinkError
        world, cfg = self.world, self.settings.get()
        if what in ("brighter", "dimmer"):
            level = max(10, min(100, cfg["brightness"] + (20 if what == "brighter" else -20)))
            self.settings.save({"brightness": level})
            return f"{level} %"
        try:
            if what == "screenshot":
                world.device.device("screenshot", {})
                return "Saved"
            if what == "screen":
                world.device.device("device/screen", {"on": world.screen_off})
                world.screen_off = not world.screen_off
                world.changed.set()
        except LinkError as err:
            return str(err)
        return ""


def _safe(fn) -> str:
    try:
        return str(fn())[:40]
    except Exception:
        return ""
