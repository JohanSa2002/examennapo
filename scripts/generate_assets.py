"""Genera las ilustraciones, iconos y logo de static/img.

    python scripts/generate_assets.py

Las imágenes JPG son ilustraciones propias. Si desea fotografías, genere otras con los
textos (prompts) de examennapo.md y reemplace los archivos con el mismo nombre; en ese
caso no vuelva a ejecutar este script.
"""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

IMG = Path(__file__).resolve().parent.parent / "static" / "img"
SCALE = 2  # se dibuja al doble y se reduce para suavizar bordes


def canvas(width, height, stops):
    """Lienzo con degradado vertical a partir de [(posición 0-1, color)]."""
    w, h = width * SCALE, height * SCALE
    column = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        for (a, c1), (b, c2) in zip(stops, stops[1:]):
            if a <= t <= b:
                k = (t - a) / (b - a)
                column.putpixel((0, y), tuple(round(c1[i] + (c2[i] - c1[i]) * k) for i in range(3)))
                break
    return column.resize((w, h))


def glow(image, x, y, radius, color, strength=200):
    w, h = image.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    cx, cy, r = x * w, y * h, radius * h
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=strength)
    mask = mask.filter(ImageFilter.GaussianBlur(r / 2))
    image.paste(Image.new("RGB", (w, h), color), (0, 0), mask)


def ridge(draw, size, points, color, base=1.0, jitter=0.008, seed=1):
    """Silueta de montaña entre puntos (x, y) relativos, con borde irregular."""
    w, h = size
    rng = random.Random(seed)
    outline = []
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        for step in range(24):
            k = step / 24
            noise = rng.uniform(-jitter, jitter) if step else 0
            outline.append(((x1 + (x2 - x1) * k) * w, (y1 + (y2 - y1) * k + noise) * h))
    outline.append((points[-1][0] * w, points[-1][1] * h))
    outline += [(w, base * h), (0, base * h)]
    draw.polygon(outline, fill=color)


def forest(draw, size, top, bottom, colors, count, radius, seed=2):
    w, h = size
    rng = random.Random(seed)
    trees = sorted((rng.uniform(top, bottom), rng.random()) for _ in range(count))
    for y, x in trees:
        r = radius * h * (0.5 + (y - top) / max(bottom - top, 0.01))
        cx, cy = x * w, y * h
        draw.ellipse((cx - r, cy - r * 1.3, cx + r, cy + r), fill=rng.choice(colors))


def mist(image, y, thickness, strength=120, seed=3):
    w, h = image.size
    rng = random.Random(seed)
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    for _ in range(28):
        cx, cy = rng.random() * w, (y + rng.uniform(-thickness, thickness) / 2) * h
        rx, ry = rng.uniform(.05, .16) * w, rng.uniform(.3, .8) * thickness * h
        draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=strength)
    mask = mask.filter(ImageFilter.GaussianBlur(thickness * h * .6))
    image.paste(Image.new("RGB", (w, h), (245, 244, 236)), (0, 0), mask)


def person(draw, x, y, height, shirt, hat=None, backpack=None):
    """Figura sencilla con los pies en (x, y)."""
    u = height / 10
    draw.line((x - u, y, x - u * .3, y - u * 3.8), fill=(31, 41, 55), width=int(u * .9))
    draw.line((x + u * 1.1, y, x + u * .3, y - u * 3.8), fill=(31, 41, 55), width=int(u * .9))
    if backpack:
        draw.rounded_rectangle((x - u * 2.4, y - u * 7.3, x - u * .6, y - u * 4.3),
                               radius=u * .8, fill=backpack)
    draw.rounded_rectangle((x - u * 1.3, y - u * 7.5, x + u * 1.3, y - u * 3.4),
                           radius=u * .9, fill=shirt)
    draw.ellipse((x - u, y - u * 9.6, x + u, y - u * 7.5), fill=(180, 122, 84))
    if hat:
        draw.ellipse((x - u * 1.9, y - u * 9.5, x + u * 1.9, y - u * 8.8), fill=hat)
        draw.pieslice((x - u * 1.1, y - u * 10.3, x + u * 1.1, y - u * 8.4), 180, 360, fill=hat)


def palm(draw, x, y, height):
    top = (x + height * .18, y - height)
    draw.line((x, y, x + height * .06, y - height * .55, *top), fill=(120, 84, 52),
              width=int(height * .07), joint="curve")
    for angle in (200, 235, 275, 320, 355, 25, 160):
        a = math.radians(angle)
        tip = (top[0] + math.cos(a) * height * .55, top[1] + math.sin(a) * height * .38 + height * .08)
        mid = (top[0] + math.cos(a) * height * .3, top[1] + math.sin(a) * height * .3 - height * .1)
        draw.polygon((top, mid, tip, (mid[0], mid[1] + height * .1)), fill=(22, 120, 70))


def save(image, name, size):
    image.resize(size, Image.LANCZOS).save(IMG / name, quality=88, optimize=True, progressive=True)


def hero():
    image = canvas(1920, 600, [(0, (35, 66, 108)), (.35, (222, 128, 102)),
                               (.6, (253, 208, 130)), (1, (250, 224, 170))])
    glow(image, .72, .34, .28, (255, 236, 170))
    draw = ImageDraw.Draw(image)
    s = image.size
    cx, cy, r = .72 * s[0], .34 * s[1], .07 * s[1]
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 241, 196))
    ridge(draw, s, [(0, .56), (.14, .45), (.28, .55), (.8, .52), (.9, .43), (1, .5)], (120, 116, 140))
    ridge(draw, s, [(0, .66), (.18, .55), (.34, .33), (.43, .17), (.47, .2), (.5, .16), (.58, .31),
                    (.74, .55), (1, .62)], (52, 82, 96), jitter=.012, seed=4)
    mist(image, .56, .07, 150)
    draw = ImageDraw.Draw(image)
    ridge(draw, s, [(0, .6), (.2, .7), (.45, .64), (.7, .72), (1, .58)], (22, 94, 76), seed=5)
    forest(draw, s, .66, .76, [(18, 86, 66), (26, 108, 74), (13, 70, 58)], 900, .014)
    lake_top = int(.76 * s[1])
    lake = canvas(1920, 144, [(0, (94, 205, 195)), (1, (9, 112, 118))])
    image.paste(lake.crop((0, 0, s[0], s[1] - lake_top)), (0, lake_top))
    draw = ImageDraw.Draw(image)
    rng = random.Random(7)
    for _ in range(260):
        y = rng.uniform(.775, .99)
        x = rng.gauss(.72, .05) if rng.random() < .4 else rng.random()
        length = rng.uniform(.008, .05)
        draw.line((x * s[0], y * s[1], (x + length) * s[0], y * s[1]),
                  fill=(255, 226, 170) if abs(x - .72) < .09 else (150, 228, 218), width=3)
    forest(draw, s, .985, 1.05, [(8, 56, 44), (12, 70, 50)], 220, .035, seed=9)
    save(image, "hero-volcan-baru.jpg", (1920, 600))


def gulf():
    image = canvas(800, 600, [(0, (70, 160, 225)), (.45, (190, 232, 246)), (1, (190, 232, 246))])
    glow(image, .82, .14, .14, (255, 246, 190))
    s = image.size
    sea_top = int(.45 * s[1])
    sea = canvas(800, 330, [(0, (14, 116, 150)), (.4, (20, 170, 170)), (1, (130, 224, 204))])
    image.paste(sea, (0, sea_top))
    draw = ImageDraw.Draw(image)
    w, h = s
    draw.ellipse((.76 * w, .08 * h, .86 * w, .213 * h), fill=(255, 235, 140))
    for left, right, base, peak in ((.0, .36, .52, .37), (.55, .8, .475, .4), (.74, 1.08, .64, .47)):
        draw.chord((left * w, peak * h, right * w, (2 * base - peak) * h), 180, 360, fill=(28, 118, 72))
        draw.rounded_rectangle((left * w, (base - .012) * h, right * w, (base + .012) * h),
                               radius=10, fill=(240, 214, 160))
        forest(draw, s, peak + .045, base - .025,
               [(22, 105, 64), (38, 134, 76)], 0, .01)
    palm(draw, .12 * w, .45 * h, .2 * h)
    palm(draw, .2 * w, .43 * h, .16 * h)
    palm(draw, .87 * w, .55 * h, .22 * h)
    rng = random.Random(11)
    for _ in range(150):
        x, y = rng.random() * w, rng.uniform(.6, .98) * h
        draw.line((x, y, x + rng.uniform(15, 70), y), fill=(205, 245, 232), width=3)
    # lancha
    draw.polygon([(.28 * w, .72 * h), (.66 * w, .72 * h), (.59 * w, .8 * h), (.33 * w, .8 * h)],
                 fill=(250, 250, 250))
    draw.line((.3 * w, .755 * h, .635 * w, .755 * h), fill=(220, 38, 38), width=14)
    draw.rectangle((.4 * w, .6 * h, .56 * w, .615 * h), fill=(245, 158, 11))
    for x in (.41, .55):
        draw.line((x * w, .61 * h, x * w, .72 * h), fill=(71, 85, 105), width=7)
    for x, color in ((.37, (245, 158, 11)), (.45, (220, 38, 38)), (.52, (15, 118, 110))):
        person(draw, x * w, .735 * h, .11 * h, color)
    draw.line((.14 * w, .81 * h, .31 * w, .79 * h), fill=(235, 252, 248), width=9)
    draw.line((.19 * w, .84 * h, .35 * w, .81 * h), fill=(235, 252, 248), width=6)
    save(image, "tour-golfo-chiriqui.jpg", (800, 600))


def hike():
    image = canvas(800, 600, [(0, (140, 170, 190)), (.5, (225, 232, 225)), (1, (200, 215, 200))])
    glow(image, .3, .2, .2, (255, 240, 210), 170)
    draw = ImageDraw.Draw(image)
    s = image.size
    w, h = s
    ridge(draw, s, [(0, .52), (.3, .38), (.58, .15), (.64, .18), (.7, .14), (.86, .34), (1, .4)],
          (96, 128, 130), jitter=.012)
    mist(image, .43, .1, 170, seed=4)
    draw = ImageDraw.Draw(image)
    ridge(draw, s, [(0, .5), (.25, .6), (.55, .55), (.8, .62), (1, .52)], (48, 105, 78), seed=6)
    forest(draw, s, .55, .68, [(40, 95, 66), (58, 118, 76), (30, 80, 58)], 500, .018)
    mist(image, .62, .06, 110, seed=8)
    draw = ImageDraw.Draw(image)
    ridge(draw, s, [(0, .68), (.4, .74), (1, .66)], (30, 84, 52), seed=9)
    draw.polygon([(.18 * w, h), (.55 * w, h), (.6 * w, .86 * h), (.68 * w, .78 * h),
                  (.63 * w, .715 * h), (.6 * w, .72 * h), (.6 * w, .775 * h), (.46 * w, .85 * h)],
                 fill=(186, 150, 108))
    forest(draw, s, .76, .8, [(25, 75, 46), (44, 100, 58)], 12, .02, seed=3)
    person(draw, .59 * w, .805 * h, .12 * h, (15, 118, 110), (120, 53, 15), (220, 38, 38))
    person(draw, .49 * w, .87 * h, .17 * h, (245, 158, 11), (31, 41, 55), (30, 64, 175))
    person(draw, .35 * w, .965 * h, .25 * h, (220, 38, 38), (245, 158, 11), (17, 94, 89))
    for x in (.02, .09, .93, 1.0):
        draw.line((x * w, h, (x + .01) * w, .45 * h), fill=(62, 48, 38), width=22)
        forest_color = [(18, 66, 40), (34, 90, 50)]
        rng = random.Random(int(x * 100))
        for _ in range(45):
            cx, cy = (x + rng.uniform(-.08, .08)) * w, rng.uniform(.34, .58) * h
            r = rng.uniform(18, 42)
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=rng.choice(forest_color))
    mist(image, .9, .05, 60, seed=12)
    save(image, "tour-volcan-hike.jpg", (800, 600))


def coffee():
    image = canvas(800, 600, [(0, (120, 180, 220)), (.35, (255, 224, 170)), (1, (250, 214, 150))])
    glow(image, .78, .2, .2, (255, 236, 160))
    draw = ImageDraw.Draw(image)
    s = image.size
    w, h = s
    ridge(draw, s, [(0, .4), (.2, .22), (.4, .37), (.62, .19), (.8, .34), (1, .27)], (104, 122, 140))
    ridge(draw, s, [(0, .38), (.3, .45), (.55, .36), (.78, .47), (1, .39)], (62, 118, 82), seed=5)
    ridge(draw, s, [(0, .5), (.5, .46), (1, .52)], (150, 108, 70), seed=6, jitter=.003)
    rng = random.Random(21)
    for row, y in enumerate((.54, .62, .72, .85, .99)):
        radius = (.022 + row * .012) * h
        x = -radius
        while x < w + radius:
            cy = y * h + rng.uniform(-.008, .008) * h
            for _ in range(9):
                dx, dy = rng.uniform(-.7, .7) * radius, rng.uniform(-1.1, .3) * radius
                r = radius * rng.uniform(.55, .85)
                draw.ellipse((x + dx - r, cy + dy - r, x + dx + r, cy + dy + r),
                             fill=rng.choice([(24, 96, 52), (35, 122, 62), (20, 80, 46)]))
            for _ in range(8):
                dx, dy = rng.uniform(-.9, .9) * radius, rng.uniform(-1.2, .5) * radius
                r = radius * .11
                draw.ellipse((x + dx - r, cy + dy - r, x + dx + r, cy + dy + r), fill=(205, 40, 45))
            x += radius * 1.7
        if row == 2:
            person(draw, .3 * w, .765 * h, .24 * h, (245, 158, 11), (224, 190, 120))
            person(draw, .68 * w, .75 * h, .22 * h, (30, 64, 175), (224, 190, 120))
    save(image, "tour-boquete-coffee.jpg", (800, 600))


# --------------------------------------------------------------------------- SVG

ICONS = {
    "client": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/>',
    "promo": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.3"/><path d="M15 12l-5 5"/>',
    "provider": '<path d="M2 6h12v11H2zM14 10h4l4 4v3h-8"/><circle cx="6" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>',
    "service": '<path d="M12 22s7-7 7-12a7 7 0 0 0-14 0c0 5 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>',
    "admin": '<path d="M12 2l8 3v6c0 5.5-3.5 9.5-8 11-4.5-1.5-8-5.500-8-11V5z"/><path d="M8.500 12l2.500 2.500 4.500-5"/>',
    "transaction": '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20M6 15h5"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 2v5M16 2v5"/>',
    "duration": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.500 2"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 7 9-7"/>',
    "database": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
}

MARK = ('<circle cx="24" cy="24" r="22" fill="#F0FDFA" stroke="#0F766E" stroke-width="3"/>'
        '<path d="M8 32L19 15l5 7 4-5 12 15z" fill="#0F766E"/>'
        '<path d="M9 35c4-3 7-3 11 0s8 3 11 0 6-2 8-1" fill="none" stroke="#0EA5E9" '
        'stroke-width="3" stroke-linecap="round"/>'
        '<circle cx="34" cy="13" r="3.500" fill="#F59E0B"/>')

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box}"{extra}>{body}</svg>\n'


def vectors():
    for name, body in ICONS.items():
        (IMG / "icons" / f"icon-{name}.svg").write_text(SVG.format(
            box="0 0 24 24",
            extra=' fill="none" stroke="#0F766E" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"',
            body=body), encoding="utf-8")
    (IMG / "icons" / "favicon.svg").write_text(
        SVG.format(box="0 0 48 48", extra="", body=MARK), encoding="utf-8")
    text = ('<g font-family="Poppins, \'Segoe UI\', sans-serif" font-weight="600">'
            '<text x="56" y="30" font-size="21" fill="#0F766E">Chiriquí'
            '<tspan fill="#B45309">, S.A.</tspan></text>'
            '<text x="57" y="43" font-size="9" letter-spacing="2.500" fill="#64748B">TURISMO</text></g>')
    (IMG / "logo-chiriqui.svg").write_text(
        SVG.format(box="0 0 196 48", extra="", body=MARK + text), encoding="utf-8")
    calendar = ('<rect x="30" y="22" width="90" height="82" rx="10" fill="#fff" stroke="#0F766E" stroke-width="4"/>'
                '<path d="M30 46h90M52 12v18M98 12v18" stroke="#0F766E" stroke-width="4" stroke-linecap="round"/>'
                '<g fill="#CBD5E1"><circle cx="50" cy="64" r="4"/><circle cx="75" cy="64" r="4"/>'
                '<circle cx="100" cy="64" r="4"/><circle cx="50" cy="86" r="4"/><circle cx="75" cy="86" r="4"/></g>'
                '<path d="M98 106c0-26 20-40 48-38 0 28-18 42-48 38z" fill="#16A34A"/>'
                '<path d="M98 108c10-14 22-24 36-30" fill="none" stroke="#DCFCE7" stroke-width="3" stroke-linecap="round"/>')
    receipt = ('<path d="M34 10h72v98l-12-8-12 8-12-8-12 8-12-8-12 8z" fill="#fff" stroke="#0F766E" '
               'stroke-width="4" stroke-linejoin="round"/>'
               '<path d="M50 32h40M50 48h40M50 64h24" stroke="#CBD5E1" stroke-width="5" stroke-linecap="round"/>'
               '<circle cx="104" cy="70" r="24" fill="#FEF3C7" fill-opacity=".85" stroke="#F59E0B" stroke-width="5"/>'
               '<path d="M122 88l22 22" stroke="#F59E0B" stroke-width="8" stroke-linecap="round"/>')
    for name, body in (("empty-reservations", calendar), ("empty-transactions", receipt)):
        (IMG / f"{name}.svg").write_text(
            SVG.format(box="0 0 160 120", extra="", body=body), encoding="utf-8")


if __name__ == "__main__":
    (IMG / "icons").mkdir(parents=True, exist_ok=True)
    vectors()
    hero()
    gulf()
    hike()
    coffee()
    print(f"Imágenes generadas en {IMG}")
