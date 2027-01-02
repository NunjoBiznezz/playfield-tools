"""Working out which component each symbol belongs to, from the lettering beside it.

A name is nearly always printed just above its symbol, on one line or two. The same name
turns up again and again, a relay's coil once and then each of its contacts, so a name that
was misread is corrected by the others.
"""

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from types import SimpleNamespace

from schematic_ocr.glossary import WILLIAMS, Glossary, coil_number, letters

from .catalog import SYMBOLS, guess_type, plain, sounds_like_unit, split_location, suggest_name

# In points. Lettering is about 7 high on a scan at full size.
ABOVE = 16  # the most space between a symbol and its name
LINES = 6  # and between two lines of one name
WORDS = 10  # and between two words of a line
TOUCH = 5  # a name may run into the box drawn round its symbol
ALIKE = 0.84  # names as alike as this are one name, misread


NAME_PART = 0.4  # of a box, from the top, where lettering is a name and not the coil's number
NEXT = 38  # from one wiper contact to the next in a row, with one missing between
LEVEL = 4  # how far it may be out of line
UNEVEN = 0.3  # of the usual space
ROW = 4  # the fewest that are taken to be a row
CLOSE = 4  # from a wiper contact to what is printed beside it
BESIDE = 24  # from a row to the name of its unit
OFTEN = 3  # a name read this many times is taken to be right

VALUE_TEXT = re.compile(r"\d{1,3}|[A-Z]{1,2}\d?")  # 20, B, and not a wire color or a misreading

# A wire color by the look of it, even if misread: B-, 8-Y, GREY-0
WIRE = re.compile(r"\W*[A-Z0-9]{1,4}\W*[-=]\W*[A-Z0-9]{0,4}\W*", re.IGNORECASE)
ENDING = re.compile(
    r"\b(RE|RELAY|SWS?|SWITCH(ES)?|COIL|POS|POSITION|BK|BREAK)\b[\s.,]*(\([^)]*\))?[\s.,)]*$",
    re.IGNORECASE,
)
RELAY = re.compile(r"\w.*\b(RE|RELAY)[\s.,]*$", re.IGNORECASE)
SIDES = {"left", "right", "top", "bottom", "center", "upper", "lower"}


@dataclass
class Line:
    labels: list
    box: tuple

    @property
    def text(self):
        return " ".join(label.text for label in self.labels)


@dataclass
class Suggestion:
    item: object  # the symbol
    name: str  # of the component or unit it seems to belong to
    part: str
    printed: str  # the lettering that says so
    box: tuple  # round that, in points
    sure: bool  # the lettering was checked, or read the same several times
    location: str = ""  # in the machine, if that is printed too
    mark: str = ""  # for a wiper contact, what is printed beside it


def _around(boxes):
    x0, y0, x1, y1 = zip(*boxes)
    return min(x0), min(y0), max(x1), max(y1)


def _inside(box, other):
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return other[0] <= x <= other[2] and other[1] <= y <= other[3]


def _is_name_in(label, box):
    """Whether a label in the box of a symbol is its name, taken in when that was drawn."""
    middle = (label.box[1] + label.box[3]) / 2
    return middle < box[1] + NAME_PART * (box[3] - box[1]) and not coil_number(label.text)


def coil_number_in(box, labels):
    """(the number printed in the box of a coil, what is printed there as it was read).
    The number is "" if that can't be made out."""
    inside = [
        label for label in labels if not label.symbol and _inside(label.box, box)
        and not _is_name_in(label, box)
    ]
    inside.sort(key=lambda label: label.box[0])
    for label in inside:
        if number := coil_number(label.text):
            return number, label.text
    printed = " ".join(label.text for label in inside)  # often read as M, 29 and 1100
    return coil_number(printed), printed


def lines(labels):
    """Labels that are next to each other on a line, put together."""
    found = []
    for label in sorted(labels, key=lambda label: label.box[0]):
        x0, y0, _, y1 = label.box
        best = None
        for line in found:
            _, b0, a1, b1 = line.labels[-1].box
            level = min(y1, b1) - max(y0, b0) > 0.5 * min(y1 - y0, b1 - b0)
            if level and -TOUCH < x0 - a1 < WORDS and (best is None or a1 > best.box[2]):
                best = line
        if best:
            best.labels.append(label)
            best.box = _around([best.box, label.box])
        else:
            found.append(Line([label], label.box))
    return found


def _gap(a, b):
    """The space across between two boxes, less than 0 where they overlap."""
    return max(a[0], b[0]) - min(a[2], b[2])


def _whole_name(text):
    """Whether a line is a name in itself and not the first half of one: GATE RE., but not
    TOP CENT. JET. A unit's can go on: 1ST PLAYER D.U. / 9TH POS. SW."""
    return bool(ENDING.search(text))


def name_above(box, all_lines, repeated=()):
    """The lines printed just above a symbol, top one first. `repeated` are the relays named
    more than once, which are never the second half of something."""
    found, edge, top = [], box, box[1]
    for least, most in ((-TOUCH, ABOVE), (-TOUCH / 2, LINES)):
        near = [
            line for line in all_lines
            if line not in found and least <= top - line.box[3] <= most
            and line.box[1] < top and _gap(line.box, edge) < 0
        ]
        if not near:
            break
        # The lowest, and of those side by side the one most over the middle.
        lowest = max(line.box[3] for line in near)
        middle = edge[0] + edge[2]
        line = min(
            (line for line in near if lowest - line.box[3] < LINES / 2),
            key=lambda line: abs(line.box[0] + line.box[2] - middle),
        )
        if found and (_whole_name(line.text) or letters(found[0].text) in repeated):
            break  # of something else
        found.insert(0, line)
        edge, top = line.box, line.box[1]
    return found


def _must_agree(name):
    """What makes two names different however alike they are: numbers, and left or right."""
    words = re.findall(r"[a-z]+", name.casefold())
    return re.findall(r"\d+", name), SIDES.intersection(words), guess_type(name)


def _core(name):
    """Without the word Relay or Switch, which so many share."""
    kind = guess_type(name)
    return letters(re.sub(rf"\b{kind}\b", "", name) if kind else name)


def _settle(names, sure, known):
    """{name as read: name to use}. Known ones come first, then the most common. Only a name
    that is not `sure` is taken for another."""
    settled, kept = {}, list(known)
    for name, _count in names.most_common():
        same = next((k for k in kept if letters(k) == letters(name)), None)
        if same is None and name not in sure:
            close = [
                (SequenceMatcher(None, _core(name), _core(k)).ratio(), k)
                for k in kept if _must_agree(k) == _must_agree(name)
            ]
            ratio, near = max(close, default=(0, None))
            same = near if ratio >= ALIKE else None
        if same is None:
            kept.append(name)
        settled[name] = same or name
    return settled


def is_short(text):
    """Whether it can be what is printed beside a wiper contact: 20, or B."""
    return 1 <= sum(c.isalnum() for c in text) <= 3


def is_circle(text):
    """Whether it can be a drawn circle that OCR took for a letter."""
    return letters(text) in ("O", "0")


def values(contacts, labels):
    """{id of a wiper contact: what is printed beside it}. Each label goes with the contact it
    is closest to, and each contact has one at most."""
    pairs = []
    for label in labels:
        if not VALUE_TEXT.fullmatch(label.text.strip(" .,()")):
            continue
        for item in contacts:
            box = item.label.box
            if is_circle(label.text) and _inside(label.box, box):
                continue  # the contact itself
            across, down = _gap(box, label.box), _gap(box[1:] + box[:1], label.box[1:] + label.box[:1])
            space = max(across, 0) + max(down, 0)
            if space < CLOSE:
                middles = sum(
                    abs(box[n] + box[n + 2] - label.box[n] - label.box[n + 2]) for n in (0, 1))
                pairs.append((space, middles, id(item), id(label), label.text.strip(" .,()")))
    found, used = {}, set()
    for _space, _middles, item, label, text in sorted(pairs):
        if item not in found and label not in used:
            found[item] = text
            used.add(label)
    return found


def rows(items):
    """Wiper contacts in the rows, or columns, that they are drawn in. Two columns side by
    side also make many short rows, so each contact goes with the longest it is part of."""
    middles = {
        id(item): ((item.label.box[0] + item.label.box[2]) / 2,
               (item.label.box[1] + item.label.box[3]) / 2) for item in items
    }
    found = []
    for along in (0, 1):
        left = sorted(items, key=lambda item: middles[id(item)][along])
        while left:
            row = [left.pop(0)]
            for item in list(left):
                last, this = middles[id(row[-1])], middles[id(item)]
                if (this[along] - last[along] < NEXT
                        and abs(this[1 - along] - last[1 - along]) < LEVEL):
                    row.append(item)
                    left.remove(item)
            found.append(row)
    result, taken = [], set()
    for row in sorted(found, key=len, reverse=True):
        row = [item for item in row if id(item) not in taken]
        if len(row) >= ROW:
            taken.update(id(item) for item in row)
            result += [part for part in _apart(row) if len(part) >= ROW]
    return result


def _spacing(row):
    """The space from each contact to the next, and what is usual."""
    boxes = [item.label.box for item in row]
    along = 0 if boxes[-1][0] - boxes[0][0] > abs(boxes[-1][1] - boxes[0][1]) else 1
    at = [(box[along] + box[along + 2]) / 2 for box in boxes]
    steps = [b - a for a, b in zip(at, at[1:])]
    usual = sorted(steps)[len(steps) // 2]
    # With many missing, most of the spaces are double ones.
    if any(_uneven(step, usual) for step in steps) and not any(
        _uneven(step, min(steps)) for step in steps
    ):
        usual = min(steps)
    return steps, usual


def _uneven(step, usual):
    return abs(step / usual - round(step / usual)) > UNEVEN


def _apart(row):
    """Two units can be drawn end to end. Contacts are evenly spaced, so a gap that isn't a
    whole number of spaces is where one ends."""
    steps, usual = _spacing(row)
    parts = [[row[0]]]
    for step, item in zip(steps, row[1:]):
        if _uneven(step, usual):
            parts.append([])
        parts[-1].append(item)
    return parts


def _numbered(row, wanted):
    """[(number, contact)] for the `wanted` ones of a row, counted from its left or top. One
    that was not marked leaves its number out, so that it can be added later."""
    steps, usual = _spacing(row)
    numbers = [1]
    for step in steps:
        numbers.append(numbers[-1] + max(1, round(step / usual)))
    return [(n, item) for n, item in zip(numbers, row)
            if any(item is one for one in wanted)]


def _unit_beside(row, labels, glossary):
    """The label naming the unit that a row of wiper contacts is on, or None."""
    box = _around([item.label.box for item in row])
    sideways = box[3] - box[1] > box[2] - box[0]
    best = None
    for label in labels:
        across, down = _gap(box, label.box), _gap(box[1:] + box[:1], label.box[1:] + label.box[:1])
        space = max(across, 0) + max(down, 0)
        if space > BESIDE or not any(
            sounds_like_unit(text) for text in (label.text, *glossary.expand(label.text))
        ):
            continue
        # Usually it runs along the row; now and then it is at the end.
        along = (label.rotation in (90, 270)) == sideways
        rank = (not along, space)
        if best is None or rank < best[0]:
            best = rank, label
    return best and best[1]


def part_letters():
    """A, B, ... Z, AA, AB, ..."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for first in ("", *alphabet):
        for last in alphabet:
            yield first + last


def suggest(items, catalog, glossary):
    """Suggestions for the symbols on one page that belong to nothing yet, in order down the
    page. `items` is everything on the page, with a `.label`."""
    symbols = [item for item in items if item.label.symbol]
    boxes = [item.label.box for item in symbols]

    def may_name(label):
        """Not a coil's number, or anything else printed in a symbol but its name."""
        return not coil_number(label.text) and all(
            _is_name_in(label, box) for box in boxes if _inside(label.box, box)
        )

    words = [
        item.label for item in items
        if not item.label.symbol and not item.label.is_note and item.label.rotation == 0
        and may_name(item.label)
    ]
    colors = glossary if glossary.colors else Glossary(WILLIAMS)
    all_lines = [
        line for line in lines([label for label in words if not colors.is_wire(label.text)])
        if not WIRE.fullmatch(line.text) and not coil_number(line.text)
    ]
    count = Counter(letters(line.text) for line in all_lines if RELAY.search(line.text))
    repeated = {name for name, times in count.items() if times > 1}
    read, locations = [], {}
    for item in symbols:
        if item.label.word.get("component") or item.label.symbol == "contact":
            continue
        x0, y0, x1, y1 = item.label.box
        # Where the box takes in the name too, the symbol begins below that.
        y0 = max([y0, *(line.box[3] for line in all_lines if _inside(line.box, item.label.box))])
        above = name_above((x0, y0, x1, y1), all_lines, repeated)
        printed = " ".join(line.text for line in above)
        if sum(c.isalpha() for c in letters(printed)) < 3:
            continue
        labels = [label for line in above for label in line.labels]
        belongs = {label.word.get("component") for label in labels} - {None}
        if len(belongs) == 1 and (owner := belongs.pop()) in catalog.entries:
            name, sure = catalog.entries[owner]["name"], True
        else:
            also = labels[0].also if len(labels) == 1 else []
            whole = SimpleNamespace(text=printed, also=also)
            name, place = split_location(suggest_name(whole, glossary.expand(printed)))
            locations[id(item)] = place
            sure = all(label.checked for label in labels)
        read.append((item, name, printed, _around([line.box for line in above]), sure))
    known = [entry["name"] for entry in catalog.entries.values()]
    # A coil's name is its component's, so it counts for more than one over a contact.
    names = Counter()
    for item, name, *_rest in read:
        names[name] += 3 if item.label.symbol == "coil" else 1
    lettering = [i.label for i in items if not i.label.symbol and not i.label.is_note]
    banks = []  # the same for rows of wiper contacts
    for row in rows([item for item in symbols if item.label.symbol == "contact"]):
        label = _unit_beside(row, lettering, glossary)
        loose = [item for item in row if not item.label.word.get("component")]
        if label and loose:
            owner = label.word.get("component")
            known_name = catalog.entries[owner]["name"] if owner in catalog.entries else ""
            name = known_name or suggest_name(label, glossary.expand(label.text))
            banks.append((_numbered(row, loose), name, label.text, label.box, bool(known_name) or label.checked))
            names[name] += 1
    good = {name for _, name, _, _, sure in [*read, *banks] if sure}
    settled = _settle(names, good, known)
    used = {
        (plain(catalog.entries[word["component"]]["name"]), word.get("part", "").casefold())
        for word in (item.label.word for item in items)
        if word.get("component") in catalog.entries
    }
    # Lettering nobody has checked will do if it says the same in several places.
    times = Counter(settled[name] for _, name, *_rest in [*read, *banks])
    good = {settled[name] for name in good}
    good |= {name for name, count in times.items() if count >= OFTEN and (guess_type(name) or sounds_like_unit(name))}
    result = []
    read.sort(key=lambda entry: (entry[0].label.box[1], entry[0].label.box[0]))
    for item, name, printed, box, sure in read:
        name = settled[name]
        part = _part(item.label.symbol, name, used)
        used.add((plain(name), part.casefold()))
        place = locations.get(id(item), "")
        result.append(Suggestion(item, name, part, printed, box, name in good, place))
    banks.sort(key=lambda bank: bank[0][0][1].label.box[1])
    beside = values([item for item in symbols if item.label.symbol == "contact"], lettering)
    for row, name, printed, box, _sure in banks:
        name = settled[name]
        taken = {part for owner, part in used if owner == plain(name)}
        bank = next(letter for letter in part_letters() if not any(
            re.match(rf"contact {letter}\d", part, re.IGNORECASE) for part in taken))
        for n, item in row:
            part = f"Contact {bank}{n}"
            used.add((plain(name), part.casefold()))
            # What it was given by hand counts, and so does having been left blank.
            mark = item.label.word.get("label", beside.get(id(item), ""))
            result.append(Suggestion(item, name, part, printed, box, name in good, mark=mark))
    return result


def _part(symbol, name, used):
    """Coil, or Switch A, B and so on. Nothing for a switch or lamp that is a component of
    its own."""
    title = SYMBOLS.get(symbol, "").split(",")[0]
    if symbol == "other" or guess_type(name) == title != "Coil":
        return ""
    if title != "Switch":
        return title
    return next(
        part for part in (f"Switch {letter}" for letter in part_letters())
        if (plain(name), part.casefold()) not in used
    )
