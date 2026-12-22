"""Three checks of a building, and the verdict each comes to: how to do it, and what 768 points cannot tell.

The numbers have sources. Insulation: RESNET's Interim Guidelines for Thermographic Inspections of Buildings (2010) ask
for at least 10 C between inside and outside for 4 hours. Breakers: ANSI/NETA MTS table 100.18, as Fluke and others
reprint it, for similar parts under a similar load: 1 to 3 C a possible fault, 4 to 15 C a probable one, over 15 C a
major one."""

GUIDES = [
    {"id": "insulation", "icon": "layers", "title": "Missing Insulation", "text": "A gap in a wall or a ceiling shows as a patch that is colder in winter and warmer in summer",
     "palette": "iron", "span": 6, "mark": ("The Patch", "Good Wall"),
     "steps": [
         ("Wait for the right day", "It has to be at least 10 \u00b0C (18 \u00b0F) warmer inside than outside, or the other way round, and to have been so for four hours."),
         ("Keep the sun out of it", "No sun on that wall for some hours. Work from the inside, in the evening or early in the morning."),
         ("Clear the wall", "Move furniture and pictures away and wait half an hour. What stood there leaves a cold patch of its own."),
         ("Stand 1 to 2 m away", "Look straight at the wall. Studs show as thin lines at an even distance: that is how a sound wall looks."),
         ("Look for blocks between the studs", "A missing batt is a rectangle with sharp edges between two studs. A draught is a cold streak that fans out from a crack."),
         ("Mark the patch and good wall", "Put point 1 on the patch and point 2 on wall that looks right, at the same height.")],
     "limits": "With 768 points a stud 40 mm wide is one point across from about 1.3 m with the 55 degree lens, and lost from further away. The picture says where to look. "
               "Open the wall, or put a camera through a small hole, before paying for insulation."},
    {"id": "breaker", "icon": "bolt", "title": "Warm Breaker or Connection", "text": "A loose screw or a worn contact is warmer than its neighbour under the same load",
     "palette": "iron", "span": 10, "mark": ("The Warm One", "Its Neighbour"),
     "steps": [
         ("Leave the cover on", "Opening a live panel is work for an electrician with the right gear. With the cover on, look at the faces of the breakers."),
         ("Load it first", "Switch on what the circuit feeds and give it 30 minutes. With no load there is no heat. Heat grows with the square of the current."),
         ("Come close", "At 20 cm a breaker is three points wide. From further away its heat is mixed with its neighbours'."),
         ("Measure plastic", "Read the black plastic, not the screws or the bus bar. Shiny metal reads far too low."),
         ("Compare like with like", "Put point 1 on the warm one and point 2 on a breaker of the same size that carries about the same load.")],
     "limits": "The face of a breaker is much cooler than the contact inside it. A small difference here can be a large one there, and a breaker of the arc-fault or "
               "ground-fault kind runs a few degrees warm by itself. A smell, a buzz or a brown mark needs an electrician today, whatever the picture shows."},
    {"id": "leak", "icon": "drop", "title": "Water Leak", "text": "A wet place dries, and drying cools it. A hot pipe that leaks warms the wall around it",
     "palette": "iron", "span": 5, "mark": ("The Spot", "Dry Wall"),
     "steps": [
         ("Turn the water on", "Run the shower, the tap or the heating for ten minutes. For a hot pipe, use hot water."),
         ("Let air move", "A wet patch is only colder while it dries. In a closed damp room it may not show at all."),
         ("Look for a patch with a soft edge", "Water spreads downward and outward, without the straight edges of a missing batt. It often starts at a pipe, a window or a joint."),
         ("Mark the spot and dry wall", "Put point 1 on the patch and point 2 on wall that is dry for certain."),
         ("Look again tomorrow", "Keep a picture now and one from the same place a day later. Compare shows whether it grew.")],
     "limits": "The camera sees temperature, not water. A draught, a stud or a cold pipe look the same. Touch it, or use a moisture meter, before opening the wall."},
]
BY_ID = {g["id"]: g for g in GUIDES}


def verdict(ident: str, first: float, second: float, unit: str = "C") -> dict:
    """What the two marked places say: {"text", "tone"}."""
    from .words import diff
    gap = first - second
    d = f"{diff(gap, unit)} \u00b0{unit}"
    if ident == "breaker":
        if gap < 1:
            return {"text": "It is no warmer than its neighbour.", "tone": "ok"}
        if gap < 4:
            return {"text": f"{d} warmer than its neighbour: a possible fault. Look again under more load.", "tone": "warn"}
        if gap <= 15:
            return {"text": f"{d} warmer than its neighbour: a probable fault. Have an electrician check it soon.", "tone": "warn"}
        return {"text": f"{d} warmer than its neighbour: a serious fault. Switch the circuit off and call an electrician.", "tone": "bad"}
    if ident == "insulation":
        if abs(gap) < 1:
            return {"text": "The patch and the good wall are alike. Nothing is missing here, or it is not cold enough outside to show.", "tone": "ok"}
        if abs(gap) < 2:
            return {"text": f"{d} {'warmer' if gap > 0 else 'colder'}: about what a stud or a corner does.", "tone": "ok"}
        return {"text": f"{d} {'warmer' if gap > 0 else 'colder'} than good wall. Straight edges between two studs mean missing insulation, a fan shape means a draught.", "tone": "warn"}
    if ident == "leak":
        if abs(gap) < 0.7:
            return {"text": "The spot and the dry wall are alike.", "tone": "ok"}
        if gap < 0:
            return {"text": f"{d} colder than dry wall. It may be wet. Check it with a moisture meter.", "tone": "warn"}
        return {"text": f"{d} warmer than dry wall. A hot pipe runs here, or leaks here.", "tone": "warn"}
    return {"text": "", "tone": ""}
