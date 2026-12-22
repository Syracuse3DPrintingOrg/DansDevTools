"""The two jobs that have to keep time, each in a process of its own.

    python -m header_io.rt pulse '{"chip": ..., "mode": "pwm", "gpio": 18, ...}'
    python -m header_io.rt sample '{"map": [...], "samples": 200000, ...}'

The web server shares its interpreter between threads, which puts milliseconds into a pulse. Here nothing else
runs, and where the unit allows it (LimitRTPRIO) the process is put ahead of ordinary ones.

pulse makes a signal on one or two pins until its input closes, so it cannot outlive the tool. A line of JSON on
its input changes the signal. It writes a line of JSON twice a second: {"edges", "late_us", "worst_us", "done"}.

sample reads the level register as fast as it can for a short time, and writes one JSON object: the changes, with
their times, and how even the sampling was. It maps the register read-only and holds no pin.
"""

from __future__ import annotations

import array
import gc
import json
import mmap
import os
import signal
import sys
import threading
import time

MOST = 200_000   # changes kept in one burst
SPIN = 120_000   # ns before an edge at which to stop sleeping and watch the clock


def first_in_line(core: int, level: int = 10) -> bool:
    """Ahead of ordinary programs, on a core of its own. Interrupts and most of the system's work are on core 0."""
    gc.disable()
    try:
        cores = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cores[core]})
    except (OSError, AttributeError, IndexError):
        pass
    try:
        os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(level))
        return True
    except (PermissionError, OSError, AttributeError):
        return False


# ---------- pulse ----------

def edges(spec: dict, state: dict):
    """The signal as (time to the next edge in ns, {gpio: level}) without end, or until its pulses are done.

    state is changed from outside while this runs: a servo's position, a stop.
    """
    mode, gpio = spec["mode"], spec["gpio"]
    if mode in ("pwm", "square"):
        while True:
            period = 1e9 / state["hz"]
            high = round(period * state["duty"] / 100)
            if 0 < high:
                yield high, {gpio: 1}
            if high < period:
                yield round(period) - high, {gpio: 0}
    if mode == "servo":
        sweep = 1
        while True:
            frame = round(1e9 / 50)
            if state.get("sweep"):
                step = (state["hi_us"] - state["lo_us"]) / max(1.0, state["seconds"] * 50)
                at = state["us"] + sweep * step
                if at >= state["hi_us"] or at <= state["lo_us"]:
                    sweep = -1 if at >= state["hi_us"] else 1
                state["us"] = min(state["hi_us"], max(state["lo_us"], at))
            high = round(state["us"] * 1000)
            yield high, {gpio: 1}
            yield frame - high, {gpio: 0}
    if mode == "train":
        rest, on = 1 - spec["level"], round(spec["width_us"] * 1000)
        for _ in range(spec["count"]):
            yield on, {gpio: 1 - rest}
            yield round(spec["period_us"] * 1000) - on, {gpio: rest}
        return
    if mode == "step":
        # A stepper loses steps when it starts too fast: the speed climbs from a crawl at `accel` steps/s^2.
        left, speed, direction = spec["steps"], min(50.0, spec["speed"]), spec["dir"]
        yield 10_000_000, {spec["dir_gpio"]: direction}
        while left != 0:
            gap = 1e9 / speed
            yield 5_000, {gpio: 1}
            yield round(gap) - 5_000, {gpio: 0}
            left -= 1
            slow = left > 0 and speed * speed / (2 * spec["accel"]) >= left
            speed = max(50.0, speed - spec["accel"] / speed) if slow else min(spec["speed"], speed + spec["accel"] / speed)
        return


def outputs(chip: str, pins: list[int], rest: int):
    """The pins as outputs: (set one, let them go as inputs)."""
    if chip == "demo":
        return (lambda gpio, level: None), (lambda: None)
    import gpiod
    from gpiod.line import Bias, Direction, Value
    levels = {0: Value(0), 1: Value(1)}
    request = gpiod.request_lines(chip, consumer="ddt-header", config={
        g: gpiod.LineSettings(direction=Direction.OUTPUT, bias=Bias.AS_IS, output_value=levels[rest]) for g in pins})

    def let_go() -> None:
        request.reconfigure_lines({g: gpiod.LineSettings(direction=Direction.INPUT, bias=Bias.AS_IS) for g in pins})
        request.release()
    return (lambda gpio, level: request.set_value(gpio, levels[level])), let_go


def pulse(spec: dict) -> None:
    pins = [spec["gpio"]] + ([spec["dir_gpio"]] if spec.get("dir_gpio") is not None else [])
    set_level, let_go = outputs(spec["chip"], pins, 1 - spec.get("level", 1) if spec["mode"] == "train" else 0)
    state = dict(spec)
    count, late_sum, worst, stop = [0], [0], [0], threading.Event()

    def commands() -> None:
        for line in sys.stdin:
            try:
                change = json.loads(line)
            except ValueError:
                continue
            state.update(change)
        stop.set()   # the tool closed our input, or is gone

    def report(done: bool = False) -> None:
        n = max(1, count[0])
        print(json.dumps({"edges": count[0], "late_us": round(late_sum[0] / n / 1000, 1),
                          "worst_us": round(worst[0] / 1000, 1), "us": state.get("us"), "done": done}), flush=True)

    def reports() -> None:
        while not stop.wait(0.5):
            report()

    threading.Thread(target=commands, daemon=True).start()
    threading.Thread(target=reports, daemon=True).start()
    first_in_line(-1)
    now = time.monotonic_ns
    finished = False
    try:
        at = due = now() + 1_000_000
        # What setting a pin takes, learned as it goes and allowed for: up, down, and any other pin. They differ,
        # because one edge comes after a long sleep and the next often after a short wait.
        leads = [0.0, 0.0, 0.0]
        for gap, change in edges(spec, state):
            which = change.get(spec["gpio"], 2)
            while True:
                left = at - leads[which] - now()
                if left <= 0:
                    break
                if left > SPIN + 50_000:
                    # In slices, so a slow signal still stops at once.
                    if stop.wait(min(0.05, (left - SPIN) / 1e9)):
                        break
            if stop.is_set():
                break
            for gpio, level in change.items():
                set_level(gpio, level)
            done = now()
            late = done - at
            if late < 100_000:
                leads[which] = min(60_000.0, max(0.0, leads[which] + late * 0.1))
            count[0] += 1
            late_sum[0] += abs(late)
            worst[0] = max(worst[0], abs(late))
            # After a long hold-up carry on from now, rather than rush out the edges that were missed.
            due = due + gap if done < due + gap else done + gap
            # A pulse is as long as it was asked to be, however late it began: a servo goes by nothing else.
            at = max(due, done + gap) if change.get(spec["gpio"]) else due
        else:
            finished = True
            while not stop.is_set() and at > now():
                stop.wait(0.001)
    finally:
        let_go()
        stop.set()
        report(finished)


# ---------- sample ----------

# Looks at the pins until `end` and notes each change in room set aside beforehand. Measured on SPI transfers of the
# board's own, whose clock has a known number of edges: written like this it sees all of them up to 250 kHz and 98.7 %
# at 500 kHz. A loop that made a list as it went saw 86 % and 65 %, because the pins are not looked at while Python
# finds memory. The look is written out 32 times for the same reason: going round a loop costs a fifth of the time.
LOOK = """
        now = register[index] & mask
        if now != was:
            times[n] = clock()
            levels[n] = was = now
            n += 1"""
# One loop waits for the trigger and records, so nothing is lost in going from the one to the other, and what came
# before the trigger is there too. Whether the trigger has come is worked out from what was noted, once the pins are
# quiet: doing it at once cost the first four edges of a transfer. care and want are the trigger's levels, want -1 for any change; hit is the change
# that was it, -1 while it has not come.
WATCH = f"""
def watch(register, index, clock, forced, mask, ns, wait, times, levels, most, care, want):
    n = looks = worst = seen = quiet = 0
    first = was = register[index] & mask
    begin = last = clock()
    armed = care != 0
    hit = -1
    end = last + (wait if armed else ns)
    while last < end:{LOOK * 32}
        looks += 32
        at = clock()
        if at - last > worst:
            worst = at - last
        last = at
        if armed:
            if n != seen and (n == quiet or n - seen > 2000):
                while seen < n:
                    level, prior = levels[seen], levels[seen - 1] if seen else first
                    if (level ^ prior) & care and (want < 0 or level & care == want):
                        armed, hit, worst, end = False, seen, 0, times[seen] + ns
                        break
                    seen += 1
                if armed and n > most // 2:
                    first, n, seen, begin = levels[n - 1], 0, 0, last
            elif forced:
                armed, worst, end = False, 0, last + ns
            quiet = n
        elif n >= most:
            break
    return n, looks, worst, begin, last, first, hit, armed
"""
_made: dict = {}
exec(WATCH, _made)   # a fixed text, from above
watch = _made["watch"]


def rehearse(clock) -> None:
    """Runs the loop for a few milliseconds on a number in memory that another process keeps changing.

    Python works out how to run a piece of code quickly while it runs it. Left to the capture, that takes 4 us just
    after the first change, which is two edges of a 250 kHz clock.
    """
    page = memoryview(mmap.mmap(-1, 4096)).cast("I")
    child = os.fork()
    if child == 0:
        end = clock() + 200_000_000
        while clock() < end:
            page[0] ^= 1
        os._exit(0)
    times, levels = array.array("q", bytes(8 * 40_000)), array.array("I", bytes(4 * 40_000))
    for _ in range(6):
        watch(page, 0, clock, [], 1, 1_000_000, 1_000_000, times, levels, 39_000, 1, 1)
    os.kill(child, signal.SIGKILL)
    os.waitpid(child, 0)


def collect(register, index: int, clock, spec: dict, forced: list | None = None) -> dict:
    """Every change of the pins in `mask` for `ns` from the trigger on, and up to a tenth as much from before it:
    [ns since the start, levels]. Something in `forced` takes the place of the trigger."""
    times, levels = array.array("q", bytes(8 * MOST)), array.array("I", bytes(4 * MOST))
    for i in range(0, MOST, 256):     # written once now, so that no page has to be found later
        times[i], levels[i] = 1, 1
    mask, ns, trigger, forced = spec["mask"], spec["ns"], spec.get("trigger") or {}, forced if forced is not None else []
    care, want = trigger.get("care", 0), -1 if trigger.get("want", 0) is None else trigger.get("want", 0)
    if care and not trigger.get("edge") and register[index] & care == want:
        care = 0      # the levels are there already
    n, looks, worst, begin, last, first, hit, waiting = watch(
        register, index, clock, forced, mask, ns, int(spec.get("wait", 10) * 1e9), times, levels, MOST - 32, care, want)
    if waiting:
        return {"triggered": False}
    start = max(begin, times[hit] - ns // 10) if hit >= 0 else last - ns if care else begin
    skip = 0
    while skip < n and times[skip] <= start:
        skip += 1
    return {"triggered": True, "changes": [[0, levels[skip - 1] if skip else first]] + [
                [times[i] - start, levels[i]] for i in range(skip, n)],
            "ns": last - start, "at": times[hit] - start if hit >= 0 else None, "step_ns": round((last - begin) / looks),
            "worst_ns": worst, "full": n >= MOST - 32}


def sample(spec: dict) -> None:
    path, size, offset = spec["map"]
    fd = os.open(path, os.O_RDONLY | os.O_SYNC)
    register = memoryview(mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ)).cast("I")
    forced: list = []
    signal.signal(signal.SIGUSR1, lambda *_: forced.append(1))   # Trigger Now
    rehearse(time.monotonic_ns)
    first_in_line(-2)
    print(json.dumps(collect(register, offset // 4, time.monotonic_ns, spec, forced)), flush=True)


if __name__ == "__main__":
    {"pulse": pulse, "sample": sample}[sys.argv[1]](json.loads(sys.argv[2]))
