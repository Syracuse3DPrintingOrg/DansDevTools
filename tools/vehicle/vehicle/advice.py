"""What the common trouble codes mean for the person driving, written for this tool.

Each entry: the codes it covers, what is going on, what usually causes it (the
likeliest first), what to look at first, and how soon. The standard's own short
names for all 9,500 codes, and causes for the ones not here, come from obdex
(codes.py). {bank}, {cyl} and {sensor} are filled in from the code's number.

How soon: "later" drive on and fix it when it suits, "soon" get it looked at
within days, "stop" do not drive.
"""

from __future__ import annotations

LATER, SOON, STOP = "later", "soon", "stop"

FLASH = "If the check engine light flashes, ease off at once: fuel that did not burn is overheating the catalytic converter."
WIRES = "Look at the plug and the wires of that part for corrosion, chafing and a loose fit before you buy anything."
READ_FIRST = "Read the live value on the Live page and compare it with what makes sense, before you replace the sensor."

# (codes, plain words, why, check first, how soon)
ENTRIES: list[tuple[str, str, tuple[str, ...], tuple[str, ...], str]] = [
    # Misfires
    ("P0300", "Several cylinders are not burning their fuel every time. You may feel a shake at idle or when you pull away.",
     ("Worn spark plugs or weak ignition coils", "Air getting in behind the air flow sensor", "Low fuel pressure", "Low compression, or a stretched timing chain"),
     ("Look at Misfires on the Live page: one cylinder that stands out is a plug, coil or injector, all of them alike is air or fuel.", "How old are the spark plugs? Most last 60,000 to 100,000 miles.", FLASH), SOON),
    ("P0301-P0312", "Cylinder {cyl} is not burning its fuel every time. You may feel a shake at idle or when you pull away.",
     ("A worn spark plug on cylinder {cyl}", "A weak ignition coil on cylinder {cyl}", "A clogged or leaking injector", "Low compression in that cylinder"),
     ("Swap the coil of cylinder {cyl} with its neighbor, clear the codes and drive. If the code moves to the other cylinder, the coil is bad.", "Take out the plug of cylinder {cyl} and look at it: oil, a wide gap or a crack tells you a lot.", FLASH), SOON),
    # Mixture
    ("P0171 P0174", "Bank {bank} runs lean: there is more air than the engine expected, and it has added as much fuel as it may.",
     ("Air leaking in after the air flow sensor: a split hose, an intake gasket, the crankcase vent", "A dirty air flow sensor that reads too little", "Weak fuel pressure: a clogged filter or a tired pump", "A small exhaust leak before the oxygen sensor"),
     ("Watch Fuel Trims on the Live page. High at idle and better at 2,500 rpm is an air leak. Rising with speed and load is fuel.", "Listen for a hiss with the engine idling, and look at every rubber hose on the intake.", "Clean the air flow sensor with the spray made for it. It costs little and is often the answer.",
      "When P0171 and P0174 are both there, look for one cause that both banks share."), SOON),
    ("P0172 P0175", "Bank {bank} runs rich: it gets more fuel than it can burn, and the engine has taken away as much as it may.",
     ("A leaking injector, or fuel pressure that is too high", "A dirty or faulty air flow sensor that reads too much", "A vapor purge valve stuck open", "An oxygen sensor that is worn"),
     ("Does the oil smell of gasoline, or is its level rising? Then change it soon, and find the leaking injector.", "Look at the air filter: a badly clogged one can do it.", "Watch Fuel Trims on the Live page: strongly negative at idle that gets better with speed points at the purge valve or an injector."), SOON),
    ("P2187 P2189", "Bank {bank} runs lean at idle. At speed the engine manages.",
     ("A small air leak: a hose, the crankcase vent, an intake gasket", "A dirty throttle or air flow sensor", "The oil filler cap or dipstick not sealing"),
     ("With the engine idling, open the oil filler cap a little. If it was already sucking hard, or the idle does not change at all, suspect the crankcase vent.", "Look at every rubber hose on the intake."), SOON),
    ("P2188 P2190 P2178 P2180", "Bank {bank} gets too much fuel.", ("A purge valve that does not close", "A leaking injector", "An air flow sensor that reads too much"), ("Watch Fuel Trims on the Live page at idle and at 2,500 rpm.", "Smell the oil for gasoline."), SOON),
    ("P2177 P2179", "Bank {bank} runs lean while driving.", ("Weak fuel pressure: a clogged filter or a tired pump", "An air flow sensor that reads too little", "An air leak in the intake"), ("Watch Fuel Trims on the Live page while somebody else drives: rising with load is fuel, falling with load is an air leak.",), SOON),
    ("P2195 P2197", "The front oxygen sensor on bank {bank} says lean and does not change its mind.", ("The sensor itself is worn", "An exhaust leak before the sensor", "The engine really is lean: an air leak or weak fuel pressure"), ("Are there P0171 or P0174 as well? Then fix those first.", "Listen for an exhaust leak at the manifold with the engine cold."), SOON),
    ("P2196 P2198", "The front oxygen sensor on bank {bank} says rich and does not change its mind.", ("The sensor itself is worn, or contaminated by oil or coolant", "The engine really is rich: a leaking injector or purge valve"), ("Are there P0172 or P0175 as well? Then fix those first.",), SOON),
    ("P2096-P2099", "The sensor after the catalytic converter disagrees with the one before it about the mixture on bank {bank}.", ("An exhaust leak near the sensors", "A worn front oxygen sensor", "A small air or fuel fault"), ("Look and listen for an exhaust leak first.",), SOON),
    # Air and temperature sensors
    ("P0100-P0104", "The engine does not trust its air flow sensor.", ("A dirty sensor", "A loose or split air hose between the sensor and the throttle", "A bad plug or wire"),
     ("Is the air filter box closed, and the hose tight at both ends? This often comes after a filter change.", "Clean the sensor with the spray made for it, let it dry, and clear the code."), SOON),
    ("P0105-P0109", "The engine does not trust its manifold pressure sensor.", ("A bad plug or wire at the sensor", "A cracked or blocked vacuum hose to it", "The sensor itself"), ("With the ignition on and the engine off, Manifold Pressure on the Live page should read the same as Outside Pressure.",), SOON),
    ("P0110-P0114", "The reading of the intake air temperature makes no sense.", ("The sensor or the air flow sensor was left unplugged", "A bad wire", "The sensor itself"), ("Is its plug on? This often comes after an air filter change.", "On a cold engine, Intake Air Temperature should be close to Coolant Temperature."), LATER),
    ("P0115-P0119", "The reading of the coolant temperature makes no sense, so the engine guesses.", ("The sensor itself", "A bad plug or wire", "Low coolant"),
     ("Check the coolant level with the engine cold.", READ_FIRST, "Until it is fixed the temperature gauge may be wrong: watch for steam and smell."), SOON),
    ("P0125 P0126", "The engine takes too long to get warm enough.", ("A thermostat stuck open", "Low coolant", "The coolant temperature sensor"), ("Check the coolant level with the engine cold.", "Watch Coolant Temperature on the Live page: it should reach about 190 °F and stay."), LATER),
    ("P0128", "The engine stays cooler than it should. It is safe to drive, but uses more fuel, and the heater may be weak.", ("A thermostat stuck open: by far the most common", "Low coolant", "The coolant temperature sensor"),
     ("Check the coolant level with the engine cold.", "Watch Coolant Temperature on the Live page on the highway: if it drops when you drive faster, it is the thermostat."), LATER),
    ("P0217", "The engine is overheating.", ("Coolant is low or leaking", "The water pump or its belt", "A cooling fan that does not run", "A thermostat stuck closed"),
     ("Stop, switch the engine off and let it cool for an hour. Never open the cap on a hot engine.", "Then check the coolant level, and look under the car for a leak."), STOP),
    ("P0480-P0483 P0691-P0694", "A cooling fan does not run as it should.", ("The fan motor", "Its relay or fuse", "A bad plug"), ("Switch the air conditioning on with the engine running: the fan should start.", "Watch the temperature in slow traffic until it is fixed."), SOON),
    # Throttle and pedal
    ("P0120-P0124 P0220-P0224", "The throttle position sensor gives a reading that makes no sense.", ("A dirty or worn throttle body", "A bad plug or wire", "The sensor inside it"), ("Clean the throttle body.", WIRES), SOON),
    ("P2135 P2138", "Two sensors that should agree about the pedal or the throttle do not. The engine may refuse to go fast, to be safe.", ("A bad plug or wire at the pedal or throttle", "A worn pedal sensor or throttle body"), (WIRES, "Watch Pedal D and Pedal E on the Live page while you press slowly: they should move together, without a jump."), SOON),
    ("P2122 P2123 P2127 P2128", "The gas pedal's sensor reads too low or too high. The engine may refuse to go fast, to be safe.", ("A bad plug or wire at the pedal", "The pedal module itself"), (WIRES,), SOON),
    ("P2101 P2111 P2112 P2118 P2119 P0638", "The electric throttle does not go where it is told. The engine may refuse to go fast, to be safe.", ("A dirty throttle body that sticks", "A bad plug", "A worn throttle motor"), ("Clean the throttle body.", "Many cars need to learn the throttle again after cleaning: ignition on for 30 seconds, then off for 30."), SOON),
    ("P0505-P0507", "The engine does not idle at the speed it wants.", ("A dirty throttle or idle valve", "An air leak in the intake", "A stuck purge valve"), ("Clean the throttle body.", "Listen for a hiss with the engine idling."), LATER),
    # Oxygen sensors
    ("P0130-P0134 P0150-P0154", "The oxygen sensor before the catalytic converter on bank {bank} is slow, silent or stuck.", ("The sensor is worn: they last about 100,000 miles", "An exhaust leak near it", "A bad plug or wire"),
     ("Watch it on the Live page with the engine warm: it should swing quickly, or sit close to 1.000 when it is a wide range sensor.", "Look for a black or white crust when you take it out: oil or coolant is getting into the exhaust."), SOON),
    ("P0135 P0155", "The heater inside the front oxygen sensor on bank {bank} does not work, so it takes minutes to start measuring.", ("The sensor's own heater has burned out", "A blown fuse", "A bad plug or wire"), ("Check the fuse first: it is free.", "The heater cannot be mended. The sensor is replaced as one part."), LATER),
    ("P0136-P0140 P0142-P0146 P0156-P0160", "The oxygen sensor after the catalytic converter on bank {bank} is slow, silent or stuck. The engine runs well without it, but cannot check the converter.", ("The sensor is worn", "An exhaust leak near it", "A bad plug or wire"), (WIRES,), LATER),
    ("P0141 P0147 P0161", "The heater inside an oxygen sensor after the catalytic converter on bank {bank} does not work.", ("The sensor's own heater has burned out", "A blown fuse", "A bad plug or wire"), ("Check the fuse first: it is free.",), LATER),
    # Catalytic converter
    ("P0420 P0421 P0430 P0431", "The catalytic converter on bank {bank} no longer cleans the exhaust as well as it should.", ("The converter is worn out, often because the engine misfired or burned oil", "A worn oxygen sensor after it", "An exhaust leak near the sensors"),
     ("Fix any misfire or mixture code first: they ruin a new converter as well.", "On the Live page the rear sensor should be steady. If it swings like the front one, the converter is done.", "Look for an exhaust leak before you spend money: a converter costs many times more than a gasket."), LATER),
    # Fuel vapor
    ("P0440 P0442 P0455 P0456 P0457", "Fuel vapor leaks out of the tank or its hoses. The car drives normally.", ("The gas cap is loose, or its seal is cracked", "A cracked vapor hose", "A purge or vent valve that does not close"),
     ("Tighten the gas cap until it clicks. The light goes out by itself after a few days of driving.", "Look at the cap's rubber seal. A new cap is cheap.", "If it comes back, a shop can fill the system with smoke and see the leak."), LATER),
    ("P0441 P0496 P0443-P0445 P0458 P0459", "The valve that lets fuel vapor into the engine does not open or close as it should.", ("The purge valve is stuck", "A bad plug or wire at the valve", "A blocked hose"),
     ("Is the engine hard to start just after filling up? That is a purge valve stuck open.", "Take the hose off the valve with the engine idling: with the valve at rest there should be no suction."), LATER),
    ("P0446-P0449 P0498 P0499", "The vent valve of the fuel vapor system does not work as it should.", ("The vent valve is stuck, often from dust or water", "A blocked vent hose or filter", "A bad plug or wire"), ("Does the pump keep clicking off while you fill up? Then the vent is blocked.",), LATER),
    ("P0450-P0454", "The pressure sensor of the fuel tank gives a reading that makes no sense.", ("The sensor on the tank", "A bad plug or wire", "A blocked vent"), (WIRES,), LATER),
    ("P0460-P0464", "The fuel gauge's sensor gives a reading that makes no sense.", ("The float in the tank is worn or stuck", "A bad plug or wire"), ("Do not trust the gauge: fill up by distance until it is fixed.",), LATER),
    # EGR and secondary air
    ("P0400 P0401", "Too little exhaust is fed back into the engine. You may hear a rattle when you accelerate.", ("Soot blocks the EGR valve or its passage", "The valve is stuck closed", "A cracked vacuum hose"), ("Clean the EGR valve and the passage behind it: that is usually all it is.",), LATER),
    ("P0402", "Too much exhaust is fed back into the engine. It may idle badly or stall.", ("The EGR valve is stuck open, often by soot", "Its position sensor"), ("Clean the EGR valve.",), SOON),
    ("P0403-P0409", "The EGR valve's circuit gives a reading that makes no sense.", ("The valve or its sensor", "A bad plug or wire"), (WIRES,), SOON),
    ("P0410-P0418 P0491 P0492", "The pump that blows fresh air into the exhaust on a cold start does not do its work. The car drives normally.", ("The air pump, often after water got in", "Its valve is stuck by soot", "Its relay or fuse"), ("Listen on a cold start: the pump should run for about a minute, like a small vacuum cleaner.", "Check its fuse and relay."), LATER),
    # Timing, crank, cam, knock
    ("P0335-P0339", "The engine loses sight of its crankshaft. It may stall, or not start.", ("The crankshaft sensor, often only when hot", "Its plug or wire", "A damaged tooth ring"), ("Does it stall when hot and start again once it has cooled? That is the sensor.", WIRES), SOON),
    ("P0340-P0344 P0345-P0349 P0365-P0369 P0390-P0394", "The engine loses sight of its camshaft. It may start slowly or lack power.", ("The camshaft sensor", "Its plug or wire, often soaked in oil", "A stretched timing chain or belt"), (WIRES, "Check the oil level."), SOON),
    ("P0016-P0019 P0008 P0009", "The camshaft and the crankshaft no longer line up. If it is a stretched chain, the engine can be damaged.", ("A stretched timing chain, or a belt that jumped a tooth", "Low, old or wrong oil", "A stuck camshaft actuator or its valve"), ("Check the oil level and when it was last changed.", "A rattle for a few seconds on a cold start is a worn chain. Do not wait with that."), SOON),
    ("P0010-P0015 P0020-P0025", "The camshaft on bank {bank} does not move to where the engine asks.", ("Low, old or wrong oil", "The oil control valve is blocked or stuck", "The actuator on the camshaft"), ("Check the oil level, and change the oil if it is old. That alone often cures it.", "The oil control valve is usually easy to take out and look at."), SOON),
    ("P0324-P0334", "The engine does not trust its knock sensor, so it holds back on power to be safe.", ("The sensor itself", "Its plug or wire", "Bad fuel, or an engine that really knocks"), ("Fill up with better fuel and see if it comes back.", WIRES), SOON),
    ("P0350-P0362", "The circuit of an ignition coil does not work as it should.", ("The ignition coil", "Its plug or wire"), ("Swap the coil with its neighbor, clear the codes and see if the code moves.", FLASH), SOON),
    ("P0200-P0212", "The circuit of a fuel injector does not work as it should.", ("The injector's plug or wire", "The injector", "Rarely, the engine computer"), (WIRES, "Swap the injector with its neighbor and see if the code moves.", FLASH), SOON),
    # Fuel supply
    ("P0087 P0088 P0089 P0093", "The fuel pressure is not what the engine asks for. It may lose power when you need it.", ("A clogged fuel filter", "A tired fuel pump", "The pressure regulator or its sensor", "A leak"), ("Do you smell fuel? Then stop, and do not start the engine again.", "When was the fuel filter last changed?"), SOON),
    ("P0190-P0194", "The fuel pressure sensor gives a reading that makes no sense.", ("The sensor", "Its plug or wire"), (WIRES,), SOON),
    ("P0230-P0233 P0627-P0629", "The fuel pump's circuit does not work as it should. The engine may not start.", ("The fuel pump relay", "A blown fuse", "The pump itself"), ("Turn the ignition on without starting: you should hear the pump hum for two seconds.", "Check its fuse, and swap its relay with another of the same kind."), SOON),
    # Turbo
    ("P0299", "The turbo makes less pressure than it should, so the engine lacks power.", ("A split or loose hose between the turbo and the engine", "A stuck wastegate", "A worn turbo"), ("Look at every hose and clamp from the turbo to the throttle. Oil on one marks a leak.", "Does the turbo whine or smoke? Then do not wait."), SOON),
    ("P0234", "The turbo makes more pressure than it should.", ("A stuck wastegate", "A split hose to the wastegate", "The boost pressure sensor"), ("Drive gently until it is fixed: too much pressure can damage the engine.",), SOON),
    ("P0243-P0246 P2262 P2263", "The turbo's control does not work as it should.", ("The wastegate valve or its hose", "A bad plug or wire", "A sticking turbo"), (WIRES,), SOON),
    # Transmission
    ("P0700", "The transmission has a fault of its own, and asks for the light. This code only says to look there.", ("The real code is in the transmission's own module", "Low or old transmission fluid"), ("Look on the Modules page: the transmission says what it is.", "Check the fluid's level and color, where the car has a dipstick for it."), SOON),
    ("P0705-P0709", "The transmission does not know which gear the lever is in.", ("The switch on the transmission", "It is out of adjustment", "A bad plug or wire"), ("Does it start only in Neutral, or show the wrong gear? That is the switch.",), SOON),
    ("P0715-P0718 P0720-P0722", "A speed sensor in the transmission is silent or makes no sense. It may shift hard.", ("The sensor", "Its plug or wire", "Low transmission fluid"), (WIRES,), SOON),
    ("P0730-P0736", "A gear slips, or is not the one the transmission asked for.", ("Low or old transmission fluid", "A worn clutch pack inside", "A stuck valve"), ("Check the fluid first. If it smells burnt, drive as little as you can.",), SOON),
    ("P0740-P0744", "The torque converter's clutch does not lock as it should. The car uses more fuel and may shudder at a steady speed.", ("Old transmission fluid", "The lock-up valve", "A worn converter"), ("A change of the right fluid often cures the shudder.",), SOON),
    ("P0750-P0774", "A shift valve inside the transmission does not do its work. It may stay in one gear.", ("Old or low transmission fluid", "The shift valve", "A bad plug or wire at the transmission"), ("Check the fluid's level and color.",), SOON),
    ("P0218", "The transmission is too hot.", ("Low transmission fluid", "Towing or steep roads", "A blocked cooler"), ("Stop somewhere safe and let it idle in Park for ten minutes, then check the fluid.",), STOP),
    # Electrical
    ("P0560-P0562", "The car's voltage is too low.", ("A weak battery", "Loose or corroded battery terminals", "An alternator that no longer charges"), ("Look at Charging on the Live page: with the engine running it should be 13.5 to 14.8 V.", "Clean the battery terminals and tighten them."), SOON),
    ("P0563", "The car's voltage is too high, which can damage its electronics.", ("The alternator's regulator", "A battery charger or jump starter was connected"), ("Look at Charging on the Live page: more than 15 V with the engine running needs a new regulator.",), SOON),
    ("P0620-P0622", "The alternator is not controlled as it should be. The battery may run down while you drive.", ("The alternator", "Its plug or wire", "The belt"), ("Look at Charging on the Live page.", "Is the belt tight and not shiny?"), SOON),
    ("P0600-P0607 P060A-P060D", "The engine computer found a fault in itself.", ("A low battery or a bad ground confused it", "It needs an update from the maker", "The computer itself, rarely"), ("Charge the battery, clean its terminals, clear the code and see if it comes back.",), SOON),
    ("P0500-P0503", "The car does not know its own speed. The speedometer, the shifting or cruise control may be off.", ("A speed sensor, often a wheel's", "Its plug or wire", "A damaged tooth ring"), ("Is the ABS light on as well? Then look at the Modules page: the brakes know which wheel.",), SOON),
    ("P0504 P0571", "The switch at the brake pedal does not say what the pedal does. The brake lights may not work.", ("The brake light switch", "It is out of adjustment", "A blown fuse"), ("Have somebody look at the brake lights while you press the pedal.",), SOON),
    ("P0520-P0523", "The oil pressure sensor gives a reading that makes no sense.", ("The oil pressure sensor", "Its plug or wire", "The oil pressure really is wrong"), ("Check the oil level now, before you drive on.",), SOON),
    ("P0524", "The oil pressure is too low. An engine without oil pressure is ruined in minutes.", ("Very low oil", "The wrong oil or a blocked filter", "A worn oil pump"), ("Stop and switch the engine off.", "Check the oil level. If it is fine, have the car towed and the pressure measured."), STOP),
    # Diesel
    ("P2463 P242F P244B", "The diesel particulate filter is full, and does not clean itself.", ("Many short trips, so it never gets hot enough", "A faulty pressure sensor or its hoses", "A filter full of ash after many miles"),
     ("Drive 20 minutes on the highway above 50 mph, and see if it clears.", "Do not switch the engine off while it is cleaning itself: a high idle and a hot smell are the sign."), SOON),
    ("P2002 P244A", "The diesel particulate filter lets too much soot through.", ("The filter is cracked or was taken out", "A pressure sensor, or a split hose to it"), ("Wipe the inside of the tailpipe: black soot means the filter no longer works.",), SOON),
    ("P2452-P2455", "The pressure sensor of the diesel particulate filter gives a reading that makes no sense.", ("A split or blocked hose to the sensor", "The sensor", "Its plug or wire"), ("Look at the two thin hoses between the filter and the sensor.",), SOON),
    ("P20EE P20E8 P204F P207F P203F P2BAD P20BA", "The system that cleans a diesel's exhaust with DEF (the blue liquid) does not do its work. The car may limit its speed after a while.", ("DEF is low, old or the wrong liquid", "A blocked DEF injector", "The heater, pump or a NOx sensor"), ("Check the DEF level and fill it with fresh DEF.", "Read how many miles the car gives you before it limits itself."), SOON),
    ("P0380 P0670-P0678", "A diesel's glow plugs do not all heat. It starts badly in the cold.", ("A burned out glow plug", "The glow plug relay or module"), (WIRES,), LATER),
    # Hybrid and electric
    ("P0A80 P0A7F", "The high voltage battery is worn, or some of its cells are weaker than the rest.", ("Worn battery modules", "Its cooling fan or filter is blocked with dust"), ("Clean the battery's fan and its filter, often beside the rear seat.", "Do not touch orange cables or open the battery."), SOON),
    ("P0AA6", "High voltage is not kept away from the car's body as it should be.", ("Water or damage at a high voltage cable, motor or the air conditioning", "The battery itself"), ("Do not touch orange cables or open any high voltage part.", "Have it towed to a shop that works on hybrids."), STOP),
    # The network between the units
    ("U0001 U0073 U0074 U0028", "The wires the modules talk over have a fault.", ("A bad plug or a chafed wire", "One module that disturbs all the others", "A weak battery"), ("Charge the battery first: low voltage causes a crowd of these.", "Was a radio, alarm or remote start put in lately? Unplug it and try again."), SOON),
    ("U0100", "Other modules have lost contact with the engine computer.", ("Its fuse or relay", "A bad ground", "Wires damaged by heat or rodents"), ("Does the engine run? Then the fault came and went: look for a loose plug.", "Check the fuses for the engine computer."), SOON),
    ("U0101", "Other modules have lost contact with the transmission.", ("A bad plug at the transmission", "Its fuse", "The transmission's module"), ("Look at the plug on the transmission for fluid or corrosion.",), SOON),
    ("U0121 U0415", "Other modules have lost contact with the brakes' module. Plain braking works, ABS and stability control may not.", ("A bad plug at the ABS module", "Its fuse", "The ABS module"), ("Keep more distance until it is fixed: the wheels can lock.", "Check the ABS fuses."), SOON),
    ("U0140 U0155 U0151 U0131", "Modules in the car have lost contact with each other.", ("A weak battery", "A bad plug or wire", "The module that went silent"), ("Charge the battery, clear the codes and see which come back.",), SOON),
]


def _spread(text: str) -> list[str]:
    out = []
    for part in text.split():
        a, _, b = part.partition("-")
        rows = [a] if not b else [f"{a[0]}{n:04X}" for n in range(int(a[1:], 16), int(b[1:], 16) + 1)]
        # P0130-P0134 means those five. P013A is something else, and has to be named to be meant.
        out += rows if not (a + b)[1:].replace("P", "").isdigit() else [x for x in rows if x[1:].isdigit()]
    return out


# Which bank a code speaks of. Everything else named {bank} here is bank 1.
BANK2 = {"P0174", "P0175", "P2189", "P2190", "P2179", "P2180", "P2197", "P2198", "P2098", "P2099", "P0430", "P0431"} | {f"P{n:04X}" for n in range(0x150, 0x162)} | {f"P{n:04X}" for n in range(0x20, 0x26)}

BY_CODE = {code: (says, why, check, urgency) for codes, says, why, check, urgency in ENTRIES for code in _spread(codes)}


def find(code: str) -> dict | None:
    """The entry for a code, with its bank and cylinder filled in."""
    entry = BY_CODE.get(code)
    if not entry:
        return None
    says, why, check, urgency = entry
    # P0301 to P0312: the last two digits are the cylinder, written in tens and not in hex.
    names = {"bank": 2 if code in BANK2 else 1, "cyl": int(code[3:]) if code[3:].isdigit() else ""}

    def fill(text: str) -> str:
        return text.replace("{bank}", str(names["bank"])).replace("{cyl}", str(names["cyl"]))
    return {"says": fill(says), "why": [fill(x) for x in why], "check": [fill(x) for x in check], "urgency": urgency}
