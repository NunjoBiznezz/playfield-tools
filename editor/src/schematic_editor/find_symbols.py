"""Finding the symbols on a scan that look like one a person has marked.

1. The sample is slid over the whole page and scored at every spot by how alike the two are
   (normalised cross-correlation). Many spots are a little alike: a switch is mostly wire.
2. The best few are taken as examples of the symbol, and the thousands of others as examples
   of what it is not. What tells the two apart is worked out from them (a linear
   discriminant), and every spot is scored again by that. Repeated with the new best ones,
   this settles on the symbol, and ignores what varies: labels close by, numbers in a coil.

Tried on Williams' Lady Luck (1968): from one sample each, some 75 coils and 310 contacts.
"""

from dataclasses import dataclass

import numpy as np

LIKELY = 0.5  # 1 is a typical one and 0 is typically something else
POSSIBLE = 0.35  # worth showing to a person
SIDEWAYS = 0.6  # few are drawn that way, so there has to be less doubt
CLEAR = 0.72  # as alike as this in step 1 is taken as an example
SPOTS = 5000  # looked at more closely
ROUNDS = 3
STRIP = 1024  # rows done at a time, to save memory
SOFT = 1.2  # blur, in pixels, so that a slightly different line still overlaps
STROKE = 0.2  # of full black, the least that two kinds differ by somewhere
NUDGE = 4  # pixels a match may be moved to line it up


@dataclass
class Match:
    box: tuple  # x0, y0, x1, y1 in pixels of the page image
    score: float
    turned: bool  # found with the sample on its side
    variant: bool = False  # of the other of two kinds found: see split


def ink(image):
    """A page or part of one as float, 0 for paper to 1 for black, slightly blurred."""
    dark = 1 - np.asarray(image, dtype=np.float32) / 255
    reach = int(np.ceil(SOFT * 3))
    bell = np.exp(-np.arange(-reach, reach + 1) ** 2 / (2 * SOFT**2)).astype(np.float32)
    bell /= bell.sum()
    for axis in (0, 1):
        edges = [(0, 0), (0, 0)]
        edges[axis] = (reach, reach)
        wide = np.pad(dark, edges, mode="edge")
        total = np.zeros_like(dark)
        for n, weight in enumerate(bell):
            total += weight * np.take(wide, range(n, n + dark.shape[axis]), axis=axis)
        dark = total
    return dark


def _quick_length(n):
    """The next size up that Fourier transforms are fast for."""
    while True:
        rest = n
        for factor in (2, 3, 5):
            while rest % factor == 0:
                rest //= factor
        if rest == 1:
            return n
        n += 1


def _window_sums(values, h, w):
    """The sum of every h x w window."""
    total = np.cumsum(np.cumsum(values, axis=0, dtype=np.float64), axis=1)
    total = np.pad(total, ((1, 0), (1, 0)))
    return total[h:, w:] - total[:-h, w:] - total[h:, :-w] + total[:-h, :-w]


def likeness(page, sample):
    """How alike `sample` is to the page at every position of its top left corner."""
    h, w = sample.shape
    rows, columns = page.shape[0] - h + 1, page.shape[1] - w + 1
    if rows < 1 or columns < 1:
        return np.zeros((0, 0), np.float32)
    flat = sample - sample.mean()
    size = (flat**2).sum()
    result = np.zeros((rows, columns), np.float32)
    if size < 1e-3 * h * w:
        return result  # blank
    for top in range(0, rows, STRIP):
        strip = page[top:top + STRIP + h - 1]
        shape = tuple(_quick_length(n) for n in strip.shape)
        product = np.fft.rfft2(strip, shape) * np.conj(np.fft.rfft2(flat, shape))
        here = min(STRIP, rows - top)
        together = np.fft.irfft2(product, shape)[:here, :columns]
        spread = _window_sums(strip**2, h, w) - _window_sums(strip, h, w) ** 2 / (h * w)
        alike = together / np.sqrt(size * np.maximum(spread[:here], 1e-3))
        # Nearly blank paper can score by chance. It has to have a fair share of the ink.
        alike[spread[:here] < 0.15 * size] = 0
        result[top:top + here] = alike
    return result


def _peaks(scores, h, w, least):
    """(y, x, score) of the best spots, no two closer than about half the sample."""
    found = []
    ys, xs = np.nonzero(scores >= least)
    values = scores[ys, xs]
    free = np.ones(scores.shape, bool)
    for n in np.argsort(-values):
        y, x = int(ys[n]), int(xs[n])
        if free[y, x]:
            found.append((y, x, float(values[n])))
            if len(found) >= SPOTS:
                break
            free[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = False
    return found


def _spots(page, sample):
    """A few thousand spots that are at all like the sample."""
    scores = likeness(page, sample)
    found = []
    for least in (0.45, 0.35, 0.25, 0.15):
        found = _peaks(scores, *sample.shape, least)
        if len(found) >= 1500:
            break
    return found


def _features(page, spots, h, w):
    """Each spot as a row of numbers: its picture, made small, in even light."""
    step = max(1, round((h * w / 900) ** 0.5))
    rows = []
    for y, x in spots:
        patch = page[y:y + h // step * step, x:x + w // step * step]
        rows.append(patch.reshape(h // step, step, w // step, step).mean(axis=(1, 3)).ravel())
    rows = np.stack(rows)
    rows -= rows.mean(axis=1, keepdims=True)
    return rows / (np.linalg.norm(rows, axis=1, keepdims=True) + 0.05)


def _tell_apart(rows, yes):
    """A function that scores rows: about 1 for those like `yes`, about 0 for the rest."""
    good, bad = rows[yes].mean(axis=0), rows[~yes].mean(axis=0)
    spread = np.cov(rows[~yes].T) / 2
    if yes.sum() > 1:
        spread += np.cov(rows[yes].T) / 2
    spread += np.eye(len(spread)) * np.trace(spread) / len(spread) / 2
    direction = np.linalg.solve(spread, good - bad)
    return lambda rows: (rows - bad) @ direction / ((good - bad) @ direction)


class _Finder:
    """Learns a symbol from one sample on a page, and then finds it."""

    def __init__(self, page, sample):
        self.sample = sample
        self.h, self.w = sample.shape
        self.margin = max(6, min(self.h, self.w) // 3)
        self.judge = None
        spots, rows = self._look(page)
        alike = np.array([score for _, _, score in spots])
        if len(spots) < 50:
            return
        # Only the best to begin with, or it learns from its mistakes. A sample with a label
        # in it is clearly like few others: then the best dozen will do.
        yes = alike >= max(CLEAR, alike[min(len(alike), 60) - 1])
        if yes.sum() < 12:
            yes = alike >= max(0.55, alike[11])
        for _ in range(ROUNDS):
            if yes.sum() < 3 or (~yes).sum() < 50:
                return
            self.judge = _tell_apart(rows, yes)
            now = self.judge(rows) > LIKELY
            if (now == yes).all():
                return
            yes = now

    def _look(self, page):
        margin = self.margin
        spots = [
            (y, x, score) for y, x, score in _spots(page, self.sample)
            if margin <= y <= page.shape[0] - self.h - margin
            and margin <= x <= page.shape[1] - self.w - margin
        ]
        if not spots:
            return [], None
        places = [(y - margin, x - margin) for y, x, _ in spots]
        return spots, _features(page, places, self.h + 2 * margin, self.w + 2 * margin)

    def find(self, page):
        """[(box, score)]"""
        spots, rows = self._look(page)
        if not spots:
            return []
        if self.judge is None:
            # Too few to learn from. What is clearly the same will have to do.
            scores, least = [score for _, _, score in spots], CLEAR
        else:
            scores, least = self.judge(rows), POSSIBLE
        return [((x, y, x + self.w, y + self.h), float(score))
                for (y, x, _), score in zip(spots, scores) if score >= least]


def _overlap(a, b):
    across = min(a[2], b[2]) - max(a[0], b[0])
    down = min(a[3], b[3]) - max(a[1], b[1])
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return max(0, across) * max(0, down) / smaller


def find_similar(image, boxes):
    """Every place on a page that looks like the samples in `boxes`, best first. Looks for
    them on their side too. `image` is the page in grey, as an array."""
    page = ink(image)
    on_side = np.rot90(page)  # a symbol drawn running down the page is upright here
    found = []
    for x0, y0, x1, y1 in boxes:
        finder = _Finder(page, page[y0:y1, x0:x1])
        found += [Match(box, score, False) for box, score in finder.find(page)]
        for (u0, v0, u1, v1), score in finder.find(on_side):
            if score < SIDEWAYS:
                continue
            # Back to the page as it is: (x, y) there is (y, width - x) here.
            box = (page.shape[1] - v1, u0, page.shape[1] - v0, u1)
            found.append(Match(box, score, True))
    found.sort(key=lambda match: -match.score)
    kept = []
    for match in found:
        if all(_overlap(match.box, other.box) < 0.4 for other in kept):
            kept.append(match)
    return kept


def split(image, matches):
    """Look for two kinds among the matches, such as contacts with and without a stroke
    through them, and mark the rarer as `variant`. The matches are lined up on the way."""
    page = ink(image)
    group = [m for m in matches if m.score >= POSSIBLE]
    sure = [m for m in group if m.score >= LIKELY and not m.turned]
    if len(sure) < 12:
        return

    def patch(box, turned):
        x0, y0, x1, y1 = box
        here = page[max(0, y0):y1, max(0, x0):x1]
        return np.rot90(here) if turned else here

    average = np.mean([patch(m.box, False) for m in sure[:60]], axis=0)
    flat = average - average.mean()
    group = [m for m in group if patch(m.box, m.turned).shape == average.shape]
    for match in group:
        x0, y0, x1, y1 = match.box
        options = []
        for dy in range(-NUDGE, NUDGE + 1):
            for dx in range(-NUDGE, NUDGE + 1):
                box = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
                here = patch(box, match.turned)
                if here.shape == average.shape:
                    here = here - here.mean()
                    options.append(((here * flat).sum() / (np.linalg.norm(here) + 1e-6), box))
        match.box = max(options)[1]
    rows = np.stack([patch(m.box, m.turned).ravel() for m in group])
    usual = np.stack([patch(m.box, False).ravel() for m in sure])
    # Start from the most usual ones and those least like them.
    first = usual[:40].mean(axis=0)
    far = ((usual - first) ** 2).sum(axis=1)
    centres = [first, usual[np.argsort(far)[-max(5, len(usual) // 8):]].mean(axis=0)]
    for _ in range(30):
        far = [((usual - centre) ** 2).sum(axis=1) for centre in centres]
        other = far[1] < far[0]
        if not 3 <= other.sum() <= len(usual) - 3:
            return
        centres = [usual[~other].mean(axis=0), usual[other].mean(axis=0)]
    # Judge by the parts where the two differ, not by stray ink around them.
    apart = centres[1] - centres[0]
    if np.abs(apart).max() < STROKE:
        return  # no line that one has and the other lacks: they are all the same
    apart[np.abs(apart) < np.abs(apart).max() * 0.4] = 0
    other = rows @ apart > (centres[0] + centres[1]) @ apart / 2
    if other.sum() > len(rows) / 2:
        other = ~other
    for match, different in zip(group, other):
        match.variant = bool(different)
