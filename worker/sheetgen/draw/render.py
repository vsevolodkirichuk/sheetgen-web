# -*- coding: utf-8 -*-
"""Лист (примитивы в мм) → PNG / PDF / SVG одним рисовальщиком на matplotlib: ставится через pip на любой ОС,
шрифты растеризатору не нужны (текст — контуры букв). Соответствие мм → пиксели точное и общее с эталоном."""
from __future__ import annotations

import math

import matplotlib
matplotlib.use("Agg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.figure import Figure
from matplotlib.patches import PathPatch
from matplotlib.transforms import Affine2D

from ..geom.hlr import arc_points
from .text import resolve_font, text_path

PT = 72.0 / 25.4                       # пунктов в миллиметре


def pixel_size(sheet) -> tuple[int, int]:
    dpi = sheet.style.dpi
    return round(sheet.w / 25.4 * dpi), round(sheet.h / 25.4 * dpi)


def to_px(sheet, p) -> list[float]:
    """мм листа (y вверх) → пиксели растра (y вниз)."""
    wpx, hpx = pixel_size(sheet)
    return [p[0] * wpx / sheet.w, (sheet.h - p[1]) * hpx / sheet.h]


def _pen(st, layer: str | None) -> str:
    """Цвет слоя. Часть CAD выводит осевые, штриховые и штриховку своим пером — это и есть layer_ink;
    размерные линии и выноски идут цветом размеров, остальное — основными чернилами."""
    pens = getattr(st, "layer_ink", None) or {}
    if layer in pens:
        return pens[layer]
    return st.dim_ink if layer in ("dim", "ext", "leader") else st.ink


def _layer_style(layer: str, p: dict, st) -> tuple[float, tuple | None]:
    dash = lambda seq: (0, tuple(v * PT for v in seq))
    if layer == "visible":
        return st.w_thick, None
    if layer == "hidden":
        return st.w_thin, dash(st.hidden_dash)
    if layer == "center":
        return st.w_thin, dash(st.center_dash)
    if layer == "cutplane":
        return st.w_thick * 1.6, None
    if layer == "frame":
        return (st.w_thick if p.get("thick", True) else st.w_thin), None
    return st.w_thin, None                                      # dim ext leader thin hatch cutplane_arrow


def render(sheet, png=None, pdf=None, svg=None) -> None:
    st = sheet.style
    wpx, hpx = pixel_size(sheet)
    paper = getattr(st, "paper", "#ffffff")
    fig = Figure(figsize=(wpx / st.dpi, hpx / st.dpi), dpi=st.dpi, facecolor=paper)
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_facecolor(paper)                                     # бумага: белая, тёплая, кремовая, серая
    ax.set_xlim(0, sheet.w); ax.set_ylim(0, sheet.h); ax.axis("off")
    fp = resolve_font(st.fonts, getattr(st, "font_weight", "normal"))

    groups: dict[tuple, list] = {}
    fills: dict[str, list] = {}                                 # заливки по цвету: перо у слоя может быть своим
    for p in sheet.prims:
        t = p["type"]
        if t == "text":
            path, w, h = text_path(p["raw"], fp, p["h"])
            tr = Affine2D().translate(-w * 0.5, -h * 0.5).rotate_deg(p["angle"]).translate(*p["c"]) + ax.transData
            col = st.dim_ink if p.get("role") in ("dim", "tol_upper", "tol_lower") else st.ink
            ax.add_patch(PathPatch(path, transform=tr, facecolor=col, edgecolor="none", lw=0))
            continue
        dimcol = _pen(st, p.get("layer"))
        if t == "arrow":
            _arrow(p, st, groups, fills.setdefault(dimcol, []), dimcol)
            continue
        if t == "symbol":
            groups.setdefault((st.w_thin, None, st.ink), []).extend(p["strokes"])
            fills.setdefault(st.ink, []).extend(p["fills"])
            continue
        if t == "hatch":
            groups.setdefault((st.w_thin * getattr(st, "hatch_w", 0.8), None, dimcol), []).extend(p["lines"])
            continue
        key = _layer_style(p["layer"], p, st) + (dimcol,)
        if t == "line":
            pts = [p["p1"], p["p2"]]
        elif t == "polyline":
            pts = p["pts"]
        else:
            n = max(32, min(720, int(p["r"] * 4)))
            pts = arc_points({**p, "a0": 0.0, "a1": 360.0}, n) if t == "circle" else arc_points(p, n)
            if t == "circle":
                pts = pts + pts[:1]
        for piece in (_with_gaps(pts, p["gaps"]) if p.get("gaps") else [pts]):
            groups.setdefault(key, []).append(piece)

    with matplotlib.rc_context({"lines.scale_dashes": False}):
        for key, segs in groups.items():
            w, dash, col = key if len(key) == 3 else (*key, st.ink)
            if not dash:
                segs = _chain(segs)
            ax.add_collection(LineCollection(segs, colors=col, linewidths=w * PT, linestyles=[dash] if dash else "solid",
                                             capstyle=st.cap if not dash else "butt",
                                             # торцы «butt» — CAD с прямыми углами: стык острый, иначе угол скруглён
                                             joinstyle="miter" if st.cap == "butt" else "round"))
        for col, polys in fills.items():
            if polys:
                ax.add_collection(PolyCollection(polys, facecolors=col, edgecolors="none"))
        if png:
            fig.savefig(png, dpi=st.dpi, facecolor=paper)
        if pdf:
            fig.savefig(pdf, facecolor=paper)
        if svg:
            fig.savefig(svg, facecolor=paper)


def _arrow(p: dict, st, groups: dict, fills: list, col: str = "#000000") -> None:
    """Наконечник собирается из параметров стиля, а не выбирается из готовых картинок.

    Форма: от острия назад на длину len, полуширина основания = len·w/6, то есть угол при вершине равен
    2·arctg(w/6) — при w=1 это 19°, как и требуют ГОСТ 2.307 и ISO 129. Подрез задней кромки делает из
    треугольника «дротик», несимметрия — полустрелку."""
    tip, d, ln, kind = p["tip"], p["dir"], p["len"], p.get("style", "filled")
    hw = ln * p["w"] / 6.0
    n = [-d[1], d[0]]
    base = [tip[0] - d[0] * ln, tip[1] - d[1] * ln]
    skew = getattr(st, "arrow_skew", 0.0)
    a = [base[0] + n[0] * hw * (1.0 + skew), base[1] + n[1] * hw * (1.0 + skew)]
    b = [base[0] - n[0] * hw * (1.0 - skew), base[1] - n[1] * hw * (1.0 - skew)]
    thin = (st.w_thin, None, col)

    def side(end, sign):
        """Бок наконечника: прямой или прогнутый внутрь (вогнутая стрелка «barbed»)."""
        c = getattr(st, "arrow_concave", 0.0)
        if c <= 1e-6:
            return [end]
        m = [(tip[0] + end[0]) * 0.5 - n[0] * sign * hw * c, (tip[1] + end[1]) * 0.5 - n[1] * sign * hw * c]
        return [m, end]

    if kind in ("filled", "hollow", "barbed", "half"):
        notch = getattr(st, "arrow_notch", 0.0)
        back = [base[0] + d[0] * ln * notch, base[1] + d[1] * ln * notch]
        if kind == "half":                                       # полустрелка: бок только с одной стороны
            poly = [tip] + side(a, 1.0) + [back]
        else:
            poly = [tip] + side(a, 1.0) + ([back] if notch > 1e-6 else []) + side(b, -1.0)[::-1]
        if kind == "hollow":
            groups.setdefault(thin, []).append(poly + [tip])
        else:
            fills.append(poly)
    elif kind == "open":
        groups.setdefault(thin, []).append([a, tip, b])
    elif kind == "tick":
        ang = math.radians(getattr(st, "tick_angle", 45.0))
        c, s_ = math.cos(ang), math.sin(ang)
        u = [d[0] * c - d[1] * s_, d[0] * s_ + d[1] * c]
        h = ln * getattr(st, "tick_len", 0.6)
        groups.setdefault((st.w_thick, None, col), []).append(
            [[tip[0] - u[0] * h, tip[1] - u[1] * h], [tip[0] + u[0] * h, tip[1] + u[1] * h]])
    elif kind == "box":                                          # квадратный ограничитель
        r = ln * 0.30
        sq = [[tip[0] + d[0] * r * sx + n[0] * r * sy, tip[1] + d[1] * r * sx + n[1] * r * sy]
              for sx, sy in ((-1, -1), (-1, 1), (1, 1), (1, -1))]
        fills.append(sq)
    else:                                                        # точка: закрашенная или контурная
        r = ln * getattr(st, "dot_r", 0.22)
        ring = [[tip[0] + r * math.cos(t), tip[1] + r * math.sin(t)] for t in (i * math.pi / 8 for i in range(16))]
        if kind == "dot_hollow":
            groups.setdefault(thin, []).append(ring + ring[:1])
        else:
            fills.append(ring)


def _chain(segs: list, eps: float = 1e-3) -> list:
    """Сплошные рёбра, сходящиеся в узле ровно по два, склеить в одну ломаную.

    Каждое ребро — отдельный отрезок, и в углу встречаются два торца. При концах «butt» (так рисует часть CAD)
    внешний угол остаётся выщербленным на полпера. В одной ломаной угол рисуется соединением линий (joinstyle),
    и контур замкнут. Узел, где сходятся три ребра и больше (Т-стык), не склеивается: там торец и так под пером
    соседа. Эталон не трогается — он по-прежнему по рёбрам, это только отрисовка. eps в мм листа."""
    key = lambda q: (round(q[0] / eps), round(q[1] / eps))
    segs = [list(s) for s in segs if len(s) > 1]
    deg: dict[tuple, list] = {}
    for n, s in enumerate(segs):
        k0, k1 = key(s[0]), key(s[-1])
        if k0 == k1:
            continue                                             # замкнутое (окружность): уже одна ломаная
        deg.setdefault(k0, []).append(n)
        deg.setdefault(k1, []).append(n)
    used = [False] * len(segs)
    out = []

    def grow(path, tail_key):
        while True:
            nb = deg.get(tail_key, [])
            if len(nb) != 2:
                return path
            nxt = next((m for m in nb if not used[m]), None)
            if nxt is None:
                return path
            used[nxt] = True
            s = segs[nxt]
            if key(s[0]) == tail_key:
                path = path + s[1:]
                tail_key = key(s[-1])
            else:
                path = path + s[::-1][1:]
                tail_key = key(s[0])

    for n, s in enumerate(segs):
        if used[n]:
            continue
        used[n] = True
        path = grow(s, key(s[-1]))
        back = grow(path[::-1], key(path[0]))                    # в обе стороны от стартового ребра
        if len(back) > 2 and key(back[0]) == key(back[-1]):
            back = back + [back[1]]                              # замкнутый контур: стык в начале тоже соединением
        out.append(back)
    return out


def _with_gaps(pts: list, gaps: list) -> list:
    """Ломаная без долей gaps: там, где линию перекрывает размерное число, она прерывается."""
    n = len(pts) - 1
    if n < 1:
        return [pts]

    def at(t):
        u = max(0.0, min(1.0, t)) * n
        i = min(int(u), n - 1)
        f = u - i
        a, b = pts[i], pts[i + 1]
        return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]

    out, prev = [], 0.0
    for lo, hi in gaps:
        if lo > prev:
            inner = [q for i, q in enumerate(pts) if prev < i / n < lo]
            out.append([at(prev)] + inner + [at(lo)])
        prev = max(prev, hi)
    if prev < 1.0:
        inner = [q for i, q in enumerate(pts) if prev < i / n < 1.0]
        out.append([at(prev)] + inner + [pts[-1]])
    return [q for q in out if len(q) > 1]
