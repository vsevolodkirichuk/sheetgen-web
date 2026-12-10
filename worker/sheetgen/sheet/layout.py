# -*- coding: utf-8 -*-
"""
Компоновка листа: формат, масштаб из стандартного ряда, расстановка видов по методу проецирования
(первый угол: вид сверху ПОД главным, вид слева СПРАВА; третий угол: наоборот), след секущей плоскости,
обозначение разреза, рамка и основная надпись. Виды выровнены по общим осям: у главного и вида сверху общий x,
у главного и бокового общий y — начало координат у всех видов одно (проекция начала координат детали).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..draw.style import SCALES_ASME, SCALES_ISO, SHEETS
from ..draw.text import resolve_font, text_width
from ..plan.dims import view_axes
from .compose import Block, _bbox_of, _text, compose_view, clear_text
from .titleblock import block_size, frame_and_title, margins

GAP = 14.0          # зазор между видами по умолчанию; лист берёт свой из style.view_gap


@dataclass
class Sheet:
    w: float
    h: float
    scale: float
    scale_text: str
    style: object
    blocks: list[Block]
    prims: list[dict] = field(default_factory=list)      # все примитивы листа, мм, y вверх, с id
    meta: dict = field(default_factory=dict)


def scale_text(s: float, style) -> str:
    f = lambda v: f"{v:g}".replace(".", style.decimal)
    return f"{f(s)}:1" if s >= 1 else f"1:{f(1 / s)}"


def build_sheet(views, plan, style, rng: random.Random, meta: dict, sem: dict | None = None) -> Sheet:
    fp = resolve_font(style.fonts, getattr(style, "font_weight", "normal"))
    first = rng.choice(style.sheets)
    family = ["ANSI_A", "ANSI_B", "ANSI_C", "ANSI_D"] if first.startswith("ANSI") else ["A4", "A3", "A2", "A1"]
    from ..draw.style import PORTRAIT
    portrait = rng.random() < max(style.portrait_prob, PORTRAIT.get(first, 0.0))
    scales = SCALES_ASME if style.standard == "ASME" else SCALES_ISO
    ml, mb, mr, mt = margins(style)
    bw, bh = block_size(style)
    m = getattr(style, "margin_extra", 10.0)                     # поле между видами и рамкой: воздух на листе

    def try_sheet(name: str):
        W, H = SHEETS[name]
        if portrait:
            W, H = H, W
        inner = (ml, mb, W - mr, H - mt)
        regions = [(inner[0] + m, inner[1] + bh + m, inner[2] - m, inner[3] - m)]      # над основной надписью
        if inner[2] - bw - 2 * m - inner[0] > 80:
            regions.append((inner[0] + m, inner[1] + m, inner[2] - bw - m, inner[3] - m))   # слева от неё, на всю высоту
        def extent(v):                                           # вид с разрывом короче своей модели на вырезанный участок
            brk = v.meta.get("break")
            w = (v.bbox[2] - v.bbox[0]) - ((brk[1] - brk[0]) - brk[2] if brk else 0.0)
            return max(w, v.bbox[3] - v.bbox[1])
        span = max(extent(v) for v in views if v.bbox and v.kind != "detail")
        room = max(max(r[2] - r[0], r[3] - r[1]) for r in regions)
        for i, s in enumerate(scales):
            if span * s > room:
                continue                                         # один только самый большой вид не влезает: не компоновать
            blocks = _compose_all(views, plan, style, s, fp, scales, sem)
            _arrange(blocks, style)
            _arrange_extra(blocks, getattr(style, "view_gap", GAP))
            x0, y0, x1, y1 = _total_bbox(blocks)
            fit = [r for r in regions if x1 - x0 <= r[2] - r[0] and y1 - y0 <= r[3] - r[1]]
            if fit:
                return True, name, W, H, s, blocks, max(fit, key=lambda r: (r[2] - r[0]) * (r[3] - r[1])), (x0, y0, x1, y1)
        s = scales[-1]
        blocks = _compose_all(views, plan, style, s, fp, scales, sem)
        _arrange(blocks, style)
        _arrange_extra(blocks, getattr(style, "view_gap", GAP))
        return False, name, W, H, s, blocks, regions[0], _total_bbox(blocks)

    # аннотации не масштабируются: если размеров много, вид на малом листе сжимается в точку — тогда лист больше
    view_mm = lambda blocks: max(max(b.geom_bbox[2] - b.geom_bbox[0], b.geom_bbox[3] - b.geom_bbox[1]) for b in blocks)
    # самый мелкий вид тоже должен читаться: у рельса в 1,7 м профиль 35 мм в 1:20 выходил полоской 1,75 мм
    small_mm = lambda blocks: min(max(b.geom_bbox[2] - b.geom_bbox[0], b.geom_bbox[3] - b.geom_bbox[1])
                                  for b in blocks if b.view.kind not in ("iso",))

    def select():
        tries = [try_sheet(n) for n in family[family.index(first):]] if first in family else [try_sheet(first)]
        good = [t for t in tries if t[0] and view_mm(t[5]) >= 80.0 and small_mm(t[5]) >= 15.0]
        if not good:                                             # ни один не даёт 15 мм — берётся самый читаемый мелкий вид
            cand = [t for t in tries if t[0] and view_mm(t[5]) >= 80.0]
            good = sorted(cand, key=lambda t: -small_mm(t[5]))[:1] or [t for t in tries if t[0] and view_mm(t[5]) >= 50.0]
        if good and good[0][1] == first and first in family and family.index(first) > 0:
            for n in family[:family.index(first)]:               # тот же масштаб влезает на меньший формат — берём его
                t = try_sheet(n)
                if t[0] and t[4] == good[0][4]:
                    good = [t]
                    break
        return (good[0] if good else max(tries, key=lambda t: (t[0], view_mm(t[5])))), bool(good)

    best, layout_ok = select()
    # Книжный лист под широкую раскладку — пустой лист с мелкими видами: ствол ⌀70×971 на A1 книжном в 1:4, регулятор
    # 705 мм в 1:10 (заполнение 3 %), подшипник ⌀110 в 1:1. Ориентация по жребию; если раскладка шире высоты,
    # пробуется альбомная — и берётся, только если читается не хуже: вид не мельче, масштаб не меньше. A4 остаётся
    # книжным, как принято по ГОСТ 2.301.
    if portrait and best[1] != "A4":
        bx0, by0, bx1, by1 = best[7]
        if (bx1 - bx0) > 1.15 * (by1 - by0):
            portrait = False
            alt, alt_ok = select()
            if alt_ok and (not layout_ok or (alt[4] >= best[4] and view_mm(alt[5]) >= view_mm(best[5]) - 1e-6)):
                best, layout_ok = alt, alt_ok
            else:
                portrait = True
    fits, name, W, H, s, blocks, region, (x0, y0, x1, y1) = best
    dx = region[0] + 0.5 * ((region[2] - region[0]) - (x1 - x0)) - x0
    dy = region[1] + 0.5 * ((region[3] - region[1]) - (y1 - y0)) - y0
    for b in blocks:
        b.origin = [b.origin[0] + dx, b.origin[1] + dy]

    sheet = Sheet(w=W, h=H, scale=s, scale_text=scale_text(s, style), style=style, blocks=blocks,
                  meta={**meta, "sheet": name, "scale_text": scale_text(s, style), "fits": fits, "layout_ok": layout_ok,
                        "view_mm": round(view_mm(blocks), 1),
                        "callouts_lost": sum(b.__dict__.get("callouts_lost", 0) for b in blocks),
                        "inner_dims": sum(b.__dict__.get("inner_dims", 0) for b in blocks),
                        # раскладка не удалась — какой вид раздут сильнее всех (габарит блока к габариту геометрии)
                        "layout_blowup": None if layout_ok else max(
                            ((b.view.id, round(max(b.full_bbox[2] - b.full_bbox[0], b.full_bbox[3] - b.full_bbox[1])
                                               / max(1e-6, max(b.geom_bbox[2] - b.geom_bbox[0], b.geom_bbox[3] - b.geom_bbox[1])), 1))
                             for b in blocks), key=lambda t: t[1])})
    for b in blocks:
        for p in b.prims:
            sheet.prims.append(_shift(p, b.origin, b.view.id))
    frame, inner, tb = frame_and_title(W, H, style, sheet.meta, fp, rng)
    for p in frame:
        p["view"] = None
        sheet.prims.append(p)
    _sheet_blocks(sheet, plan, style, fp, rng, inner, tb)
    sheet.meta["titleblock_rect"] = list(tb)
    # то, что видно на растре: двойники ближе толщины пера, ложные стыки, крошки (sheet/drawn.py)
    from .drawn import tidy
    from ..export.gt import measure_refs
    pinned, measured = measure_refs(plan, views)
    sheet.meta["drawn"] = tidy(sheet.prims, style, pinned, measured)
    clear_text(sheet.prims, style)                             # разрыв выносных, осевых и штриховки под размерным числом
    _assign_ids(sheet.prims)
    return sheet


def _sheet_blocks(sheet: Sheet, plan, style, fp, rng, inner, tb) -> None:
    """Примечания, таблица изменений, общая шероховатость — туда, где не заняты виды и основная надпись."""
    from .annot import general_roughness, notes_block, revision_table
    taken = [tuple(tb)] + [(b.origin[0] + b.full_bbox[0], b.origin[1] + b.full_bbox[1], b.origin[0] + b.full_bbox[2],
                            b.origin[1] + b.full_bbox[3]) for b in sheet.blocks]
    hit = lambda r: any(not (r[2] <= o[0] or o[2] <= r[0] or r[3] <= o[1] or o[3] <= r[1]) for o in taken) or \
        r[0] < inner[0] or r[1] < inner[1] or r[2] > inner[2] or r[3] > inner[3]

    def place(prims, w, h, spots):
        if not prims:
            return
        for x, y_top in spots:
            rect = (x, y_top - h, x + w, y_top)
            if not hit(rect):
                taken.append(rect)
                for p in prims:
                    q = _shift(p, [x, y_top], None)
                    sheet.prims.append(q)
                return

    rev, w, h = revision_table(style, fp, rng)
    place(rev, w, h, [(inner[2] - w, inner[3])])
    gr, w, h = general_roughness(style, fp, rng)
    place(gr, w, h, [(inner[2] - w - 6.0, inner[3] - 6.0), (inner[2] - w - 6.0, inner[3] - 40.0), (tb[0] - w - 8.0, inner[1] + h + 8.0)])
    notes, w, h = notes_block(style, plan, fp, rng)
    place(notes, w, h, [(tb[0] + 2.0, tb[3] + 6.0 + h), (inner[2] - w - 6.0, tb[3] + 6.0 + h), (inner[0] + 8.0, inner[1] + 8.0 + h),
                        (inner[0] + 8.0, inner[3] - 8.0), (tb[0] - w - 8.0, inner[1] + 8.0 + h)])
    if plan.stats.get("note_radius") is not None and not any(p.get("owner") == "notes" for p in sheet.prims):
        plan.stats["note_radius_unplaced"] = True                # примечание не влезло: радиус остаётся без источника


def _compose_all(views, plan, style, s, fp, scales=SCALES_ISO, sem=None) -> list[Block]:
    cut_on = {v.parent: v for v in views if v.kind == "section" and v.parent}
    pool = list(style.letters[2:6])                               # буквы баз; первые буквы заняты разрезами
    def view_scale(v):                                           # выносной элемент: область на бумаге около 20 мм радиусом
        if v.kind != "detail":
            return s
        k = min((2, 2.5, 4, 5, 8, 10, 20), key=lambda m: abs(v.meta["radius"] * s * m - 20.0))
        # результат приводится к стандартному ряду: s·k даёт нестандартные масштабы вроде 1:1,25
        sc = min(scales, key=lambda q: abs(math.log(q) - math.log(s * k)))
        v.meta["scale"] = sc
        return sc
    blocks = [compose_view(v, [d for d in plan.dims if d.view == v.id], style, view_scale(v), fp, cut=cut_on.get(v.id),
                           extra_marks=plan.marks.get(v.id, ()), seed=plan.stats.get("seed", 0), datum_pool=pool, sem=sem) for v in views]
    for b in blocks:
        v = b.view
        if v.kind == "detail":
            sc_txt = scale_text(v.meta["scale"], style)
            label = (f"DETAIL {v.label}\nSCALE {sc_txt}" if style.standard == "ASME" else f"{v.label} ({sc_txt})").split("\n")
            top = b.full_bbox[3]
            for i, line in enumerate(label[::-1]):
                hh = style.text_h * style.label_scale
                _text(b, v.id, line, [0.5 * (b.geom_bbox[0] + b.geom_bbox[2]), top + 3.0 + hh * 0.5 + i * hh * 1.6], 0.0, hh,
                      text_width(line, fp, hh), b.boxes, role="view_label")
            b.full_bbox = _bbox_of(b.prims, b.geom_bbox)
        if v.kind == "section" and v.label:
            label = style.section_label.format(L=v.label, S=scale_text(s, style))
            fx0, fy0, fx1, fy1 = b.full_bbox
            hl = style.text_h * style.label_scale
            w = text_width(label, fp, hl)
            # подпись — в занятые места вида: рамки допусков и базы ставятся позже и ложились поверх «Б-Б» (p05201)
            _text(b, v.id, label, [0.5 * (b.geom_bbox[0] + b.geom_bbox[2]), fy1 + 4.0 + hl * 0.5], 0.0, hl, w, b.boxes,
                  role="view_label")
            b.full_bbox = _bbox_of(b.prims, b.geom_bbox)
    if sem is not None:
        # базы расставляются по всем видам первым проходом, и только потом рамки допусков: иначе рамка может
        # сослаться на базу, которую на лист поставить не удалось
        from .semantic import place, place_datums
        sem.pop("drawn", None); sem.pop("_n", None); sem.pop("_fcf_done", None); sem.pop("_ra_done", None)
        sem.pop("datum_owner", None); sem.pop("_fcf_letters", None); sem.pop("_ra_fits", None)
        for b in blocks:
            place_datums(b, style, fp, b.boxes, sem)
        for b in blocks:
            place(b, style, fp, b.boxes, sem)
        from .semantic import drop_unused_datums
        drop_unused_datums(blocks, sem)
        for b in blocks:
            b.full_bbox = _bbox_of([p for p in b.prims if p.get("type") != "symbol"], b.geom_bbox)
    return blocks


def _arrange(blocks: list[Block], style) -> None:
    GAP = getattr(style, "view_gap", 14.0)                   # зазор свой у каждого листа
    """Положение начала координат каждого вида относительно главного."""
    first = style.projection == "first"
    front = next((b for b in blocks if b.view.base_kind == "front"), blocks[0])
    front.origin = [0.0, 0.0]
    f = front.full_bbox
    for b in blocks:
        if b is front or b.view.kind in ("iso", "detail"):
            continue
        k, fb = b.view.base_kind, b.full_bbox
        if k == "top":
            b.origin = [0.0, (f[1] - GAP - fb[3]) if first else (f[3] + GAP - fb[1])]
        elif (k == "left") == first:                              # вид слева в первом угле и вид справа в третьем — справа
            b.origin = [f[2] + GAP - fb[0], 0.0]
        else:
            b.origin = [f[0] - GAP - fb[2], 0.0]


def _arrange_extra(blocks: list[Block], gap: float = GAP) -> None:
    GAP = gap
    """Изометрия и выносные элементы — справа от основных видов, сверху вниз."""
    main = [b for b in blocks if b.view.kind not in ("iso", "detail")]
    x0, y0, x1, y1 = _total_bbox(main)
    y = y1
    for b in blocks:
        if b.view.kind in ("iso", "detail"):
            fb = b.full_bbox
            b.origin = [x1 + GAP - fb[0], y - fb[3]]
            y -= (fb[3] - fb[1]) + GAP


def _total_bbox(blocks) -> tuple:
    xs, ys = [], []
    for b in blocks:
        xs += [b.origin[0] + b.full_bbox[0], b.origin[0] + b.full_bbox[2]]
        ys += [b.origin[1] + b.full_bbox[1], b.origin[1] + b.full_bbox[3]]
    return (min(xs), min(ys), max(xs), max(ys))


def _shift(p: dict, o, view_id) -> dict:
    q = dict(p)
    q["view"] = view_id
    mv = lambda pt: [pt[0] + o[0], pt[1] + o[1]]
    for key in ("p1", "p2", "c", "tip"):
        if key in q:
            q[key] = mv(q[key])
    if "pts" in q:
        q["pts"] = [mv(w) for w in q["pts"]]
    if "loops" in q:
        q["loops"] = [[mv(w) for w in lp] for lp in q["loops"]]
    if "lines" in q:
        q["lines"] = [[mv(a), mv(b)] for a, b in q["lines"]]
    if "strokes" in q:
        q["strokes"] = [[mv(w) for w in st] for st in q["strokes"]]
        q["fills"] = [[mv(w) for w in st] for st in q["fills"]]
    if "bbox" in q:
        q["bbox"] = [q["bbox"][0] + o[0], q["bbox"][1] + o[1], q["bbox"][2] + o[0], q["bbox"][3] + o[1]]
    return q


def _assign_ids(prims: list[dict]) -> None:
    prefix = {"line": "L", "circle": "C", "arc": "A", "polyline": "P", "arrow": "AR", "text": "T", "hatch": "H", "symbol": "S"}
    n: dict[str, int] = {}
    for p in prims:
        k = prefix[p["type"]]
        n[k] = n.get(k, 0) + 1
        p["id"] = f"{k}{n[k]}"
