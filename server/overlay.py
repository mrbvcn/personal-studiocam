"""Sovraimpressione disegnata sul computer (Pillow): stessa grafica di web/shared/draw.js, ma in un PNG trasparente
che ffmpeg sovrappone al video del telefono. Così il telefono non deve disegnare né ricodificare niente."""
import os
from PIL import Image, ImageDraw, ImageFont, ImageFilter

BONUS_AT = 4  # falli di squadra da cui si mostra BONUS (tenere uguale a draw.js)
PERIODS = ["1QT", "2QT", "3QT", "4QT"] + [f"{n}OT" for n in range(1, 10)]
FONTDIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "shared", "fonts")
_fonts, _wm = {}, {}

def font(weight, size):
    size = max(1, int(round(size)))
    key = (weight, size)
    if key not in _fonts:
        path = os.path.join(FONTDIR, "Barlow-ExtraBold.ttf" if weight >= 800 else "Barlow-Bold.ttf")
        try: _fonts[key] = ImageFont.truetype(path, size)
        except Exception: _fonts[key] = ImageFont.load_default(size)
    return _fonts[key]

def watermark(path, ver):
    if not ver: return None
    if _wm.get("ver") != ver:
        _wm.clear(); _wm["ver"] = ver
        try: _wm["img"] = Image.open(path).convert("RGBA")
        except Exception: _wm["img"] = None
    return _wm["img"]

def render(s, tstr, W, H, wm_path):
    k = W / 1920
    h = H / k  # coordinate logiche: larghezza 1920, come in draw.js
    o, wm = s["overlay"], s["overlay"]["wm"]
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    def box(x, y, w, hh, fill): d.rectangle((x * k, y * k, (x + w) * k - 1, (y + hh) * k - 1), fill=fill)
    def txt(t, x, y, weight, size, fill, anchor="mm"): d.text((x * k, y * k), str(t), font=font(weight, size * k), fill=fill, anchor=anchor)
    def width(t, weight, size): return font(weight, size * k).getlength(str(t)) / k
    if o["bug"]:
        nw = max(150, *(width(n, 800, 34) for n in s["names"])) + 44
        sw, cw, rh = 84, 196, 76
        tot = 2 * nw + 2 * sw + cw
        x0 = (1920 - tot) / 2 if o["bugpos"] == "tc" else 40
        y0 = 40; cy = y0 + rh / 2
        xs = [x0, x0 + nw, x0 + nw + sw, x0 + nw + sw + cw, x0 + nw + 2 * sw + cw]
        for i, nx, sx in ((0, xs[0], xs[1]), (1, xs[4], xs[3])):
            box(nx, y0, nw, rh, (12, 12, 12, 230)); txt(s["names"][i], nx + nw / 2, cy + 1, 800, 34, (255, 255, 255, 255))
            box(sx, y0, sw, rh, (255, 255, 255, 255)); txt(s["score"][i], sx + sw / 2, cy + 2, 800, 50, (17, 17, 17, 255))
            if s["poss"] == i:  # freccia possesso, rivolta verso il punteggio
                e = nx + 6 if i else nx + nw - 6; dd = 1 if i else -1
                d.polygon([((e + dd * 12) * k, (cy - 10) * k), (e * k, cy * k), ((e + dd * 12) * k, (cy + 10) * k)], fill=(255, 176, 0, 255))
            rx, ry = (sx if i else nx), y0 + rh
            box(rx, ry, nw + sw, 30, (0, 0, 0, 184))
            txt(f"FALLI {s['fouls'][i]}    TO {s['timeouts'][i]}", rx + 14, ry + 16, 700, 20, (255, 176, 0, 255), "lm")
            if s["fouls"][i] >= BONUS_AT:
                box(rx + nw + sw - 96, ry + 4, 88, 22, (217, 45, 32, 255)); txt("BONUS", rx + nw + sw - 52, ry + 16, 800, 16, (255, 255, 255, 255))
        box(xs[2], y0, cw, rh, (28, 28, 28, 242))
        txt(PERIODS[s["period"]], xs[2] + cw / 2, y0 + 19, 700, 20, (255, 176, 0, 255))
        # cronometro: cifre in celle di larghezza fissa, così non "balla"
        cell = max(width(c, 800, 40) for c in "0123456789")
        adv = lambda c: cell if c.isdigit() else width(c, 800, 40)
        x = xs[2] + cw / 2 - sum(adv(c) for c in tstr) / 2
        for c in tstr:
            txt(c, x + adv(c) / 2, y0 + 51, 800, 40, (255, 255, 255, 255)); x += adv(c)
    img = watermark(wm_path, wm.get("ver"))
    if wm.get("show") and (img or wm.get("text")):
        m, hh = 36, wm["size"] / 100 * h
        right, top = wm["pos"].endswith("r"), wm["pos"][0] == "t"
        al = wm["opacity"] / 100
        if img:
            w = hh * img.width / img.height
            key = (wm["ver"], round(w * k), round(hh * k), wm["opacity"])  # il logo ridimensionato si calcola una volta sola
            if _wm.get("key") != key:
                lg = img.resize((max(1, key[1]), max(1, key[2])), Image.LANCZOS)
                lg.putalpha(lg.getchannel("A").point(lambda v: int(v * al))); _wm["key"], _wm["lg"] = key, lg
            lg = _wm["lg"]
            im.alpha_composite(lg, (round((1920 - m - w if right else m) * k), round((m if top else h - m - hh) * k)))
        else:
            f = font(800, hh * .6 * k)
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0)); ld = ImageDraw.Draw(layer)
            px, py = (1920 - m if right else m) * k, (m + hh / 2 if top else h - m - hh / 2) * k
            ld.text((px, py), wm["text"], font=f, fill=(0, 0, 0, 153), anchor="rm" if right else "lm")
            layer = layer.filter(ImageFilter.GaussianBlur(4 * k)); ld = ImageDraw.Draw(layer)
            ld.text((px, py), wm["text"], font=f, fill=(255, 255, 255, 255), anchor="rm" if right else "lm")
            layer.putalpha(layer.getchannel("A").point(lambda v: int(v * al)))
            im.alpha_composite(layer)
    return im
