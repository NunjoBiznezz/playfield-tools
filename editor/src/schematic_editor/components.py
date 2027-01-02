"""Every change that can be made to components and units, and to what labels belong to.

Each is one undo step: a new Catalog, and new records for the labels it touches.
"""

from .catalog import MAX_NAME, guess_type, plain, sounds_like_unit, tidy
from .pdf_view import ChangeLabels


def _push(view, text, catalog, changes=()):
    # What belongs to something is no longer just a note.
    changes = [
        (item, {k: v for k, v in word.items() if k != "note" or "component" not in word})
        for item, word in changes
    ]
    view.undo_stack.push(ChangeLabels(view, text, changes, catalog))


def _unlinked(word):
    return {key: value for key, value in word.items() if key not in ("component", "part")}


def _belonging(view, id):
    return [item for item in view.label_items if item.label.word.get("component") == id]


def _unit_id(catalog, name):
    """(catalog, id of the unit with this name), making it if there is none."""
    if not plain(name):
        return catalog, ""
    for id, unit in catalog.units.items():
        if plain(unit["name"]) == plain(name):
            return catalog, id
    return catalog.add(name.strip()[:MAX_NAME], is_unit=True)


def create(view, name, unit=False, items=(), unit_name="", **fields):
    """Make a component or unit, and have `items` belong to it. Returns its id.
    `unit_name` is the unit it is part of, which is made if there is none."""
    catalog, part_of = _unit_id(view.label_file.catalog, unit_name)
    catalog, id = catalog.add(name.strip()[:MAX_NAME], unit, unit=part_of, **fields)
    changes = [(item, {**item.label.word, "component": id}) for item in items]
    _push(view, "New Unit" if unit else "New Component", catalog, changes)
    return id


def link(view, items, name):
    """Have labels belong to the component or unit called `name`, making it if there is none.
    With no name, they belong to nothing. Returns the id if one was made."""
    catalog = view.label_file.catalog
    if not plain(name):
        changes = [(i, _unlinked(i.label.word)) for i in items if "component" in i.label.word]
        if changes:
            _push(view, "Unlink Label", catalog, changes)
        return None
    id = catalog.find(name)
    if id is None:
        unit = sounds_like_unit(name)
        return create(view, name, unit, items, **({} if unit else {"type": guess_type(name)}))
    changes = [
        (item, {**item.label.word, "component": id})
        for item in items
        if item.label.word.get("component") != id
    ]
    if changes:
        _push(view, "Link Label", catalog, changes)
    return None


def assign(view, groups, text="Suggest Components"):
    """Have many symbols belong to components at once, making the ones that are missing.
    `groups` is [(component name, type if it is new, [(item, part, label)], and
    perhaps its location in the machine if it is new)]."""
    catalog, changes = view.label_file.catalog, []
    for name, type, places, *location in groups:
        name = name.strip()[:MAX_NAME]
        id = catalog.find(name)
        if id is None:
            unit = sounds_like_unit(name)
            fields = {} if unit else {"type": type}
            if any(location):
                fields["location"] = location[0]
            catalog, id = catalog.add(name, unit, **fields)
        for item, part, mark in places:
            word = {**item.label.word, "component": id, "part": part.strip()[:MAX_NAME]}
            if mark != item.label.mark:
                word["label"] = mark[:MAX_NAME]
            changes.append((item, tidy_part(word)))
    if changes:
        _push(view, text, catalog, changes)


def set_part(view, items, part):
    """Say which part of their component labels are."""
    part = part.strip()[:MAX_NAME]
    changes = []
    for item in items:
        word = tidy_part({**item.label.word, "part": part})
        if word != item.label.word:
            changes.append((item, word))
    if changes:
        _push(view, "Set Part", view.label_file.catalog, changes)


def tidy_part(word):
    return word if word.get("part") else {k: v for k, v in word.items() if k != "part"}


def change(view, id, unit_name=None, **fields):
    """Change fields of a component or unit. `unit_name` is the unit it is part of, which is
    made if there is none; "" for none."""
    catalog = view.label_file.catalog
    entry = {**catalog.entries[id], **fields}
    if unit_name is not None:
        catalog, entry["unit"] = _unit_id(catalog, unit_name)
    entry = tidy(entry)
    if entry != view.label_file.catalog.entries[id]:
        _push(view, "Edit Unit" if id in catalog.units else "Edit Component", catalog.put(entry))


def merge(view, id, into):
    """Make one component (or unit) part of another: labels, aliases and notes move over."""
    catalog = view.label_file.catalog
    old, kept = catalog.entries[id], catalog.entries[into]
    names = [*kept.get("aliases", []), old["name"], *old.get("aliases", [])]
    aliases = {plain(name): name for name in names if plain(name) != plain(kept["name"])}
    notes = "\n".join(e["notes"] for e in (kept, old) if e.get("notes"))
    # What only the old one says is kept too.
    entry = tidy({**old, **kept, "aliases": list(aliases.values()), "notes": notes})
    members = [e for e in catalog.components.values() if e.get("unit") == id]
    catalog = catalog.drop(id).put(entry)
    for member in members:
        catalog = catalog.put({**member, "unit": into})
    changes = [(i, {**i.label.word, "component": into}) for i in _belonging(view, id)]
    _push(view, "Merge Components", catalog, changes)


def remove(view, id):
    """Delete a component or unit. Its labels, and a unit's components, stay."""
    unit = id in view.label_file.catalog.units
    changes = [(item, _unlinked(item.label.word)) for item in _belonging(view, id)]
    catalog = view.label_file.catalog.drop(id)
    _push(view, "Delete Unit" if unit else "Delete Component", catalog, changes)
