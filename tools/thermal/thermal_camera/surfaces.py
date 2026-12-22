"""How well a surface radiates, in words a person can choose from.

The numbers are for long-wave cameras, from Optris' table (optris.com, Emissivity Table) and, for vinyl tape, from the
tables in FLIR's manuals. They are good to two digits at best: a surface's age and finish matter more than the table.
"""

SURFACES = [
    {"id": "board", "name": "Circuit Board", "e": 0.91, "text": "Solder mask and bare laminate"},
    {"id": "plastic", "name": "Black Plastic", "e": 0.93, "text": "Chips, connectors, relays, breakers"},
    {"id": "tape", "name": "Electrical Tape", "e": 0.96, "text": "Vinyl tape, stuck flat. The way to measure shiny metal"},
    {"id": "paint", "name": "Paint", "e": 0.93, "text": "Any colour, white too. Not metallic paint"},
    {"id": "wall", "name": "Wall", "e": 0.91, "text": "Plaster, drywall, brick, wallpaper"},
    {"id": "concrete", "name": "Concrete", "e": 0.95, "text": "Floors, block"},
    {"id": "wood", "name": "Wood", "e": 0.91, "text": "Bare or varnished"},
    {"id": "rubber", "name": "Rubber", "e": 0.93, "text": "Belts, hoses, tyres"},
    {"id": "ceramic", "name": "Ceramic and Glass", "e": 0.92, "text": "Tiles, resistors, glass. It shows the surface, never what is behind"},
    {"id": "skin", "name": "Skin or Water", "e": 0.97, "text": "Hands, wet surfaces. This is not a clinical thermometer"},
    {"id": "anodized", "name": "Dull Anodized Aluminium", "e": 0.95, "text": "Black or grey heat sinks. A clear shiny one is nearer 0.55"},
    {"id": "rust", "name": "Rusty Steel", "e": 0.75, "text": "Between 0.6 and 0.85, so expect several degrees of doubt"},
    {"id": "oxide", "name": "Dark, Oxidized Copper", "e": 0.70, "text": "Between 0.6 and 0.8"},
    {"id": "shiny", "name": "Shiny Metal", "e": None, "text": "Bare copper, solder, tin, polished steel: 0.02 to 0.3"},
]
BY_ID = {s["id"]: s for s in SURFACES}
SHINY = ("Shiny metal reads far too low. It is a mirror here: most of what the camera gets from it is the heat of the room and of "
         "you. Put a piece of electrical tape on it, wait until the tape is as warm as the metal, and measure the tape.")

# Things people want to measure, and their smaller side in mm.
PARTS = [
    ("0402 resistor", 0.5), ("0603 resistor", 0.8), ("0805 capacitor", 1.25), ("SOT-23 transistor", 1.3), ("SOIC-8 chip", 3.9),
    ("5 x 5 mm QFN chip", 5.0), ("TO-220 transistor", 10.0), ("Electrolytic capacitor, 10 mm", 10.0), ("Relay", 15.0),
    ("Circuit breaker", 18.0), ("Wall socket", 70.0), ("Radiator", 400.0),
]
