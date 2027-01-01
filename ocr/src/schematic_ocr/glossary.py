"""
What the abbreviations and wire colour codes on a schematic mean.

A glossary is two lists of [as printed, meaning], kept in the PDF's data as
    "glossary": {"abbreviations": [["Re", "Relay"], ...], "colors": [["Blu", "Blue"], ...]}
It makes more words searchable at a label: GATE RE. is also found as GATE RELAY, and G-Y as
GREEN-YELLOW. They are worked out from the list each time, never stored with the label, so
changing an entry changes every label that uses it.

A meaning can offer a choice, as in "Insert / Backbox".
"""

import re

# As printed in the tables on Williams' Lady Luck (1968). Grey is used there but not listed.
WILLIAMS = {
    "abbreviations": [
        ["Adj", "Adjustment"], ["Amp", "Ampere"], ["Bk", "Break"], ["Bot", "Bottom"],
        ["Cent", "Center"], ["C.", "Close"], ["Cons", "Conservative"], ["D.U.", "Drum Unit"],
        ["E.O.S.", "End of Stroke"], ["G.O.", "Game Over"], ["Imp", "Impulse"],
        ["Ind", "Index"], ["Ins", "Insert / Backbox"], ["Lib", "Liberal"], ["L.", "Left"],
        ["M-B", "Make Break"], ["No.", "Number"], ["O.", "Open"], ["P.F.", "Playfield"],
        ["Pt", "Point"], ["Pos", "Position"], ["Re", "Relay"], ["R.P.", "Replay"],
        ["R.", "Right"], ["R.O.", "Rollover"], ["Sw", "Switch"], ["Sws", "Switches"],
        ["S.U.", "Step Unit"], ["V.", "Volt"],
    ],
    "colors": [
        ["R", "Red"], ["Blu", "Blue"], ["Y", "Yellow"], ["G", "Green"], ["W", "White"],
        ["Br", "Brown"], ["O", "Orange"], ["B", "Black"], ["J", "Jumper"], ["Grey", "Grey"],
    ],
}

LOOKALIKES = {"O": "[O0]", "S": "[S5]"}  # letters OCR takes for digits, in E.O.S. and the like
ALSO_WORDS = {"GO"}  # needs its full stops to be an abbreviation
MEASURES = {"volt", "ampere"}  # can follow a number directly: 6V
DASH = r"[-\u2013\u2014=]"
# A coil by type, wire gauge and turns: M-29-1100, or FL-28-375/28-400 for a double winding.
COIL = re.compile(
    r"\W*([A-Z]{1,2}\d?)\W{0,3}(\d{2})\W{1,3}(\d{3,4})(?:\W{1,3}(\d{2})\W{1,3}(\d{3,4}))?\W*")


def coil_number(text):
    """The coil number that `text` is, always written M-29-1100. "" if it isn't one."""
    match = COIL.fullmatch(text)
    if not match:
        return ""
    kind, gauge, turns, gauge2, turns2 = match.groups()
    return f"{kind}-{gauge}-{turns}" + (f"/{gauge2}-{turns2}" if turns2 else "")


def letters(text):
    """Only the letters and digits, in capitals: how entries are compared."""
    return re.sub(r"[\W_]", "", text).upper()


def _pattern(printed, meaning):
    """A regular expression for an abbreviation as it may turn up on a label."""
    pieces = [piece for piece in re.split(r"[\W_]+", printed) if piece]
    before, after = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
    if len(pieces) > 1:  # D.U., which is also written D. U., D-U and DU
        gap = r"[.\s-]+" if "".join(pieces).upper() in ALSO_WORDS else r"[.\s-]*"
        spelled = [LOOKALIKES.get(p.upper(), re.escape(p)) for p in pieces]
        return before + gap.join(spelled) + r"\.?" + after
    word = re.escape(pieces[0])
    if meaning.casefold() == "number":  # not the NO of NO MATCH
        return before + word + r"\.?(?=[\s-]*\d)"
    if meaning.casefold() in MEASURES:
        return r"(?:(?<=\d)|(?<=\d\s))" + word + r"(?:\.|" + after + ")"
    if len(pieces[0]) == 1:
        # One letter means too many things. It has to have its full stop or come before a
        # word, and not be part of something like P.O.
        alone = r"(?<![A-Za-z0-9])(?<![A-Za-z0-9][.-])"
        return alone + word + r"(?:\.(?!\s?[A-Za-z]\b)|(?=\s+(?:&|[A-Za-z]{3})))" + after
    return before + word + r"\.?" + after


class Glossary:
    """Never altered: a change makes a new one, so undo can put the old one back."""

    def __init__(self, records=None):
        records = records or {}
        self.abbreviations = [(p, m) for p, m in records.get("abbreviations", ())]
        self.colors = [(p, m) for p, m in records.get("colors", ())]
        self._known = {}
        usable = [(p, m) for p, m in self.abbreviations if letters(p) and m.strip()]
        # Longest first, so that R.P. is not taken for R.
        usable.sort(key=lambda entry: -len(letters(entry[0])))
        self._entries = usable
        self._abbreviation = re.compile(
            "|".join(f"({_pattern(p, m)})" for p, m in usable) or r"(?!)", re.IGNORECASE)
        self._color = {letters(p): (p, m) for p, m in self.colors if letters(p) and m.strip()}
        for p, m in self.colors:  # one that is already spelled out
            self._color.setdefault(letters(m), (p, m))
        if self._color:
            # A color spelled out needs no table: Williams' own leaves out Grey, and uses it.
            for _, m in WILLIAMS["colors"]:
                self._color.setdefault(letters(m), (m, m))
            self._color.setdefault("GRAY", self._color["GREY"])

    def __bool__(self):
        return bool(self.abbreviations or self.colors)

    def records(self):
        """As stored in the PDF."""
        return {"abbreviations": [list(e) for e in self.abbreviations],
                "colors": [list(e) for e in self.colors]}

    def expand(self, text):
        """The ways `text` reads with its abbreviations spelled out; often none."""
        return self._look_up(text)[0]

    def used(self, text):
        """The (printed, meaning) entries that `text` uses."""
        return self._look_up(text)[1]

    def is_wire(self, text):
        """Whether it is a wire colour and nothing else."""
        return self._wire(text) is not None

    def wire_doubt(self, text):
        """What is odd about a label that looks like a wire color but isn't one in the table,
        as P-O or BR-. "" if nothing is, or if it is something else altogether."""
        if not self.colors or not re.search(DASH, text) or len(text) > 16:
            return ""
        if self.is_wire(text) or coil_number(text) or re.search(rf"\s{DASH}\s", text):
            return ""
        pieces = [piece.strip(" .") for piece in re.split(DASH, text)]
        if len(pieces) > 4 or not all(re.fullmatch(r"[A-Za-z0-9]{0,6}", p) for p in pieces):
            return ""

        usual = {letters(printed) for printed, _ in WILLIAMS["colors"]}  # Grey, for one

        def known(piece):
            code = letters(piece).replace("0", "O").replace("8", "B")
            return code in self._color or code in usual

        named = [piece for piece in pieces if piece]
        if len(named) > 1 and letters(text) in {letters(p) for p, _ in self.abbreviations}:
            return ""  # M-B
        odd = [piece for piece in named if not known(piece)]
        digits = any(c.isdigit() for c in text)
        if len(odd) == len(named) or (odd and not any(c.isalpha() for c in text)):
            return ""  # something else, such as 7-8
        if any(len(piece) > 1 and piece.isdigit() for piece in odd):
            return ""  # 23-G
        if odd:
            verb = "is" if len(odd) == 1 else "are"
            return f"{' and '.join(dict.fromkeys(odd))} {verb} not in the color table"
        if len(named) == 1:
            return "a color seems to be missing"
        return "it has digits where the letters should be" if digits else ""

    def _look_up(self, text):
        if text not in self._known:
            number = coil_number(text)
            if number:  # printed M 29 1100 as often as M-29-1100
                self._known[text] = ([] if number in text else [number]), []
            else:
                self._known[text] = self._wire(text) or self._words(text)
        return self._known[text]

    def _wire(self, text):
        """For a label that is a wire colour and nothing else."""
        bare = re.sub(rf"^(?:{DASH}|[\s.])+|(?:{DASH}|[\s.])+$", "", text)
        found = []
        for piece in re.split(rf"[\s.]*{DASH}[\s.]*", bare):
            code = piece.upper()
            entry = self._color.get(code)
            if entry is None and re.search("[A-Za-z]", text):  # OCR takes O for 0, and B for 8
                entry = self._color.get(code.replace("0", "O").replace("8", "B"))
            if entry is None:
                return None
            found.append(entry)
        if len(found) == 2 and found[0] == found[1]:
            return None  # a line of the table itself: Blu - Blue
        # A lone letter is a colour only when drawn as part of the wire: -O-
        in_wire = re.match(rf"\s*{DASH}", text) and re.search(rf"{DASH}\s*$", text)
        if len(found) > 4 or (len(found) == 1 and len(bare) < 3 and not in_wire):
            return None
        meaning = self._color_name(found)
        return ([] if letters(meaning) == letters(text) else [meaning]), found

    @staticmethod
    def _color_name(found):
        return "-".join(meaning for _, meaning in found).upper()

    def _words(self, text):
        used, readings = [], []

        def wire_in_text(match):  # TO R-O @ 19C
            found = [self._color.get(code.upper()) for code in match.group().split("-")]
            if None in found:
                return match.group()
            used.extend(entry for entry in found if entry not in used)
            return self._color_name(found)

        original = text
        text = re.sub(r"(?<![\w.-])[A-Za-z]+(?:-[A-Za-z]+)+(?![\w.-])", wire_in_text, text)
        small = sum(c.islower() for c in original)
        capitals = small * 3 < sum(c.isupper() for c in original)  # 2nd PLAYER counts too
        for choice in range(3):
            more = False

            def spell_out(match):
                nonlocal more
                entry = self._entries[match.lastindex - 1]
                choices = [part.strip() for part in entry[1].split("/") if part.strip()]
                if any(c.casefold() in text.casefold() for c in choices):
                    return match.group()  # a line of the table itself: Re - Relay
                if entry not in used:
                    used.append(entry)
                more = more or len(choices) > choice + 1
                meant = choices[min(choice, len(choices) - 1)]
                spaced = " " if text[match.end():match.end() + 1].isdigit() else ""
                return (" " if text[:match.start()][-1:].isdigit() else "") + meant + spaced

            reading = self._abbreviation.sub(spell_out, text)
            if reading != original:
                reading = re.sub(r"\s+", " ", reading).strip()
                readings.append(reading.upper() if capitals else reading)
            if not more:
                break
        return list(dict.fromkeys(readings)), used
