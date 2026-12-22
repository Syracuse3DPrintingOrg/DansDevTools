"""What to buy. One place for prices, with the month they were looked up."""

GEAR = {
    "looked_up": "December 2026",
    "receiver": {"title": "38 kHz infrared receiver", "price": "$1 to $3",
                 "text": "A TSOP38238 or a VS1838B: three legs and a black window. Loose, or on a small board with the legs marked S, + and -."},
    "led": {"title": "Infrared LED, 940 nm, with a transistor", "price": "$1 to $3",
            "text": "A TSAL6200 or any 5 mm 940 nm LED, a 2N2222 or S8050 transistor, a 1 k\u03a9 and a 47 \u03a9 resistor. The pin alone is too weak for an LED."},
    "board": {"title": "Or a ready-made transmitter board", "price": "$2 to $6",
              "text": "Takes the place of the LED, the transistor and the resistors. Look for one with a transistor on it and three legs: signal, power and ground."},
    "not": ["A KY-005 board: it is a bare LED with no transistor, and reaches a hand's width.",
            "A receiver without a number: some are for 56 kHz, and hear most remotes badly.",
            "A radio remote (433 MHz garage doors, many ceiling fans): it sends no light, and nothing here hears it."]}
