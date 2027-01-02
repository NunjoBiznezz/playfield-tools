"""Components and units: what they are.

A component is one relay, coil, switch, lamp and so on. It is defined once, and any number
of labels can belong to it. A unit (the Bonus Unit) is an assembly that components are part
of. The format is described in schematic_ocr.pdfdata; components.py makes the changes.
"""

import re

from schematic_ocr.glossary import letters

TYPES = ("Relay", "Coil", "Switch", "Lamp", "Motor", "Fuse", "Transformer")
LOCATIONS = ("Playfield", "Backbox", "Bottom panel", "Cabinet", "Coin door")
PARTS = ("Coil", "Switch A", "Switch B", "Switch C", "Switch D")
MAX_NAME = 100

# What a drawn symbol can show, as stored and as shown to a person.
SYMBOLS = {
    "coil": "Coil",
    "switch-open": "Switch, normally open",
    "switch-closed": "Switch, normally closed",
    # M-B: one long leaf that opens one contact and closes another. Drawn as two in one.
    "switch-both": "Switch, make-break",
    # One of the copper contacts on the board of a stepper unit that its wiper passes over.
    "contact": "Wiper contact",
    "lamp": "Lamp",
    "motor": "Motor",
    "fuse": "Fuse",
    "other": "Other symbol",
}

# The last word of a name usually says what it is.
TYPE_WORDS = {
    "re": "Relay", "relay": "Relay",
    "coil": "Coil", "solenoid": "Coil",
    "sw": "Switch", "switch": "Switch",
    "lamp": "Lamp", "light": "Lamp", "lite": "Lamp", "lites": "Lamp",
    "motor": "Motor", "fuse": "Fuse", "transformer": "Transformer",
}


def plain(text):
    """Without case, spaces or full stops, so "gate re" finds GATE RE. and G.ATERE."""
    return re.sub(r"[\s.]", "", text).casefold()


def by_name(entry):
    """Sorts No. 2 before No. 10."""
    pieces = re.split(r"(\d+)", entry["name"].casefold())
    return [(piece.isdigit(), int(piece) if piece.isdigit() else piece) for piece in pieces if piece]


def _last_word(name):
    words = [word for word in re.findall(r"[a-z]+", name.casefold()) if len(word) > 1]
    return words[-1] if words else ""


def split_location(name):
    """(name without where it is, the location): Trough Switch (Playfield) is two things."""
    match = re.fullmatch(r"(.*\S)\s*\(([^()]*)\)[\s.]*", name)
    if match:
        for place in LOCATIONS:
            if letters(place) == letters(match[2]):
                return match[1].strip(" .,"), place
    return name, ""


def guess_type(name):
    return TYPE_WORDS.get(_last_word(name), "")


def sounds_like_unit(name):
    return _last_word(name) == "unit"


def suggest_name(label, readings=()):
    """A name for the component a label is about: GATE RE. -> Gate Relay.
    `readings` are what the glossary makes of it."""
    size = len(label.text.split())
    if readings:
        return in_words(readings[0])
    spelled_out = [term for term in label.also if len(term.split()) == size]
    words = in_words(max([label.text, *spelled_out], key=len)).split()
    if len(words) > 1:
        words[-1] = {"re": "Relay", "sw": "Switch"}.get(plain(words[-1]), words[-1])
    return " ".join(words)


def in_words(text):
    """Lettering as you would write it: 1ST PLAYER 10-PT. -> 1st Player 10 Pt."""
    text = re.sub(r"(?<=\d)\s*-\s*(?=[A-Za-z]{2})", " ", text.strip(" .,-"))
    text = re.sub(r"\b\d+(ST|ND|RD|TH)\b", lambda match: match.group().lower(), text)
    text = re.sub(r"(?<![A-Za-z.])(?<!\b[A-Z]-)[A-Z]{2,}(?![A-Za-z]|\.[A-Z]|-[A-Z]\b)",
                  lambda match: match.group().capitalize(), text)
    return " ".join(re.sub(r"\bOf\b", "of", text).split())


class Catalog:
    """The components and units of one PDF, each as its record, by id.

    Never altered: a change makes a new one, so undo can simply put the old one back.
    """

    def __init__(self, components=(), units=()):
        self.components = {entry["id"]: entry for entry in components}
        self.units = {entry["id"]: entry for entry in units}
        self.entries = {**self.components, **self.units}
        for entry in self.entries.values():
            entry["name"]  # raise now if one is missing

    def records(self):
        """As they are stored in the PDF. Left out when there are none."""
        lists = {"components": list(self.components.values()), "units": list(self.units.values())}
        return {key: entries for key, entries in lists.items() if entries}

    def find(self, name):
        """The id of the component or unit with this name, or None."""
        wanted = plain(name)
        return next((id for id, e in self.entries.items() if plain(e["name"]) == wanted), None)

    def location(self, entry):
        """Where it is in the machine: its own place, or else its unit's."""
        unit = self.units.get(entry.get("unit"), {})
        return entry.get("location") or unit.get("location", "")

    def put(self, entry):
        """With `entry` added, or in place of the one with its id."""
        if entry["id"].startswith("u"):
            return Catalog(self.components.values(), {**self.units, entry["id"]: entry}.values())
        return Catalog({**self.components, entry["id"]: entry}.values(), self.units.values())

    def drop(self, id):
        components = [
            {key: value for key, value in e.items() if not (key == "unit" and value == id)}
            for e in self.components.values()
            if e["id"] != id
        ]
        return Catalog(components, [e for e in self.units.values() if e["id"] != id])

    def add(self, name, is_unit=False, **fields):
        """(catalog with a new component or unit, its id)."""
        kind = "u" if is_unit else "c"
        used = [int(id[1:]) for id in self.entries if id[0] == kind and id[1:].isdigit()]
        entry = tidy({"id": f"{kind}{max(used, default=0) + 1}", "name": name, **fields})
        return self.put(entry), entry["id"]


def tidy(entry):
    """Without empty fields."""
    return {key: value for key, value in entry.items() if value}
