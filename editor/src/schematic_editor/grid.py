"""The grid printed round a schematic, and where on it something is: 23 G.

One side has numbers and the other letters, evenly spaced. Each marks the middle of its
strip. OCR misses or misreads some, so they are worked out from the ones that fit together.
"""

import re
from dataclasses import dataclass

MARGIN = 0.08  # of the page's width or height, where the marks are
LEAST = 4  # marks that have to fit together
NARROWEST = 20  # points from one mark to the next
OFF = 0.12  # of the space between two, how far a mark may be from where it should be


@dataclass(frozen=True)
class Scale:
    """The marks along one direction: number `n` is at `start` + `step` * n."""

    start: float
    step: float
    letters: bool

    def mark(self, position):
        n = round((position - self.start) / self.step)
        n = max(n, 1)  # what is above the first mark counts as under it
        if self.letters and n > 26:
            return ""
        return chr(ord("A") + n - 1) if self.letters else str(n)


def _fit(marks):
    """(how many fit, start, step) for the best even spacing of [(n, position)]."""
    best = (0, 0, 0)
    for i, (n, at) in enumerate(marks):
        for m, other in marks[i + 1:]:
            if m == n or at == other:
                continue
            step = (other - at) / (m - n)
            start = at - step * n
            fitting = {k: p for k, p in marks if abs(start + step * k - p) < OFF * abs(step)}
            if len(fitting) > best[0]:
                # Once more with all that fit, so that the two it began with matter less.
                middle = sum(fitting) / len(fitting)
                level = sum(fitting.values()) / len(fitting)
                step = (sum((k - middle) * (p - level) for k, p in fitting.items())
                        / sum((k - middle) ** 2 for k in fitting))
                best = (len(fitting), level - step * middle, step)
    return best


def mark_number(text):
    """(whether it is a letter, its number) for what can be a mark: B is 2. None for others."""
    text = text.strip(" .,-")
    if re.fullmatch(r"\d{1,2}", text):
        return False, int(text)
    if re.fullmatch(r"[A-Za-z]", text):
        return True, ord(text.upper()) - ord("A") + 1
    return None


class Grid:
    """`labels` are those of one page, `width` and `height` its size in points. A label that
    somebody said is a mark counts wherever it is, and one that they said isn't never does."""

    def __init__(self, labels, width, height):
        self.across = self.down = None
        self._names = {}  # of the marks, by the id of their label
        size = width, height
        possible = [
            (label, *mark) for label in labels
            if label.on_grid is not False and (mark := mark_number(label.text))
        ]
        found = []
        for along in (0, 1):  # marks spaced out across the page, or down it
            side = 1 - along
            edge = MARGIN * size[side]
            for letters in (False, True):
                marks = [
                    (label, n, (label.box[along] + label.box[along + 2]) / 2)
                    for label, is_letter, n in possible
                    if is_letter == letters and (
                        label.on_grid or label.box[side + 2] < edge
                        or label.box[side] > size[side] - edge
                    )
                ]
                count, start, step = _fit(sorted({(n, at) for _label, n, at in marks}))
                told = sum(bool(label.on_grid) for label, _n, _at in marks)
                if abs(step) >= NARROWEST and count >= (2 if told >= 2 else LEAST):
                    found.append((count, along, Scale(start, step, letters), marks))
        # Numbers go one way and letters the other.
        for _count, along, scale, marks in sorted(found, key=lambda entry: -entry[0]):
            other = self.down if along == 0 else self.across
            if getattr(self, ("across", "down")[along]) is None and (
                other is None or other.letters != scale.letters
            ):
                setattr(self, ("across", "down")[along], scale)
                for label, n, at in marks:
                    if abs(scale.start + scale.step * n - at) < OFF * abs(scale.step):
                        mark = chr(ord("A") + n - 1) if scale.letters else n
                        self._names[id(label)] = f"{('Column', 'Row')[along]} {mark}"

    def name(self, label):
        """Column B or Row 8 for a label that marks it, "" for any other."""
        return self._names.get(id(label), "")

    def place(self, box):
        """Where the middle of a box is, as 23 G. Just 23 if only the numbers are known,
        and "" if neither is."""
        marks = [
            (scale.letters, scale.mark((low + high) / 2))
            for scale, low, high in (
                (self.across, box[0], box[2]), (self.down, box[1], box[3])
            )
            if scale
        ]
        return " ".join(mark for _letters, mark in sorted(marks) if mark)
