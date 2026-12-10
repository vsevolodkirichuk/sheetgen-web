# -*- coding: utf-8 -*-
"""Рамка и основная надпись примитивами: ГОСТ 2.104 (форма 1, упрощённо), ISO 7200, ANSI, простая.
Всё содержимое — такие же примитивы листа (слой frame, надписи role=title), поэтому попадает в эталон."""
from __future__ import annotations

import random

from ..draw.text import text_width

# Материал и его класс. Класс нужен примечаниям: закалку назначают только закаливаемой стали, анодирование —
# только алюминию, и ни то ни другое — пластику. Без связки лист получает требования вроде «закалить до 40-45 HRC
# и анодировать», невыполнимые ни для одного материала.
MATERIALS = {"ru": [("Сталь 45 ГОСТ 1050-2013", "steel_hard"), ("Сталь 40Х ГОСТ 4543-2016", "steel_hard"),
                    ("Д16Т ГОСТ 4784-2019", "alu"), ("Ст3 ГОСТ 380-2005", "steel_mild"),
                    ("БрАЖ9-4 ГОСТ 18175-78", "bronze"), ("СЧ20 ГОСТ 1412-85", "cast_iron")],
             "en": [("AISI 1045", "steel_hard"), ("AL 6061-T6", "alu"), ("AISI 304", "steel_stainless"),
                    ("S235JR", "steel_mild"), ("EN AW-7075", "alu"), ("C45E", "steel_hard"),
                    ("POM-C", "plastic"), ("ABS", "plastic"), ("Ti-6Al-4V", "titanium")]}
NAMES = ["Ivanov", "Petrov", "Smith", "Mueller", "Garcia", "Rossi", "Novak", "Kim", "Silva", "Dubois"]

# плотность по классу материала, г/см3: масса в штампе считается по объёму тела, а не выдумывается
DENSITY = {"steel_hard": 7.85, "steel_mild": 7.85, "steel_stainless": 7.9, "alu": 2.7,
           "bronze": 8.3, "cast_iron": 7.2, "titanium": 4.43, "plastic": 1.4}


def _mass_text(m: float) -> str:
    """Масса в графе основной надписи: у мелкой детали два знака после запятой давали «0,00»; пишется три значащие
    цифры (0,00412 → «0,00412»), у крупной — сотые."""
    if m >= 1.0:
        t = f"{m:.2f}"
    else:
        t = f"{m:.3g}"
        if "e" in t:
            t = f"{m:.6f}".rstrip("0")
    return t.replace(".", ",")


def mass_kg(volume_mm3: float, mat_class: str) -> float:
    """Масса детали: объём тела на плотность материала. Графа «Масса» перестаёт быть заглушкой."""
    rho = DENSITY.get(mat_class)
    return 0.0 if not rho or volume_mm3 <= 0 else volume_mm3 * 1e-3 * rho * 1e-3


def margins(style) -> tuple[float, float, float, float]:
    """left, bottom, right, top"""
    if style.titleblock == "gost":
        return 20.0, 5.0, 5.0, 5.0
    if style.titleblock == "ansi":
        return 12.7, 12.7, 12.7, 12.7
    return 20.0, 10.0, 10.0, 10.0


def block_size(style) -> tuple[float, float]:
    return {"gost": (185.0, 55.0), "iso": (180.0, 36.0), "ansi": (170.0, 38.0), "simple": (120.0, 20.0), "none": (0.0, 0.0)}[style.titleblock]


def frame_and_title(W: float, H: float, style, meta: dict, fp, rng: random.Random) -> tuple[list, tuple, tuple]:
    ml, mb, mr, mt = margins(style)
    inner = (ml, mb, W - mr, H - mt)
    bw, bh = block_size(style)
    bw = min(bw, inner[2] - inner[0])
    tb = (inner[2] - bw, inner[1], inner[2], inner[1] + bh)
    prims: list[dict] = []
    L = lambda x0, y0, x1, y1, thick=True: prims.append(
        {"type": "line", "layer": "frame", "owner": "frame", "p1": [x0, y0], "p2": [x1, y1], "thick": thick})

    def T(text, x, y, h=2.5, anchor="l"):
        w = text_width(text, fp, h)
        cx = x + w * 0.5 if anchor == "l" else (x if anchor == "c" else x - w * 0.5)
        prims.append({"type": "text", "layer": "text", "owner": "frame", "raw": text, "c": [cx, y], "angle": 0.0, "h": h,
                      "w": w, "bbox": [cx - w * 0.5, y - h * 0.5, cx + w * 0.5, y + h * 0.5], "role": "title"})

    for a, b in (((inner[0], inner[1]), (inner[2], inner[1])), ((inner[2], inner[1]), (inner[2], inner[3])),
                 ((inner[2], inner[3]), (inner[0], inner[3])), ((inner[0], inner[3]), (inner[0], inner[1]))):
        L(*a, *b)
    x0, y0, x1, y1 = tb
    if style.titleblock == "none":                               # у 22 % авторов основной надписи нет вовсе
        return prims, inner, tb
    L(x0, y0, x0, y1); L(x0, y1, x1, y1)
    title = meta.get("title", "PART")[:28]
    scale_txt = meta.get("scale_text", "1:1")
    mat = meta.get("material") or rng.choice(MATERIALS["ru" if style.lang == "ru" else "en"])[0]
    number = meta.get("designation", "")
    who = (meta.get("developer") or "").strip() or rng.choice(NAMES)
    org = (meta.get("organization") or "").strip()

    if style.titleblock == "gost":
        cols = [7, 10, 23, 15, 10]
        x = x0
        for c in cols:
            x += c
            L(x, y0, x, y1, thick=(x == x0 + 65))
        for i in range(1, 11):
            L(x0, y0 + 5 * i, x0 + 65, y0 + 5 * i, thick=i in (6, 7))
        L(x0 + 65, y0 + 40, x1, y0 + 40); L(x0 + 65, y0 + 15, x1, y0 + 15)
        L(x0 + 135, y0, x0 + 135, y0 + 40); L(x0 + 135, y0 + 35, x1, y0 + 35); L(x0 + 135, y0 + 20, x1, y0 + 20)
        L(x0 + 150, y0 + 20, x0 + 150, y0 + 40); L(x0 + 167, y0 + 20, x0 + 167, y0 + 40); L(x0 + 155, y0 + 15, x0 + 155, y0 + 20)
        for k, s in enumerate(["Изм.", "Лист", "№ докум.", "Подп.", "Дата"]):
            T(s, x0 + sum(cols[:k]) + 0.8, y0 + 32.5, 1.8)
        for k, s in enumerate(["Разраб.", "Пров.", "Т.контр.", "", "Н.контр.", "Утв."]):
            if s:
                T(s, x0 + 0.8, y0 + 27.5 - 5 * k, 1.8)
            dt = meta.get("date", "")
        dt_ru = f"{dt[8:10]}.{dt[5:7]}.{dt[2:4]}" if len(dt) == 10 else ""
        dev = (meta.get("developer") or "").strip()
        if dev:
            T(dev[:18], x0 + 17.8, y0 + 27.5, 1.8)
            T(dt_ru, x0 + 40, y0 + 27.5, 1.8)
        else:
            fam = rng.sample(["Иванов", "Петров", "Сидоров", "Кузнецов", "Смирнов", "Волков", "Орлов", "Белов"], 5)
            for k, name_item in zip((0, 1, 2, 4, 5), fam):
                T(name_item, x0 + 17.8, y0 + 27.5 - 5 * k, 1.8)
                T(dt_ru, x0 + 40, y0 + 27.5 - 5 * k, 1.8)
        if org:
            T(org[:20], x0 + 160, y0 + 7.5, 2.5, "c")
        T(number or "АБВГ.000000.001", x0 + 125, y0 + 47.5, 5.0, "c")
        T(title, x0 + 100, y0 + 30, 3.5, "c")
        T(mat[:32], x0 + 100, y0 + 7.5, 2.6, "c")
        T("Лит.", x0 + 142.5, y0 + 37.5, 1.8, "c"); T("Масса", x0 + 158.5, y0 + 37.5, 1.8, "c")
        T("У", x0 + 142.5, y0 + 27.5, 3.0, "c")                  # литера: учебная
        if meta.get("mass_kg"):
            T(_mass_text(meta["mass_kg"]), x0 + 158.5, y0 + 27.5, 3.0, "c")
        T("Масштаб", x0 + 176, y0 + 37.5, 1.8, "c"); T(scale_txt, x0 + 176, y0 + 27.5, 3.5, "c")
        T("Лист 1", x0 + 145, y0 + 17.5, 1.8, "c"); T("Листов 1", x0 + 170, y0 + 17.5, 1.8, "c")
    elif style.titleblock == "iso":
        L(x0, y0 + 12, x1, y0 + 12, False); L(x0, y0 + 24, x1, y0 + 24, False)
        L(x0 + 60, y0, x0 + 60, y1, False); L(x0 + 130, y0, x0 + 130, y1, False); L(x0 + 155, y0, x0 + 155, y0 + 12, False)
        for (cx, cy, lab, val, hv) in ((x0, y0 + 24, "Designed by", who, 3.0), (x0, y0 + 12, "Date", meta.get("date", "2024-05-17"), 3.0),
                                       (x0, y0, "Material", mat, 2.5), (x0 + 60, y0 + 12, "Title", title, 3.5),
                                       (x0 + 60, y0, "Drawing No.", number or "DRW-0001", 3.0), (x0 + 130, y0 + 24, "Owner", org[:18], 2.5),
                                       (x0 + 130, y0, "Scale", scale_txt, 3.5), (x0 + 155, y0, "Sheet", "1/1", 3.0)):
            T(lab, cx + 1.0, cy + 10.0, 1.6)
            if val:
                T(val, cx + 2.0, cy + 4.5, hv)
        _projection_symbol(prims, x0 + 142, y0 + 17, style.projection)
    elif style.titleblock == "ansi":
        L(x0, y0 + 12, x1, y0 + 12, False); L(x0, y0 + 26, x1, y0 + 26, False)
        L(x0 + 62, y0, x0 + 62, y1, False); L(x0 + 120, y0, x0 + 120, y0 + 12, False); L(x0 + 145, y0, x0 + 145, y0 + 12, False)
        T("UNLESS OTHERWISE SPECIFIED:", x0 + 1, y0 + 35, 1.6)
        T("DIMENSIONS ARE IN " + ("INCHES" if style.units == "inch" else "MILLIMETERS"), x0 + 1, y0 + 32, 1.6)
        T("TOLERANCES: .XX ±.01  .XXX ±.005", x0 + 1, y0 + 29, 1.6)
        T("DRAWN", x0 + 1, y0 + 22, 1.6); T(who.upper(), x0 + 16, y0 + 19, 2.5)
        T("MATERIAL", x0 + 1, y0 + 9.5, 1.6); T(mat.upper(), x0 + 3, y0 + 4.5, 2.5)
        T("TITLE:", x0 + 63, y0 + 23.5, 1.6); T(title.upper(), x0 + 116, y0 + 18, 3.5, "c")
        T("SIZE", x0 + 63, y0 + 9.5, 1.6); T("B", x0 + 68, y0 + 4.5, 3.5)
        T("DWG. NO.", x0 + 78, y0 + 9.5, 1.6); T(number or "A-10042", x0 + 82, y0 + 4.5, 3.0)
        T("SCALE: " + scale_txt, x0 + 121, y0 + 5, 2.2); T("SHEET 1 OF 1", x0 + 146, y0 + 5, 2.2)
        _projection_symbol(prims, x0 + 150, y0 + 32, style.projection)
    else:
        L(x0 + 60, y0, x0 + 60, y1, False); L(x0 + 95, y0, x0 + 95, y1, False); L(x0, y0 + 10, x0 + 60, y0 + 10, False)
        T(title, x0 + 2, y0 + 15, 3.0); T(mat, x0 + 2, y0 + 5, 2.5)
        T("Scale " + scale_txt, x0 + 62, y0 + 10, 2.5); T(number or "001", x0 + 97, y0 + 10, 3.0)
    return prims, inner, tb


def _projection_symbol(prims: list, cx: float, cy: float, projection: str) -> None:
    """Знак метода проецирования: усечённый конус и его вид с торца (ISO 5456-2)."""
    side = -1.0 if projection == "first" else 1.0
    a = cx + side * 5.0                                          # где стоит вид с торца
    add = lambda **kw: prims.append({"layer": "frame", "owner": "frame", "thick": False, **kw})
    add(type="circle", c=[a, cy], r=3.0); add(type="circle", c=[a, cy], r=1.8)
    k0, k1 = cx - side * 1.0, cx - side * 9.0
    for p1, p2 in (([k0, cy - 3.0], [k0, cy + 3.0]), ([k1, cy - 1.8], [k1, cy + 1.8]),
                   ([k0, cy - 3.0], [k1, cy - 1.8]), ([k0, cy + 3.0], [k1, cy + 1.8])):
        add(type="line", p1=p1, p2=p2)
