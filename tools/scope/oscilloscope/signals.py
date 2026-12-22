"""Drawn signals for the pretend scope: volts at the probe's tip over time. Each is worked out once as a stretch that
repeats without a seam, because twenty-four million sines a second is more than a small computer can do."""

from __future__ import annotations

import numpy as np

HUM = 60.0


def ring_in(t: np.ndarray, period: float, high: float, duty: float = 0.5, tau: float = 9e-9, ringing: float = 0.0, f_ring: float = 9e6, damp: float = 90e-9, phase: float = 0.0):
    """A square wave as a real driver makes it: edges that take a moment, and ring."""
    t = t + phase * period
    p = t % period
    up, down = p, p - duty * period
    v = np.where(p < duty * period, 1 - np.exp(-up / tau), 0.0)
    v += np.where(p >= duty * period, np.exp(-np.maximum(down, 0) / tau), 0.0)
    if ringing:
        ring = lambda q: np.where((q >= 0) & (q < 12 * damp), np.exp(-np.clip(q, 0, 12 * damp) / damp) * np.sin(2 * np.pi * f_ring * q), 0.0)  # noqa: E731
        v += ringing / high * (ring(up) * (p < duty * period) - ring(down) * (p >= duty * period))
    return high * v


def levels(t: np.ndarray, bits: list[tuple[float, float]], tau: float) -> np.ndarray:
    """Volts from [(when, level)], softened by tau."""
    when = np.array([b[0] for b in bits])
    value = np.array([b[1] for b in bits])
    i = np.clip(np.searchsorted(when, t, side="right") - 1, 0, len(bits) - 1)
    was = value[np.maximum(i - 1, 0)]
    return value[i] + (was - value[i]) * np.exp(-np.maximum(t - when[i], 0) / tau)


def uart_bits(text: bytes, baud: float, start: float, high: float = 3.3) -> list[tuple[float, float]]:
    out, at, bit = [(0.0, high)], start, 1 / baud
    for b in text:
        for v in [0] + [(b >> k) & 1 for k in range(8)] + [1]:
            out.append((at, high * v))
            at += bit
    return out


def i2c_bits(data: list[int], hz: float, start: float, high: float = 3.3) -> tuple[list, list]:
    """SCL and SDA of one write, every byte acknowledged."""
    q = 0.25 / hz
    scl, sda, at = [(0.0, high)], [(0.0, high)], start
    sda.append((at, 0.0))
    scl.append((at + q, 0.0))
    at += 2 * q
    for byte in data:
        for v in [(byte >> k) & 1 for k in range(7, -1, -1)] + [0]:
            sda.append((at, high * v))
            scl += [(at + q, high), (at + 3 * q, 0.0)]
            at += 4 * q
    sda.append((at, 0.0))
    scl.append((at + q, high))
    sda.append((at + 2 * q, high))
    return scl, sda


def _square(t):
    return ring_in(t, 1e-3, 3.3, ringing=0.8), ring_in(t, 1e-3, 3.3, ringing=0.3, phase=0.25)


def _sine(t):
    return 1.2 * np.sin(2 * np.pi * 1000 * t), 0.8 * np.sin(2 * np.pi * 1000 * t - np.pi / 4)


def _uart(t):
    bits = uart_bits(b"boot: ok\r\nadc=2047 temp=23.5C\r\n", 115200, 0.4e-3)
    return levels(t, bits, 0.12e-6), np.full_like(t, 3.3)


def _i2c(t):
    a, b = i2c_bits([0x78, 0x00, 0xAF, 0x21], 100e3, 0.15e-3), i2c_bits([0xEC, 0xF7], 100e3, 1.1e-3)
    return tuple(levels(t, one + two[1:], 0.35e-6) for one, two in zip(a, b))


def _pwm(t):
    """25 kHz with a duty that goes from 20 to 80 % and back twice a second."""
    period = 1 / 25e3
    k = np.floor(t / period)
    duty = 0.5 + 0.3 * np.sin(2 * np.pi * 2 * k * period)
    return np.where(t % period < duty * period, 5.0, 0.0), np.full_like(t, 0.0)


def _servo(t):
    return np.where(t % 0.02 < 1.5e-3, 5.0, 0.0), np.zeros_like(t)


def _ripple(t):
    """A 5 V converter at 150 kHz: a triangle, and a spike at each switching. Channel 2 sees it through a capacitor."""
    p = (t * 150e3) % 1
    tri = np.where(p < 0.4, p / 0.4, (1 - p) / 0.6) - 0.5
    ring = np.exp(-p / 0.02) * np.sin(2 * np.pi * p * 40) + 0.7 * np.where(p >= 0.4, np.exp(-(p - 0.4) / 0.02) * np.sin(2 * np.pi * (p - 0.4) * 40), 0)
    ac = 0.036 * tri + 0.022 * ring + 0.006 * np.sin(2 * np.pi * 120 * t)
    return 5.03 + ac, ac


def _clipped(t):
    return 9.0 * np.sin(2 * np.pi * 400 * t), np.zeros_like(t)


def _open(t):
    """A probe held in the air: hum from the mains, and a trace of a switching supply."""
    hum = 0.16 * np.sin(2 * np.pi * HUM * t) + 0.035 * np.sin(2 * np.pi * 3 * HUM * t + 0.7) + 0.02 * np.sin(2 * np.pi * 5 * HUM * t)
    return hum, np.zeros_like(t)


def _nothing(t):
    return np.zeros_like(t), np.zeros_like(t)


def _probe(t, tau: float, amount: float):
    """The 1 kHz output through a x10 probe whose trimmer is off: the edges overshoot or lag."""
    p = (t * 1000) % 1 / 1000
    first = p < 0.5e-3
    v = np.where(first, 2.0, 0.0)
    return v + np.where(first, 1, -1) * 2.0 * amount * np.exp(-np.where(first, p, p - 0.5e-3) / tau)


def _clock(t):
    """An 8 MHz crystal at its output leg: rounder than a logic signal, and not from rail to rail."""
    a = 2 * np.pi * 8e6 * t
    return 1.5 + 1.2 * np.sin(a) + 0.12 * np.sin(2 * a + 0.5), np.zeros_like(t)


# id: (name, what it stands for, the drawing, seconds it repeats after, whether it wants a x10 probe on channel 1, noise in volts)
SCENES = {
    "square": ("1 kHz Square Wave", "A microcontroller's pin, with ringing at the edges", _square, 1e-3, False, 0.012),
    "sine": ("Sine Waves", "Two channels an eighth of a period apart, with noise", _sine, 1e-3, False, 0.03),
    "uart": ("Serial Text", "A board that prints at 115200 baud", _uart, 5e-3, False, 0.02),
    "i2c": ("I2C Bus", "Clock on channel 1, data on channel 2", _i2c, 2e-3, False, 0.02),
    "clock": ("Crystal, 8 MHz", "A microcontroller's clock at the crystal's leg", _clock, 1e-6, True, 0.02),
    "pwm": ("Fan PWM", "25 kHz at 5 V, through a x10 probe, with a duty that moves", _pwm, 0.5, True, 0.03),
    "servo": ("Servo Signal", "A 1.5 ms pulse every 20 ms, 5 V, through a x10 probe", _servo, 0.02, True, 0.03),
    "ripple": ("Supply Ripple", "A 5 V supply through a x10 probe on channel 1, and straight through a capacitor on channel 2", _ripple, 1 / 30, True, 0.003),
    "under": ("Probe, Trimmer Too Low", "The 1 kHz output through a x10 probe", lambda t: (_probe(t, 90e-6, -0.18), np.zeros_like(t)), 1e-3, True, 0.012),
    "over": ("Probe, Trimmer Too High", "The 1 kHz output through a x10 probe", lambda t: (_probe(t, 90e-6, 0.18), np.zeros_like(t)), 1e-3, True, 0.012),
    "clipped": ("Too Large", "18 V peak to peak into an input that takes 10", _clipped, 2.5e-3, False, 0.02),
    "open": ("Nothing Connected", "A probe in the air picks up the mains", _open, 1 / HUM, False, 0.006),
    "flat": ("Probe on Ground", "0 V, for the zero calibration", _nothing, 1e-3, False, 0.004),
}


def table(scene: str, rate: float, least: int = 1 << 18, most: int = 1 << 21) -> list[np.ndarray]:
    """A stretch of a scene that can be repeated end to end: both channels at a sample rate, in volts."""
    _, _, draw, repeats, _, noise = SCENES[scene]
    turns = max(1, int(np.ceil(least / (repeats * rate))))
    n = max(64, int(round(repeats * rate * turns)))
    if n > most:                              # only the fan's: cut where one of its pulses ends
        unit = max(1, round(rate / 25e3))
        n = most - most % unit
    t = np.mod(np.arange(n) / rate, repeats)
    rng = np.random.default_rng(7)
    # A socket with nothing on it has only the converter's own flicker.
    return [(np.asarray(v, float) + rng.normal(0, noise if np.any(v) else 0.003, n)).astype(np.float32) for v in draw(t)]
