# -*- coding: utf-8 -*-
"""
Проекция тела с удалением невидимых линий (HLR OpenCASCADE) → примитивы вида в мм.

Кадр вида: z — направление НА наблюдателя, x — вправо по экрану, y = z × x — вверх.
Примитивы в формате pseudo_blueprint (блок 2), чтобы по видам сразу считалась наша метрика:
    {"type": "line", "p0", "p1"} | {"type": "circle", "c", "r"} | {"type": "arc", "c", "r", "a0", "a1"} (против
    часовой от a0 к a1, градусы) | {"type": "polyline", "pts"};  у каждого style: visible | hidden и
    edge: sharp (ребро излома) | outline (очерк кривой поверхности) | smooth (касательное ребро).
"""
from __future__ import annotations

import math

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape, HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .merge import merge_view

Vec3 = tuple[float, float, float]

# (метод HLRToShape, style, edge)
_PARTS = (("VCompound", "visible", "sharp"), ("OutLineVCompound", "visible", "outline"),
          ("Rg1LineVCompound", "visible", "smooth"), ("HCompound", "hidden", "sharp"),
          ("OutLineHCompound", "hidden", "outline"), ("Rg1LineHCompound", "hidden", "smooth"))


def view_y(z: Vec3, x: Vec3) -> Vec3:
    return (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])


def to_view_2d(p: Vec3, z: Vec3, x: Vec3) -> tuple[float, float]:
    y = view_y(z, x)
    return (p[0] * x[0] + p[1] * x[1] + p[2] * x[2], p[0] * y[0] + p[1] * y[1] + p[2] * y[2])


def project(shape, z: Vec3, x: Vec3, size: float, poly: bool = False, smooth: bool = True) -> list[dict]:
    """Примитивы вида. size — габарит детали, от него считаются допуски. poly=True — полигональный
    HLR по сетке: быстрее на телах со сплайнами, но окружности и дуги приходят ломаными."""
    ax = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*z), gp_Dir(*x))
    if poly:
        BRepMesh_IncrementalMesh(shape, max(size * 2e-3, 0.02), False, 0.3, True)
        algo = HLRBRep_PolyAlgo()
        algo.Load(shape)
        algo.Projector(HLRAlgo_Projector(ax))
        algo.Update()
        out = HLRBRep_PolyHLRToShape()
        out.Update(algo)
    else:
        algo = HLRBRep_Algo()
        algo.Add(shape)
        algo.Projector(HLRAlgo_Projector(ax))
        algo.Update()
        algo.Hide()
        out = HLRBRep_HLRToShape(algo)

    defl = max(size * 2e-4, 0.01)
    prims: list[dict] = []
    # Проекция габарита тела: всё настоящее ребро лежит внутри. HLR на части сплайновых поверхностей отдаёт очерк
    # с точками за десятки метров от детали (−58 744 мм у детали в 510 мм) — вид раздувается, и раскладка уводит
    # лист в 1:20 с деталью в точку. Такие рёбра отбрасываются.
    lim = _view_limits(shape, z, x, size)
    for method, style, kind in _PARTS:
        if kind == "smooth" and not smooth:
            continue
        try:
            comp = getattr(out, method)()
        except Exception:
            continue
        if comp is None or comp.IsNull():
            continue
        BRepLib.BuildCurves3d_s(comp)
        exp = TopExp_Explorer(comp, TopAbs_EDGE)
        while exp.More():
            p = _edge_to_prim(TopoDS.Edge_s(exp.Current()), defl)
            if p is not None and (lim is None or _inside(p, lim)):
                p["style"], p["edge"] = style, kind
                prims.append(p)
            exp.Next()
    return merge_view(prims, size)


def _view_limits(shape, z, x, size: float):
    try:
        from .occ_io import bbox
        b = bbox(shape)
    except Exception:
        return None
    pts = [to_view_2d((b[i], b[1 + j], b[2 + k]), z, x) for i in (0, 3) for j in (0, 3) for k in (0, 3)]
    m = 0.02 * size + 1e-3
    return (min(q[0] for q in pts) - m, min(q[1] for q in pts) - m, max(q[0] for q in pts) + m, max(q[1] for q in pts) + m)


def _inside(p: dict, lim) -> bool:
    t = p["type"]
    if t == "line":
        pts = [p["p0"], p["p1"]]
    elif t == "polyline":
        pts = p["pts"]
    elif t == "circle":
        pts = [[p["c"][0] - p["r"], p["c"][1]], [p["c"][0] + p["r"], p["c"][1]], [p["c"][0], p["c"][1] - p["r"]], [p["c"][0], p["c"][1] + p["r"]]]
    else:
        pts = arc_points(p, 8)
    return all(lim[0] <= q[0] <= lim[2] and lim[1] <= q[1] <= lim[3] for q in pts)


def _edge_to_prim(edge, defl: float) -> dict | None:
    try:
        crv = BRepAdaptor_Curve(edge)
        t = crv.GetType()
        u1, u2 = crv.FirstParameter(), crv.LastParameter()
        if t == GeomAbs_Line:
            a, b = crv.Value(u1), crv.Value(u2)
            if a.Distance(b) < 1e-7:
                return None
            return {"type": "line", "p0": [a.X(), a.Y()], "p1": [b.X(), b.Y()]}
        if t == GeomAbs_Circle:
            circ = crv.Circle()
            c, r = circ.Location(), circ.Radius()
            if abs(abs(circ.Axis().Direction().Z()) - 1.0) < 1e-6:          # окружность в плоскости вида
                if abs(abs(u2 - u1) - 2 * math.pi) < 1e-6:
                    return {"type": "circle", "c": [c.X(), c.Y()], "r": r}
                a0, am, a1 = (_angle(crv.Value(u), c) for u in (u1, 0.5 * (u1 + u2), u2))
                if (am - a0) % 360.0 > (a1 - a0) % 360.0:                     # параметр идёт по часовой
                    a0, a1 = a1, a0
                return {"type": "arc", "c": [c.X(), c.Y()], "r": r, "a0": a0, "a1": a1}
        disc = GCPnts_QuasiUniformDeflection(crv, defl)
        if disc.IsDone() and disc.NbPoints() >= 2:
            pts = [[disc.Value(i).X(), disc.Value(i).Y()] for i in range(1, disc.NbPoints() + 1)]
            if len(pts) == 2:
                if math.dist(pts[0], pts[1]) < 1e-7:
                    return None
                return {"type": "line", "p0": pts[0], "p1": pts[1]}
            return {"type": "polyline", "pts": pts}
    except Exception:
        return None
    return None


def _angle(p, c) -> float:
    return math.degrees(math.atan2(p.Y() - c.Y(), p.X() - c.X())) % 360.0


def prims_bbox(prims: list[dict]) -> tuple[float, float, float, float] | None:
    xs, ys = [], []
    for p in prims:
        t = p["type"]
        if t == "line":
            xs += [p["p0"][0], p["p1"][0]]; ys += [p["p0"][1], p["p1"][1]]
        elif t == "circle":
            xs += [p["c"][0] - p["r"], p["c"][0] + p["r"]]; ys += [p["c"][1] - p["r"], p["c"][1] + p["r"]]
        elif t == "arc":
            for q in arc_points(p, 12):
                xs.append(q[0]); ys.append(q[1])
        elif t == "polyline":
            xs += [q[0] for q in p["pts"]]; ys += [q[1] for q in p["pts"]]
        elif t == "hatch_region":
            for lp in p["loops"]:
                xs += [q[0] for q in lp]; ys += [q[1] for q in lp]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def arc_points(p: dict, n: int = 24) -> list[list[float]]:
    span = (p["a1"] - p["a0"]) % 360.0 or 360.0
    k = max(2, int(n * span / 360.0) + 1)
    return [[p["c"][0] + p["r"] * math.cos(math.radians(p["a0"] + span * i / (k - 1))),
             p["c"][1] + p["r"] * math.sin(math.radians(p["a0"] + span * i / (k - 1)))] for i in range(k)]
