"""Assemble Evo frontend from frontend/ parts, in order.

Parts named by job: head/styles, sign-in, chat interface, chat, email,
connectors, options (tasks/files), settings, browser/voice, scripts, polish.
Output is website/index.html and app/www/index.html (byte-identical).
Edit a part, run: python3 build_frontend.py [--check]
"""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent
PARTS = sorted((ROOT / "frontend").glob("*.html"))
def assembled():
    return b"".join(p.read_bytes() for p in PARTS)
if __name__ == "__main__":
    data = assembled()
    targets = [ROOT / "website/index.html", ROOT / "app/www/index.html"]
    if "--check" in sys.argv:
        ok = all(t.read_bytes() == data for t in targets)
        print("frontend parts:", len(PARTS), "bytes:", len(data), "in-sync:", ok)
        raise SystemExit(0 if ok else 1)
    for t in targets:
        t.write_bytes(data)
    print("built", len(data), "bytes from", len(PARTS), "parts")
