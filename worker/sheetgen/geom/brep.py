# -*- coding: utf-8 -*-
"""Разбор граней тела: плоские грани (для главных осей и уровней), цилиндры и конусы (оси,
отверстия). Логика цилиндров перенесена из cad-3dto2d/annotations/cylinders.py без pydantic."""
from __future__ import annotations

import math
from dataclasses import dataclass

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import (GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_Cone, GeomAbs_Cylinder,
                         GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus)
from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class Cylinder:
    point: Vec3           # точка на оси (проекция начала координат на ось)
    axis: Vec3            # единичное направление, знак канонический
    radius: float
    v_min: float          # протяжённость вдоль оси относительно point
    v_max: float
    angle_span: float     # суммарный угол по всем кускам грани, рад
    internal: bool        # отверстие (материал снаружи поверхности)
    conical: bool = False
    r_min: float = 0.0    # радиусы торцов: у конуса radius — опорный и ни одному торцу не равен
    r_max: float = 0.0
    pieces: int = 1       # из скольких граней склеена поверхность
    angle_total: float = 0.0   # суммарный угол по всем кускам без ограничения 2π: у резьбы он много больше
    helical: bool = False      # у кусков есть винтовые кромки: полоска витка, а не кольцевой поясок
    angle_cover: float = 0.0   # охват по окружности — объединение угловых интервалов кусков, не больше 2π
    semi_angle: float = 0.0    # у конуса — полуугол при вершине, рад
    v_rmax: float = 0.0        # у конуса — положение вдоль оси (как v_min/v_max) торца с радиусом r_max

    @property
    def full(self) -> bool:
        return self.angle_span >= 5.5

    def axis_points(self) -> tuple[Vec3, Vec3]:
        p, a = self.point, self.axis
        return (tuple(p[i] + a[i] * self.v_min for i in range(3)),
                tuple(p[i] + a[i] * self.v_max for i in range(3)))


def faces(shape):
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        yield TopoDS.Face_s(exp.Current())
        exp.Next()


def _area(face) -> float:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return abs(props.Mass())


def _canonical(d: Vec3) -> tuple[Vec3, float]:
    for c in d:
        if abs(c) > 1e-9:
            return (d, 1.0) if c > 0 else ((-d[0], -d[1], -d[2]), -1.0)
    return d, 1.0


def face_stats(shape) -> dict:
    """Счётчики граней по типам: дескриптор сложности и фильтр сплайнов."""
    names = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone", GeomAbs_Torus: "torus",
             GeomAbs_Sphere: "sphere", GeomAbs_BSplineSurface: "bspline", GeomAbs_BezierSurface: "bspline"}
    out = {"n_faces": 0, "plane": 0, "cylinder": 0, "cone": 0, "torus": 0, "sphere": 0, "bspline": 0, "other": 0}
    for f in faces(shape):
        out["n_faces"] += 1
        try:
            out[names.get(BRepAdaptor_Surface(f).GetType(), "other")] += 1
        except Exception:
            out["other"] += 1
    return out


def direction_votes(shape) -> list[tuple[Vec3, float]]:
    """Направления, по которым деталь «построена»: нормали плоских граней и оси цилиндров,
    вес = площадь грани. Знак канонический, близкие направления склеены."""
    votes: list[list] = []
    for f in faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            t = ad.GetType()
            if t == GeomAbs_Plane:
                d = ad.Plane().Axis().Direction()
            elif t == GeomAbs_Cylinder:
                d = ad.Cylinder().Axis().Direction()
            elif t == GeomAbs_Cone:
                d = ad.Cone().Axis().Direction()
            else:
                continue
            v, _ = _canonical((d.X(), d.Y(), d.Z()))
            w = _area(f)
        except Exception:
            continue
        for item in votes:
            if abs(sum(a * b for a, b in zip(item[0], v))) > 0.9994:      # ~2°
                item[1] += w
                break
        else:
            votes.append([v, w])
    return sorted(((tuple(v), w) for v, w in votes), key=lambda t: -t[1])


def principal_frame(shape) -> tuple[Vec3, Vec3, Vec3]:
    """Три взаимно перпендикулярных направления с наибольшей суммарной площадью граней.
    У детали, построенной по осям модели, это сами оси модели."""
    votes = direction_votes(shape)
    ex, ey, ez = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    if not votes:
        return ex, ey, ez
    total = sum(w for _, w in votes)
    on_axes = sum(w for v, w in votes if max(abs(c) for c in v) > 0.9994)
    if on_axes >= 0.6 * total:                       # деталь и так стоит по осям
        return ex, ey, ez
    d1 = votes[0][0]
    d2 = next((v for v, _ in votes[1:] if abs(sum(a * b for a, b in zip(d1, v))) < 0.035), None)
    if d2 is None:
        helper = ex if abs(d1[0]) < 0.9 else ey
        d2 = _unit(_cross(d1, helper))
    d2 = _unit(tuple(b - sum(a * c for a, c in zip(d1, d2)) * a for a, b in zip(d1, d2)))
    d3 = _unit(_cross(d1, d2))
    return d1, d2, d3


def align_to_frame(shape, frame: tuple[Vec3, Vec3, Vec3]):
    """Повернуть тело так, чтобы направления frame стали осями X, Y, Z."""
    d1, d2, d3 = frame
    if d1 == (1.0, 0.0, 0.0) and d2 == (0.0, 1.0, 0.0):
        return shape
    src = gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(*d3), gp_Dir(*d1))
    dst = gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1), gp_Dir(1, 0, 0))
    trsf = gp_Trsf()
    trsf.SetDisplacement(src, dst)
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def planar_area_by_axis(shape) -> dict[int, float]:
    """Суммарная площадь плоских граней с нормалью вдоль каждой оси (после align_to_frame)."""
    areas = {0: 0.0, 1: 0.0, 2: 0.0}
    for f in faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            if ad.GetType() != GeomAbs_Plane:
                continue
            n = ad.Plane().Axis().Direction()
            nv = (abs(n.X()), abs(n.Y()), abs(n.Z()))
            k = max(range(3), key=lambda i: nv[i])
            if nv[k] >= 0.9994:
                areas[k] += _area(f)
        except Exception:
            continue
    return areas


def revolution_axis(shape, ext, tol_rel: float = 0.02) -> int | None:
    """Ось вращения по площади поверхностей вращения. Цилиндров у точёной детали может не быть вовсе: профиль,
    набранный дугами, даёт торы и поверхности вращения, и проверка по полным наружным цилиндрам его не видит.

    Критерий: вокруг общей оси лежит не меньше половины площади тела. Скругления-торы одиночны и общей оси не
    образуют, поэтому порог по площади отсекает их сам."""
    from OCP.GeomAbs import GeomAbs_SurfaceOfRevolution
    groups: dict[tuple, float] = {}
    rings: dict[tuple, list] = {}                                # (радиус, угол) кусков поверхностей вращения
    total = 0.0
    for f in faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            t = ad.GetType()
            a_ = _area(f)
            total += a_
            rad = None
            if t == GeomAbs_Cylinder:
                ax = ad.Cylinder().Axis()
                rad = ad.Cylinder().Radius()
            elif t == GeomAbs_Cone:
                ax = ad.Cone().Axis()
                c_ = ad.Cone()
                rad = max(c_.RefRadius() + v * math.sin(c_.SemiAngle()) for v in (ad.FirstVParameter(), ad.LastVParameter()))
            elif t == GeomAbs_Torus:
                ax = ad.Torus().Axis()
                rad = ad.Torus().MajorRadius() + ad.Torus().MinorRadius()
            elif t == GeomAbs_Sphere:
                continue                                         # сфера соосна чему угодно: голоса не даёт
            elif t == GeomAbs_SurfaceOfRevolution:
                ax = ad.AxeOfRevolution()
            else:
                continue
            ang = abs(ad.LastUParameter() - ad.FirstUParameter())
        except Exception:
            continue
        d, o = ax.Direction(), ax.Location()
        dv, _ = _canonical((d.X(), d.Y(), d.Z()))
        k = max(range(3), key=lambda i: abs(dv[i]))
        if abs(dv[k]) < 0.999:
            continue                                             # ось не по координатной: деталь уже приведена к осям
        rest = [i for i in range(3) if i != k]
        pos = (o.X(), o.Y(), o.Z())
        key = (k, round(pos[rest[0]], 3), round(pos[rest[1]], 3))
        groups[key] = groups.get(key, 0.0) + a_
        if rad is not None:
            rings.setdefault(key, []).append((rad, ang))
    if not groups or total <= 0:
        return None
    key, area = max(groups.items(), key=lambda kv: kv[1])
    k = key[0]
    if area < 0.5 * total:
        return None
    # Наружные поверхности вращения должны обходить ось почти целиком. Гнутая U-полоса (коуш p04460) — полукольцо
    # R18 и дуги вокруг одной оси при квадратном габарите: по площади и габариту — «тело вращения», и лист выходил
    # с полуразрезом без обозначения, «⌀36h6» на высоте полосы и «3 отв. ⌀18» на одном отверстии. Порог 216° — с
    # запасом для точёных деталей с лысками.
    rs = rings.get(key, [])
    if rs:
        rmax = max(r for r, _ in rs)
        if sum(a for r, a in rs if r >= 0.95 * rmax) < 1.2 * math.pi:
            return None
    others = [ext[i] for i in range(3) if i != k]
    return k if abs(others[0] - others[1]) < tol_rel * max(others) else None


def cylinders(shape) -> list[Cylinder]:
    """Все цилиндрические и конические грани, куски одной поверхности склеены."""
    groups: dict[tuple, dict] = {}
    for face in faces(shape):
        try:
            ad = BRepAdaptor_Surface(face)
            t = ad.GetType()
            if t == GeomAbs_Cylinder:
                s = ad.Cylinder()
                loc, d, r, conical, ang = s.Axis().Location(), s.Axis().Direction(), s.Radius(), False, 0.0
            elif t == GeomAbs_Cone:
                s = ad.Cone()
                loc, d, r, conical, ang = s.Axis().Location(), s.Axis().Direction(), s.RefRadius(), True, s.SemiAngle()
            else:
                continue
            u1, u2 = ad.FirstUParameter(), ad.LastUParameter()
            v1, v2 = ad.FirstVParameter(), ad.LastVParameter()
            # радиус конуса вдоль образующей: r(v) = RefRadius + v·sin(полуугол); у цилиндра оба торца одинаковы
            re1, re2 = r + v1 * math.sin(ang), r + v2 * math.sin(ang)
        except Exception:
            continue
        dv, sign = _canonical((d.X(), d.Y(), d.Z()))
        p = (loc.X(), loc.Y(), loc.Z())
        t0 = sum(a * b for a, b in zip(p, dv))
        base = tuple(p[i] - t0 * dv[i] for i in range(3))
        # V у конуса отсчитывается вдоль образующей, а не вдоль оси: положение на оси — v·cos(полуугла). Раньше бралось
        # v целиком, и торцы конуса уходили мимо своих уровней (у полуугла 30° — на 13 % длины)
        ax1, ax2 = t0 + sign * v1 * math.cos(ang), t0 + sign * v2 * math.cos(ang)
        vv = sorted((ax1, ax2))
        internal = face.Orientation() == TopAbs_REVERSED
        key = (*(round(c, 3) for c in base), *(round(c, 4) for c in dv), round(r, 3), internal, conical)
        if conical and abs(math.sin(ang)) > 1e-9:
            # у соосных конусов с одним опорным радиусом (две фаски 45° на концах вала) разные вершины: без неё
            # в ключе они склеивались в одну «поверхность» длиной во всю деталь
            apex = t0 + sign * (-r / math.sin(ang)) * math.cos(ang)
            key = key + (round(apex, 3), round(ang, 4))
        g = groups.setdefault(key, {"point": base, "axis": dv, "radius": r, "internal": internal,
                                    "conical": conical, "v_min": vv[0], "v_max": vv[1], "angle": 0.0,
                                    "r_min": min(re1, re2), "r_max": max(re1, re2), "pieces": 0,
                                    "semi": abs(ang), "v_rmax": ax1 if re1 >= re2 else ax2})
        g["v_min"], g["v_max"] = min(g["v_min"], vv[0]), max(g["v_max"], vv[1])
        if max(re1, re2) >= g["r_max"]:
            g["v_rmax"] = ax1 if re1 >= re2 else ax2
        g["r_min"], g["r_max"] = min(g["r_min"], re1, re2), max(g["r_max"], re1, re2)
        g["angle"] += abs(u2 - u1)
        g["pieces"] += 1
        iv = _angle_interval(ad, u1, u2, v1, v2, base, dv)
        if iv is not None:
            g.setdefault("ivs", []).append(iv)
        if not g.get("helical") and abs(u2 - u1) > 1.0:
            g["helical"] = _helix_edge(face, base, dv, r)
    return [Cylinder(point=g["point"], axis=g["axis"], radius=g["radius"], v_min=g["v_min"], v_max=g["v_max"],
                     angle_span=min(g["angle"], 2 * math.pi + 0.1), internal=g["internal"], conical=g["conical"],
                     r_min=g["r_min"], r_max=g["r_max"], pieces=g["pieces"], angle_total=g["angle"],
                     helical=bool(g.get("helical")), angle_cover=_cover(g.get("ivs", []), g["angle"]),
                     semi_angle=g["semi"], v_rmax=g["v_rmax"])
            for g in groups.values()]


def _angle_interval(ad, u1, u2, v1, v2, base, axis):
    """Угловой интервал грани вокруг оси в общей системе: у кусков одной поверхности нуль угла u может быть свой."""
    try:
        ref = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
        e1 = _unit(_cross(axis, ref))
        e2 = _cross(axis, e1)
        vm = 0.5 * (v1 + v2)

        def ang(u):
            q = ad.Value(u, vm)
            d = (q.X() - base[0], q.Y() - base[1], q.Z() - base[2])
            return math.atan2(sum(d[k] * e2[k] for k in range(3)), sum(d[k] * e1[k] for k in range(3)))
        span = abs(u2 - u1)
        if span >= 2 * math.pi - 1e-6:
            return (0.0, 2 * math.pi)
        a0 = ang(u1)
        step = math.remainder(ang(u1 + 0.01 * span) - a0, 2 * math.pi)
        start = a0 if step >= 0 else a0 - span
        return (start % (2 * math.pi), span)
    except Exception:
        return None


def _cover(ivs, fallback) -> float:
    """Длина объединения интервалов на окружности."""
    if not ivs:
        return min(fallback, 2 * math.pi)
    segs = []
    for a, w in ivs:
        if w >= 2 * math.pi - 1e-6:
            return 2 * math.pi
        b = a + w
        if b > 2 * math.pi:
            segs += [(a, 2 * math.pi), (0.0, b - 2 * math.pi)]
        else:
            segs.append((a, b))
    segs.sort()
    tot, cur = 0.0, None
    for a, b in segs:
        if cur is None or a > cur[1] + 1e-6:
            if cur:
                tot += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    if cur:
        tot += cur[1] - cur[0]
    return min(tot, 2 * math.pi)


def _helix_edge(face, base, axis, r) -> bool:
    """Есть ли у грани винтовая кромка: кривая, которая идёт и вдоль оси, и вокруг неё. Полоска витка резьбы
    ограничена такими кромками; цилиндр, разрезанный кольцевыми канавками на пояски по обороту (рёбра изолятора
    p02553, дорожки подшипника p05502), — окружностями и прямыми швами. По числу оборотов их не отличить:
    пояски давали «M64×6» на деталях без резьбы."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    ref = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = _unit(_cross(axis, ref))
    e2 = _cross(axis, e1)
    exp = TopExp_Explorer(face, TopAbs_EDGE)
    while exp.More():
        try:
            c = BRepAdaptor_Curve(TopoDS.Edge_s(exp.Current()))
            if c.GetType() not in (GeomAbs_Line, GeomAbs_Circle, GeomAbs_Ellipse):
                t0, t1 = c.FirstParameter(), c.LastParameter()
                ts, angs = [], []
                for i in range(5):
                    q = c.Value(t0 + (t1 - t0) * i / 4)
                    d = (q.X() - base[0], q.Y() - base[1], q.Z() - base[2])
                    ts.append(sum(d[k] * axis[k] for k in range(3)))
                    angs.append(math.atan2(sum(d[k] * e2[k] for k in range(3)), sum(d[k] * e1[k] for k in range(3))))
                turn = sum(abs(math.remainder(b - a, 2 * math.pi)) for a, b in zip(angs, angs[1:]))
                if max(ts) - min(ts) > 1e-3 * max(r, 1.0) and turn > 0.2:
                    return True
        except Exception:
            pass
        exp.Next()
    return False


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v: Vec3) -> Vec3:
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v) if n > 0 else (0.0, 0.0, 1.0)
