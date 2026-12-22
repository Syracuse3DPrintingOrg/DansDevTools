"""What to buy, for somebody who has no thermal camera yet, and how it goes on the header.

Prices are for one, in US dollars, as seen on makers' and shops' own pages in the month below. This is the only place
they are written down.
"""

PRICES_FROM = "December 2026"

GEAR = [
    {"id": "mlx90640-55", "name": "MLX90640 board, 55 degree lens", "price": "$55 to $75", "points": "32 x 24 points", "best": True,
     "for": "The one to get for circuit boards. At 10 cm one point covers 3 mm.",
     "which": "Waveshare MLX90640-D55, Adafruit 4407 or SparkFun SEN-14844, or any board with nothing but the sensor and the pins VIN, GND, SDA and SCL. "
              "The GY-MCU90640 has a processor of its own that talks serial: it works here only with its PS pad joined to ground."},
    {"id": "mlx90640-110", "name": "MLX90640 board, 110 degree lens", "price": "$40 to $75", "points": "32 x 24 points",
     "for": "For rooms, walls and machines close by. On a circuit board its points are nearly three times as coarse.",
     "which": "Waveshare MLX90640-D110, Adafruit 4469 or SparkFun SEN-14843."},
    {"id": "usb", "name": "Topdon TC001 or InfiRay P2 Pro", "price": "$180 to $280", "points": "256 x 192 points",
     "for": "Sixty times the points, over USB. Parts as small as a 0805 show up.",
     "which": "Only models that plug in as USB 0bda:5830. The TC001 Max, the TC002 for iPhones and the newer P3 speak another language and do not work here."},
    {"id": "mlx90641", "name": "MLX90641 board", "price": "About $45", "points": "16 x 12 points",
     "for": "Fewer points and less noise than the MLX90640. For watching one machine.", "which": "Waveshare MLX90641-D55. The same pins and the same address."},
    {"id": "amg8833", "name": "AMG8833 board (Grid-EYE)", "price": "$25 to $50", "points": "8 x 8 points",
     "for": "Shows where something warm is, from 0 to 80 \u00b0C. Too coarse for a circuit board.", "which": "Adafruit 3538, SparkFun SEN-14607 and their copies."},
    {"id": "mlx90614", "name": "MLX90614 thermometer (GY-906)", "price": "$10 to $25", "points": "One point",
     "for": "One temperature without touching: a bearing, a pan, a bed. No picture.", "which": "The 3 V kind (type BAA). It needs the I2C bus at 100 kHz."},
]

# Pin on the 40-pin header, and what goes there. The same four for every board above.
WIRES = [
    {"place": 1, "pin": "3.3 V", "to": "VIN or VCC", "tone": "3v3"},
    {"place": 3, "pin": "SDA, GPIO 2", "to": "SDA", "tone": "i2c"},
    {"place": 5, "pin": "SCL, GPIO 3", "to": "SCL", "tone": "i2c"},
    {"place": 6, "pin": "Ground", "to": "GND", "tone": "gnd"},
]
