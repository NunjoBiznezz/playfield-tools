#!/usr/bin/env python3
"""
pf.py - list and run the playfield scripts (finds new scripts by itself)
======================================================================
Run it from a game folder (Lady Luck, Tropic Isle ...):

    python3 scripts/pf.py                    list the commands you can run
    python3 scripts/pf.py --all              also list helper libraries and legacy scripts
    python3 scripts/pf.py help stencils      what a script does and all its options
    python3 scripts/pf.py stencils --dry-run run a script (the rest is passed on to it)
    python3 scripts/pf.py find decal         search every script's description for a word

Nothing to register: every .py / .sh in scripts/ (shared, from playfield-tools) and in
the game's own game_scripts/ is picked up. The description is the first sentence of the
script's docstring (.py) or its top comment (.sh), so give a new script one of those.
A name can be shortened: "stencils", "rect" (stencil_rectify), "build_pl" ...

How a script is sorted (no running, just reading the file):
  helper   - its description says "Helper library" or "not run on its own", or it
             has no  if __name__ == "__main__"  and doesn't read sys.argv
  legacy   - its description says LEGACY
  command  - everything else
Put "pf: hide" anywhere in a script to leave it out of the list.

Standard library only. Python scripts run in the shared environment
(~/.venvs/playfield-tools) when it is there, .sh scripts with bash.
"""
import ast, os, re, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
VENV_PY = os.path.expanduser("~/.venvs/playfield-tools/bin/python")
SKIP = {"pf.py"}


def first_sentence(text):
    lines, out = [l.strip() for l in text.strip().splitlines()], []
    for l in lines:
        if not l:
            if out:
                break
            continue
        if set(l) <= set("=-~"):
            continue
        out.append(l)
    s = " ".join(out)
    s = re.sub(r"^[\w.-]+\.(py|sh)\s*(-|:)?\s*", "", s)   # drop "name.py - "
    if not s and len(lines) > 1:
        return first_sentence("\n".join(lines[1:]))
    m = re.search(r"(?<=[a-z0-9)])\.\s", s + " ")
    s = s[:m.start() + 1] if m else s
    return s if len(s) <= 95 else s[:92].rstrip() + "..."


def shell_header(src):
    out = []
    for l in src.splitlines():
        if l.startswith("#!"):
            continue
        if l.startswith("#"):
            out.append(l.lstrip("#").strip())
        elif l.strip() or out:
            break
    return "\n".join(out)


def options_from_argparse(tree):
    """[(flags, help, default)] read from add_argument(...) calls, without running."""
    opts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument":
            flags = [a.value for a in node.args if isinstance(a, ast.Constant)]
            kw = {k.arg: k.value for k in node.keywords}
            def lit(n):
                try:
                    return ast.literal_eval(n)
                except Exception:
                    return None
            helptext = lit(kw["help"]) if "help" in kw else ""
            default = lit(kw["default"]) if "default" in kw else None
            if kw.get("action") is not None and lit(kw["action"]) in ("store_true", "store_false"):
                default = None
            opts.append((", ".join(map(str, flags)), helptext or "", default))
    return opts


def describe(path, where):
    name = os.path.basename(path)
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    if "pf: hide" in src:
        return None
    info = {"name": name, "path": path, "where": where, "opts": []}
    if name.endswith(".py"):
        try:
            tree = ast.parse(src)
            doc = ast.get_docstring(tree) or ""
            info["opts"] = options_from_argparse(tree)
        except SyntaxError:
            doc = ""
        runnable = "__main__" in src or "sys.argv" in src
    else:
        doc = shell_header(src)
        runnable = True
    head = doc[:600]
    info["doc"] = doc
    info["desc"] = first_sentence(doc) or "(no description - add a docstring or top comment)"
    if "LEGACY" in head:
        info["kind"] = "legacy"
    elif re.search(r"helper library|not run on its own", head, re.I) or not runnable:
        info["kind"] = "helper"
    else:
        info["kind"] = "command"
    return info


def discover():
    found = []
    dirs = [(HERE, "shared")]
    game = os.path.join(os.getcwd(), "game_scripts")
    if os.path.isdir(game):
        dirs.append((game, "this game"))
    for d, where in dirs:
        for f in sorted(os.listdir(d)):
            if f.endswith((".py", ".sh")) and not f.startswith("_") and f not in SKIP:
                i = describe(os.path.join(d, f), where)
                if i:
                    found.append(i)
    return found


def lookup(scripts, word):
    stem = lambda i: os.path.splitext(i["name"])[0]
    exact = [i for i in scripts if word in (i["name"], stem(i))]
    if exact:
        # stencils -> stencils.sh rather than stencils.py if both somehow exist
        return sorted(exact, key=lambda i: i["kind"] != "command")[0], []
    hits = [i for i in scripts if stem(i).startswith(word)] or \
           [i for i in scripts if word in stem(i)]
    return (hits[0], []) if len(hits) == 1 else (None, hits)


def print_list(scripts, show_all):
    groups = [("Commands (shared)", lambda i: i["kind"] == "command" and i["where"] == "shared"),
              ("Commands for this game (game_scripts/)", lambda i: i["kind"] == "command" and i["where"] == "this game")]
    if show_all:
        groups += [("Helper libraries (used by the commands, not run on their own)", lambda i: i["kind"] == "helper"),
                   ("Legacy (kept for reference)", lambda i: i["kind"] == "legacy")]
    w = max((len(i["name"]) for i in scripts), default=10)
    for title, test in groups:
        items = [i for i in scripts if test(i)]
        if not items:
            continue
        print(f"\n{title}")
        for i in items:
            print(f"  {i['name']:<{w}}  {i['desc']}")
    hidden = sum(i["kind"] != "command" for i in scripts)
    print("\npython3 scripts/pf.py help NAME   for details and options;  pf.py NAME ...  to run")
    if hidden and not show_all:
        print(f"({hidden} helper/legacy scripts not shown: add --all)")


def print_help(i):
    rel = os.path.relpath(i["path"])
    print(f"{i['name']}   [{i['kind']}, {i['where']}]   {rel}\n")
    print(i["doc"].strip() or "(no description)")
    if i["opts"]:
        print("\nOptions (read from the script):")
        for flags, h, d in i["opts"]:
            extra = f"  (default {d})" if d not in (None, "", False) and "default" not in h else ""
            print(f"  {flags:<22} {h}{extra}")


def run(i, args):
    if i["name"].endswith(".sh"):
        cmd = ["bash", i["path"]] + args
    else:
        py = VENV_PY if os.path.exists(VENV_PY) else sys.executable
        cmd = [py, i["path"]] + args
    if i["kind"] != "command":
        print(f"note: {i['name']} is a {i['kind']} script - it may not do anything on its own", file=sys.stderr)
    return subprocess.call(cmd)


def main(argv):
    scripts = discover()
    if not argv or argv[0] in ("-a", "--all", "list", "-h", "--help"):
        if argv and argv[0] in ("-h", "--help"):
            print(__doc__.strip().split("\n\n", 2)[1])
        print_list(scripts, bool(argv) and argv[0] in ("-a", "--all"))
        return 0
    if argv[0] == "find" and len(argv) > 1:
        word = " ".join(argv[1:]).lower()
        for i in scripts:
            if word in (i["name"] + " " + i["doc"]).lower():
                print(f"  {i['name']:<24} [{i['kind']}]  {i['desc']}")
        return 0
    if argv[0] == "help" and len(argv) > 1:
        word, args = argv[1], []
    else:
        word, args = argv[0], argv[1:]
    i, choices = lookup(scripts, word)
    if not i:
        print(f"No single script matches '{word}'." + (" Did you mean:" if choices else ""))
        for c in choices:
            print(f"  {c['name']:<24} {c['desc']}")
        return 1
    if argv[0] == "help":
        print_help(i)
        return 0
    return run(i, args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
