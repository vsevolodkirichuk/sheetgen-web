# -*- coding: utf-8 -*-
"""
Обозначения, которых нет в геометрии детали и которые на реальных листах есть: шероховатость, базы, рамки
допусков формы и расположения, блок примечаний, таблица изменений, общая шероховатость в углу листа.
Значения случайные, но записаны в эталон ровно так, как нарисованы. Примитив «symbol» = штрихи + заливки + рамка.
"""
from __future__ import annotations

import math
import random

from ..draw.text import text_width
from .compose import _overlap, _text

RA_MM = ["0,8", "1,6", "3,2", "3,2", "6,3", "6,3", "12,5"]
RA_INCH = ["32", "63", "63", "125", "125", "250"]
GDT = ["perpendicularity", "parallelism", "position", "flatness", "concentricity", "circularity"]

# Примечание = (текст, допустимые классы материала, группа). Пустой набор классов — годится любому материалу.
# Группа «tol» — общий допуск: их не бывает двух на листе. Класс материала приходит из основной надписи
# (sheet/titleblock.py: MATERIALS), поэтому закалку не назначают пластику, а анодирование — стали.
HARD = {"steel_hard"}
ANOD = {"alu"}
METAL = {"steel_hard", "steel_mild", "steel_stainless", "alu", "bronze", "cast_iron", "titanium"}

NOTES = {
    "ru": [("Неуказанные предельные отклонения размеров: H14, h14, ±IT14/2.", set(), "tol"),
           ("Общие допуски по ГОСТ 30893.1 — m.", set(), "tol"),
           ("Острые кромки притупить R0,3 max.", set(), ""),
           ("Покрытие: Хим. Окс. прм.", {"steel_mild", "steel_hard", "alu"}, "fin"),
           ("HRC 40…45.", HARD, "heat"),
           ("Маркировать {D} шрифтом 3-Пр3 ГОСТ 26.008-85.", set(), ""),
           ("Заусенцы не допускаются.", set(), "")],
    "en": [("GENERAL TOLERANCES ISO 2768-mK.", set(), "tol"),
           ("BREAK ALL SHARP EDGES 0.2 MAX.", set(), ""),
           ("SURFACE FINISH Ra 3.2 UNLESS OTHERWISE NOTED.", set(), ""),
           ("DEBURR ALL EDGES.", set(), ""),
           ("HEAT TREAT TO 40-45 HRC.", HARD, "heat"),
           ("ANODIZE BLACK, 10-15 µm.", ANOD, "fin"),
           ("ALL DIMENSIONS IN MILLIMETERS.", set(), ""),
           ("DO NOT SCALE DRAWING.", set(), "")],
    "asme": [("INTERPRET DIMENSIONS AND TOLERANCES PER ASME Y14.5-2009.", set(), "tol"),
             ("REMOVE ALL BURRS AND SHARP EDGES .010 MAX.", set(), ""),
             ("SURFACE FINISH 125 MICROINCHES UNLESS OTHERWISE SPECIFIED.", set(), ""),
             ("MATERIAL CERTIFICATION REQUIRED.", METAL, ""),
             ("FINISH: CLEAR ANODIZE PER MIL-A-8625, TYPE II.", ANOD, "fin"),
             ("PART TO BE FREE OF OIL AND DEBRIS.", set(), "")],
}


def pick_notes(pool, mat_class: str, rng, k: int) -> list:
    """Примечания, совместимые с материалом; из каждой взаимоисключающей группы — не больше одного.
    Если материал на листе не указан, требований к материалу (закалка, покрытие) не даётся вовсе."""
    ok = [t for t in pool if (not t[1] or mat_class in t[1]) and (mat_class or not t[2] in ("heat", "fin"))]
    rng.shuffle(ok)
    out, groups = [], set()
    for text, _, grp in ok:
        if grp and grp in groups:
            continue
        if grp:
            groups.add(grp)
        out.append(text)
        if len(out) >= k:
            break
    # Общий допуск на лист обязателен: без него размеры без отклонений не имеют допуска вовсе (проверка глазами
    # отметила листы без него). Если жребий его не выбрал — он встаёт первой строкой.
    if "tol" not in groups:
        tol = next((t for t in ok if t[2] == "tol"), None)
        if tol is not None:
            out.insert(0, tol[0])
    return out


def _sym(b, owner, kind, strokes, fills, boxes, view_id=None) -> None:
    xs = [q[0] for s in strokes + fills for q in s]
    ys = [q[1] for s in strokes + fills for q in s]
    bbox = [min(xs), min(ys), max(xs), max(ys)]
    b.prims.append({"type": "symbol", "layer": "thin", "owner": owner, "kind": kind, "strokes": strokes, "fills": fills, "bbox": bbox})
    boxes.append(tuple(bbox))


def _rot(pts, ang_deg, origin):
    c, s = math.cos(math.radians(ang_deg)), math.sin(math.radians(ang_deg))
    return [[origin[0] + x * c - y * s, origin[1] + x * s + y * c] for x, y in pts]


def roughness_strokes(h: float, machined: bool = True) -> list:
    """Знак шероховатости остриём в (0, 0), раскрыт вверх (ISO 1302, ГОСТ 2.309, ASME Y14.36)."""
    t = math.tan(math.radians(60))
    h1, h2 = 1.4 * h, 3.0 * h
    out = [[[-h1 / t, h1], [0.0, 0.0], [h2 / t, h2]]]
    if machined:
        out.append([[-h1 / t, h1], [h1 / t, h1]])
    return out


def gdt_strokes(kind: str, c, s: float) -> list:
    """Знак вида допуска в клетке со стороной s и центром c."""
    x, y, r = c[0], c[1], 0.3 * s
    circle = lambda rad: [[x + rad * math.cos(a), y + rad * math.sin(a)] for a in (i * math.pi / 12 for i in range(25))]
    if kind == "perpendicularity":
        return [[[x, y - r], [x, y + r]], [[x - r, y - r], [x + r, y - r]]]
    if kind == "parallelism":
        return [[[x - r, y - r], [x - 0.2 * r, y + r]], [[x + 0.2 * r, y - r], [x + r, y + r]]]
    if kind == "position":
        return [circle(0.75 * r), [[x - 1.2 * r, y], [x + 1.2 * r, y]], [[x, y - 1.2 * r], [x, y + 1.2 * r]]]
    if kind == "flatness":
        return [[[x - r, y - 0.6 * r], [x + 0.5 * r, y - 0.6 * r], [x + r, y + 0.6 * r], [x - 0.5 * r, y + 0.6 * r], [x - r, y - 0.6 * r]]]
    if kind == "concentricity":
        return [circle(r), circle(0.5 * r)]
    if kind == "runout":                                         # радиальное биение (ГОСТ 2.308, ISO 1101): косая стрелка
        return [[[x - r, y - r], [x + r, y + r]],
                [[x + r, y + r], [x + 0.25 * r, y + r]], [[x + r, y + r], [x + r, y + 0.25 * r]]]
    return [circle(r)]


def view_symbols(b, style, fp, seed: int, boxes: list, datum_pool: list) -> None:
    """Шероховатость, база и рамка допуска на наружных гранях вида. Случайный выбор привязан к (seed, вид):
    при переборе масштаба лист не «пляшет»."""
    rng = random.Random(f"{seed}:{b.view.id}:sym")
    if b.view.kind in ("iso", "detail"):
        return
    ex = style.extra
    S, h = b.scale, style.text_h
    x0, y0, x1, y1 = b.geom_bbox
    tops = [p for p in b.prims if p["type"] == "line" and p["layer"] == "visible" and abs(p["p1"][1] - p["p2"][1]) < 1e-6
            and abs(p["p1"][1] - y1) < 1e-3 and abs(p["p1"][0] - p["p2"][0]) > 12.0]
    rights = [p for p in b.prims if p["type"] == "line" and p["layer"] == "visible" and abs(p["p1"][0] - p["p2"][0]) < 1e-6
              and abs(p["p1"][0] - x1) < 1e-3 and abs(p["p1"][1] - p["p2"][1]) > 12.0]
    name = b.view.id[2:].lower()
    n_an = [0]

    def owner(kind):
        n_an[0] += 1
        return f"{name}.an{n_an[0]}"

    def free_spot(line, size_along, size_out, vertical):
        lo, hi = sorted((line["p1"][1], line["p2"][1]) if vertical else (line["p1"][0], line["p2"][0]))
        for _ in range(8):
            t = rng.uniform(lo + size_along, hi - size_along) if hi - lo > 2 * size_along else None
            if t is None:
                return None
            box = (x1, t - size_along, x1 + size_out, t + size_along) if vertical else (t - size_along, y1, t + size_along, y1 + size_out)
            if not any(_overlap(box, o) for o in boxes):
                return t
        return None

    # --- шероховатость на верхней или правой грани
    if rng.random() < ex.get("p_rough", 0.35):
        for line, vertical in ([(rng.choice(tops), False)] if tops else []) + ([(rng.choice(rights), True)] if rights and rng.random() < 0.4 else []):
            val = rng.choice(RA_INCH if style.units == "inch" else RA_MM).replace(",", style.decimal)
            label = val if style.standard == "ASME" else f"Ra {val}"
            tw = text_width(label, fp, h * 0.8)
            t = free_spot(line, 2.0 * h, 3.4 * h + (h if style.standard == "ASME" else 0), vertical)
            if t is None:
                continue
            tip = [x1, t] if vertical else [t, y1]
            ang = -90.0 if vertical else 0.0
            strokes = roughness_strokes(h)
            top = strokes[0][2]
            if style.standard != "ASME":
                strokes.append([top, [top[0] + tw + 1.5, top[1]]])                 # полка с параметром шероховатости
                tc = [top[0] + 0.75 + tw * 0.5, top[1] + 0.6 + h * 0.4]
            else:
                tc = [-0.9 * h, 1.4 * h + 0.6 + h * 0.4]
            o = owner("roughness")
            _sym(b, o, "roughness", [_rot([[q[0], q[1]] for q in s], ang, [0, 0]) for s in strokes], [], boxes)
            b.prims[-1]["strokes"] = [[[q[0] + tip[0], q[1] + tip[1]] for q in s] for s in b.prims[-1]["strokes"]]
            bb = b.prims[-1]["bbox"]
            b.prims[-1]["bbox"] = [bb[0] + tip[0], bb[1] + tip[1], bb[2] + tip[0], bb[3] + tip[1]]
            boxes[-1] = tuple(b.prims[-1]["bbox"])
            c = _rot([tc], ang, [0, 0])[0]
            _text(b, o, label, [c[0] + tip[0], c[1] + tip[1]], 90.0 if vertical else 0.0, h * 0.8, tw, boxes, role="roughness")

    # --- база на верхней грани и рамка допуска на правой (или наоборот)
    if rng.random() < ex.get("p_gdt", 0.15) and tops:
        letter = datum_pool.pop(0) if datum_pool else None
        line = rng.choice(tops)
        s = 2.0 * h
        t = free_spot(line, s, 2.4 * s, False)
        if letter and t is not None:
            o = owner("datum")
            tri = [[t - 0.35 * s, y1 + 0.6 * s * 0.0], [t + 0.35 * s, y1], [t, y1 + 0.55 * s]]
            tri[0][1] = y1
            stem = [[t, y1 + 0.55 * s], [t, y1 + 1.2 * s]]
            box = [[t - 0.5 * s, y1 + 1.2 * s], [t + 0.5 * s, y1 + 1.2 * s], [t + 0.5 * s, y1 + 2.2 * s], [t - 0.5 * s, y1 + 2.2 * s], [t - 0.5 * s, y1 + 1.2 * s]]
            _sym(b, o, "datum", [stem, box], [tri], boxes)
            _text(b, o, letter, [t, y1 + 1.7 * s], 0.0, h, text_width(letter, fp, h), boxes, role="datum")
            if rights:                                           # рамка: вид допуска | значение | база
                kind = rng.choice(GDT[:4])
                val = rng.choice(["0,02", "0,05", "0,05", "0,1", "0,2"]).replace(",", style.decimal)
                if style.units == "inch":
                    val = rng.choice([".001", ".002", ".005", ".010"])
                val = ("⌀" + val) if kind == "position" else val
                w_val = text_width(val, fp, h) + 2.0
                line = rng.choice(rights)
                t2 = free_spot(line, s, 12.0 + 2 * s + w_val, True)
                if t2 is not None:
                    o2 = owner("gdt")
                    fx = x1 + 10.0
                    cells = [fx, fx + s, fx + s + w_val, fx + 2 * s + w_val]
                    frame = [[[cells[0], t2 - s / 2], [cells[-1], t2 - s / 2], [cells[-1], t2 + s / 2], [cells[0], t2 + s / 2], [cells[0], t2 - s / 2]]]
                    frame += [[[cx, t2 - s / 2], [cx, t2 + s / 2]] for cx in cells[1:-1]]
                    frame += gdt_strokes(kind, [fx + s / 2, t2], s)
                    frame.append([[x1 + 1.0, t2], [fx, t2]])
                    _sym(b, o2, "gdt", frame, [], boxes)
                    b.prims[-1]["gdt"] = {"characteristic": kind, "tolerance": val, "datums": [letter]}
                    b.prims.append({"type": "arrow", "layer": "leader", "owner": o2, "tip": [x1, t2], "dir": [-1.0, 0.0],
                                    "len": style.arrow_len, "w": style.arrow_w, "style": "filled"})
                    _text(b, o2, val, [0.5 * (cells[1] + cells[2]), t2], 0.0, h, w_val - 2.0, boxes, role="gdt")
                    _text(b, o2, letter, [0.5 * (cells[2] + cells[3]), t2], 0.0, h, text_width(letter, fp, h), boxes, role="gdt")


# ==================================================================== блоки листа

def notes_block(style, plan, fp, rng: random.Random) -> tuple[list, float, float]:
    """Примечания / технические требования. Общий радиус скруглений из планировщика попадает сюда первой строкой."""
    h = style.text_h * 0.9
    pool = NOTES["ru" if style.lang == "ru" else "asme" if style.standard == "ASME" else "en"]
    lines = pick_notes(pool, plan.stats.get("material_class", ""), rng, rng.randint(2, 4))
    lines = [t.replace("{D}", plan.stats.get("designation", "")) for t in lines]   # «маркировать» — с обозначением
    r = plan.stats.get("note_radius")
    if r is not None:
        v = f"{r / (25.4 if style.units == 'inch' else 1.0):.{style.decimals}f}".rstrip("0").rstrip(".").replace(".", style.decimal)
        lines.insert(0, f"Неуказанные радиусы R{v}." if style.lang == "ru" else f"ALL UNSPECIFIED RADII R{v}.")
    ch = plan.stats.get("note_chamfer")
    if ch is not None:
        c = f"{ch[0] / (25.4 if style.units == 'inch' else 1.0):.{max(style.decimals, 2)}f}".rstrip("0").rstrip(".").replace(".", style.decimal)
        a = f"{ch[1]:g}".replace(".", style.decimal)
        lines.insert(0, f"Неуказанные фаски {c}×{a}°." if style.lang == "ru" else f"ALL UNSPECIFIED CHAMFERS {c}X{a}°.")
    # справочные размеры «(86*)» требуют строки в технических требованиях (ГОСТ 2.307 п. 1.10)
    has_ref = any(getattr(d, "reference", False) for d in plan.dims)
    if has_ref and style.lang == "ru":
        lines.append("* Размеры для справок.")
    # блок технических требований есть всегда: в нём общий допуск, без которого лист неполон
    head = None if style.lang == "ru" else "NOTES:"
    rows = ([head] if head else []) + [f"{i + 1}. {t}" for i, t in enumerate(lines)]
    width = max(text_width(t, fp, h) for t in rows)
    step = h * 1.9
    prims = []
    for i, t in enumerate(rows):
        w = text_width(t, fp, h)
        y = -(i + 0.5) * step
        prims.append({"type": "text", "layer": "text", "owner": "notes", "raw": t, "c": [w * 0.5, y], "angle": 0.0, "h": h, "w": w,
                      "bbox": [0.0, y - h * 0.5, w, y + h * 0.5], "role": "note"})
    return prims, width, len(rows) * step


def revision_table(style, fp, rng: random.Random) -> tuple[list, float, float]:
    if rng.random() > style.extra.get("p_rev", 0.4 if style.standard == "ASME" else 0.12):
        return [], 0.0, 0.0
    cols = [("REV", 12.0), ("DESCRIPTION", 62.0), ("DATE", 24.0), ("APPROVED", 26.0)] if style.lang != "ru" else \
           [("Изм.", 12.0), ("Описание", 62.0), ("Дата", 24.0), ("Утв.", 26.0)]
    n = rng.randint(1, 3)
    rh, h = 6.0, 2.2
    W, H = sum(c[1] for c in cols), rh * (n + 1)
    prims = []
    L = lambda a, c: prims.append({"type": "line", "layer": "frame", "owner": "revisions", "p1": a, "p2": c, "thick": False})
    for i in range(n + 2):
        L([0.0, -i * rh], [W, -i * rh])
    x = 0.0
    for name, w in cols + [("", 0.0)]:
        L([x, 0.0], [x, -H])
        x += w
    rows = [[c[0] for c in cols]] + [[chr(65 + i), rng.choice(["INITIAL RELEASE", "UPDATED DIMENSIONS", "ADDED TOLERANCES", "MATERIAL CHANGED"])
                                      if style.lang != "ru" else rng.choice(["Введено", "Изменены размеры", "Зам. материал"]),
                                      f"{rng.randint(1, 28):02d}.{rng.randint(1, 12):02d}.{rng.randint(2019, 2025)}", rng.choice(["JS", "MK", "AP", "DR"])]
                                     for i in range(n)]
    for i, row in enumerate(rows):
        x = 0.0
        for (name, w), t in zip(cols, row):
            tw = text_width(t, fp, h)
            c = [x + 1.0 + tw * 0.5, -(i + 0.5) * rh]
            prims.append({"type": "text", "layer": "text", "owner": "revisions", "raw": t, "c": c, "angle": 0.0, "h": h, "w": tw,
                          "bbox": [c[0] - tw * 0.5, c[1] - h * 0.5, c[0] + tw * 0.5, c[1] + h * 0.5], "role": "revision"})
            x += w
    return prims, W, H


def general_roughness(style, fp, rng: random.Random) -> tuple[list, float, float]:
    """Общая шероховатость: у ГОСТ в правом верхнем углу «√ Ra 6,3 (√)», у ISO рядом с основной надписью."""
    if style.standard == "ASME" or rng.random() > style.extra.get("p_gen_rough", 0.45 if style.lang == "ru" else 0.2):
        return [], 0.0, 0.0
    h = style.text_h
    val = rng.choice(["3,2", "6,3", "6,3", "12,5"]).replace(",", style.decimal)
    label = f"Ra {val}"
    tw = text_width(label, fp, h)
    strokes = roughness_strokes(h)
    top = strokes[0][2]
    strokes.append([top, [top[0] + tw + 1.5, top[1]]])
    ox = top[0] + tw + 6.0
    strokes += [[[q[0] + ox + 2.5, q[1]] for q in s] for s in roughness_strokes(h * 0.8, machined=False)]
    par = lambda x0, flip: [[x0 + flip * 1.2 * math.cos(a) - flip * 1.2, 1.5 * h + 2.0 * h * math.sin(a)] for a in (i * math.pi / 10 - math.pi / 2 for i in range(11))]
    strokes += [par(ox, -1.0), par(ox + 7.0, 1.0)]
    xs = [q[0] for s in strokes for q in s]
    ys = [q[1] for s in strokes for q in s]
    prims = [{"type": "symbol", "layer": "thin", "owner": "general_roughness", "kind": "roughness", "strokes": strokes, "fills": [],
              "bbox": [min(xs), min(ys), max(xs), max(ys)]},
             {"type": "text", "layer": "text", "owner": "general_roughness", "raw": label, "c": [top[0] + 0.75 + tw * 0.5, top[1] + 0.6 + h * 0.5],
              "angle": 0.0, "h": h, "w": tw, "bbox": [top[0] + 0.75, top[1] + 0.6, top[0] + 0.75 + tw, top[1] + 0.6 + h], "role": "roughness"}]
    top_y, left_x = max(ys) + h, min(xs)                          # привести к общему правилу блоков листа: левый верх в (0, 0), вниз
    for q in prims:
        if q["type"] == "symbol":
            q["strokes"] = [[[a - left_x, c - top_y] for a, c in st] for st in q["strokes"]]
            q["bbox"] = [q["bbox"][0] - left_x, q["bbox"][1] - top_y, q["bbox"][2] - left_x, q["bbox"][3] - top_y]
        else:
            q["c"] = [q["c"][0] - left_x, q["c"][1] - top_y]
            q["bbox"] = [q["bbox"][0] - left_x, q["bbox"][1] - top_y, q["bbox"][2] - left_x, q["bbox"][3] - top_y]
    return prims, max(xs) - min(xs), top_y - min(ys)
