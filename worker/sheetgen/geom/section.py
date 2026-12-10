# -*- coding: utf-8 -*-
"""
Простой разрез: плоскость перпендикулярна направлению взгляда, ближняя к наблюдателю часть снята.
Возвращает видимые линии оставшегося тела + hatch_region (контуры сечения, первый контур грани внешний,
остальные — пустоты). Штриховые линии в разрезе не показываются (ISO 128, ГОСТ 2.305).
Обход рёбер контура — BRepTools_WireExplorer: TopExp_Explorer отдаёт рёбра не по связности, и полигон
сечения выходит самопересекающимся (грабли из cad-3dto2d).
"""
from __future__ import annotations

import math

from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepLib import BRepLib
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Plane
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .brep import Cylinder
from .hlr import project, to_view_2d
from .occ_io import volume

Vec3 = tuple[float, float, float]


def choose_depth(cyls: list[Cylinder], box: tuple, z: Vec3, shape=None) -> tuple[float, float] | None:
    """Положение секущей плоскости вдоль z (координата вида) и её оценка. Кандидаты — плоскости через оси
    отверстий, лежащие поперёк взгляда; оценка = суммарная длина отверстий, разрезаемых вдоль оси.
    None — внутри нечего показывать."""
    k = max(range(3), key=lambda i: abs(z[i]))
    sign = 1.0 if z[k] > 0 else -1.0
    inner = [c for c in cyls if c.internal and c.radius > 0 and abs(c.axis[k]) < 0.05]
    through = [c for c in cyls if c.internal and abs(c.axis[k]) > 0.95]         # отверстия вдоль взгляда: плоскость должна пройти по оси
    cands: dict[float, float] = {}
    tol = max(box[3 + k] - box[k], 1e-6) * 5e-3
    lo_k, hi_k = box[k], box[3 + k]
    # Полукруглые концы паза — два полуцилиндра одного радиуса на одной линии вдоль k. Плоскость через ось одного
    # конца режет паз у самого края детали: у плиты p01666 разрез прошёл в 10 мм от края по скруглениям углов, и в
    # нём вышла длина 338,3 при 340. Такая пара — один паз: плоскость через его середину.
    half = [c for c in inner if getattr(c, "angle_cover", 2 * math.pi) <= math.pi + 0.3] if shape is not None else []
    used = set()
    clf = None
    if half:
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.TopAbs import TopAbs_OUT
        clf = BRepClass3d_SolidClassifier(shape)

    def void_between(a, b):
        # концы одного паза: посередине между ними пустота; у концов разных пазов между ними металл
        vm = 0.5 * (a.v_min + a.v_max)
        q = [0.5 * (a.point[i] + b.point[i]) + a.axis[i] * vm for i in range(3)]
        clf.Perform(gp_Pnt(*q), 1e-6)
        return clf.State() == TopAbs_OUT
    for i, a in enumerate(half):
        if id(a) in used:
            continue
        ax = max(range(3), key=lambda q: abs(a.axis[q]))
        j = 3 - k - ax
        mate = None
        for b in half[i + 1:]:
            if id(b) in used or abs(b.radius - a.radius) > tol or max(range(3), key=lambda q: abs(b.axis[q])) != ax:
                continue
            if abs(b.point[j] - a.point[j]) > tol or abs(b.point[k] - a.point[k]) <= 2 * a.radius or not void_between(a, b):
                continue
            if mate is None or abs(b.point[k] - a.point[k]) < abs(mate.point[k] - a.point[k]):
                mate = b
        if mate is None:
            continue
        used.update((id(a), id(mate)))
        mid = 0.5 * (a.point[k] + mate.point[k])
        d = sign * mid
        key = next((q for q in cands if abs(q - d) < tol), d)
        cands[key] = cands.get(key, 0.0) + sum((c.v_max - c.v_min) * max(c.radius, 1e-3) for c in (a, mate))
    for c in inner:
        if id(c) in used:
            continue
        if min(abs(c.point[k] - lo_k), abs(c.point[k] - hi_k)) < 0.02 * (hi_k - lo_k):
            continue                                            # плоскость у самой стенки: разрез покажет сплошной брусок
        d = sign * c.point[k]
        key = next((q for q in cands if abs(q - d) < tol), d)
        # вклад — площадь продольного сечения отверстия (длина × радиус), а не одна длина: иначе длинное
        # отверстие ⌀1 перевешивало главную расточку, и разрез проходил в 0,5 мм от стенки мимо всего внутреннего
        cands[key] = cands.get(key, 0.0) + (c.v_max - c.v_min) * max(c.radius, 1e-3)
    if not cands:
        if not through:
            return None
        return sign * 0.5 * (box[k] + box[3 + k]), 0.0
    d, score = max(cands.items(), key=lambda kv: kv[1])
    return d, score


def make_section(shape, z: Vec3, x: Vec3, depth: float, box: tuple, size: float, poly: bool = False,
                 ribs: list | None = None, rot_axis: tuple | None = None) -> list[dict] | None:
    """depth — координата плоскости вдоль z в кадре вида (наблюдатель со стороны +z). rot_axis — (точка,
    направление) оси тела вращения: для него есть запасной путь, если снять половину тела не удалось."""
    prims = _cut_section(shape, z, x, depth, box, size, poly, ribs)
    if prims is None and rot_axis is not None:
        prims = _plane_section(shape, z, x, depth, size, poly, rot_axis)
    return prims


def _cut_section(shape, z, x, depth, box, size, poly, ribs):
    k = max(range(3), key=lambda i: abs(z[i]))
    sign = 1.0 if z[k] > 0 else -1.0
    pad = 2.0 * size + 10.0
    lo = [box[i] - pad for i in range(3)]
    hi = [box[3 + i] + pad for i in range(3)]
    plane = sign * depth                                   # положение плоскости по оси модели
    if sign > 0:
        lo[k] = plane
    else:
        hi[k] = plane
    if hi[k] - lo[k] < 1e-6:
        return None
    half = BRepPrimAPI_MakeBox(gp_Pnt(*lo), hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]).Shape()
    try:
        cut = BRepAlgoAPI_Cut(shape, half)
        cut.Build()
        if not cut.IsDone():
            return None
        rest = cut.Shape()
        # На части тел вырез «удаётся», но отдаёт пустое тело (ствол p05486: конус врезания с обрывками нарезов).
        # Порог — именно пустота: плоскость у дальней стенки законно оставляет малую долю тела (кронштейн p04363).
        if volume(rest) <= 1e-6 * volume(shape):
            return None
    except Exception:
        return None

    prims = [p for p in project(rest, z, x, size, poly=poly) if p["style"] == "visible"]
    if not prims:
        return None
    defl = max(size * 2e-4, 0.01)
    regions = []
    exp = TopExp_Explorer(rest, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        exp.Next()
        try:
            ad = BRepAdaptor_Surface(face)
            if ad.GetType() != GeomAbs_Plane:
                continue
            pl = ad.Plane()
            n = pl.Axis().Direction()
            if abs(n.X() * z[0] + n.Y() * z[1] + n.Z() * z[2]) < 0.99:
                continue
            loc = pl.Location()
            if abs(loc.X() * z[0] + loc.Y() * z[1] + loc.Z() * z[2] - depth) > max(size * 1e-3, 0.05):
                continue                                   # булева операция может сдвинуть грань на доли мм
            loops = _face_loops(face, z, x, defl)
            if loops:
                regions.append({"type": "hatch_region", "loops": loops})
        except Exception:
            continue
    if ribs:
        regions = _drop_ribs(regions, ribs, z, x, depth, defl)
    if not regions:
        return None
    regions, region = _merge_regions(regions, defl)
    if region is not None:
        prims = _clip_inside(prims, region, max(size * 1e-3, defl))
    return prims + regions


def _drop_ribs(regions: list[dict], ribs: list, z: Vec3, x: Vec3, depth: float, defl: float) -> list[dict]:
    """Убрать из штриховки рёбра, рассечённые вдоль (ГОСТ 2.305 п. 6.5, ISO 128-50).

    Ребро рассечено вдоль, когда плоскость разреза параллельна его широким граням и проходит между ними:
    тогда в сечении видна вся стенка целиком, и её по стандарту показывают нерассечённой. Контур ребра при
    этом остаётся — он приходит из проекции оставшегося тела, убирается только штриховка."""
    try:
        from shapely.geometry import Polygon, MultiPolygon
        from shapely.ops import unary_union
    except ImportError:
        return regions
    subs = []
    for r in ribs:
        s = sum(r["n"][i] * z[i] for i in range(3))
        if abs(s) < 0.98:
            continue                                   # рассечено поперёк: тонкая полоска, её штрихуют
        c1, c2 = sorted((s * r["w1"], s * r["w2"]))
        if not (c1 + 1e-6 < depth < c2 - 1e-6):
            continue                                   # плоскость не проходит через стенку
        loops = _face_loops(r["face"], z, x, defl)
        if not loops:
            continue
        try:
            q = Polygon(loops[0], loops[1:]).buffer(0)
            if not q.is_empty:
                subs.append(q)
        except Exception:
            continue
    if not subs:
        return regions
    sub = unary_union(subs)
    out = []
    eps = (defl * 8.0) ** 2
    for reg in regions:
        lp = reg["loops"]
        try:
            poly = Polygon(lp[0], lp[1:]).buffer(0)
            rest = poly.difference(sub)
        except Exception:
            out.append(reg)
            continue
        if rest.is_empty:
            continue
        for q in (rest.geoms if isinstance(rest, MultiPolygon) else [rest]):
            if q.area < eps:
                continue
            out.append({"type": "hatch_region",
                        "loops": [[list(c) for c in q.exterior.coords[:-1]]] +
                                 [[list(c) for c in h.coords[:-1]] for h in q.interiors]})
    return out


def _ensure_pcurves(wire, face) -> None:
    """Достроить 2D-кривые рёбер на плоской грани. Булева операция оставляет рёбра без них, и тогда
    BRepTools_WireExplorer не видит в контуре ни одного ребра, а сечение молча выходит пустым."""
    try:
        exp = TopExp_Explorer(wire, TopAbs_EDGE)
        while exp.More():
            BRepLib.BuildPCurveForEdgeOnPlane_s(TopoDS.Edge_s(exp.Current()), face)
            exp.Next()
    except Exception:
        pass


def _face_loops(face, z: Vec3, x: Vec3, defl: float) -> list[list[list[float]]]:
    outer = BRepTools.OuterWire_s(face)
    loops, first = [], None
    wexp = TopExp_Explorer(face, TopAbs_WIRE)
    while wexp.More():
        wire = TopoDS.Wire_s(wexp.Current())
        wexp.Next()
        _ensure_pcurves(wire, face)                          # после булевой операции 2D-кривых может не быть
        pts: list[list[float]] = []
        eexp = BRepTools_WireExplorer(wire, face)
        while eexp.More():
            edge = eexp.Current()
            try:
                crv = BRepAdaptor_Curve(edge)
                disc = GCPnts_QuasiUniformDeflection(crv, defl)
                if disc.IsDone():
                    seg = [list(to_view_2d((disc.Value(i).X(), disc.Value(i).Y(), disc.Value(i).Z()), z, x))
                           for i in range(1, disc.NbPoints() + 1)]
                    if edge.Orientation() == TopAbs_REVERSED:
                        seg = seg[::-1]
                    if pts and seg and math.dist(pts[-1], seg[0]) > math.dist(pts[-1], seg[-1]):
                        seg = seg[::-1]
                    pts.extend(seg if not pts else seg[1:])
            except Exception:
                pass
            eexp.Next()
        # Сцеплять рёбра по концам в обход WireExplorer нельзя: у повреждённого булевой операцией контура
        # петли сливаются в одну, и сечение выходит заштрихованным насквозь — труба притворяется прутком.
        # Лучше не построить сечение вовсе: несуществующий разрез честнее неверного.
        if len(pts) >= 3:
            if wire.IsSame(outer):
                first = pts
            else:
                loops.append(pts)
    return ([first] + loops) if first else loops


def _plane_section(shape, z: Vec3, x: Vec3, depth: float, size: float, poly: bool, rot_axis: tuple):
    """Разрез тела вращения без снятия половины тела. Булева операция на части тел не может отрезать половину
    (ствол p05486 — ни при каком сдвиге плоскости), и лист выходил без разреза: канал, патронник и конусы
    оставались штриховыми и без размеров. Контур сечения берётся пересечением тела с плоскостью: кривые на
    плоскости строятся и там, где вырез ломается, теряются лишь отдельные рёбра — разрывы до 0,5 % габарита
    замыкаются отрезками. Линии за плоскостью у тела вращения — это проекция целого тела, в которой штриховые
    становятся видимыми; внутри сечения линий нет.

    Сечение проверяется по теореме Паппа — Гульдина: половина сечения по одну сторону оси, обёрнутая вокруг
    оси, должна дать объём тела. Контур, сцепленный неверно (труба, ставшая прутком), даёт другой объём —
    такой разрез не строится: несуществующий разрез честнее неверного."""
    try:
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
        from OCP.gp import gp_Dir, gp_Pln
        from shapely.geometry import LineString, MultiPolygon, Point, Polygon
        k = max(range(3), key=lambda i: abs(z[i]))
        sign = 1.0 if z[k] > 0 else -1.0
        o = [0.0, 0.0, 0.0]
        o[k] = sign * depth
        sec = BRepAlgoAPI_Section(shape, gp_Pln(gp_Pnt(*o), gp_Dir(*z)))
        sec.Build()
        if not sec.IsDone():
            return None
        defl = max(size * 2e-4, 0.01)
        segs = []
        exp = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
        while exp.More():
            try:
                crv = BRepAdaptor_Curve(TopoDS.Edge_s(exp.Current()))
                disc = GCPnts_QuasiUniformDeflection(crv, defl)
                if disc.IsDone() and disc.NbPoints() >= 2:
                    segs.append([list(to_view_2d((disc.Value(i).X(), disc.Value(i).Y(), disc.Value(i).Z()), z, x))
                                 for i in range(1, disc.NbPoints() + 1)])
            except Exception:
                pass
            exp.Next()
        region = None
        for lp in _chain_loops(segs, 5e-3 * size):
            q = Polygon(lp).buffer(0)
            if q.is_empty:
                continue
            region = q if region is None else region.symmetric_difference(q)   # вложенные контуры — пустоты
        if region is None or region.is_empty:
            return None
        a0 = to_view_2d(rot_axis[0], z, x)
        a1 = to_view_2d(tuple(rot_axis[0][i] + rot_axis[1][i] for i in range(3)), z, x)
        dx, dy = a1[0] - a0[0], a1[1] - a0[1]
        big = 1e6
        axis_line = LineString([(a0[0] - big * dx, a0[1] - big * dy), (a0[0] + big * dx, a0[1] + big * dy)])
        vol = volume(shape)
        best = None
        for side in (1.0, -1.0):
            nx, ny = -dy * side * big, dx * side * big
            half_plane = Polygon([(a0[0] - big * dx, a0[1] - big * dy), (a0[0] + big * dx, a0[1] + big * dy),
                                  (a0[0] + big * dx + nx, a0[1] + big * dy + ny),
                                  (a0[0] - big * dx + nx, a0[1] - big * dy + ny)])
            half = region.intersection(half_plane)
            if half.is_empty:
                continue
            err = abs(2.0 * math.pi * half.area * axis_line.distance(half.centroid) - vol) / max(vol, 1e-9)
            best = err if best is None else min(best, err)
        if best is None or best > 0.08:
            return None
        regions = []
        for q in (region.geoms if isinstance(region, MultiPolygon) else [region]):
            if q.area < (defl * 8.0) ** 2:
                continue
            regions.append({"type": "hatch_region",
                            "loops": [[list(c) for c in q.exterior.coords[:-1]]] +
                                     [[list(c) for c in h.coords[:-1]] for h in q.interiors]})
        if not regions:
            return None
        inner = region.buffer(-2e-3 * size)
        prims = []
        for p in project(shape, z, x, size, poly=poly):
            if p["style"] not in ("visible", "hidden"):
                continue
            pts = _samples(p)
            if pts and sum(inner.contains(Point(q)) for q in pts) * 2 > len(pts):
                continue                                   # линия внутри сечения: там плоскость разреза
            q = dict(p)
            q["style"] = "visible"
            prims.append(q)
        return prims + regions if prims else None
    except Exception:
        return None


def _samples(p: dict) -> list:
    t = p["type"]
    if t == "line":
        a, b = p["p0"], p["p1"]
        return [(a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])) for f in (0.25, 0.5, 0.75)]
    if t in ("arc", "circle"):
        c, r = p["c"], p["r"]
        a0 = p.get("a0", 0.0)
        span = ((p["a1"] - a0) % 360.0 or 360.0) if t == "arc" else 360.0
        return [(c[0] + r * math.cos(math.radians(a0 + f * span)), c[1] + r * math.sin(math.radians(a0 + f * span)))
                for f in (0.25, 0.5, 0.75)]
    if t == "polyline" and p["pts"]:
        pts = p["pts"]
        return [tuple(pts[i]) for i in (len(pts) // 4, len(pts) // 2, 3 * len(pts) // 4)]
    return []


def _chain_loops(segs: list, gap: float) -> list:
    """Сцепить полилинии сечения в замкнутые контуры: к концу цепочки присоединяется ближайший свободный конец,
    разрыв не больше gap закрывается отрезком."""
    tol = gap * 1e-3
    free = [list(s) for s in segs if len(s) >= 2]
    loops = []
    while free:
        cur = free.pop(0)
        while True:
            end = cur[-1]
            d_close = math.dist(end, cur[0])
            if len(cur) > 2 and d_close <= tol:
                break
            best, bi, rev = None, -1, False
            for i, s in enumerate(free):
                for r_, pt in ((False, s[0]), (True, s[-1])):
                    d = math.dist(end, pt)
                    if best is None or d < best:
                        best, bi, rev = d, i, r_
            if best is None or best > gap or (len(cur) > 2 and d_close <= best):
                break
            s = free.pop(bi)
            s = s[::-1] if rev else s
            cur.extend(s[1:] if best <= tol else s)
        if len(cur) >= 3 and math.dist(cur[-1], cur[0]) <= gap:
            loops.append(cur)
    return loops


def _merge_regions(regions: list, defl: float):
    """Сечение — одна область штриховки на каждый сплошной кусок. Булева операция на части тел отдаёт грань
    сечения задвоенной или кусками (заглушка p00015 с неудачной заливкой резьбы — 15 кусков, каждый дважды), и
    штриховка шла дважды со сдвигом — выглядела рваной. Куски объединяются; возвращается и общий контур."""
    try:
        from shapely.geometry import MultiPolygon, Polygon
        from shapely.ops import unary_union
        polys = []
        for r in regions:
            lp = r["loops"]
            q = Polygon(lp[0], lp[1:]).buffer(0)
            if not q.is_empty:
                polys.append(q)
        if not polys:
            return regions, None
        u = unary_union([q.buffer(defl * 0.5) for q in polys]).buffer(-defl * 0.5)
        out = []
        for q in (u.geoms if isinstance(u, MultiPolygon) else [u]):
            if q.is_empty or q.area < (defl * 8.0) ** 2:
                continue
            out.append({"type": "hatch_region",
                        "loops": [[list(c) for c in q.exterior.coords[:-1]]] +
                                 [[list(c) for c in h.coords[:-1]] for h in q.interiors]})
        return (out or regions), u
    except Exception:
        return regions, None


def _clip_inside(prims: list, region, tol: float) -> list:
    """Линии внутри сечения не рисуются: плоскость разреза — ближайшая к наблюдателю, за ней ничего не видно. Такие
    линии оставались от швов между кусками грани сечения и от рёбер за плоскостью — поперёк штриховки."""
    try:
        from shapely.geometry import LineString, MultiLineString
        inner = region.buffer(-tol)
        if inner.is_empty:
            return prims
        out = []
        for p in prims:
            t = p["type"]
            if t == "line":
                pts = [p["p0"], p["p1"]]
            elif t == "polyline":
                pts = p["pts"]
            elif t in ("arc", "circle"):
                c, r = p["c"], p["r"]
                a0 = p.get("a0", 0.0)
                span = ((p["a1"] - a0) % 360.0 or 360.0) if t == "arc" else 360.0
                n = max(8, int(span / 5))
                pts = [[c[0] + r * math.cos(math.radians(a0 + span * i / n)),
                        c[1] + r * math.sin(math.radians(a0 + span * i / n))] for i in range(n + 1)]
            else:
                out.append(p)
                continue
            ls = LineString(pts)
            if not ls.intersects(inner):
                out.append(p)
                continue
            rest = ls.difference(inner)
            if rest.is_empty:
                continue
            for g in (rest.geoms if isinstance(rest, MultiLineString) else [rest]):
                cs = [list(c) for c in g.coords]
                if len(cs) < 2 or g.length < tol:
                    continue
                q = {k: v for k, v in p.items() if k not in ("p0", "p1", "pts", "c", "r", "a0", "a1")}
                if len(cs) == 2:
                    q.update(type="line", p0=cs[0], p1=cs[1])
                else:
                    q.update(type="polyline", pts=cs)
                out.append(q)
        return out
    except Exception:
        return prims
