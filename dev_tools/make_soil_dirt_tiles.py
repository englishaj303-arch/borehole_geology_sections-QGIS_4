"""Draws the two tiles that the FGDC standard does not have: 901 (soil / humus) and 902 (dirt).

Run:  python make_soil_dirt_tiles.py     (needs Pillow; writes 901.png and 902.png here)

Same format as the FGDC tiles (seamless square tile, black lines on a transparent background).
The plugin itself draws the lines pale cream on a dark colour of the lithology (see
patterns.line_is_light), so the tiles need no light copy.  Made for this plugin (GPL, like the
code)."""
import math
import os
import random

from PIL import Image, ImageDraw

SIZE = 800                      # px, like the FGDC tiles
SS = 3                          # supersampling
LINE = (0, 0, 0)                # colour of the lines (black, like all the tiles)
W = 4 * SS                      # line width


def wrap(draw_one):
    """Draw an element at the 9 shifted positions so the tile repeats without a seam."""
    def fn(d, *a):
        for dx in (-SIZE * SS, 0, SIZE * SS):
            for dy in (-SIZE * SS, 0, SIZE * SS):
                draw_one(d, dx, dy, *a)
    return fn


def far_enough(pts, x, y, gap):
    for (px, py) in pts:
        ddx = min(abs(px - x), SIZE - abs(px - x))
        ddy = min(abs(py - y), SIZE - abs(py - y))
        if ddx * ddx + ddy * ddy < gap * gap:
            return False
    return True


def scatter(rng, n, gap, tries=4000):
    pts = []
    for _ in range(tries):
        if len(pts) >= n:
            break
        x, y = rng.uniform(0, SIZE), rng.uniform(0, SIZE)
        if far_enough(pts, x, y, gap):
            pts.append((x, y))
    return pts


@wrap
def line(d, dx, dy, pts):
    d.line([(x * SS + dx, y * SS + dy) for x, y in pts], fill=LINE + (255,), width=W, joint="curve")
    for x, y in (pts[0], pts[-1]):                       # round caps
        r = W / 2
        d.ellipse([x * SS + dx - r, y * SS + dy - r, x * SS + dx + r, y * SS + dy + r], fill=LINE + (255,))


@wrap
def dot(d, dx, dy, x, y, r):
    d.ellipse([(x - r) * SS + dx, (y - r) * SS + dy, (x + r) * SS + dx, (y + r) * SS + dy],
              fill=LINE + (255,))


@wrap
def arc(d, dx, dy, x, y, r, a0):
    d.arc([(x - r) * SS + dx, (y - r) * SS + dy, (x + r) * SS + dx, (y + r) * SS + dy],
          a0, a0 + 180, fill=LINE + (255,), width=W)
    for a in (a0, a0 + 180):                           # round caps, like the other strokes
        ex, ey = x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a))
        rc = W / 2
        d.ellipse([ex * SS + dx - rc, ey * SS + dy - rc, ex * SS + dx + rc, ey * SS + dy + rc],
                  fill=LINE + (255,))


def squiggle(rng, x, y, length):
    """Irregular wavy stroke: a slowly turning direction plus a sine wiggle."""
    ang = rng.uniform(0, 2 * math.pi)
    amp, per = rng.uniform(4, 9), rng.uniform(18, 30)
    pts, t = [], 0.0
    while t <= length:
        ang += rng.uniform(-0.12, 0.12)
        wob = amp * math.sin(t / per * 2 * math.pi)
        px = x + math.cos(ang) * t - math.sin(ang) * wob
        py = y + math.sin(ang) * t + math.cos(ang) * wob
        pts.append((px, py))
        t += 2.5
    return pts


def tick(rng, x, y, size):
    """Plant-like tick: a short stem with two small branches (a 'Y' / 'v')."""
    ang = rng.uniform(-0.5, 0.5) - math.pi / 2          # growing up
    sx, sy = x + math.cos(ang) * size, y + math.sin(ang) * size
    out = [[(x, y), (sx, sy)]]
    for side in (-1, 1):
        a2 = ang + side * rng.uniform(0.6, 0.9)
        out.append([(sx, sy), (sx + math.cos(a2) * size * 0.55, sy + math.sin(a2) * size * 0.55)])
    return out


def finish(img, name):
    img = img.resize((SIZE, SIZE), Image.LANCZOS)
    img.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), name))


def blank():
    return Image.new("RGBA", (SIZE * SS, SIZE * SS), LINE + (0,))     # same colour: no dark fringe


def soil():
    rng = random.Random(901)
    img = blank()
    d = ImageDraw.Draw(img)
    for x, y in scatter(rng, 34, 92):
        line(d, squiggle(rng, x, y, rng.uniform(55, 105)))
    for x, y in scatter(rng, 26, 105):
        for seg in tick(rng, x, y, rng.uniform(22, 32)):
            line(d, seg)
    finish(img, "901.png")


def dirt():
    rng = random.Random(902)
    img = blank()
    d = ImageDraw.Draw(img)
    spots = scatter(rng, 120, 62)
    for i, (x, y) in enumerate(spots):
        kind = i % 6
        if kind in (0, 1):                                  # short dashes
            a, ln = rng.uniform(0, math.pi), rng.uniform(16, 34)
            line(d, [(x, y), (x + math.cos(a) * ln, y + math.sin(a) * ln)])
        elif kind == 2:                                     # dots
            dot(d, x, y, rng.uniform(3.5, 6))
        elif kind == 3:                                     # tiny arcs / pebbles
            arc(d, x, y, rng.uniform(9, 15), rng.choice((0, 180, 90, 270)))
        elif kind == 4:                                     # grass / root marks: a fan of 3 ticks
            for k in (-1, 0, 1):
                a = -math.pi / 2 + k * 0.45 + rng.uniform(-0.08, 0.08)
                ln = rng.uniform(18, 28) * (0.8 if k else 1.0)
                line(d, [(x, y), (x + math.cos(a) * ln, y + math.sin(a) * ln)])
        else:                                               # small pebble ring
            r = rng.uniform(6, 9)
            d2 = r * SS
            for dx in (-SIZE * SS, 0, SIZE * SS):
                for dy in (-SIZE * SS, 0, SIZE * SS):
                    d.ellipse([x * SS + dx - d2, y * SS + dy - d2, x * SS + dx + d2, y * SS + dy + d2],
                              outline=LINE + (255,), width=W)
    finish(img, "902.png")


if __name__ == "__main__":
    soil()
    dirt()
