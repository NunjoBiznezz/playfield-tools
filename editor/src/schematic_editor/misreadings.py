"""Words that OCR probably got wrong, and what they most likely are: PESET is RESET.

A word is compared with those that pinball schematics use, with the glossary's, and with the
ones in labels that somebody has checked. Letters that look alike on a drawing count as less
of a difference than others.
"""

import re
from collections import Counter

from schematic_ocr.glossary import DASH, WILLIAMS, letters

# Common words of electro-mechanical machines. Those that are only here so that they aren't
# taken for a misreading of another (BELL for BALL) matter as much.
WORDS = frozenset("""
    ACTUATOR ADJUST ADJUSTMENT ADVANCE ALTERNATING ALTERNATOR AMPERE ANTI APRON ARCH ARE BACK BACKBOX
    BALL BALLS BANK BANKS BELL BELLS BLACK BLUE BOARD BONUS BOTTOM BOTTOMS BOX BREAK BROWN BULB BUMPER
    BUMPERS BUST BUTTON BUTTONS CABINET CAM CARD CARDS CENTER CENTERS CHANGE CHANGES CHEAT CHIME
    CHIMES CHUTE CIRCUIT CIRCUITS CLOSE CLOSED CLOSES CODE COIL COILS COIN COINS COLOR COLORS
    CONSERVATIVE CONTACT CONTACTS CONTROL COUNT COUNTER CREDIT CREDITS CUTOUT DEALER DECAGON DELAY
    DETENT DIAGRAM DIFFERENT DISC DISPLAY DOOR DOUBLE DOWN DROP DRUM DRUMS DWELL EJECT ELECTRONICS
    ENERGIZED EXTRA FEATURE FIRST FLIPPER FLIPPERS FOUR FRONT FUSE FUSES GAME GAMES GATE GREEN GREY
    HANDLE HIGH HOLD HOLDS HOLE HOLES IMPULSE INDEX INSERT INSERTS INTERLOCK JACK JOKER JUMPER KICK
    KICKER KICKERS KNOCKER LAMP LAMPS LANE LANES LARGE LAST LATCH LATCHED LEFT LEVEL LIBERAL LIGHT
    LIGHTS LINE LITE LITES LOCATION LOCATIONS LOCK LOCKOUT MACHINE MAKE MASTER MATCH MISCELLANEOUS
    MODEL MOTOR MUST NORMALLY NUMBER OPEN OPENS ORANGE OUTHOLE OUTLET OVER PANEL PLACE PLAY PLAYER
    PLAYERS PLAYFIELD PLAYMETER PLAYS PLUG POINT POINTS POSITION POSITIONS POWER PULSE PULSES RAIL
    REBOUND RELAY RELAYS RELEASE RELEASES REPLAY REPLAYS RESET RESETS RESISTOR RETURN RIGHT ROLLOVER
    ROLLOVERS RUNS RUNWAY SCORE SCORES SECOND SELECTOR SERIES SERVICE SHOOTER SHOWN SIDE SINGLE SLAM
    SLING SLOT SMALL SOCKET SPECIAL SPINNER SPLICE START STEP STEPPER STOP STROKE SWITCH SWITCHES
    SYMBOL SYMBOLS TABLE TARGET TARGETS TENS THIRD THIS THRU TILT TIMES TOGGLE TOTAL TRANSFORMER TRIP
    TROUGH UNIT UNITS UPPER VOLT VOLTS WHEN WHITE WIRE WIRES WITH YELLOW ZERO
""".split())
ALIKE = ("O0DQCG", "OAU", "PRFE", "B8SGED", "HNM", "ILT1J", "UV", "GCES", "5S", "2Z", "DB", "WM",
         "KX", "AR", "YVT", "OB")
LESS = 0.5  # what it costs to take one for the other
MOST = 1.0  # cost for a word of four or five letters; longer ones can have half as much again
SEVERAL = 3  # a word in this many checked labels is a word


def _cost(a, b):
    if a == b:
        return 0
    return LESS if any(a in group and b in group for group in ALIKE) else 1


def distance(a, b, most=9):
    """How different two words in capitals are. Stops counting above `most`."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(last[j] + 1, row[-1] + 1, last[j - 1] + _cost(x, y)))
        if min(row) > most:
            return most + 1
    return row[-1]


def _closest(word, choices, most):
    """(the choice most like a word, how different it is), if one is more like it than all
    others are."""
    ranked = sorted((distance(word, choice, most), choice) for choice in choices)[:2]
    if not ranked or ranked[0][0] > most:
        return None
    if len(ranked) > 1 and ranked[1][0] == ranked[0][0]:
        return None
    return ranked[0][1], ranked[0][0]


class Reader:
    def __init__(self, labels, glossary):
        checked = Counter(
            word for label in labels if label.checked
            for word in set(re.findall(r"[A-Z]{4,}", label.text.upper()))
        )
        self.glossary = glossary
        # A misreading that was overlooked when its label was checked doesn't repeat much.
        self.words = WORDS | {word for word, times in checked.items() if times >= SEVERAL}
        for printed, meaning in (*WILLIAMS["abbreviations"], *glossary.abbreviations,
                                 *glossary.colors):
            self.words |= set(re.findall(r"[A-Z]{4,}", f"{printed} {meaning}".upper()))
        self.colors = {letters(p) for p, _ in glossary.colors} | {"GREY"}
        self._known = {}

    def _word(self, word):
        """(what a word should be, whether that is fairly sure)."""
        capitals = word.upper()
        if capitals.endswith("RE") and capitals[:-2] in self.words and capitals not in self.words:
            return f"{word[:-2]} {word[-2:]}", True  # RESETRE is RESET RE
        if capitals not in self._known:
            answer = capitals, True
            if capitals not in self.words and sum(c.isalpha() for c in word) >= 3:
                most = MOST if len(word) < 6 else 1.5 * MOST
                if best := _closest(capitals, self.words, most):
                    answer = best[0], best[1] <= (LESS if len(word) < 6 else MOST)
            self._known[capitals] = answer
        right, sure = self._known[capitals]
        if right == capitals:
            return word, True
        if word[0].isupper() and any(c.islower() for c in word):
            right = right.capitalize()
        return (right.lower() if word.islower() else right), sure

    def _wire(self, text):
        """The same for a wire color with a piece that isn't in the table: P-O is R-O."""
        sure = True
        def piece(match):
            nonlocal sure
            code = match.group().upper()
            if code in self.colors:
                return match.group()
            near = [c for c in self.colors if len(c) == len(code) or len(code) > 2]
            best = _closest(code, near, LESS if len(code) < 3 else MOST)
            # So few letters leave room for doubt, except for the one that is always the same.
            sure = sure and best is not None and (len(code) > 2 or (code, best[0]) == ("P", "R"))
            return best[0] if best else match.group()
        return re.sub(r"[A-Za-z0-9]+", piece, text), sure

    def read(self, text):
        """(what a label should say, whether that is fairly sure). The same text if nothing
        seems to be wrong with it."""
        if self.glossary.wire_doubt(text):
            fixed, sure = self._wire(text)
            return (fixed, sure) if self.glossary.is_wire(fixed) else (text, True)
        if re.search(rf"^\s*{DASH}|{DASH}\s*$", text) or self.glossary.is_wire(text):
            return text, True
        sure = True
        def word(match):
            nonlocal sure
            right, certain = self._word(match.group())
            sure = sure and certain
            return right
        return re.sub(r"(?<![A-Za-z0-9])[A-Za-z0-9]{4,}(?![A-Za-z0-9])", word, text), sure


def find_misreadings(items, glossary):
    """[(item, what it should say, whether that is fairly sure)] for labels that nobody has
    checked, on all pages."""
    reader = Reader([item.label for item in items], glossary)
    found = []
    for item in items:
        label = item.label
        if label.symbol or not label.text or (label.checked and not glossary.wire_doubt(label.text)):
            continue
        if label.word.get("as_is"):
            continue
        text, sure = reader.read(label.text)
        if text != label.text:
            found.append((item, text, sure))
    return found
