"""
Word fixing: OCR on hand lettering often gets a word nearly right ("TRANSFORRER",
"JL0-BLO"). When a word read is close to a common schematic word, that word is added
as extra invisible text at the same spot, so a search for TRANSFORMER finds it. The
word as read is kept too, so nothing that was read correctly is lost.

Add your own words with --words FILE (one per line).
"""

import difflib
import re

SCHEMATIC_WORDS = """
YELLOW BLACK BLUE BLU RED GREEN GRN WHITE WHT BROWN BRN ORANGE ORN GRAY GREY SLATE VIOLET
PURPLE TAN PINK TRACER STRIPE
OUTLET TRANSFORMER PRIMARY SECONDARY FUSE AMP AMPS VOLT VOLTS SLO-BLO WATT WATTS OHM OHMS
RESISTOR CAPACITOR CONDENSER DIODE RECTIFIER BRIDGE THERMISTOR GROUND PLUG CORD LINE
RELAY SWITCH SWITCHES COIL COILS MOTOR UNIT LAMP LAMPS LIGHT LIGHTS BULB CONTACT CONTACTS
RESET STEPPER STEP CAM CAMS ZERO TRIP LATCH LOCKOUT HOLD HOLDING RELEASE
BUMPER BUMPERS POP SLINGSHOT KICKER KICKERS FLIPPER FLIPPERS ROLLOVER ROLLOVERS TARGET
TARGETS SPINNER GATE SAUCER HOLE HOLES CHUTE TROUGH OUTHOLE SHOOTER PLUNGER LANE LANES
BONUS CREDIT CREDITS REPLAY REPLAYS SCORE SCORES MATCH TILT GAME OVER BALL BALLS COIN
CHIME CHIMES BELL KNOCKER COUNTER METER PLAYER PLAYERS SPECIAL EXTRA ADVANCE ALTERNATE
SEQUENCE TOTALIZER SELECTOR LIMIT ADJUSTMENT NORMAL OPEN CLOSED CENTER LEFT RIGHT TOP
BOTTOM UPPER LOWER FRONT REAR CABINET BACKBOX PLAYFIELD BACKGLASS INSERT INSERTS
ONES TENS HUNDREDS THOUSANDS UNITS REEL REELS DROP ARROW STAR WHEEL ROTATING ILLUMINATION
POINT POINTS VALUE LIT WHEN SERVICE MANUAL SCHEMATIC DIAGRAM WIRING NOTE SEE
LITE LITES DISPLAY DISPLAYS SWS CONT DRUM DRUMS DEALER SINGLE DOUBLE OUTHOLE EJECT
DELAY PLAY PLAYS COUNT COUNTS INDEX IND BUSY CHEAT ANTI KICK OFF ON TOGGLE TENS DIGIT
""".split()


def _norm(s):
    """Upper case, letters and digits only."""
    return re.sub(r"[^A-Z0-9]", "", s.upper())


class WordFixer:
    """Suggests the common word a misread word was probably meant to be."""

    def __init__(self, extra_words=(), cutoff=0.7):
        self.cutoff = cutoff
        self.by_norm = {}
        for w in list(SCHEMATIC_WORDS) + [w.strip() for w in extra_words if w.strip()]:
            self.by_norm.setdefault(_norm(w), w.upper())
        self.norms = list(self.by_norm)

    def fix(self, text):
        """The common word `text` is close to, or None if it is already one / not close.
        Short words and numbers are left alone (too easy to turn into a wrong word)."""
        n = _norm(text)
        if len(n) < 4 or sum(ch.isalpha() for ch in n) < 0.75 * len(n) or n in self.by_norm:
            return None
        m = difflib.get_close_matches(n, self.norms, n=1, cutoff=self.cutoff)
        return self.by_norm[m[0]] if m else None
