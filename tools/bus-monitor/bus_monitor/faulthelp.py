"""What a fault usually means, and what to check, for the faults the decoders report.

Each entry matches a fault's text as the decoders write it and gives a title in
words, what it usually means, and what to check, likeliest and cheapest first.
A fault no entry matches still gets its own text and a few general checks.
"""

from __future__ import annotations

import re

from .decoders.j1939 import FMI

LINE = "Find the right baud rate and parity on the Identify page. A few percent off, or the wrong parity, damages every frame."
TERMINATION = "Measure between A and B with the power off: about 60 ohms means both ends have their 120 ohm resistor, 120 means one end is missing."
BIAS = "With nobody talking, the two wires should sit at least 0.2 V apart. If the line floats, it needs bias resistors at one end."
GROUND = "Connect the grounds of both devices. Two wires alone let their voltages drift apart until bits are lost."
SWAP = "Swap A and B. Makers do not agree on which is which, and swapping them does no harm."


def _e(pattern: str, title: str, means: str, *check: str) -> tuple:
    return re.compile(pattern, re.I), title, means, list(check)


# Matched in order. Groups of the pattern go into the title and the text as {0}, {1}.
ENTRIES = [
    _e(r"^CRC: bytes that fit no Modbus frame", "Damaged Modbus frames",
       "The bytes failed their checksum (CRC), so some of them changed on the wire or the line is being read at the "
       "wrong speed. When every frame is damaged it is the speed or parity. When only some are, it is the wiring: "
       "noise, a missing termination resistor, or two devices talking at once.",
       LINE, TERMINATION, BIAS, GROUND,
       "Keep the pair away from motor and mains cable, and use twisted pair with its shield grounded at one end.",
       "Make sure no two devices share a unit number, and that only one master asks questions."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*Illegal function", "Unit {0} does not know that request",
       "The device is there and answering, but it does not support the function that was used. Many meters keep their "
       "readings in input registers (function 4) and answer nothing to holding register reads (function 3), or the other "
       "way round.",
       "Read the other table: input registers instead of holding registers.",
       "Look in the device's manual for the functions it supports."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*Illegal data address", "Unit {0} has no such register",
       "The device is there and answering, but the register that was asked for does not exist on it (exception 2). "
       "The wiring and the speed are fine.",
       "Check the register number. Manuals often write 40001 or 30001 for the first register, which goes out as 0.",
       "Try one lower and one higher: some manuals count from 1, the protocol counts from 0.",
       "Ask for fewer registers at a time. One missing register in a block makes some devices refuse the whole block.",
       "Check that the register map is the one for this exact model."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*Illegal data value", "Unit {0} refused the value",
       "The register exists, but the value or the number of registers asked for is not allowed (exception 3).",
       "Ask for fewer registers in one go.",
       "For a write, check the range in the manual, and whether the value needs a scale (230.0 V sent as 2300)."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*Server device failure", "Unit {0} failed inside",
       "The device understood the request and could not carry it out (exception 4). Through a gateway it often means the "
       "device behind the gateway did not answer.",
       "Look at the device itself for an alarm or a fault code.",
       "Through a gateway, check the wiring and the unit number behind it.",
       "Turn the device off and on, and see whether it comes back."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*(?:Server device busy|Acknowledge)", "Unit {0} is busy",
       "The device is doing something else and asks for the request again later. One or two are normal.",
       "Ask less often: raise the interval of the source."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*Gateway path unavailable", "The gateway cannot reach unit {0}",
       "The Modbus gateway answered, and says it has no way to that unit (exception 10).",
       "Check the unit number.", "Check the gateway's own settings: which units are on which of its ports."),
    _e(r"(?:unit (\d+):?|unit (\d+) \w+ \d+:?) ?.*Gateway target failed", "Nothing answered behind the gateway",
       "The gateway passed the request for unit {0} on and got no answer (exception 11). The network side is fine.",
       "Check the power, the wiring and the unit number of the device behind the gateway.",
       "Check that the gateway's serial port has the device's baud rate and parity."),
    _e(r"^MBAP:", "Not Modbus TCP",
       "The bytes on this connection do not start with a Modbus TCP header, so something else is talking on this port, "
       "or a serial gateway passes Modbus RTU through unchanged.",
       "For a gateway that passes RTU through, choose the Modbus RTU decoder for this source.",
       "Check the port number: Modbus TCP is normally 502."),
    _e(r"^NMEA checksum", "Damaged GPS sentence",
       "The sentence does not match its own checksum, so characters changed or went missing on the way.",
       "Check the baud rate: older receivers use 4800, newer ones 9600 or more.",
       "At high update rates a slow line drops characters. Raise the receiver's baud rate or have it send fewer sentences.",
       "Check the ground wire between the receiver and the adapter."),
    _e(r"GPS reports (?:no position fix|its fix is not valid)", "GPS has no position",
       "The receiver works and talks, but it does not hear enough satellites to say where it is. After a cold start this "
       "is normal for a few minutes.",
       "Give the antenna a clear view of the sky. Indoors, a window is often not enough.",
       "Check the antenna's plug and cable.", "Wait: the first position after a long time off can take 15 minutes."),
    _e(r"^not an NMEA sentence", "Not a GPS sentence",
       "A line arrived that does not start with $ or !. One line after starting is normal. Many mean the speed is wrong or "
       "the receiver talks another language, such as u-blox's own binary messages.",
       LINE, "Set the receiver to send NMEA 0183."),
    _e(r"^bytes that are not text", "Bytes that are not text",
       "The line holds bytes no text has, so the speed is wrong or the device sends more than text.",
       LINE, "Look at the raw bytes: change the source's decoder to Raw Bytes."),
    _e(r"^Lamp on: (.+)", "Lamp on: {0}",
       "The controller asks for its warning lamp. The trouble codes beside it say why.",
       "Read the trouble codes from the same controller.",
       "A red stop lamp means stop the machine. An amber one means it can run but needs attention."),
    _e(r"^SPN (\d+) \((.+?)\) FMI (\d+): (.+)", "{1}: {3}", "J1939", "J1939"),
    _e(r"^(.+): the sender reports a sensor error", "{0}: sensor error",
       "The controller itself says it cannot read this sensor.",
       "Check the sensor's plug and wiring.", "Look for a trouble code from the same controller."),
    _e(r"^J1939 transport", "A long message arrived in pieces",
       "J1939 sends long messages as numbered pieces, and some were missing or the sender gave up.",
       "Look at the share of damaged frames: a noisy bus loses pieces.",
       "Check that the bus has two 120 ohm resistors, one at each end."),
    _e(r"^Check engine lamp on, (\d+)", "Check engine lamp on",
       "The engine controller has {0} stored trouble codes and has lit the lamp.",
       "Ask for the stored codes from the Send page (service 03), or read them with a scan tool."),
    _e(r"^Trouble code ([PCBU][0-9A-F]{4}) \((\w+)\)", "Trouble code {0}", "OBD", "OBD"),
    _e(r"^Module refused mode (\w+): (.+)", "The module refused: {1}",
       "A control module understood the request and said no.",
       "Service not supported means this car does not have it: nothing is wrong.",
       "Conditions not correct usually means the ignition or the engine must be on, or off."),
    _e(r"^ISO-TP", "A long answer arrived out of order",
       "Long answers come in numbered frames, and one was missing or out of turn.",
       "Look for damaged frames or a busy bus.", "If two tools ask at once, unplug one."),
    _e(r"^Node (\d+) EMCY (\w+): (.+)", "Node {0}: {2}",
       "The node sent an emergency message with error code {1}. It sends one when the error starts and another when it "
       "clears.",
       "Look up code {1} in the node's manual.",
       "Check the node's supply voltage, temperature and load, whichever the text names."),
    _e(r"^SDO abort on (\w+): (.+)", "Refused: {1}",
       "A node refused to read or write one object ({0}).",
       "Check the object's index and sub-index in the node's EDS file.",
       "Some objects can only be written while the node is pre-operational."),
    _e(r"no ACK on transmission", "Nobody acknowledged",
       "A frame went out and no other device confirmed it. On CAN, every healthy device confirms every frame, so this "
       "adapter is alone or cannot hear the others.",
       "Check that at least one other device is powered and on the same two wires.",
       "Check the bitrate: at the wrong one nobody can answer.",
       "Check CAN high against CAN high and low against low."),
    _e(r"^CAN error frame: .*bus off", "Bus off",
       "The adapter saw so many errors that it took itself off the bus. The bitrate or the wiring is wrong.",
       "Check the bitrate on the Identify page.",
       "Measure between CAN high and low with the power off: about 60 ohms is right, 120 means one resistor is missing, "
       "near 0 is a short.",
       "Swap CAN high and low, then pause and start the source again."),
    _e(r"^CAN error frame", "Errors on the CAN bus",
       "Frames are being damaged. One now and then is normal when a device is plugged in. A steady stream is not.",
       "Check the bitrate on the Identify page.",
       "Measure between CAN high and low with the power off: about 60 ohms is right.",
       "Keep the branches off the main pair short: under 0.3 m at 1 Mbit/s, a few metres at 125 kbit/s.",
       "Unplug devices one at a time until the errors stop."),
    _e(r"^SDI-12 CRC", "Damaged sensor reply",
       "The sensor's answer does not match its checksum.",
       "Check the sensor's data and ground wires, and that its supply is above 9.6 V while it measures.",
       "Keep the cable under 60 m, with no more than ten sensors on it."),
    _e(r"^DMX: .*more than 512", "Two DMX packets ran together",
       "A DMX packet holds at most 512 channels. Two were read as one, because a USB adapter does not see the pause "
       "between them.",
       "Set the FTDI adapter's latency to 1 ms, or raise the gap that ends a frame in the source's settings."),
    _e(r"^(?:RDM|DMX)", "Damaged lighting packet",
       "The packet does not match its checksum or is cut short.",
       "Fit the 120 ohm terminator in the last fixture.",
       "Use DMX cable (110 ohm). Microphone cable works over a few metres and then does not."),
    _e(r"^VE\.Direct checksum", "Damaged VE.Direct block",
       "The block does not add up, so bytes changed or went missing. One when the source starts is normal: it began in the "
       "middle of a block.",
       "Check the plug at the charger's VE.Direct port.",
       "VE.Direct is always 19200 baud, no parity."),
    _e(r"^Error (\d+): (.+)", "Charger error {0}: {1}",
       "The charger reports this error itself.",
       "Look up error {0} in Victron's list of error codes for the model.",
       "Check the battery and panel voltages on the Values view against the charger's limits."),
    _e(r"^Alarm(?:: (.+)| on)", "Device alarm: {0}",
       "The device raised its own alarm.", "Compare the reading with the alarm limit set in the device."),
    _e(r": bytes outside a frame", "Bytes outside any frame",
       "Bytes arrived between frames that the frame definition does not describe. They are noise, the end of a frame that "
       "was cut, or a kind of frame the definition lacks.",
       LINE, "Compare the raw bytes with the frame definition's start byte and length."),
    _e(r": length out of range", "Frame length makes no sense",
       "The byte that should hold the frame's length is out of range, so the frame did not really start there.",
       LINE, "Check the length field's place in the frame definition."),
    _e(r"^(?:sum8|xor8|lrc|crc8|crc16-modbus|crc16-ccitt): frame says", "Wrong checksum",
       "The frame's checksum does not match its bytes. When every frame is wrong, the definition's checksum settings are "
       "wrong. When only some are, bytes are being damaged on the line.",
       "If every frame fails: check the checksum's kind, starting value and the bytes it covers in the frame definition.",
       TERMINATION, GROUND),
    _e(r": frame (?:does not end|too short)", "Frame cut short",
       "The frame stopped before its end.", LINE,
       "Raise the gap that ends a frame in the source's settings."),
    _e(r"^I2C (0x\w+): no answer", "Device {0} does not answer",
       "Nothing acknowledged this address on the I2C bus.",
       "Check the device's supply, ground, SDA and SCL.",
       "Check the address: many parts have pins that change it, and some manuals give it shifted by one bit "
       "(0x90 for 0x48).",
       "SDA and SCL each need a pull-up to 3.3 V, about 4.7 kohm. The Pi has 1.8 kohm on its main bus."),
    _e(r"device at (0x\w+) no longer answers", "Device {0} has gone",
       "It answered before and does not now.",
       "Check its plug and supply.", "Long or loose jumper wires are the usual cause on a bench."),
    _e(r"^1-Wire (\S+): CRC", "Sensor {0}: damaged reading",
       "The reading failed its checksum.",
       "Check the 4.7 kohm pull-up between data and 3.3 V. Long cables need less, down to 2.2 kohm.",
       "Run the sensors along one cable, not in a star."),
    _e(r"^1-Wire (\S+): 85", "Sensor {0} did not measure",
       "85.0 °C is what the sensor holds from power-on until it measures. It did not have the power or the time to.",
       "Give the sensor its own 3.3 V wire instead of powering it from the data line.",
       "Read it less often."),
    _e(r"^1-Wire (\S+): no longer", "Sensor {0} has gone",
       "It was on the bus before and is not now.", "Check its plug and cable."),
    _e(r"^1-Wire (\S+):", "Sensor {0} gave no reading",
       "The sensor is listed but could not be read.", "Check its supply and the pull-up on the data line."),
    _e(r"payload is not JSON", "Message is not JSON",
       "The source expects JSON on this topic, and this message is something else.",
       "Change the source's decoder to Text, or narrow its topic."),
    _e(r"payload is not UTF-8", "Message is not text",
       "The message holds bytes no text has: a picture, or a packed format.",
       "Change the source's decoder to Raw Bytes, or narrow its topic."),
    _e(r"^(\w+) (below|above) ([-\d.]+ ?\S*)$", "{0} is {1} {2}",
       "The reading is outside the limit in the register map. The communication is fine: this is about what the device "
       "measures.",
       "Look at the reading's chart: is it steady, or does it jump?",
       "Check the value with a meter before trusting the alarm. The wrong register map gives wrong numbers."),
    _e(r"^(\w+): (.+)$", "{0}: {1}",
       "The device reports this itself, in the register or field named. The communication is fine.",
       "Look up the text in the device's manual.",
       "See when it started and what the other readings did at that moment, on the Values view."),
]

# The standard's failure texts, short enough for a title.
FMI_SHORT = {0: "far too high", 1: "far too low", 2: "erratic signal", 3: "voltage too high", 4: "voltage too low",
             5: "open circuit", 6: "short to ground", 7: "not moving as it should", 8: "wrong frequency",
             9: "messages stopped", 10: "changing too fast", 11: "cause not known", 12: "bad part",
             13: "out of calibration", 14: "special instructions", 15: "a little too high", 16: "too high",
             17: "a little too low", 18: "too low", 19: "bad data from the bus", 20: "drifted high",
             21: "drifted low", 31: "condition present"}

GENERAL = ["Look at the frames around it: what was asked just before?",
           "See whether it comes at a steady pace, or when something on the bench switches."]

FMI_MEANS = {
    (0, 15, 16): ("The reading is higher than it should ever be.",
                  "Check whether it is true first: a gauge or a thermometer on the part itself."),
    (1, 17, 18): ("The reading is lower than it should be.",
                  "Check whether it is true first: a level, a pressure or a temperature at the part itself."),
    (2,): ("The signal jumps or does not make sense.", "Look for a loose plug or a chafed wire to the sensor."),
    (3,): ("The sensor's wire carries too much voltage.", "Look for a short to the supply, or an open ground wire at the sensor."),
    (4,): ("The sensor's wire carries too little voltage.", "Look for a short to ground, or a missing supply at the sensor."),
    (5,): ("Too little current flows: the circuit is open.", "Look for an unplugged connector or a broken wire or coil."),
    (6,): ("Too much current flows: the circuit is shorted to ground.", "Unplug the part. If the code changes to an open circuit, the part is bad. If not, the wire is."),
    (7,): ("The part moves too slowly, or not where it was told.", "Check the mechanical part: a stuck valve, a slack belt, a dirty filter."),
    (9, 19): ("The messages for this value stopped or were damaged on the bus.", "Check that the controller that sends it is powered, and its CAN wiring."),
}


def _spn(m: re.Match) -> dict:
    name, fmi = m[2], int(m[3])
    means, check = next((v for k, v in FMI_MEANS.items() if fmi in k), ("The controller reports a problem with this part.", "Look up the code in the engine maker's manual."))
    return {"title": f"{name}: {FMI_SHORT.get(fmi, 'fault')}", "means": f"{means} The controller sends this as SPN {m[1]}, FMI {fmi}: {FMI.get(fmi, m[4])[:1].lower()}{FMI.get(fmi, m[4])[1:]}.",
            "check": [check, f"Search the engine maker's manual for SPN {m[1]} FMI {fmi}."]}


OBD_AREA = {"P": "engine and transmission", "C": "brakes, steering and suspension", "B": "body and cabin",
            "U": "the network between the control modules"}
OBD_P = {"0": "fuel and air", "1": "fuel and air", "2": "fuel and air, injectors", "3": "ignition or a misfire",
         "4": "emission controls", "5": "speed and idle control", "6": "the control module and its outputs",
         "7": "the transmission", "8": "the transmission", "9": "the transmission"}


def _dtc(m: re.Match) -> dict:
    code, state = m[1], m[2]
    area = OBD_AREA[code[0]]
    if code[0] == "P" and code[2] in OBD_P:
        area = OBD_P[code[2]]
    # P0 and P2 codes, and C0, B0 and U0, are the standard's own; the rest belong to the maker.
    who = "Every maker gives this code the same meaning." if code[1] == "0" or code[:2] == "P2" else \
        "This code is the car maker's own."
    how = {"stored": "It has happened often enough to be kept.", "pending": "It has been seen once and is not confirmed yet.",
           "permanent": "It stays until the car has checked for itself that the repair worked."}.get(state, "")
    return {"title": f"Trouble code {code}", "means": f"A {state} code about {area}. {how} {who}".replace("  ", " "),
            "check": [f"Look up {code} for this make and model.",
                      "Write the codes down before anybody clears them. Clearing also resets the emission monitors."]}


def explain(text: str) -> dict:
    """{"title", "means", "check": [...]} for one fault text."""
    for pattern, title, means, check in ENTRIES:
        m = pattern.search(text)
        if not m:
            continue
        if means == "J1939":
            return _spn(m)
        if means == "OBD":
            return _dtc(m)
        got = [g for g in m.groups() if g is not None] or [""]
        if pattern.pattern.startswith("^(\\w+)"):  # a register's own name
            from .words import label

            got[0] = label(got[0])

        def fill(s: str) -> str:
            for i, g in enumerate(got):
                s = s.replace("{%d}" % i, g)
            return re.sub(r"\{\d\}", "", s).strip(" :")

        return {"title": fill(title)[:160], "means": fill(means), "check": [fill(c) for c in check]}
    return {"title": text[:1].upper() + text[1:160], "means": "The device or the decoder reported this.", "check": list(GENERAL)}
