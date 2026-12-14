"""Exercise the actual Tk draw routine offscreen; never connect to the gateway."""
import sys
from pathlib import Path
import tkinter as tk
import bootstrap

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'core'))
import pet

root = tk.Tk()
root.withdraw()
try:
    for scale in (1., 1.25, 1.5, 1.75, 2.):
        app = object.__new__(pet.PetApp)
        app.root, app.S = root, scale
        app._sprite = app._frame_job = None
        app.canvas = tk.Canvas(root)
        w, h = int(160*scale), int(154*scale)
        app._draw_static(w, h)
        for name in pet.SPRITES:
            app._set_sprite(name, 'static')
            assert app.frame.width() == app.frame.height() == int(128*scale)
            x,y,x2,y2 = app.canvas.bbox(app.sprite_item)
            assert 0 <= x < x2 <= w and 0 <= y < y2 <= h
        app.canvas.destroy()
    print('PASS: 5 scales x 3 sprites in withdrawn Tk canvas')
finally:
    root.destroy()
