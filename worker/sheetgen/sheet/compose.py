# -*- coding: utf-8 -*-
"""
Вид в масштабе + его аннотации → примитивы на бумаге (мм, y вверх, начало — проекция начала координат детали).
Каждый примитив несёт слой и владельца (owner): id сущности вида, id размера или id вида. Картинка и все
эталоны выгружаются из одного и того же списка, поэтому разойтись не могут.

Слои — как в 01_vector тимлида: visible hidden center dim ext leader thin hatch cutplane break frame.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..draw.text import text_width
from ..geom.hlr import arc_points
from ..plan.dims import Dim


@dataclass
class Block:
    view: object                          # ViewGeom
    scale: float
    prims: list[dict] = field(default_factory=list)
    geom_bbox: tuple = (0, 0, 0, 0)
    full_bbox: tuple = (0, 0, 0, 0)
    origin: list = field(default_factory=lambda: [0.0, 0.0])    # куда на листе попадает начало координат вида
    sc: object = None                     # координаты вида → бумага (с учётом разрыва)
    text_boxes: list = field(default_factory=list)   # рамки надписей: выноски не должны их пересекать
    boxes: list = field(default_factory=list)        # занятые области вида: знаки расставляются после размеров
    callouts: list = field(default_factory=list)     # поставленные выноски ⌀/R: к полке крепится рамка допуска
    linear_dims: list = field(default_factory=list)  # линейные размеры вида: под число ⌀ крепится рамка допуска


def fmt_value(value_mm: float, style) -> str:
    inch = style.units == "inch"
    t = f"{value_mm / 25.4 if inch else value_mm:.{style.decimals}f}"
    if "." in t and not (style.trailing_zeros or inch):
        t = t.rstrip("0").rstrip(".")
    elif "." in t and inch and not style.trailing_zeros:          # дюймы: не короче двух знаков
        while t.endswith("0") and len(t.split(".")[1]) > 2:
            t = t[:-1]
    if inch and style.drop_lead_zero and t.startswith("0."):
        t = t[1:]
    return t.replace(".", style.decimal) or "0"


def _num(v: float, style, decimals: int | None = None) -> str:
    t = f"{v:.{style.decimals if decimals is None else decimals}f}"
    if style.units == "inch":
        t = t[1:] if t.startswith("0.") else t
    elif "." in t:
        t = t.rstrip("0").rstrip(".")
    return t.replace(".", style.decimal) or "0"


def label_parts(d: Dim, style) -> tuple[str, str | None, str | None]:
    """(основная строка, верхнее отклонение, нижнее отклонение). Предельные отклонения рисуются столбиком."""
    if d.kind in ("thread", "note") or (d.kind == "linear" and d.text):
        core = d.text                                             # у шага ряда окон: «14×50=700»
    elif d.kind == "angular":
        core = f"{d.value:.1f}".rstrip("0").rstrip(".").replace(".", style.decimal) + "°"
    elif d.kind == "chamfer":
        c = fmt_value(d.value, style)
        a = f"{d.angle:g}".replace(".", style.decimal)
        core = f"{c} X {a}°" if style.standard == "ASME" else (f"C{c}" if style.extra.get("chamfer_c") and d.angle == 45.0 else f"{c}×{a}°")
    else:
        core = ("R" if d.kind == "radius" else "⌀" if d.kind == "diameter" else "") + fmt_value(d.value, style)
    up = lo = None
    if d.tol:
        k = 1.0 if style.units == "mm" else 1 / 25.4
        dec = style.decimals if style.units == "inch" else 2
        if d.tol["type"] == "fit":
            core += d.tol["code"]
        elif d.tol["type"] == "sym":
            core += "±" + _num(d.tol["v"] * k, style, dec)
        elif d.tol["type"] == "limit_pair":                       # предельные размеры парой чисел: наибольший над наименьшим
            pre = core[:len(core) - len(fmt_value(d.value, style))]
            # знаков столько, чтобы пара различалась: при одном знаке 6,95 и 6,9 обе выходили «6,9/6,9»
            dec = style.decimals
            while dec < 3 and _num(d.value + d.tol["up"], style, dec) == _num(d.value + d.tol["lo"], style, dec):
                dec += 1
            core, up, lo = pre, _num(d.value + d.tol["up"], style, dec), _num(d.value + d.tol["lo"], style, dec)
        else:
            sign = lambda v: ("+" if v > 0 else "-" if v < 0 else "") + _num(abs(v) * k, style, dec)
            up, lo = sign(d.tol["up"]), sign(d.tol["lo"])
    if d.count > 1:
        if d.kind == "radius":                                   # радиусы пересчитывают редко и только когда их мало
            core = f"{d.count}×{core}" if d.count <= 4 else core
        elif d.kind == "angular":                                 # повтор одинакового угла: «40×82,9°»
            core = f"{d.count}×{core}" if style.standard != "ASME" else f"{d.count}X {core}"
        elif d.kind == "chamfer" and style.lang == "ru":
            core = f"{core} {d.count} фаски" if d.count <= 4 else f"{core} {d.count} фасок"
        else:
            if getattr(d, "boss", False):                         # штифты, бобышки — не отверстия
                core = f"{d.count}×{core}" if style.lang == "ru" or style.standard != "ASME" else f"{d.count}X {core}"
            else:
                cnt = style.count_fmt.format(n=d.count)
                core = (core + " " + cnt.strip()) if style.count_after else (cnt + core)
    if d.depth:                                                  # глухое отверстие: глубина в той же выноске
        core += (f", глуб. {fmt_value(d.depth, style)}" if style.lang == "ru" else f" DEEP {fmt_value(d.depth, style)}")
    if d.reference:                                              # замыкающий размер цепи: в скобках, ЕСКД 2.307 и Y14.5
        core = f"({core}*)" if style.lang == "ru" else f"({core})"
    return core, up, lo


def dim_text(d: Dim, style) -> str:
    """Строка размера так, как она пишется в эталон: ⌀ для диаметра, × для количества, отклонения через дробь."""
    core, up, lo = label_parts(d, style)
    return core if up is None else f"{core} {up}/{lo}"


def label_width(d: Dim, style, fp) -> float:
    core, up, lo = label_parts(d, style)
    w = text_width(core, fp, style.text_h) if core else 0.0
    hs = style.text_h * (0.85 if d.tol and d.tol["type"] == "limit_pair" else 0.6)
    return w if up is None else w + (0.8 if core else 0.0) + max(text_width(up, fp, hs), text_width(lo, fp, hs))


def _label(b: "Block", d: Dim, style, fp, center, angle: float, boxes: list) -> None:
    """Надпись размера; предельные отклонения — две мелкие строки столбиком справа от числа."""
    core, up, lo = label_parts(d, style)
    h = style.text_h
    w_core = text_width(core, fp, h)
    if up is None:
        _text(b, d.id, core, center, angle, h, w_core, boxes, role="dim")
        return
    pair = bool(d.tol) and d.tol["type"] == "limit_pair"
    hs = h * (0.85 if pair else 0.6)
    w_tol = max(text_width(up, fp, hs), text_width(lo, fp, hs))
    total = w_core + (0.8 if core else 0.0) + w_tol
    t = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    n = (-t[1], t[0])
    at = lambda along, across: [center[0] + t[0] * along + n[0] * across, center[1] + t[1] * along + n[1] * across]
    if core:
        _text(b, d.id, core, at(-total * 0.5 + w_core * 0.5, 0.0), angle, h, w_core, boxes, role="dim")
    off = hs * 0.62 if pair else h * 0.42
    lift = (off + (hs - h) * 0.5) if (pair and not style.text_inline) else 0.0   # пара целиком над линией: нижнее число на месте обычного
    _text(b, d.id, up, at(total * 0.5 - w_tol * 0.5, off + lift), angle, hs, text_width(up, fp, hs), boxes, role="tol_upper")
    _text(b, d.id, lo, at(total * 0.5 - w_tol * 0.5, -off + lift), angle, hs, text_width(lo, fp, hs), boxes, role="tol_lower")


def compose_view(view, dims: list[Dim], style, scale: float, fp, cut=None, extra_marks=(), seed: int = 0,
                 datum_pool: list | None = None, sem: dict | None = None) -> Block:
    b = Block(view=view, scale=scale)
    S = scale
    brk = view.meta.get("break")
    if brk:                                                      # вид с разрывом: интервал (a, b) вырезан, правая часть придвинута
        a_, b_, gap = brk
        shift = (b_ - a_) - gap
        mu = lambda u: u if u <= a_ else (u - shift if u >= b_ else a_ + (u - a_) * gap / (b_ - a_))
    else:
        mu = lambda u: u
    sc = lambda q: [mu(q[0]) * S, q[1] * S]
    b.sc = sc
    src_prims = _split_at_break(view.prims, brk) if brk else view.prims
    for p in src_prims:
        t, eid = p["type"], p.get("eid")
        if t == "hatch_region":
            loops = [[sc(q) for q in lp] for lp in p["loops"]]
            b.prims.append({"type": "hatch", "layer": "hatch", "owner": eid, "loops": loops, "angle": style.hatch_angle,
                            "lines": hatch_lines(loops, style.hatch_step, style.hatch_angle)})
            continue
        layer = "hidden" if p["style"] == "hidden" else ("thin" if p.get("edge") == "smooth" else "visible")
        q = {"type": t, "layer": layer, "owner": eid}
        if t == "line":
            q.update(p1=sc(p["p0"]), p2=sc(p["p1"]))
        elif t == "circle":
            q.update(c=sc(p["c"]), r=p["r"] * S)
        elif t == "arc":
            q.update(c=sc(p["c"]), r=p["r"] * S, a0=p["a0"], a1=p["a1"])
        else:
            q.update(pts=[sc(w) for w in p["pts"]])
        b.prims.append(q)
    x0, y0, x1, y1 = mu(view.bbox[0]) * S, view.bbox[1] * S, mu(view.bbox[2]) * S, view.bbox[3] * S
    b.geom_bbox = (x0, y0, x1, y1)
    if brk:
        _break_lines(b, view, brk, sc, style)
    if view.kind == "detail":                                    # рамка выносного элемента
        b.prims.append({"type": "circle", "layer": "thin", "owner": view.id, "c": sc(view.meta["center"]), "r": view.meta["radius"] * S})
    for dm in view.meta.get("details", ()):                      # на родителе: область-круг и буква
        cc, rr = sc(dm["c"]), dm["r"] * S
        b.prims.append({"type": "circle", "layer": "thin", "owner": dm["eid"], "c": cc, "r": rr})
        hh = style.text_h * style.label_scale
        b.prims.append({"type": "text", "layer": "text", "owner": dm["eid"], "raw": dm["label"], "angle": 0.0, "h": hh,
                        "w": text_width(dm["label"], fp, hh), "role": "detail_letter",
                        "c": [cc[0] + rr * 0.75 + hh, cc[1] + rr * 0.75 + hh * 0.6],
                        "bbox": [cc[0] + rr * 0.75 + hh * 0.5, cc[1] + rr * 0.75, cc[0] + rr * 0.75 + hh * 1.5, cc[1] + rr * 0.75 + hh * 1.2]})

    over = style.center_over
    for i, m in enumerate(view.marks):
        owner = f"{view.id[2:].lower()}.c{i + 1}"
        if m["kind"] == "cross":
            (cx, cy), arm = sc(m["c"]), m["r"] * S + over
            # Крест ставится по оси отверстия. Если само отверстие в этом виде не нарисовано (штриховые линии
            # выключены профилем, элемент срезан разрезом), крест повисает в пустоте и обозначает ничто.
            if not any(q["type"] in ("circle", "arc") and math.dist(q["c"], (cx, cy)) < 1.0 for q in b.prims
                       if q["type"] in ("circle", "arc")):
                continue
            b.prims.append({"type": "line", "layer": "center", "owner": owner, "p1": [cx - arm, cy], "p2": [cx + arm, cy]})
            b.prims.append({"type": "line", "layer": "center", "owner": owner, "p1": [cx, cy - arm], "p2": [cx, cy + arm]})
        else:
            if brk and min(m["p0"][0], m["p1"][0]) < brk[0] and max(m["p0"][0], m["p1"][0]) > brk[1] and abs(m["p0"][1] - m["p1"][1]) < 1e-4 * (abs(m["p0"][0] - m["p1"][0]) + 1e-9):
                lo_, hi_ = sorted((m["p0"][0], m["p1"][0]))
                yy = m["p0"][1]
                b.prims.append({"type": "line", "layer": "center", "owner": owner, "p1": [sc([lo_, yy])[0] - over, yy * S], "p2": sc([brk[0], yy])})
                b.prims.append({"type": "line", "layer": "center", "owner": owner, "p1": sc([brk[1], yy]), "p2": [sc([hi_, yy])[0] + over, yy * S]})
                continue
            a, c = sc(m["p0"]), sc(m["p1"])
            ln = math.dist(a, c) or 1.0
            ux, uy = (c[0] - a[0]) / ln, (c[1] - a[1]) / ln
            b.prims.append({"type": "line", "layer": "center", "owner": owner,
                            "p1": [a[0] - ux * over, a[1] - uy * over], "p2": [c[0] + ux * over, c[1] + uy * over]})

    for m in extra_marks:
        if m["kind"] == "pcd" and m["r"] > 0.75 * max(view.bbox[2] - view.bbox[0], view.bbox[3] - view.bbox[1]):
            continue                                             # «окружность центров» больше вида — ложная, не рисуется
        if m["kind"] == "pcd":                                   # окружность центров отверстий
            b.prims.append({"type": "circle", "layer": "center", "owner": m["eid"], "c": sc(m["c"]), "r": m["r"] * S})
        elif m["kind"] == "thread_ext":                          # резьба вдоль оси: тонкая линия по впадинам
            # ГОСТ 2.311: тонкую линию проводят не ближе 0,8 мм от основной — на мелком масштабе она иначе тонет в ней
            gap = m.get("gap", 0.0) * S
            sh = [(0.8 - gap) * w for w in m["off"]] if m.get("off") and gap < 0.8 else [0.0, 0.0]
            mv = lambda q: [q[0] + sh[0], q[1] + sh[1]]
            lo_, hi_ = sorted((m["p0"][0], m["p1"][0]))
            if brk and lo_ < brk[0] and hi_ > brk[1] and abs(m["p0"][1] - m["p1"][1]) < 1e-6:
                yy = m["p0"][1]                                  # вид с разрывом: линия рвётся вместе с видом
                b.prims.append({"type": "line", "layer": "thin", "owner": m["eid"], "p1": mv(sc([lo_, yy])), "p2": mv(sc([brk[0], yy]))})
                b.prims.append({"type": "line", "layer": "thin", "owner": m["eid"], "p1": mv(sc([brk[1], yy])), "p2": mv(sc([hi_, yy]))})
            else:
                b.prims.append({"type": "line", "layer": "thin", "owner": m["eid"], "p1": mv(sc(m["p0"])), "p2": mv(sc(m["p1"]))})
        elif m["kind"] == "thread":                              # условное изображение резьбы: тонкая дуга на 3/4 окружности
            r = m["r"] * S
            if m.get("crest") is not None and abs(m["r"] - m["crest"]) * S < 0.8:
                r = m["crest"] * S + (0.8 if m["r"] > m["crest"] else -0.8)
            b.prims.append({"type": "arc", "layer": "thin", "owner": m["eid"], "c": sc(m["c"]), "r": r, "a0": 285.0, "a1": 195.0})

    boxes: list[tuple] = []                                     # занятые надписями рамки, чтобы выноски не налезали
    pad = {"below": 0.0, "above": 0.0, "left": 0.0, "right": 0.0}
    if cut is not None:                                         # след секущей плоскости: размеры встают уже за ним
        n0 = len(b.prims)
        cut_trace(b, cut, style, fp, boxes)
        ex = _bbox_of(b.prims[n0:], b.geom_bbox)
        pad = {"below": y0 - ex[1], "above": ex[3] - y1, "left": x0 - ex[0], "right": ex[2] - x1}
    b.linear_dims = [d for d in dims if not d.callout and d.kind != "angular"]
    _place_linear(b, b.linear_dims, style, fp, boxes, pad)
    _place_angular(b, [d for d in dims if d.kind == "angular"], style, fp, boxes)
    _place_callouts(b, [d for d in dims if d.callout], style, fp, boxes)
    restagger(b, style)                                          # числа, перечёркнутые выносными соседей
    if sem is None:
        from .annot import view_symbols                           # импорт здесь: annot пользуется функциями отсюда
        view_symbols(b, style, fp, seed, boxes, datum_pool if datum_pool is not None else [])
    b.boxes = boxes                                              # знаки по элементам ставятся в layout, двумя проходами
    # Габарит блока считается БЕЗ знаков шероховатости, баз и рамок допусков. Иначе рамка, отнесённая на 10 мм от
    # вида, раздувает блок, перебор масштабов уходит на меньший, и деталь на листе становится вдвое мельче:
    # замеряли A1 2,5:1 → A3 1:2,5. Знаки мелкие и лежат у края вида, зазора GAP между видами им хватает.
    b.full_bbox = _bbox_of([p for p in b.prims if p.get("type") != "symbol"], b.geom_bbox)
    return b


# ------------------------------------------------------------ линейные размеры

def _place_linear(b: Block, dims: list[Dim], style, fp, boxes: list, pad: dict) -> None:
    S = b.scale
    x0, y0, x1, y1 = b.geom_bbox
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    sides: dict[str, list] = {"below": [], "above": [], "left": [], "right": []}
    for d in dims:
        if d.dir == "h":
            ya = sum(q[1] for q in d.alt1 + d.alt2) / max(1, len(d.alt1 + d.alt2)) * S
            sides["below" if ya <= cy else "above"].append(d)
        else:
            xa = sum(q[0] for q in d.alt1 + d.alt2) / max(1, len(d.alt1 + d.alt2)) * S
            sides["left" if xa <= cx else "right"].append(d)
    # Размер элемента глубоко внутри вида (ступица колеса, карман в середине плиты) сначала пробуется поставить
    # рядом с элементом: иначе выносные тянутся через весь вид, пересекая всё на пути (так было на колесе p04335).
    for side, group in sides.items():
        keep = []
        for d in group:
            if not _place_inner(b, d, style, fp, boxes, side):
                keep.append(d)
        sides[side] = keep
    # Перегруженную сторону разгрузить на противоположную — но только теми размерами, выносные которых туда не
    # пересекают контур и штриховку. Раньше уходили последние по списку: у разреза p05201 ⌀3,7 и ⌀1,7 фасок правого торца
    # переехали влево, и выносные прошли через весь разрез по штриховке — «размеры внутри детали».
    idx = _vis_index(b)

    def reach(d, side):
        """Насколько далеко выносным идти до края вида на этой стороне; None — выносная пересекла бы контур
        детали или прошла по штриховке сечения."""
        j = 1 if side in ("below", "above") else 0
        edge = {"below": y0, "above": y1, "left": x0, "right": x1}[side]
        worst = 0.0
        for alts in (d.alt1 or [d.p1], d.alt2 or [d.p2]):
            q = b.sc(min(alts, key=lambda q: abs(q[j] * S - edge)))
            e = list(q)
            e[j] = edge
            step = 0.6 if edge > q[j] else -0.6                  # от самой точки: своя кромка не в счёт
            a0 = list(q)
            a0[j] = q[j] + step
            if abs(edge - q[j]) > 1.2:
                if idx.seg_count(a0, e) > 0:
                    return None
                lo, hi = sorted((a0[j], e[j]))
                strip = (lo, q[1 - j] - 0.3, hi, q[1 - j] + 0.3) if j == 0 else (q[1 - j] - 0.3, lo, q[1 - j] + 0.3, hi)
                if _on_hatch(b, strip):
                    return None
            worst = max(worst, abs(edge - q[j]))
        return worst

    for a, c in (("below", "above"), ("left", "right")):
        for src, dst in ((a, c), (c, a)):
            movable = [(reach(d, dst), d) for d in sides[src]]
            movable = [d for r_, d in sorted((t for t in movable if t[0] is not None), key=lambda t: t[0])]
            while len(sides[src]) > style.max_dims_per_side and len(sides[dst]) < len(sides[src]) - 1 and movable:
                d = movable.pop(0)
                sides[src].remove(d)
                sides[dst].append(d)

    for side, group in sides.items():
        horiz = side in ("below", "above")
        k = 0 if horiz else 1                                   # координата, вдоль которой идёт размерная линия
        span = lambda d: sorted((b.sc(d.p1)[k], b.sc(d.p2)[k]))

        def occupied(d):                                        # интервал вдоль размерной линии вместе с текстом и стрелками
            lo, hi = span(d)
            along = style.text_h if (not horiz and style.text_orient == "horizontal") else label_width(d, style, fp)
            if hi - lo >= along + 2 * style.arrow_len + 2.0:
                return lo, hi
            return lo - 2.2 * style.arrow_len, hi + 2.2 * style.arrow_len + along + 2.0

        rows: list[list] = []
        for d in sorted(group, key=lambda d: span(d)[1] - span(d)[0]):
            lo, hi = occupied(d)
            for row in rows:
                if all(hi <= a - 0.5 or lo >= c + 0.5 for a, c in row["spans"]):
                    break
            else:
                row = {"spans": [], "dims": []}
                rows.append(row)
            row["spans"].append((lo, hi))
            row["dims"].append(d)
        wide = (not horiz) and style.text_orient == "horizontal"  # горизонтальный текст на вертикальной линии: ряд шире
        off = pad[side] + style.dim_first
        for r, row in enumerate(rows):
            tw_row = max(label_width(d, style, fp) for d in row["dims"]) if wide else 0.0
            if r:
                off += max(style.dim_step, 0.5 * (tw_row + prev_tw) + 2.0) if wide else style.dim_step
            elif wide:
                off += 0.5 * tw_row
            prev_tw = tw_row
            pos = {"below": y0 - off, "above": y1 + off, "left": x0 - off, "right": x1 + off}[side]
            for d in row["dims"]:
                _draw_linear(b, d, style, fp, horiz, pos, boxes)


def _on_hatch(b: Block, box: tuple) -> bool:
    """Прямоугольник заходит на штриховку разреза. Размер внутри вида ставится только на свободном поле: поверх
    сечения он читается как размер «внутри детали» (разрез p05201, «10,2» между отверстиями)."""
    poly = b.__dict__.get("_hatch_poly", False)
    if poly is False:
        poly = None
        try:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            ps = []
            for p in b.prims:
                if p["type"] == "hatch" and p.get("loops"):
                    q = Polygon(p["loops"][0], p["loops"][1:]).buffer(0)
                    if not q.is_empty:
                        ps.append(q)
            poly = unary_union(ps) if ps else None
        except Exception:
            poly = None
        b.__dict__["_hatch_poly"] = poly
    if poly is None:
        return False
    from shapely.geometry import box as sbox
    return poly.intersection(sbox(*box)).area > 0.05 * max((box[2] - box[0]) * (box[3] - box[1]), 1e-9)


def _place_inner(b: Block, d: Dim, style, fp, boxes: list, side: str) -> bool:
    """Поставить линейный размер внутри вида, у самого элемента, если элемент далеко от края вида и рядом есть
    чистое место: размерная линия, надпись и выносные не задевают контур, чужие надписи и размерные полосы."""
    horiz = side in ("below", "above")
    k, j = (0, 1) if horiz else (1, 0)
    x0, y0, x1, y1 = b.geom_bbox
    pa, pc = b.sc(d.p1), b.sc(d.p2)
    lo_k, hi_k = sorted((pa[k], pc[k]))
    edge = {"below": y0, "above": y1, "left": x0, "right": x1}[side]
    near_j = min(pa[j], pc[j]) if side in ("below", "left") else max(pa[j], pc[j])
    extent = (y1 - y0) if horiz else (x1 - x0)
    depth = abs(near_j - edge)
    if depth < max(15.0, 0.25 * extent):
        return False                                            # элемент у края: снаружи ему и место
    h, tw = style.text_h, label_width(d, style, fp)
    along = h if (not horiz and style.text_orient == "horizontal") else tw
    if hi_k - lo_k < along + 2 * style.arrow_len + 2.0:
        return False                                            # число не помещается между стрелками — внутри тесно
    idx = _vis_index(b)
    pt = lambda u, v: [u, v] if horiz else [v, u]
    gap = getattr(style, "text_gap", 0.8)
    mid = 0.5 * (lo_k + hi_k)
    toward = -1.0 if side in ("below", "left") else 1.0         # сначала — в сторону «своего» края
    for dist in (style.dim_first * 0.7, style.dim_first, style.dim_first * 1.5, style.dim_first * 2.2):
        for sgn in (toward, -toward):
            base = max(pa[j], pc[j]) if sgn > 0 else min(pa[j], pc[j])
            pos = base + sgn * dist
            if not ((y0 if horiz else x0) + 2.0 < pos < (y1 if horiz else x1) - 2.0):
                continue
            strip = (lo_k - 1.0, pos - 1.5, hi_k + 1.0, pos + 1.5) if horiz else (pos - 1.5, lo_k - 1.0, pos + 1.5, hi_k + 1.0)
            if style.text_inline:
                tc = pt(mid, pos)
            elif horiz:
                tc = [mid, pos + gap + h * 0.5]
            elif style.text_orient == "horizontal":
                tc = [pos - gap - tw * 0.5, mid]
            else:
                tc = [pos - gap - h * 0.5, mid]
            bw, bh = (tw, h) if (horiz or style.text_orient == "horizontal") else (h, tw)
            tb = (tc[0] - bw * 0.5 - 0.8, tc[1] - bh * 0.5 - 0.8, tc[0] + bw * 0.5 + 0.8, tc[1] + bh * 0.5 + 0.8)
            if idx.box_hits(strip) or idx.box_hits(tb) or any(_overlap(tb, o) or _overlap(strip, o) for o in boxes)                     or _on_hatch(b, strip) or _on_hatch(b, tb):
                continue
            ok = True
            for q in (pa, pc):                                   # выносные от точек элемента до размерной линии
                s0 = q[j] + (1.0 if pos > q[j] else -1.0) * min(1.0, abs(pos - q[j]) * 0.3)
                a_, c_ = pt(q[k], s0), pt(q[k], pos)
                if idx.seg_count(a_, c_) > 0 or any(_seg_hits(a_, c_, o, pad=0.2) for o in boxes):
                    ok = False
                    break
            if not ok:
                continue
            _draw_linear(b, d, style, fp, horiz, pos, boxes)
            b.__dict__["inner_dims"] = b.__dict__.get("inner_dims", 0) + 1
            return True
    return False


def _draw_linear(b: Block, d: Dim, style, fp, horiz: bool, pos: float, boxes: list) -> None:
    S, k, j = b.scale, (0 if horiz else 1), (1 if horiz else 0)
    near = lambda alts, fallback: min(alts or [fallback], key=lambda q: abs(q[j] * S - pos))
    qa, qc = near(d.alt1, d.p1), near(d.alt2, d.p2)
    d.p1, d.p2 = list(qa), list(qc)                              # какие именно точки измерены — в эталон (координаты вида)
    a, c = b.sc(qa), b.sc(qc)
    if a[k] > c[k]:
        a, c = c, a
    h = style.text_h
    tw = label_width(d, style, fp)
    pt = lambda u, v: [u, v] if horiz else [v, u]                # (вдоль линии, поперёк) → (x, y)
    add = lambda **kw: b.prims.append({"owner": d.id, **kw})

    for q in (a, c):                                            # выносные
        sgn = 1.0 if pos >= q[j] else -1.0
        add(type="line", layer="ext", p1=pt(q[k], q[j] + sgn * style.ext_gap), p2=pt(q[k], pos + sgn * style.ext_over))
    length = c[k] - a[k]
    along = h if (not horiz and style.text_orient == "horizontal") else tw     # сколько текст занимает ВДОЛЬ размерной линии
    inside = length >= along + 2 * style.arrow_len + 2.0
    arrows_in = length >= 2 * style.arrow_len + 1.5
    lo, hi = (a[k], c[k]) if arrows_in else (a[k] - 2.2 * style.arrow_len, c[k] + 2.2 * style.arrow_len)
    axis_dir = [1.0, 0.0] if horiz else [0.0, 1.0]
    neg = [-axis_dir[0], -axis_dir[1]]
    add(type="arrow", layer="dim", tip=pt(a[k], pos), dir=neg if arrows_in else axis_dir, len=style.arrow_len,
        w=style.arrow_w, style=style.arrow)
    add(type="arrow", layer="dim", tip=pt(c[k], pos), dir=axis_dir if arrows_in else neg, len=style.arrow_len,
        w=style.arrow_w, style=style.arrow)

    horizontal_text = style.text_orient == "horizontal" or horiz
    angle = 0.0 if horizontal_text else 90.0
    gap = getattr(style, "text_gap", 0.8)                        # зазор числа над размерной линией — свой у листа
    mid = 0.5 * (a[k] + c[k]) if inside else hi + 1.0 + along * 0.5

    if style.text_inline:                                       # текст в разрыве размерной линии
        tc = pt(mid, pos)
        half = (tw if (horiz or not horizontal_text) else h) * 0.5 + gap
        if inside:
            add(type="line", layer="dim", p1=pt(lo, pos), p2=pt(mid - half, pos))
            add(type="line", layer="dim", p1=pt(mid + half, pos), p2=pt(hi, pos))
        else:
            add(type="line", layer="dim", p1=pt(lo, pos), p2=pt(hi, pos))

    else:                                                       # текст над линией (ISO, ГОСТ)
        add(type="line", layer="dim", p1=pt(lo, pos), p2=pt(max(hi, mid + tw * 0.5) if not inside else hi, pos))
        if horiz:
            tc = [mid, pos + gap + h * 0.5]
        elif horizontal_text:
            tc = [pos - gap - tw * 0.5, mid]
        else:
            tc = [pos - gap - h * 0.5, mid]
    _label(b, d, style, fp, tc, angle, boxes)
    strip = (lo - 1.0, pos - 1.5, hi + 1.0, pos + 1.5) if horiz else (pos - 1.5, lo - 1.0, pos + 1.5, hi + 1.0)
    boxes.append(strip)                                         # полоса размерной линии: выноски её обходят


# ------------------------------------------------------------------- выноски

AUX_LAYERS = ("ext", "dim", "center", "thin", "leader", "cutplane", "hatch")


def _aux_segments(b: "Block", owner):
    """Отрезки всех вспомогательных линий вида, кроме принадлежащих самому размеру."""
    for p in b.prims:
        if p.get("owner") == owner or p.get("layer") not in AUX_LAYERS:
            continue
        t = p.get("type")
        if t == "line":
            yield p["p1"], p["p2"]
        elif t == "polyline":
            for u, v in zip(p["pts"], p["pts"][1:]):
                yield u, v
        elif t == "hatch":
            for u, v in p["lines"]:
                yield u, v
        elif t in ("arc", "circle"):
            c, r = p["c"], p["r"]
            a0 = p.get("a0", 0.0)
            sweep = ((p.get("a1", 360.0) - a0) % 360.0) or 360.0
            n = max(12, int(sweep / 10))
            pts = [[c[0] + r * math.cos(math.radians(a0 + sweep * i / n)),
                    c[1] + r * math.sin(math.radians(a0 + sweep * i / n))] for i in range(n + 1)]
            for u, v in zip(pts, pts[1:]):
                yield u, v


def restagger(b: "Block", style) -> int:
    """Увести размерное число из-под чужих линий: сдвигом вдоль своей размерной линии, а если места нет —
    за стрелку, продлив размерную линию.

    По ГОСТ 2.307 и ISO 129 никакая линия не должна пересекать размерное число. В лесенке размеров выносные
    линии соседей идут ровно через середину размерной линии — там, где число и стоит по умолчанию, поэтому
    чистого места при расстановке ещё не видно: соседние размеры тогда не нарисованы. Отсюда отдельный проход
    по готовому виду. ГОСТ 2.307 п. 1.9 прямо разрешает при нехватке места наносить число за стрелками,
    продлевая размерную линию, — это и делается второй попыткой.

    Числа, которым свободного места не нашлось, помечаются clear=True: под ними позже (clear_text) будут
    прерваны вспомогательные линии. Это крайняя мера, а не первый ход."""
    texts = [p for p in b.prims if p["type"] == "text" and p.get("role") in ("dim", "tol_upper", "tol_lower")]
    alien_text = [(p.get("owner"), tuple(p["bbox"])) for p in b.prims if p["type"] == "text"]
    by_owner: dict = {}
    for t in texts:
        by_owner.setdefault(t.get("owner"), []).append(t)
    moved = 0
    for owner, group in by_owner.items():
        mine = [p for p in b.prims if p.get("owner") == owner and p["type"] == "line" and p.get("layer") == "dim"]
        if not mine:
            moved += _restagger_callout(b, owner, group)      # надпись на выноске: полку отодвигаем дальше
            continue
        horiz = abs(mine[0]["p1"][1] - mine[0]["p2"][1]) < 1e-6
        k = 0 if horiz else 1
        ends = [q[k] for p in mine for q in (p["p1"], p["p2"])]
        lo, hi = min(ends), max(ends)
        gboxes = [list(t["bbox"]) for t in group]            # внутри блока bbox это (x0, y0, x1, y1)
        span = max(bx[k + 2] - bx[k] for bx in gboxes)
        segs = list(_aux_segments(b, owner))
        others = [bx for own, bx in alien_text if own != owner]

        def hit(dt: float) -> bool:
            for bx in gboxes:
                q = _shifted(tuple(bx), dt, k)
                if any(_seg_hits(u, v, q, pad=0.0) for u, v in segs):
                    return True
                if _geom_hits(b, q) or any(_overlap(q, o) for o in others):
                    return True
            return False

        if not hit(0.0):
            continue
        done = False
        room = 0.5 * (hi - lo) - 0.5 * span - 1.0
        if room > 0.5:
            # Вдоль своей размерной линии — мелким шагом по всей свободной длине, от середины к краям. Шесть
            # фиксированных положений оставляли под числом чужие выносные на 30 листах из 80 (182 разрыва линий).
            step = max(0.5, 0.25 * span)
            n = int(room / step)
            shifts = sorted({round(sg * i * step, 4) for i in range(1, n + 1) for sg in (1, -1)} | {room, -room},
                            key=abs)
            for dt in shifts:
                if not hit(dt):
                    _move_label(group, dt, k)
                    done = True
                    break
        if not done:                                          # за стрелку, продлив размерную линию
            cur = 0.5 * (min(bx[k] for bx in gboxes) + max(bx[k + 2] for bx in gboxes))
            for extra, side in [(e, sd) for e in (0.0, 0.5 * span, 1.0 * span, 2.0 * span) for sd in (1, -1)]:
                edge = hi if side > 0 else lo
                dt = edge + side * (style.arrow_len + 1.0 + 0.5 * span + extra) - cur
                if hit(dt):
                    continue
                _move_label(group, dt, k)
                tip = edge + side * (style.arrow_len + 1.5 + span + extra)
                src = next((p for p in mine if abs(p["p1"][k] - edge) < 1e-6 or abs(p["p2"][k] - edge) < 1e-6), mine[0])
                end = src["p1"] if abs(src["p1"][k] - edge) < 1e-6 else src["p2"]
                far = list(end)
                far[k] = tip
                # Продолжение размерной линии — отдельный отрезок: концы самой размерной линии должны
                # остаться там, где измерено, иначе эталон и проверки читают не те точки.
                b.prims.append({"owner": owner, "type": "line", "layer": "dim", "p1": list(end), "p2": far})
                done = True
                break
        if done:
            moved += 1
        else:
            for t in group:
                t["clear"] = True                             # место не нашлось: линии под числом придётся прервать
    return moved


def _restagger_callout(b: "Block", owner, group: list) -> int:
    """Надпись на выноске: если её перечёркивают чужие линии, отодвинуть полку дальше по выноске.

    Сама выноска при этом удлиняется, стрелка остаётся на элементе. Это ровно то, что делает конструктор,
    когда полка попала в лес выносных линий: ведёт выноску дальше, а не рвёт чужие линии."""
    lead = [p for p in b.prims if p.get("owner") == owner and p.get("layer") == "leader" and p["type"] == "line"]
    if len(lead) < 2:
        for t in group:
            t["clear"] = True
        return 0
    stem, shelf = lead[0], lead[1]
    ux, uy = stem["p2"][0] - stem["p1"][0], stem["p2"][1] - stem["p1"][1]
    ln = math.hypot(ux, uy)
    if ln < 1e-6:
        for t in group:
            t["clear"] = True
        return 0
    ux, uy = ux / ln, uy / ln
    gboxes = [list(t["bbox"]) for t in group]
    segs = list(_aux_segments(b, owner))
    others = [tuple(p["bbox"]) for p in b.prims if p["type"] == "text" and p.get("owner") != owner]

    def hit(dx: float, dy: float) -> bool:
        for bx in gboxes:
            q = (bx[0] + dx, bx[1] + dy, bx[2] + dx, bx[3] + dy)
            if any(_seg_hits(u, v, q, pad=0.0) for u, v in segs):
                return True
            if _geom_hits(b, q) or any(_overlap(q, o) for o in others):
                return True
        return False

    if not hit(0.0, 0.0):
        return 0
    for step in (4.0, 8.0, 13.0, 19.0, 26.0, 34.0):
        dx, dy = ux * step, uy * step
        if hit(dx, dy):
            continue
        stem["p2"] = [stem["p2"][0] + dx, stem["p2"][1] + dy]
        shelf["p1"] = [shelf["p1"][0] + dx, shelf["p1"][1] + dy]
        shelf["p2"] = [shelf["p2"][0] + dx, shelf["p2"][1] + dy]
        for t in group:
            t["c"][0] += dx
            t["c"][1] += dy
            t["bbox"][0] += dx
            t["bbox"][1] += dy
            t["bbox"][2] += dx
            t["bbox"][3] += dy
        return 1
    for t in group:
        t["clear"] = True
    return 0


def _move_label(group: list, dt: float, k: int) -> None:
    for t in group:
        t["c"][k] += dt
        t["bbox"][k] += dt
        t["bbox"][k + 2] += dt


def _shifted(box, dt, k):
    q = list(box)
    q[k] += dt
    q[k + 2] += dt
    return tuple(q)


def _tip_radius(b: Block, d: Dim, c: list, r: float):
    """Радиус острия выноски в направлении a (градусы). Резьба в отверстии на торце — тонкая дуга на 3/4 окружности
    с разрывом в четверть; острие, попавшее в разрыв, висело между окружностями и упиралось в кольцевую грань
    (M8-6H на p01604). Если дуги в этом направлении нет, острие ставится на сплошную окружность отверстия, а если
    нет и её — направление не годится (None)."""
    if d.kind not in ("thread", "diameter") or r <= 0:
        return lambda a: r
    arc = next((p for p in b.prims if p.get("layer") == "thin" and p["type"] == "arc"
                and math.dist(p["c"], c) <= 0.02 * r + 0.05 and abs(p["r"] - r) <= 0.1 * r), None)
    if arc is None:
        return lambda a: r
    a0, span = arc["a0"] % 360.0, (arc["a1"] - arc["a0"]) % 360.0
    solid = [p["r"] for p in b.prims if p.get("layer") == "visible" and p["type"] == "circle"
             and math.dist(p["c"], c) <= 0.02 * r + 0.05 and p["r"] < r * 0.99]
    r2 = max(solid) if solid else None

    def f(a):
        t = (a - a0) % 360.0
        if 10.0 <= t <= span - 10.0:                     # на нарисованной части дуги, не у самого её конца
            return r
        return r2
    return f


def _place_callouts(b: Block, dims: list[Dim], style, fp, boxes: list) -> None:
    S = b.scale
    x0, y0, x1, y1 = b.geom_bbox
    vc = [0.5 * (x0 + x1), 0.5 * (y0 + y1)]
    for d in dims:
        c = b.sc(d.p1)
        r = d.value * S * (0.5 if d.kind in ("diameter", "thread") else 1.0)
        if d.kind == "note":                                     # надпись на выноске (число зубьев): от венца наружу
            r = 0.0
            base = 60.0 if c[1] >= vc[1] else -60.0
        elif d.kind == "chamfer":                                # выноска от середины фаски по нормали наружу
            r = 0.0
            m = next((q for q in b.view.prims if q.get("eid") == d.measures[0]["ref"]), None)
            dx, dy = (m["p1"][0] - m["p0"][0], m["p1"][1] - m["p0"][1]) if m else (1.0, -1.0)
            base = math.degrees(math.atan2(dx, -dy))
            if math.cos(math.radians(base)) * (c[0] - vc[0]) + math.sin(math.radians(base)) * (c[1] - vc[1]) < 0:
                base += 180.0
        elif d.kind == "radius" or d.on_arc:
            base = math.degrees(math.atan2(d.p2[1] - d.p1[1], d.p2[0] - d.p1[0]))
        else:
            base = math.degrees(math.atan2(c[1] - vc[1], c[0] - vc[0])) if math.dist(c, vc) > 1e-6 else 45.0
            if abs(math.sin(math.radians(base))) < 0.26:        # почти горизонтальная выноска сольётся с полкой
                base += 30.0 if math.sin(math.radians(base)) >= 0 else -30.0
        h = style.text_h
        tw = label_width(d, style, fp)
        if d.kind == "chamfer":
            angles = [base + da for da in (0.0, 20.0, -20.0, 40.0, -40.0)]
        elif d.kind == "note":                                  # надпись на выноске (число элементов): любое свободное место
            angles = [base + da for da in (0.0, 20.0, -20.0, 40.0, -40.0)] + [15.0 + 30.0 * i for i in range(12)]
        elif d.kind == "radius" or d.on_arc:                    # выноска идёт по нормали к дуге, наружу или к центру
            angles = [base + da for da in (0.0, 180.0, 12.0, -12.0, 192.0, 168.0)]
        else:
            angles = [base + da for da in (0.0, 15.0, -15.0, 30.0, -30.0)] + [15.0 + 30.0 * i for i in range(12)]
        angles = [a for a in angles if abs(math.sin(math.radians(a))) >= 0.2]
        # Место для надписи ищется перебором: направление × длина выноски. Длины — короткие (надпись рядом с
        # элементом, в том числе на свободном поле внутри вида) и до выхода за габарит вида. Раньше полка всегда
        # уводилась за габарит, и выноска от внутреннего отверстия тянулась через всю деталь: на 300 листах 22 %
        # выносок пересекали три линии контура и больше, 9 % были длиннее 0,8 диагонали вида. Цена варианта:
        # пересечение контура, пересечение чужой выноски или размерной линии, длина; надпись поверх линий или
        # чужих надписей не допускается вовсе.
        idx = _vis_index(b)
        others = [(p["p1"], p["p2"]) for p in b.prims if p.get("layer") in ("leader", "dim") and p["type"] == "line"]
        diag = math.hypot(x1 - x0, y1 - y0)
        tip_r = _tip_radius(b, d, c, r)
        cands = []
        for a in angles:
            th = math.radians(a)
            u = [math.cos(th), math.sin(th)]
            ra = tip_r(a)
            if ra is None:
                continue
            tip = [c[0] + r * math.cos(math.radians(base)), c[1] + r * math.sin(math.radians(base))] if (d.kind == "radius" or d.on_arc)                 else [c[0] + ra * u[0], c[1] + ra * u[1]]
            t_exit = _ray_exit(tip, u, (x0 - 6, y0 - 6, x1 + 6, y1 + 6))
            lens = sorted({round(L, 3) for L in [6.0, 10.0, 15.0, 22.0] + [t_exit + e for e in (0.0, 6.0, 12.0, 20.0, 30.0, 45.0)]
                           if L >= 4.0})
            for L in lens:
                q = [tip[0] + u[0] * L, tip[1] + u[1] * L]
                sx = 1.0 if u[0] >= 0 else -1.0
                if style.leader_shelf:
                    shelf_end = [q[0] + sx * (tw + 2.0), q[1]]
                    tc = [q[0] + sx * (tw * 0.5 + 1.0), q[1] + 0.8 + h * 0.5]
                else:
                    shelf_end = [q[0] + sx * 3.0, q[1]]
                    tc = [shelf_end[0] + sx * (tw * 0.5 + 1.0), q[1]]
                box = (tc[0] - tw * 0.5 - 2.0, tc[1] - h * 0.5 - 1.2, tc[0] + tw * 0.5 + 2.0, tc[1] + h * 0.5 + 1.2)
                if any(_overlap(box, o) for o in boxes) or any(_seg_hits(tip, q, o) for o in b.text_boxes)                         or idx.box_hits(box):
                    continue
                skip = min(0.25 * L, 3.0)                        # у острия выноска касается своей же кромки
                a0 = [tip[0] + u[0] * skip, tip[1] + u[1] * skip]
                cross = idx.seg_count(a0, q) + idx.seg_count(q, shelf_end)
                lcross = sum(1 for p1, p2 in others if _seg_cross(tip, q, p1, p2) or _seg_cross(q, shelf_end, p1, p2))
                inside = x0 < 0.5 * (box[0] + box[2]) < x1 and y0 < 0.5 * (box[1] + box[3]) < y1
                cost = 1000.0 * cross + 400.0 * lcross + L + (0.1 * diag if inside else 0.0)
                cands.append((cost, tip, u, q, shelf_end, tc))
        if not cands:
            b.__dict__["callouts_lost"] = b.__dict__.get("callouts_lost", 0) + 1
            continue                                            # нигде нет места: размер остаётся без изображения
        _, tip, u, q, shelf_end, tc = min(cands, key=lambda t: t[0])
        best = (tip, u, q, shelf_end, tc)
        tip, u, q, shelf_end, tc = best
        add = lambda **kw: b.prims.append({"owner": d.id, **kw})
        add(type="arrow", layer="leader", tip=tip, dir=[-u[0], -u[1]], len=style.arrow_len, w=style.arrow_w,
            style="filled" if style.arrow in ("tick", "dot") else style.arrow)
        add(type="line", layer="leader", p1=tip, p2=q)
        add(type="line", layer="leader", p1=q, p2=shelf_end)
        _label(b, d, style, fp, tc, 0.0, boxes)
        d.p2 = [tip[0] / S, tip[1] / S]
        b.callouts.append({"dim": d, "q": list(q), "shelf_end": list(shelf_end), "tip": list(tip)})


def _place_angular(b: Block, dims: list[Dim], style, fp, boxes: list) -> None:
    """Угловой размер: дуга с центром в вершине между горизонтальным лучом и наклонной линией."""
    S = b.scale
    for d in dims:
        if getattr(d, "cone", None):
            _place_cone_angle(b, d, style, fp, boxes)
            continue
        v = b.sc(d.p1)
        a1 = math.degrees(math.atan2(d.p2[1] - d.p1[1], d.p2[0] - d.p1[0])) % 360.0
        a2 = math.degrees(math.atan2(d.p3[1] - d.p1[1], d.p3[0] - d.p1[0])) % 360.0
        if (a2 - a1) % 360.0 > 180.0:
            a1, a2 = a2, a1                                       # дуга всегда идёт против часовой по меньшему углу
        span = (a2 - a1) % 360.0
        leg = math.dist(d.p1, d.p3) * S
        tw = label_width(d, style, fp)
        need = (tw + 2 * style.arrow_len + 3.0) / max(math.radians(span), 1e-3)     # радиус, при котором текст влезает в дугу
        rad = min(max(need, 10.0, 0.45 * leg), 45.0)
        at = lambda ang, r: [v[0] + r * math.cos(math.radians(ang)), v[1] + r * math.sin(math.radians(ang))]
        add = lambda **kw: b.prims.append({"owner": d.id, **kw})
        for ang, reach in ((a1, math.dist(d.p1, d.p2) * S), (a2, leg)):   # выносная вдоль луча, если дуга дальше конца линии
            if rad + style.ext_over > reach:
                add(type="line", layer="ext", p1=at(ang, reach + style.ext_gap), p2=at(ang, rad + style.ext_over))
        add(type="arc", layer="dim", c=v, r=rad, a0=a1, a1=a2)
        t1 = math.radians(a1 + 90.0)
        t2 = math.radians(a2 - 90.0)
        add(type="arrow", layer="dim", tip=at(a1, rad), dir=[-math.cos(t1), -math.sin(t1)], len=style.arrow_len, w=style.arrow_w,
            style="filled" if style.arrow in ("tick", "dot") else style.arrow)
        add(type="arrow", layer="dim", tip=at(a2, rad), dir=[-math.cos(t2), -math.sin(t2)], len=style.arrow_len, w=style.arrow_w,
            style="filled" if style.arrow in ("tick", "dot") else style.arrow)
        am = a1 + span * 0.5
        _label(b, d, style, fp, at(am, rad + 1.0 + style.text_h * 0.5 + 0.5 * tw * abs(math.cos(math.radians(am)))), 0.0, boxes)


def _place_cone_angle(b: Block, d: Dim, style, fp, boxes: list) -> None:
    """Угол конуса между образующими (ГОСТ 2.320). Центр дуги — вершина конуса; сама вершина обычно далеко за
    деталью и не рисуется. Дуга идёт по образующим, между малым торцом и основанием, если конус на листе длиннее
    12 мм; иначе — за основанием, с выносными вдоль образующих."""
    S = b.scale
    v = b.sc(d.p1)
    a1 = math.degrees(math.atan2(d.p2[1] - d.p1[1], d.p2[0] - d.p1[0])) % 360.0
    a2 = math.degrees(math.atan2(d.p3[1] - d.p1[1], d.p3[0] - d.p1[0])) % 360.0
    if (a2 - a1) % 360.0 > 180.0:
        a1, a2 = a2, a1
    span = (a2 - a1) % 360.0
    near, far = d.cone["near"] * S, d.cone["far"] * S
    t0, t1 = d.cone.get("vis") or (0.0, 1.0)                     # видимая часть образующих: доли от малого торца
    if t1 > t0 and (t1 - t0) * (far - near) >= 12.0:
        rad = near + 0.5 * (t0 + t1) * (far - near)
    else:
        rad = far + max(6.0, 2.0 * style.text_h)
    at = lambda ang, r: [v[0] + r * math.cos(math.radians(ang)), v[1] + r * math.sin(math.radians(ang))]
    add = lambda **kw: b.prims.append({"owner": d.id, **kw})
    if rad > far:
        for ang in ((a1, a2) if not d.cone.get("half") else ()):
            add(type="line", layer="ext", p1=at(ang, far + style.ext_gap), p2=at(ang, rad + style.ext_over))
        if d.cone.get("half"):                                    # сторона по оси — сама осевая; выносная только у образующей
            ang = math.degrees(math.atan2(d.p3[1] - d.p1[1], d.p3[0] - d.p1[0])) % 360.0
            add(type="line", layer="ext", p1=at(ang, far + style.ext_gap), p2=at(ang, rad + style.ext_over))
    add(type="arc", layer="dim", c=v, r=rad, a0=a1, a1=a2)
    t1, t2 = math.radians(a1 + 90.0), math.radians(a2 - 90.0)
    arrow = "filled" if style.arrow in ("tick", "dot") else style.arrow
    add(type="arrow", layer="dim", tip=at(a1, rad), dir=[-math.cos(t1), -math.sin(t1)], len=style.arrow_len, w=style.arrow_w, style=arrow)
    add(type="arrow", layer="dim", tip=at(a2, rad), dir=[-math.cos(t2), -math.sin(t2)], len=style.arrow_len, w=style.arrow_w, style=arrow)
    tw = label_width(d, style, fp)
    am = a1 + span * 0.5
    _label(b, d, style, fp, at(am, rad + 1.0 + style.text_h * 0.5 + 0.5 * tw * abs(math.cos(math.radians(am)))), 0.0, boxes)


def _ray_exit(p, u, box) -> float:
    ts = []
    for k, (lo, hi) in enumerate(((box[0], box[2]), (box[1], box[3]))):
        if abs(u[k]) > 1e-9:
            ts.append(((hi if u[k] > 0 else lo) - p[k]) / u[k])
    return max(2.0, min(t for t in ts if t > 0) if any(t > 0 for t in ts) else 8.0)


def _split_at_break(prims: list, brk) -> list:
    """Горизонтальные линии, проходящие разрыв насквозь, делятся на две; контуры сечения режутся по краям разрыва."""
    a, b, _ = brk
    out = []
    for p in prims:
        if p["type"] == "line" and abs(p["p0"][1] - p["p1"][1]) < 1e-4 * (abs(p["p0"][0] - p["p1"][0]) + 1e-9) and min(p["p0"][0], p["p1"][0]) < a and max(p["p0"][0], p["p1"][0]) > b:
            lo, hi = sorted((p["p0"][0], p["p1"][0]))
            y = p["p0"][1]
            out += [{**p, "p0": [lo, y], "p1": [a, y]}, {**p, "p0": [b, y], "p1": [hi, y]}]
        elif p["type"] == "hatch_region":
            from shapely.geometry import Polygon, box
            try:
                poly = Polygon(p["loops"][0], p["loops"][1:])
                xs = [q[0] for q in p["loops"][0]]
                ys = [q[1] for q in p["loops"][0]]
                for clip in (box(min(xs) - 1, min(ys) - 1, a, max(ys) + 1), box(b, min(ys) - 1, max(xs) + 1, max(ys) + 1)):
                    part = poly.buffer(0).intersection(clip)
                    for g in getattr(part, "geoms", [part]):
                        if g.geom_type == "Polygon" and g.area > 0:
                            out.append({**p, "loops": [list(map(list, g.exterior.coords))] + [list(map(list, r.coords)) for r in g.interiors]})
            except Exception:
                out.append(p)
        else:
            out.append(p)
    return out


def _break_lines(b: "Block", view, brk, sc, style) -> None:
    """Линии обрыва — тонкие волнистые, по высоте того, что проходит через разрыв."""
    a, b_, _ = brk
    ys = [p["p0"][1] for p in view.prims if p["type"] == "line" and abs(p["p0"][1] - p["p1"][1]) < 1e-4 * (abs(p["p0"][0] - p["p1"][0]) + 1e-9)
          and min(p["p0"][0], p["p1"][0]) < a and max(p["p0"][0], p["p1"][0]) > b_ and p.get("style") == "visible"]
    if not ys:
        return
    y0, y1 = min(ys) * b.scale - 2.0, max(ys) * b.scale + 2.0
    name = view.id[2:].lower()
    for i, u in enumerate((a, b_)):
        x = sc([u, 0.0])[0]
        n = max(8, int((y1 - y0) / 1.5))
        pts = [[x + 0.9 * math.sin(2 * math.pi * 2.5 * t / n + i), y0 + (y1 - y0) * t / n] for t in range(n + 1)]
        b.prims.append({"type": "polyline", "layer": "break", "owner": f"{name}.br{i + 1}", "pts": pts})


def cut_trace(parent: "Block", sec, style, fp, boxes: list) -> None:
    """След секущей плоскости на родительском виде: толстые штрихи по концам, стрелки взгляда, буквы."""
    from ..plan.dims import view_axes
    pv = parent.view
    S = parent.scale
    (au, su), (av, sv) = view_axes(pv)
    k = max(range(3), key=lambda i: abs(sec.z[i]))
    w = (1.0 if sec.z[k] > 0 else -1.0) * sec.depth              # положение плоскости по оси детали
    x0, y0, x1, y1 = parent.geom_bbox
    y_p = (pv.z[1] * pv.x[2] - pv.z[2] * pv.x[1], pv.z[2] * pv.x[0] - pv.z[0] * pv.x[2], pv.z[0] * pv.x[1] - pv.z[1] * pv.x[0])
    look = [-sum(a * b for a, b in zip(sec.z, pv.x)), -sum(a * b for a, b in zip(sec.z, y_p))]   # куда смотрит разрез
    n = math.hypot(*look)
    if n < 0.5:
        return                                                   # плоскость на этом виде не видна линией
    look = [look[0] / n, look[1] / n]
    ext, stroke = 5.0, 8.0
    owner = f"{pv.id[2:].lower()}.cp1"
    if au == k:
        c = parent.sc([su * w, 0.0])[0]
        ends, along = ([c, y0 - ext], [c, y1 + ext]), [0.0, 1.0]
    elif av == k:
        c = sv * w * S
        ends, along = ([x0 - ext, c], [x1 + ext, c]), [1.0, 0.0]
    else:
        return
    add = lambda **kw: parent.prims.append({"owner": owner, **kw})
    add(type="line", layer="center", p1=ends[0], p2=ends[1])
    h = style.text_h * style.label_scale
    for e, sg in ((ends[0], -1.0), (ends[1], 1.0)):
        outer = [e[0] + along[0] * sg * stroke, e[1] + along[1] * sg * stroke]
        add(type="line", layer="cutplane", p1=e, p2=outer)
        mid = [0.5 * (e[0] + outer[0]), 0.5 * (e[1] + outer[1])]
        tip = [mid[0] + look[0] * 9.0, mid[1] + look[1] * 9.0]
        add(type="line", layer="cutplane_arrow", p1=mid, p2=tip)
        add(type="arrow", layer="cutplane_arrow", tip=tip, dir=look, len=style.arrow_len * 1.4, w=style.arrow_w * 1.4, style="filled")
        tw = text_width(sec.label, fp, h)
        tc = [outer[0] + along[0] * sg * (h * 1.1) - look[0] * (h * 0.6), outer[1] + along[1] * sg * (h * 1.1) - look[1] * (h * 0.6)]
        _text(parent, owner, sec.label, tc, 0.0, h, tw, boxes, role="section_letter")
        boxes.append((min(mid[0], tip[0]) - 1.5, min(mid[1], tip[1]) - 1.5, max(mid[0], tip[0]) + 1.5, max(mid[1], tip[1]) + 1.5))


# ------------------------------------------------------------------ служебное

def _text(b: Block, owner, raw, center, angle, h, w, boxes, role="dim") -> None:
    bw, bh = (w, h) if angle == 0.0 else (h, w)
    box = (center[0] - bw * 0.5, center[1] - bh * 0.5, center[0] + bw * 0.5, center[1] + bh * 0.5)
    boxes.append(box)
    b.text_boxes.append(box)
    b.prims.append({"type": "text", "layer": "text", "owner": owner, "raw": raw, "c": list(center), "angle": angle,
                    "h": h, "w": w, "bbox": list(box), "role": role})


def _seg_hits(p, q, box, pad: float = 0.6) -> bool:
    """Отрезок p–q пересекает рамку (Лианг–Барски)."""
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
            continue
        t = qq / pp
        if pp < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _leader_crosses(b: "Block", tip, q) -> bool:
    """Пересекает ли выноска видимую геометрию. Своё начало не считается: выноска и должна упираться в тот
    элемент, который обозначает, поэтому первая часть отрезка от острия отбрасывается."""
    dx, dy = q[0] - tip[0], q[1] - tip[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-6:
        return False
    skip = min(0.25 * ln, 3.0)                                   # мм от острия: там своя же кромка
    a = [tip[0] + dx * skip / ln, tip[1] + dy * skip / ln]
    for kind, u, v in _vis_segments(b):
        if kind == "s":
            if u and v and _seg_cross(a, q, u, v):
                return True
        else:
            if _seg_circle(a, q, u, v):
                return True
    return False


def _seg_cross(p1, p2, p3, p4) -> bool:
    """Пересекаются ли два отрезка (знаки ориентированных площадей)."""
    d = lambda o, a, b_: (a[0] - o[0]) * (b_[1] - o[1]) - (a[1] - o[1]) * (b_[0] - o[0])
    d1, d2, d3, d4 = d(p3, p4, p1), d(p3, p4, p2), d(p1, p2, p3), d(p1, p2, p4)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def _seg_circle(p1, p2, c, r) -> bool:
    """Пересекает ли отрезок окружность радиуса r (не просто лежит внутри)."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    fx, fy = p1[0] - c[0], p1[1] - c[1]
    a = dx * dx + dy * dy
    if a < 1e-12:
        return False
    bq = 2 * (fx * dx + fy * dy)
    cq = fx * fx + fy * fy - r * r
    disc = bq * bq - 4 * a * cq
    if disc < 0:
        return False
    disc **= 0.5
    for t in ((-bq - disc) / (2 * a), (-bq + disc) / (2 * a)):
        if 0.0 <= t <= 1.0:
            return True
    return False


def _vis_segments(b: "Block") -> list:
    """Видимая геометрия вида как отрезки и окружности; считается один раз на блок."""
    segs = b.__dict__.get("_vis_cache")
    if segs is None:
        segs = []
        for p in b.prims:
            if p.get("layer") != "visible":
                continue
            t = p["type"]
            if t == "line":
                segs.append(("s", p.get("p1") or p.get("p0"), p.get("p2") or p.get("p1")))
            elif t == "polyline":
                pts = p.get("pts") or []
                segs += [("s", u, v) for u, v in zip(pts, pts[1:])]
            elif t in ("circle", "arc"):
                segs.append(("c", p["c"], p["r"]))
        b.__dict__["_vis_cache"] = segs
    return segs


class _VisIndex:
    """Сеточный индекс видимой геометрии блока: перебор мест для выносок проверяет сотни вариантов на каждую, и на
    листе в тысячи рёбер полный проход по всем рёбрам на каждый вариант занимал минуты."""

    def __init__(self, b: "Block", cell: float = 4.0):
        self.cell, self.items, self.grid = cell, _vis_segments(b), {}
        for n, (kind, u, v) in enumerate(self.items):
            if kind == "s":
                if not (u and v):
                    continue
                pts = _sample_seg(u, v, cell * 0.5)
            else:
                k = max(8, int(2 * math.pi * v / (cell * 0.5)))
                pts = [[u[0] + v * math.cos(2 * math.pi * i / k), u[1] + v * math.sin(2 * math.pi * i / k)] for i in range(k)]
            for c in {self._key(q) for q in pts}:
                self.grid.setdefault(c, []).append(n)

    def _key(self, q):
        return (int(math.floor(q[0] / self.cell)), int(math.floor(q[1] / self.cell)))

    def _near_box(self, box):
        (i0, j0), (i1, j1) = self._key((box[0], box[1])), self._key((box[2], box[3]))
        out = set()
        for i in range(i0 - 1, i1 + 2):
            for j in range(j0 - 1, j1 + 2):
                out.update(self.grid.get((i, j), ()))
        return out

    def box_hits(self, box) -> bool:
        for n in self._near_box(box):
            kind, u, v = self.items[n]
            if kind == "s":
                if _seg_hits(u, v, box, pad=0.0):
                    return True
            else:
                nx, ny = min(max(u[0], box[0]), box[2]), min(max(u[1], box[1]), box[3])
                far = max(math.hypot(x - u[0], y - u[1]) for x in (box[0], box[2]) for y in (box[1], box[3]))
                if math.hypot(nx - u[0], ny - u[1]) <= v <= far:
                    return True
        return False

    def seg_count(self, a, c) -> int:
        near = set()
        for q in _sample_seg(a, c, self.cell * 0.5):
            i, j = self._key(q)
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    near.update(self.grid.get((i + di, j + dj), ()))
        n = 0
        for m in near:
            kind, u, v = self.items[m]
            if kind == "s":
                n += _seg_cross(a, c, u, v)
            else:
                n += _seg_circle(a, c, u, v)
        return n


def _sample_seg(a, c, step: float) -> list:
    k = max(1, int(math.dist(a, c) / step) + 1)
    return [[a[0] + (c[0] - a[0]) * i / k, a[1] + (c[1] - a[1]) * i / k] for i in range(k + 1)]


def _vis_index(b: "Block") -> _VisIndex:
    idx = b.__dict__.get("_vis_idx")
    if idx is None:
        idx = b.__dict__["_vis_idx"] = _VisIndex(b)
    return idx


def _geom_hits(b: "Block", box) -> bool:
    """Задевает ли рамка надписи видимую геометрию вида. Надпись поверх линии нечитаема и портит вход
    распознаванию, а проверялись до сих пор только наложения текста на текст."""
    for kind, u, v in _vis_segments(b):
        if kind == "s":
            if u and v and _seg_hits(u, v, box, pad=0.0):
                return True
        else:
            cx, cy, r = u[0], u[1], v
            nx, ny = min(max(cx, box[0]), box[2]), min(max(cy, box[1]), box[3])
            near = math.hypot(nx - cx, ny - cy)
            far = max(math.hypot(x - cx, y - cy) for x in (box[0], box[2]) for y in (box[1], box[3]))
            if near <= r <= far:
                return True
    return False


def _overlap(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def hatch_lines(loops, step: float, angle_deg: float) -> list:
    """Штриховка контуров параллельными линиями, чёт-нечет (пустоты внутри контура не заливаются)."""
    if not loops:
        return []
    ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    rot = lambda p: (p[0] * ca + p[1] * sa, -p[0] * sa + p[1] * ca)
    unrot = lambda p: [p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca]
    rl = [[rot(p) for p in lp] for lp in loops]
    ys = [p[1] for lp in rl for p in lp]
    y, y1 = math.floor(min(ys) / step) * step + step * 0.5, max(ys)
    out = []
    while y < y1:
        xs = []
        for lp in rl:
            for p, q in zip(lp, lp[1:] + lp[:1]):
                if (p[1] > y) != (q[1] > y):
                    xs.append(p[0] + (y - p[1]) / (q[1] - p[1]) * (q[0] - p[0]))
        xs.sort()
        for xa, xb in zip(xs[0::2], xs[1::2]):
            if xb - xa > step * 0.15:
                out.append([unrot((xa, y)), unrot((xb, y))])
        y += step
    return out


def prim_points(p: dict) -> list:
    t = p["type"]
    if t == "line":
        return [p["p1"], p["p2"]]
    if t == "circle":
        c, r = p["c"], p["r"]
        return [[c[0] - r, c[1] - r], [c[0] + r, c[1] + r]]
    if t == "arc":
        return arc_points(p, 16)
    if t == "polyline":
        return p["pts"]
    if t == "hatch":
        return [q for lp in p["loops"] for q in lp]
    if t == "text":
        return [p["bbox"][:2], p["bbox"][2:]]
    if t == "symbol":
        return [p["bbox"][:2], p["bbox"][2:]]
    if t == "arrow":
        tip, d, ln = p["tip"], p["dir"], p["len"]
        return [tip, [tip[0] - d[0] * ln, tip[1] - d[1] * ln]]
    return []


def _bbox_of(prims, start) -> tuple:
    xs, ys = [start[0], start[2]], [start[1], start[3]]
    for p in prims:
        for q in prim_points(p):
            xs.append(q[0]); ys.append(q[1])
    return (min(xs), min(ys), max(xs), max(ys))


# --------------------------------------------- разрыв линий под размерным числом

CLEAR_LAYERS = ("ext", "center", "hatch", "thin", "leader", "dim", "cutplane")


def _inside_span(a, b, box):
    """Параметрический интервал отрезка внутри рамки (Лианг—Барски), или None."""
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - box[0]), (dx, box[2] - a[0]), (-dy, a[1] - box[1]), (dy, box[3] - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return None
            t0 = max(t0, r)
        else:
            if r < t0:
                return None
            t1 = min(t1, r)
    return (t0, t1) if t1 > t0 else None


def _merge(spans, min_gap: float):
    """Слить пересекающиеся и почти соприкасающиеся интервалы."""
    if not spans:
        return []
    spans = sorted(spans)
    out = [list(spans[0])]
    for lo, hi in spans[1:]:
        if lo <= out[-1][1] + min_gap:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [(lo, hi) for lo, hi in out]


def _seg_gaps(a, b, boxes, min_len: float = 0.3):
    """Доли отрезка p1→p2, накрытые рамками надписей. Пустой список — резать нечего."""
    spans = [s for s in (_inside_span(a, b, bx) for bx in boxes) if s]
    ln = math.dist(a, b) or 1.0
    return _merge(spans, min_len / ln)


def _arc_gaps(p: dict, boxes, min_len: float = 0.3):
    """То же для дуги: доли развёртки от a0 к a1."""
    c, r = p["c"], p["r"]
    a0 = p.get("a0", 0.0)
    sweep = ((p.get("a1", 360.0) - a0) % 360.0) or 360.0
    n = max(36, int(sweep))
    inside = []
    for i in range(n + 1):
        t = math.radians(a0 + sweep * i / n)
        x, y = c[0] + r * math.cos(t), c[1] + r * math.sin(t)
        inside.append(any(bx[0] <= x <= bx[2] and bx[1] <= y <= bx[3] for bx in boxes))
    spans, lo = [], None
    for i, bad in enumerate(inside):
        if bad and lo is None:
            lo = i
        elif not bad and lo is not None:
            spans.append((lo / n, i / n))
            lo = None
    if lo is not None:
        spans.append((lo / n, 1.0))
    arc_len = math.radians(sweep) * r or 1.0
    return _merge(spans, min_len / arc_len)


def clear_text(prims: list[dict], style) -> int:
    """Прервать вспомогательные линии там, где они перечёркивают размерное число.

    ГОСТ 2.307 и ISO 129 требуют, чтобы размерное число не пересекалось никакой линией. В CAD это делает
    подложка надписи, на чертёжной доске — разрыв выносной, осевой линии или штриховки; ГОСТ 2.307 прямо
    разрешает прерывать штриховку и осевые в месте нанесения числа. Линию контура (видимую и штриховую)
    разрывать запрещено, поэтому она здесь не трогается: от неё число уходит сдвигом в restagger.

    Разрыв пишется в сам примитив полем gaps (доли длины), а не разбивает его на два: иначе у размера
    пропадает его размерная линия, ссылки src в эталоне указывают на обрывок, и стадии перестают сходиться.

    Работает на собранном листе: к этому моменту на месте и знаки, и рамки допусков, и надписи видов."""
    pad = max(0.4, 0.25 * style.text_h)
    boxes = [(p.get("owner"), (p["bbox"][0] - pad, p["bbox"][1] - pad, p["bbox"][2] + pad, p["bbox"][3] + pad))
             for p in prims if p.get("type") == "text" and p.get("clear")]
    if not boxes:
        return 0
    n = 0
    for p in prims:
        if p.get("layer") not in CLEAR_LAYERS or p.get("type") not in ("line", "hatch", "arc", "circle"):
            continue
        # Своя выносная линия задаёт измеряемую точку — её не режем. Своя размерная под своим же числом
        # или полем допуска прерывается: ровно так её рисует и CAD, когда текст стоит в разрыве.
        alien = [bx for own, bx in boxes if own != p.get("owner") or p.get("layer") == "dim"]
        if p["type"] == "line":
            g = _seg_gaps(p["p1"], p["p2"], alien)
        elif p["type"] in ("arc", "circle"):
            g = _arc_gaps(p, alien)
        else:
            lines, touched = [], False
            for u, v in p["lines"]:
                cut = _seg_gaps(u, v, alien)
                if not cut:
                    lines.append([u, v])
                    continue
                touched = True
                at = lambda t: [u[0] + (v[0] - u[0]) * t, u[1] + (v[1] - u[1]) * t]
                prev = 0.0
                for lo, hi in cut:
                    if lo > prev:
                        lines.append([at(prev), at(lo)])
                    prev = hi
                if prev < 1.0:
                    lines.append([at(prev), v])
            if touched:
                p["lines"] = lines
                n += 1
            continue
        if g:
            p["gaps"] = [[round(lo, 5), round(hi, 5)] for lo, hi in g]
            n += 1
    return n
