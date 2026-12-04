"""Offline, schematic municipal map. Markers represent settlement centres."""

from functools import lru_cache
from pathlib import Path
import csv
import io

from PIL import Image, ImageDraw, ImageFont

W, H = 1260, 450
CENTRES = {
    "Арал": (100, 110), "Қазалы": (245, 153), "Қармақшы": (399, 189),
    "Жалағаш": (506, 214), "Тереңөзек": (617, 224), "Қызылорда": (752, 265),
    "Шиелі": (925, 300), "Жаңақорған": (1084, 342), "Байқоңыр": (337, 165),
    "Жосалы": (400, 195), "Әйтеке би": (245, 157), "Төретам": (339, 196),
}

@lru_cache(maxsize=1)
def centres():
    with Path(__file__).with_name("demo_data.csv").open(encoding="utf-8-sig") as handle:
        return {row["settlement"]: (float(row["lat"]), float(row["lon"]))
                for row in csv.DictReader(handle) if row["lat"] and row["lon"]}


def _font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default()


@lru_cache(maxsize=64)
def map_image(points=(), selected="Қызылорда", dark=False, recurring=()):
    bg = "#142334" if dark else "#eae7d8"
    line = "#233953" if dark else "#dbd7c5"
    river = "#266185" if dark else "#a8c1bc"
    text = "#eef0dd" if dark else "#293e37"
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    for x in range(0, W, 34):
        draw.line((x, 0, x, H), fill=line)
    for y in range(0, H, 34):
        draw.line((0, y, W, y), fill=line)
    water = [(0,73),(102,81),(209,134),(260,112),(366,165),(445,156),
             (536,209),(620,196),(714,248),(760,227),(809,260),(874,253),
             (976,298),(1050,289),(1130,334),(1260,336)]
    draw.line(water, fill=river, width=23, joint="curve")
    draw.line(water, fill="#508fb2" if dark else "#d1e4db", width=3, joint="curve")
    spine = [(0,126), (100,110), (245,153), (337,165), (399,189), (506,214),
             (617,224), (752,265), (925,300), (1084,342), (1260,391)]
    draw.line(spine, fill="#a9a385" if dark else "#fffaf0", width=8, joint="curve")
    draw.line(spine, fill="#d4ae79" if dark else "#c1ab82", width=2, joint="curve")
    counts = dict(points)
    for label, (x, y) in CENTRES.items():
        active = label == selected
        present = counts.get(label)
        if label in ("Қармақшы", "Қазалы", "Байқоңыр") and not (active or present):
            if any(CENTRES[other] == (x, y) or
                   abs(CENTRES[other][0] - x) < 10 and abs(CENTRES[other][1] - y) < 45
                   for other in counts if other in CENTRES):
                continue
        if label in ("Жосалы", "Әйтеке би", "Төретам") and not (present or active):
            continue
        color = "#ef705c" if label in recurring else ("#29a7ce" if active else "#77988a")
        radius = 12 if active else (9 if label in recurring else 6)
        if active:
            draw.ellipse((x-27,y-27,x+27,y+27), outline=color, width=2)
        draw.ellipse((x-radius,y-radius,x+radius,y+radius), fill=color, outline=bg, width=2)
        dy = -44 if label in ("Байқоңыр", "Жаңақорған") else 20
        draw.text((x,y+dy), label + (f" · {counts[label]}" if counts.get(label) else ""),
                  font=_font(25 if active else 19, active), fill=text, anchor="mt")
    draw.text((33, 27), "ҚЫЗЫЛОРДА ОБЛЫСЫ", font=_font(25, True), fill=text)
    draw.text((34, 389), "Сызба карта · нүктелер елді мекен ортасын көрсетеді",
              font=_font(18), fill=text)
    if recurring:
        draw.ellipse((865, 392, 879, 406), fill="#ef705c")
        draw.text((887, 389), "Қайталанған ақау", font=_font(18), fill=text)
    draw.text((1196,43), "С", font=_font(20, True), fill=text, anchor="mt")
    draw.polygon(((1196,70),(1186,98),(1196,91),(1206,98)), fill=text)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()
