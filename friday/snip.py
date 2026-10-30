"""Region picker for screen questions (run by friday.screen as its own process).

    pythonw -m friday.snip <output.png>

Grabs all monitors first, shows the frozen image dimmed in a borderless topmost window, lets the user drag a
box (Esc or right-click cancels), saves only that box. Prints one JSON line: {"saved": true, "box": [...]}.
"""
from __future__ import annotations

import ctypes
import io
import json
import sys


def crop(png: bytes, box: tuple[int, int, int, int]) -> bytes:
    from PIL import Image
    x1, y1, x2, y2 = box
    img = Image.open(io.BytesIO(png))
    left, top, right, bottom = min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
    out = io.BytesIO()
    img.crop((left, top, right, bottom)).save(out, "PNG", optimize=True)
    return out.getvalue()


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not argv[0].lower().endswith(".png"):
        print(json.dumps({"saved": False, "error": "usage: friday.snip <output.png>"}))
        return 2
    target = argv[0]
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # physical pixels, same as mss
    except (AttributeError, OSError):
        pass
    import mss
    import mss.tools
    import tkinter as tk
    from PIL import Image, ImageEnhance, ImageTk

    with (getattr(mss, "MSS", None) or mss.mss)() as sct:
        mon = sct.monitors[0]
        shot = sct.grab(mon)
        png = mss.tools.to_png(shot.rgb, shot.size)
    full = Image.open(io.BytesIO(png))
    dim = ImageEnhance.Brightness(full.convert("RGB")).enhance(0.55)

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{mon['width']}x{mon['height']}{mon['left']:+d}{mon['top']:+d}")
    canvas = tk.Canvas(root, width=mon["width"], height=mon["height"], highlightthickness=0, cursor="cross")
    canvas.pack()
    bg = ImageTk.PhotoImage(dim)
    canvas.create_image(0, 0, image=bg, anchor="nw")
    canvas.create_text(mon["width"] // 2, 40, text="Drag a box around what you want to ask about  ·  Esc to cancel",
                       fill="white", font=("Segoe UI", 16))
    state: dict = {"start": None, "rect": None, "patch": None, "box": None}

    def press(e):
        state["start"] = (e.x, e.y)

    def drag(e):
        if not state["start"]:
            return
        x0, y0 = state["start"]
        if state["rect"]:
            canvas.delete(state["rect"])
        if state["patch"]:
            canvas.delete(state["patch"])
        l, t, r, b = min(x0, e.x), min(y0, e.y), max(x0, e.x), max(y0, e.y)
        if r - l > 2 and b - t > 2:
            state["img"] = ImageTk.PhotoImage(full.crop((l, t, r, b)))
            state["patch"] = canvas.create_image(l, t, image=state["img"], anchor="nw")
        state["rect"] = canvas.create_rectangle(l, t, r, b, outline="#4cc2ff", width=2)

    def release(e):
        if not state["start"]:
            return
        x0, y0 = state["start"]
        if abs(e.x - x0) > 8 and abs(e.y - y0) > 8:
            state["box"] = (x0, y0, e.x, e.y)
        root.destroy()

    def cancel(_e=None):
        state["box"] = None
        root.destroy()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    canvas.bind("<ButtonPress-3>", cancel)
    root.bind("<Escape>", cancel)
    root.after(100, lambda: (root.focus_force(), root.lift()))
    root.mainloop()

    if not state["box"]:
        print(json.dumps({"saved": False}))
        return 0
    with open(target, "wb") as f:
        f.write(crop(png, state["box"]))
    print(json.dumps({"saved": True, "box": list(state["box"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
