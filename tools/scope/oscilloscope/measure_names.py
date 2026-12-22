"""What the measurements are called, apart from measure.py so that the page can have the names before numpy is needed."""

# id: (name, unit). The order is the one on the page.
NAMES = {
    "freq": ("Frequency", "Hz"), "period": ("Period", "s"), "duty": ("Duty", "%"), "vpp": ("Peak to Peak", "V"),
    "high": ("High Level", "V"), "low": ("Low Level", "V"), "max": ("Highest", "V"), "min": ("Lowest", "V"),
    "mean": ("Average", "V"), "rms": ("RMS", "V"), "acrms": ("RMS Without DC", "V"),
    "rise": ("Rise Time", "s"), "fall": ("Fall Time", "s"), "over": ("Overshoot", "%"),
    "width": ("Pulse Width", "s"), "gap": ("Gap Width", "s"),
}
