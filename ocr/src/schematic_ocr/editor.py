"""
schematic-ocr edit FILE.pdf - check and correct the words in a searchable PDF.

Opens an editor in your web browser showing each page with a box around every word that
was read. Fix a word, delete junk, or draw a box around a label that was missed. Saving
rebuilds FILE.pdf with the corrections (in a few seconds - the page isn't read again).

The editor runs on this computer only (a small web server at 127.0.0.1); nothing is sent
anywhere. Press Ctrl-C in the terminal to stop it when you're done.
"""

import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from .pdfdata import read_pdf, write_pdf

ROTATIONS = (0, 90, 180, 270)


def clean_words(words, width, height):
    """Check and tidy the words sent back by the editor (only known fields, sane values)."""
    out = []
    for w in words:
        text = str(w.get("text", "")).strip()
        also = [str(a).strip() for a in w.get("also", []) if str(a).strip()]
        if not text and not also:
            continue
        if not text:
            text, also = also[0], also[1:]
        x0, y0, x1, y1 = (int(round(float(v))) for v in w["box"])
        x0, x1 = sorted((max(0, min(width, x0)), max(0, min(width, x1))))
        y0, y1 = sorted((max(0, min(height, y0)), max(0, min(height, y1))))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        r = int(w.get("r", 0))
        word = {"text": text[:200], "conf": int(w.get("conf", 100)),
                "r": r if r in ROTATIONS else 0, "box": [x0, y0, x1, y1],
                "src": "user" if w.get("src") == "user" else "ocr"}
        if also:
            word["also"] = also[:10]
        if w.get("ok"):
            word["ok"] = True
        if isinstance(w.get("h"), (int, float)) and w["h"] > 0:
            word["h"] = int(w["h"])
        out.append(word)
    return out


def main(argv):
    ap = argparse.ArgumentParser(prog="schematic-ocr edit", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", help="a searchable PDF made by schematic-ocr")
    ap.add_argument("--port", type=int, default=0, help="port for the editor (default: any free one)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser by itself")
    args = ap.parse_args(argv)

    path = os.path.abspath(args.pdf)
    try:
        data, jpegs = read_pdf(path)
    except (ValueError, OSError) as e:
        sys.exit(f"Error: {e}")
    symbols = any(word.get("symbol") for page in data["pages"] for word in page["words"])
    if data.get("components") or data.get("units") or symbols:
        sys.exit("Error: this PDF has components or symbols in it, which saving from this editor "
                 "would lose. Open it in the Schematic Editor instead.")
    page_html = resources.files(__package__).joinpath("editor.html").read_bytes()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the terminal quiet
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                self._send(200, page_html, "text/html; charset=utf-8")
            elif self.path == "/data":
                body = json.dumps(dict(data, file=os.path.basename(path))).encode()
                self._send(200, body, "application/json")
            elif self.path.startswith("/page/") and self.path.endswith(".jpg"):
                try:
                    n = int(self.path[len("/page/"):-len(".jpg")])
                    self._send(200, jpegs[n], "image/jpeg")
                except (ValueError, IndexError):
                    self._send(404, b"no such page", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/save":
                return self._send(404, b"not found", "text/plain")
            try:
                sent = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                if len(sent["pages"]) != len(data["pages"]):
                    raise ValueError("page count changed")
                with lock:
                    pages = []
                    for i, (p, sp) in enumerate(zip(data["pages"], sent["pages"])):
                        words = clean_words(sp["words"], p["width"], p["height"])
                        pages.append({"jpeg": jpegs[i], "width": p["width"],
                                      "height": p["height"], "words": words})
                    meta = {k: v for k, v in data.items() if k not in ("pages", "dpi")}
                    write_pdf(path, pages, data["dpi"], meta)
                    for p, new in zip(data["pages"], pages):
                        p["words"] = new["words"]
                n = sum(len(p["words"]) for p in data["pages"])
                print(f"Saved {n} words to {os.path.basename(path)}", flush=True)
                self._send(200, json.dumps({"ok": True, "words": n}).encode(), "application/json")
            except Exception as e:  # tell the page, so it doesn't look saved
                print(f"Save failed: {e}", flush=True)
                self._send(500, json.dumps({"ok": False, "error": str(e)}).encode(),
                           "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    n = sum(len(p["words"]) for p in data["pages"])
    print(f"Editing {os.path.basename(path)}: {n} words on {len(data['pages'])} page(s).")
    print(f"Editor: {url}")
    print("Saving in the editor updates the PDF. Press Ctrl-C here when you're done.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEditor closed.")
    finally:
        server.server_close()
