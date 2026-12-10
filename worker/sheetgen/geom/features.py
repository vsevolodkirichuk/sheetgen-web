# -*- coding: utf-8 -*-
"""
Распознавание элементов: отверстие, бобышка, скругление, фаска, проточка.

Планировщик размеров работает с координатными уровнями, а конструктор — с элементами. Отверстие это не два
уровня, а объект (ось, ⌀, глубина, сквозное или глухое, ступени цековки и зенковки), который простанавливается
целиком шаблоном: ⌀ + глубина + положение оси. Без этого слоя отверстие теряет размер, как только его пара
уровней не прошла один из фильтров планировщика.

Основа — граф смежности граней (AAG, Joshi & Chang 1988): вершины это грани, рёбра это общие кромки с атрибутом
выпуклая / вогнутая / гладкая. Выпуклость определяется классификатором тела: точка, отнесённая от кромки по сумме
внешних нормалей обеих граней, лежит внутри тела у вогнутой кромки и снаружи у выпуклой. Способ медленнее разбора
ориентаций, но не зависит от того, как сшито тело, а у STEP из чужих CAD это решает.

Цилиндрические и конические грани берутся уже склеенными из brep.cylinders(): куски одной поверхности там сведены,
оси канонические.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Torus
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

from .brep import Cylinder, faces

Vec3 = tuple[float, float, float]

MAX_FACES_AAG = 1200          # тяжёлое тело: граф смежности не строится, элементы берутся только по цилиндрам
TANGENT_COS = 0.9994          # ~2°: кромка считается гладкой, грани продолжают друг друга


@dataclass(frozen=True)
class Feature:
    """Элемент детали. d — диаметр или ширина, depth — глубина вдоль оси, steps — ступени от входа вглубь."""
    kind: str                       # hole | boss | fillet | chamfer | groove
    axis: Vec3 | None = None
    point: Vec3 | None = None       # точка на оси (для скругления и фаски — не задана)
    d: float = 0.0
    depth: float = 0.0
    v_min: float = 0.0              # протяжённость вдоль оси в той же параметризации, что у Cylinder
    v_max: float = 0.0
    through: bool = False
    blind_bottom: str = ""          # flat | cone | none
    steps: tuple = ()               # ((диаметр, глубина, вид), ...) от входа: cbore | csink | pilot
    r: float = 0.0                  # скругление: радиус; фаска: катет
    angle: float = 0.0              # фаска: угол к соседней грани, градусов
    cyl: object = None              # исходный Cylinder, если элемент от него
    note: str = ""
    role: str = ""                  # clearance | fit | thread | free — назначение, от него зависят допуск и Ra
    fit: str = ""                   # код посадки: H7, h6, g6 …
    ra: float = 0.0                 # шероховатость поверхности, мкм


# ==================================================================== граф смежности граней


def _outward_normal(face, p: gp_Pnt) -> Vec3 | None:
    """Внешняя нормаль грани в точке p. Ориентация грани учтена: у REVERSED нормаль поверхности смотрит внутрь."""
    try:
        surf = BRep_Tool.Surface_s(face)
        proj = GeomAPI_ProjectPointOnSurf(p, surf)
        if not proj.NbPoints():
            return None
        u, v = proj.LowerDistanceParameters()
        props = BRepLProp_SLProps(BRepAdaptor_Surface(face), u, v, 1, 1e-6)
        if not props.IsNormalDefined():
            return None
        n = props.Normal()
        s = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
        return (s * n.X(), s * n.Y(), s * n.Z())
    except Exception:
        return None


def face_graph(shape, size: float) -> dict:
    """{(i, j): 'convex' | 'concave' | 'tangent'} для пар соседних граней; i < j — индексы в списке faces(shape)."""
    fs = list(faces(shape))
    if len(fs) > MAX_FACES_AAG:
        return {}
    idx = {}
    for i, f in enumerate(fs):
        idx[f.TShape(), tuple(round(c, 6) for c in _loc(f))] = i
    emap = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, emap)
    clf = BRepClass3d_SolidClassifier(shape)
    eps = max(size * 1e-4, 1e-5)
    out: dict = {}
    for k in range(1, emap.Extent() + 1):
        owners = emap.FindFromIndex(k)
        if owners.Extent() != 2:
            continue
        fa, fb = TopoDS.Face_s(owners.First()), TopoDS.Face_s(owners.Last())
        ia, ib = idx.get((fa.TShape(), tuple(round(c, 6) for c in _loc(fa)))), idx.get((fb.TShape(), tuple(round(c, 6) for c in _loc(fb))))
        if ia is None or ib is None or ia == ib:
            continue
        key = (min(ia, ib), max(ia, ib))
        if key in out:
            continue
        edge = TopoDS.Edge_s(emap.FindKey(k))
        try:
            ad = BRepAdaptor_Curve(edge)
            p = ad.Value(0.5 * (ad.FirstParameter() + ad.LastParameter()))
        except Exception:
            continue
        na, nb = _outward_normal(fa, p), _outward_normal(fb, p)
        if na is None or nb is None:
            continue
        dot = sum(a * b for a, b in zip(na, nb))
        if dot > TANGENT_COS:
            out[key] = "tangent"
            continue
        m = tuple(a + b for a, b in zip(na, nb))
        n = math.sqrt(sum(c * c for c in m))
        if n < 1e-9:
            continue
        probe = gp_Pnt(*(p.Coord(i + 1) + eps * m[i] / n for i in range(3)))
        clf.Perform(probe, eps * 0.1)
        out[key] = "concave" if clf.State() == TopAbs_IN else "convex"
    return out


def _loc(f):
    t = f.Location().Transformation()
    return (t.TranslationPart().X(), t.TranslationPart().Y(), t.TranslationPart().Z())


# ==================================================================== элементы


def _planes(shape) -> list[dict]:
    """Плоские грани: нормаль, смещение вдоль неё, площадь. Нужны, чтобы отличить глухое отверстие от сквозного."""
    out = []
    for f in faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            if ad.GetType() != GeomAbs_Plane:
                continue
            pl = ad.Plane()
            d, o = pl.Axis().Direction(), pl.Location()
            n = (d.X(), d.Y(), d.Z())
            out.append({"n": n, "w": sum(a * b for a, b in zip(n, (o.X(), o.Y(), o.Z()))),
                        "u": (ad.FirstUParameter(), ad.LastUParameter(), ad.FirstVParameter(), ad.LastVParameter())})
        except Exception:
            continue
    return out


def _inside(clf, p: Vec3, ax: Vec3, step: float, tol: float) -> bool:
    """Лежит ли точка на оси, отнесённая от p на step вдоль ax, внутри тела."""
    try:
        clf.Perform(gp_Pnt(*(p[i] + ax[i] * step for i in range(3))), tol * 0.1)
        return clf.State() == TopAbs_IN
    except Exception:
        return False


def _axis_key(c: Cylinder, tol: float) -> tuple:
    """Ключ соосности: направление и положение оси, огрублённые до допуска."""
    return (*(round(a, 3) for a in c.axis), *(round(c.point[i] / tol) for i in range(3)))


def holes_and_bosses(cyls: list[Cylinder], planes: list[dict], box: tuple, size: float, clf=None) -> list[Feature]:
    """Соосные цилиндры одного знака сводятся в один элемент: ступени цековки, зенковки, сверления под резьбу.

    Сквозное отверстие определяется пробой точки, а не сравнением с габаритом: у конической грани (фаска на входе)
    параметр v идёт по образующей, а не по оси, поэтому протяжённость группы вдоль оси по нему считается неверно.
    Точка на оси чуть дальше конца отверстия лежит вне тела, если отверстие там выходит наружу, и внутри, если
    за ним осталось мясо."""
    tol = max(size * 1e-3, 0.02)
    groups: dict[tuple, list] = {}
    for c in cyls:
        if c.radius <= 0 or c.angle_span < 1.0:
            continue
        # ось приводится к канонической точке: проекция начала координат уже снята в brep.cylinders
        groups.setdefault((_axis_key(c, tol), c.internal), []).append(c)
    out: list[Feature] = []
    for (akey, internal), group in groups.items():
        group = sorted(group, key=lambda c: c.v_min)
        ax = group[0].axis
        k = max(range(3), key=lambda i: abs(ax[i]))
        lo_box, hi_box = box[k], box[3 + k]
        v_min = min(c.v_min for c in group)
        v_max = max(c.v_max for c in group)
        p0 = tuple(group[0].point[i] + ax[i] * v_min for i in range(3))
        p1 = tuple(group[0].point[i] + ax[i] * v_max for i in range(3))
        eps = max(size * 2e-3, 2 * tol)
        if clf is not None:
            ends_out = sum(1 for p, s in ((p0, -1.0), (p1, 1.0)) if not _inside(clf, p, ax, s * eps, tol))
        else:
            ends_out = sum(1 for q in (p0[k], p1[k]) if min(abs(q - lo_box), abs(q - hi_box)) <= 2 * tol)
        main = max(group, key=lambda c: c.radius if internal else (c.v_max - c.v_min))
        steps = tuple((round(2 * c.radius, 4), round(c.v_max - c.v_min, 4), "csink" if c.conical else "step")
                      for c in group) if len(group) > 1 else ()
        bottom = "none"
        if internal and ends_out < 2:
            far = v_max if abs(p1[k] - hi_box) > abs(p0[k] - lo_box) else v_min
            w = sum(a * b for a, b in zip(ax, group[0].point)) + far
            flat = any(abs(abs(sum(a * b for a, b in zip(pl["n"], ax))) - 1.0) < 1e-3 and abs(pl["w"] - w) <= 3 * tol
                       for pl in planes)
            bottom = "flat" if flat else ("cone" if any(c.conical for c in group) else "none")
        out.append(Feature(
            kind="hole" if internal else "boss", axis=ax, point=group[0].point, d=round(2 * main.radius, 4),
            depth=round(v_max - v_min, 4), v_min=v_min, v_max=v_max, through=internal and ends_out >= 2,
            blind_bottom=bottom, steps=steps, cyl=main,
            note="через всю деталь" if ends_out >= 2 else ""))
    return out


def ribs(shape, size: float, clf=None) -> list[dict]:
    """Рёбра жёсткости и спицы: тонкие плоские стенки между двумя массивами.

    ГОСТ 2.305 п. 6.5 (и ISO 128-50): ребро, рассечённое вдоль, показывают нерассечённым — штриховку на нём
    не ставят. Чтобы отличить ребро от плоской детали целиком, сравниваем объём самой стенки с объёмом тела:
    у пластины это почти весь объём, у ребра — малая доля.

    Возвращает для каждого ребра нормаль его широких граней n, координаты обеих граней вдоль n и саму грань,
    по которой строится профиль."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    try:
        BRepGProp.VolumeProperties_s(shape, props)
        vol = abs(props.Mass())
    except Exception:
        return []
    if vol <= 0.0:
        return []
    if clf is None:
        clf = BRepClass3d_SolidClassifier(shape)

    flat = []
    for f in faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            if ad.GetType() != GeomAbs_Plane:
                continue
            pl = ad.Plane()
            d, o = pl.Axis().Direction(), pl.Location()
            n = (d.X(), d.Y(), d.Z())
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(f, g)
            cm = g.CentreOfMass()
            flat.append({"f": f, "n": n, "w": sum(a * b for a, b in zip(n, (o.X(), o.Y(), o.Z()))),
                         "area": abs(g.Mass()), "c": (cm.X(), cm.Y(), cm.Z())})
        except Exception:
            continue

    out = []
    for i, a in enumerate(flat):
        for b in flat[i + 1:]:
            if sum(u * v for u, v in zip(a["n"], b["n"])) > -0.999:
                continue                                          # широкие грани стенки смотрят врозь
            t = abs(a["w"] + b["w"])
            small = min(a["area"], b["area"])
            if not (1e-3 < t <= 0.2 * size) or small <= 0.0:
                continue
            if not (0.35 <= a["area"] / b["area"] <= 2.85):
                continue
            if t > 0.45 * math.sqrt(small):                       # стенка должна быть тонкой на фоне своего профиля
                continue
            off = [a["c"][j] - b["c"][j] for j in range(3)]
            along = sum(off[j] * a["n"][j] for j in range(3))
            lateral = math.sqrt(max(0.0, sum(q * q for q in off) - along * along))
            if lateral > 0.4 * math.sqrt(small):                  # грани должны лежать друг против друга
                continue
            if small * t > 0.3 * vol:                             # это не ребро, а сама деталь-пластина
                continue
            if not _inside(clf, a["c"], a["n"], -0.5 * t, max(size * 1e-4, 1e-3)):
                continue                                          # между гранями должен быть материал
            big = a if a["area"] >= b["area"] else b
            out.append({"n": a["n"], "w1": a["w"], "w2": -b["w"], "t": t, "face": big["f"], "area": small})
    return out


def rounds_and_chamfers(shape, graph: dict, cyls: list[Cylinder], size: float) -> list[Feature]:
    """Скругление — цилиндр или тор, примыкающий к обеим соседним граням гладко. Фаска — узкая плоская или
    коническая грань между двумя гранями, стоящая к ним под углом."""
    fs = list(faces(shape))
    smooth: dict[int, int] = {}
    for (i, j), kind in graph.items():
        if kind == "tangent":
            smooth[i] = smooth.get(i, 0) + 1
            smooth[j] = smooth.get(j, 0) + 1
    out: list[Feature] = []
    for i, f in enumerate(fs):
        try:
            ad = BRepAdaptor_Surface(f)
            t = ad.GetType()
        except Exception:
            continue
        if t == GeomAbs_Cylinder and smooth.get(i, 0) >= 2:
            r = ad.Cylinder().Radius()
            if r < 0.25 * size:
                out.append(Feature(kind="fillet", r=round(r, 4)))
        elif t == GeomAbs_Torus and smooth.get(i, 0) >= 1:
            out.append(Feature(kind="fillet", r=round(ad.Torus().MinorRadius(), 4)))
        elif t in (GeomAbs_Plane, GeomAbs_Cone) and smooth.get(i, 0) == 0:
            nb = [k for (a, b), kd in graph.items() if kd == "convex" and i in (a, b) for k in (a, b) if k != i]
            if len(nb) < 2:
                continue
            w = _face_width(ad, t)
            if 0 < w < 0.06 * size:
                out.append(Feature(kind="chamfer", r=round(w, 4), angle=45.0))
    return out


def _face_width(ad, t) -> float:
    """Меньший размер грани в параметрах поверхности: узкая полоска — признак фаски."""
    try:
        du = abs(ad.LastUParameter() - ad.FirstUParameter())
        dv = abs(ad.LastVParameter() - ad.FirstVParameter())
        if t == GeomAbs_Cone:
            du *= max(ad.Cone().RefRadius(), 1e-6)
        return min(du, dv)
    except Exception:
        return 0.0


def extract(shape, cyls: list[Cylinder], box: tuple, size: float) -> dict:
    """Все элементы детали + сводка для meta.json."""
    graph = face_graph(shape, size)
    planes = _planes(shape)
    clf = None
    try:
        clf = BRepClass3d_SolidClassifier(shape)
    except Exception:
        pass
    feats = holes_and_bosses(cyls, planes, box, size, clf)
    if graph:
        feats += rounds_and_chamfers(shape, graph, cyls, size)
    stats = {"n": len(feats), "aag_edges": len(graph)}
    for f in feats:
        stats[f.kind] = stats.get(f.kind, 0) + 1
    stats["hole_through"] = sum(1 for f in feats if f.kind == "hole" and f.through)
    stats["hole_blind"] = sum(1 for f in feats if f.kind == "hole" and not f.through)
    stats["hole_stepped"] = sum(1 for f in feats if f.kind == "hole" and f.steps)
    return {"features": feats, "graph": graph, "stats": stats}


# ==================================================================== резьба, смоделированная в теле

# метрическая резьба с крупным шагом: номинал → (шаг, внутренний диаметр d1)
# мелкая (M1,6–M2,5): без неё внутренняя M2,5 в детали p03834 подписывалась «M3» или оставалась витками
METRIC_THREAD = {1.6: (0.35, 1.221), 2: (0.4, 1.567), 2.5: (0.45, 2.013), 3: (0.5, 2.459), 4: (0.7, 3.242), 5: (0.8, 4.134), 6: (1.0, 4.917), 8: (1.25, 6.647),
                 10: (1.5, 8.376), 12: (1.75, 10.106), 14: (2.0, 11.835), 16: (2.0, 13.835),
                 18: (2.5, 15.294), 20: (2.5, 17.294), 22: (2.5, 19.294), 24: (3.0, 20.752),
                 # крупная метрическая (ГОСТ 24705): без неё резьба M30 и больше оставалась витками
                 27: (3.0, 23.752), 30: (3.5, 26.211), 33: (3.5, 29.211), 36: (4.0, 31.670), 39: (4.0, 34.670),
                 42: (4.5, 37.129), 45: (4.5, 40.129), 48: (5.0, 42.587), 52: (5.0, 46.587), 56: (5.5, 50.046),
                 60: (5.5, 54.046), 64: (6.0, 57.505)}

HELIX_PIECES = 6              # из скольких кусков должна быть склеена поверхность, чтобы считаться винтовой
HELIX_TURNS = 4.0             # и сколько полных оборотов она обходит


@dataclass(frozen=True)
class Thread:
    """Резьба, вычерченная в теле витками. На чертеже её заменяют условным изображением и обозначением."""
    axis: Vec3
    point: Vec3
    v_min: float
    v_max: float
    r_minor: float
    r_major: float
    internal: bool
    nominal: float = 0
    pitch: float = 0.0
    long: bool = False              # нарезы ствола, шнек: не крепёжная резьба — подавляется без обозначения
    model_r: tuple = ()             # радиусы винтовых поверхностей в модели (вершины/впадины) — см. refine_threads
    model_pitch: float = 0.0        # шаг по модели: длина винта / число оборотов

    @property
    def text(self) -> str:
        p = f"{self.pitch:g}".replace(".", ",")
        return f"M{self.nominal:g}×{p}".replace(".", ",") if self.nominal else ""


def _span(c) -> float:
    return abs(c.v_max - c.v_min)


def _overlap(a, b) -> float:
    """Перекрытие двух соосных поверхностей вдоль оси; параметр v отсчитывается от своей точки у каждой."""
    def rng(c):
        o = sum(c.point[i] * a.axis[i] for i in range(3))
        k = sum(c.axis[i] * a.axis[i] for i in range(3))
        return sorted((o + k * c.v_min, o + k * c.v_max))
    (a0, a1), (b0, b1) = rng(a), rng(b)
    return max(0.0, min(a1, b1) - max(a0, b0))


def threads(cyls: list[Cylinder], size: float) -> list[Thread]:
    """Витки резьбы дают поверхность, склеенную из десятков кусков и обходящую ось много раз подряд. Обычный
    цилиндр — это один-два куска и один оборот, так что признак однозначен.

    Пара соосных винтовых поверхностей с близкими радиусами — это внутренний и наружный диаметры одной резьбы;
    одиночная винтовая поверхность тоже считается резьбой, второй диаметр берётся из стандарта."""
    tol = max(size * 1e-3, 0.02)
    # Винтовая поверхность: много кусков, в сумме больше оборотов, — либо один кусок, обходящий ось больше двух раз
    # (так резьбу строит часть CAD: одна грань-винт). Второй случай раньше не узнавался, и резьба выходила витками.
    # и кромки у кусков — винтовые: цилиндр, разрезанный кольцевыми канавками на пояски, по числу оборотов не
    # отличить от витка (brep._helix_edge)
    helical = [c for c in cyls if c.helical and ((c.pieces >= HELIX_PIECES and c.angle_total >= HELIX_TURNS * 2 * math.pi)
               or (c.angle_total >= 2.0 * 2 * math.pi + 0.5))]
    used, out = set(), []
    for i, a in enumerate(helical):
        if i in used:
            continue
        mate = None
        for j, b in enumerate(helical):
            if j <= i or j in used or b.internal != a.internal:
                continue
            # Вершины и впадины одной резьбы начинаются не в одном месте (у дула ствола p05486 — на 2,4 мм
            # врозь при допуске 1,9): пара узнаётся по перекрытию вдоль оси, а не по совпадению начала. Иначе каждый
            # диаметр подгонялся к стандарту отдельно — «M36×4» дважды на резьбе ⌀32,8, и заливка по радиусам M36
            # раздувала дуло и не доставала до впадин.
            if _axis_key(a, tol) != _axis_key(b, tol) or _overlap(a, b) < 0.5 * min(_span(a), _span(b)):
                continue
            if 1.02 < max(a.radius, b.radius) / max(min(a.radius, b.radius), 1e-9) < 1.45:
                mate = (j, b)
                break
        if mate is not None:
            used.add(mate[0])
            r_lo, r_hi = sorted((a.radius, mate[1].radius))
        else:
            # Один диаметр. Если он сам почти стандартный номинал (у наружной резьбы моделируют вершины витков:
            # ⌀24,38 у M24), это и есть номинал; иначе это впадины, и номинал на 14 % больше.
            # Один диаметр — вершины это или впадины, по нему не понять (⌀22,2 бывает и вершинами M22, и впадинами
            # M24). Различает шаг: он оценивается по геометрии (длина винта / число оборотов), и номинал берётся тот,
            # у которого совпадает шаг и к которому этот диаметр подходит как вершины или как впадины.
            d1 = 2 * a.radius
            turns = a.angle_total / (2 * math.pi)
            p_est = abs(a.v_max - a.v_min) / turns if turns > 1 else 0.0
            best = None
            for q, spec in METRIC_THREAD.items():
                P = spec[0]
                if not (0.9 * d1 <= q <= 1.3 * d1 + 1.0):
                    continue
                fit_d = min(abs(d1 - q), abs(d1 - (q - 1.2269 * P)), abs(d1 - (q - 1.0825 * P))) / q
                fit_p = abs(P - p_est) / P if p_est > 0 else 0.3
                score = fit_d + 0.5 * fit_p
                if best is None or score < best[0]:
                    best = (score, q, P)
            if best is not None and best[0] < 0.12:
                r_hi, r_lo = best[1] / 2.0, (best[1] - 1.2269 * best[2]) / 2.0
            else:
                r_lo, r_hi = a.radius, a.radius * 1.14
        used.add(i)
        d = 2 * r_hi
        nominal = min(METRIC_THREAD, key=lambda q: abs(q - d))
        if abs(nominal - d) > max(0.12 * d, 0.4):
            nominal = 0                                      # не метрическая: витки подавим, обозначение не дадим
        pitch = METRIC_THREAD[nominal][0] if nominal else 0.0
        # Крепёжная резьба короткая: внутренняя — до ~3 диаметров, наружная — до ~4. Винтовая поверхность длиннее —
        # это нарезы ствола, шнек, пружина: не резьба, её не подавляют и не подписывают. Нарезной канал ствола
        # p05486 (859 мм = 42 диаметра) принимался за «M20×2,5», и заливка «впадин» закрывала весь канал.
        # Резьба узнаётся по шагу: у метрической шаг — 3–30 % диаметра. Сумма углов кусков бывает большой и без
        # винта: сквозное отверстие вдоль вала, разрезанное десятью поперечными, давало «21 оборот» на 383 мм (шаг
        # 18 мм при ⌀8,5), нарезы ствола — шаг в сотни мм, шнек и пружина — порядка диаметра. Это не резьба: её не
        # подписывают и не заливают — заливка вокруг простого отверстия делала тело тяжёлым для HLR (час на вид).
        turns_ = sum(c.angle_total for c in [a] + ([mate[1]] if mate is not None else [])) / (2 * math.pi) / (2 if mate is not None else 1)
        pitch_ = abs(a.v_max - a.v_min) / turns_ if turns_ > 0 else 0.0
        long_ = False
        if not (0.03 <= pitch_ / max(2 * r_hi, 1e-9) <= 0.3):
            # Не резьба. Если каждая грань сама обходит ось больше оборота — это настоящий винт (нарезы ствола, шнек):
            # его всё равно заменяют гладкой поверхностью по радиусам модели, без обозначения, иначе HLR на нём не
            # укладывается во время. Куски короче оборота — простое отверстие, разрезанное поперечными: не трогать.
            if a.angle_total / max(a.pieces, 1) <= 1.2 * 2 * math.pi:
                continue
            long_ = True
            radii = [a.radius] + ([mate[1].radius] if mate is not None else [])
            if a.internal:
                r_lo = min(radii); r_hi = max(max(radii), r_lo * 1.14)
            else:
                r_hi = max(radii); r_lo = min(min(radii), r_hi * 0.86)
            nominal, pitch = 0, 0.0
        out.append(Thread(axis=a.axis, point=a.point, v_min=min(a.v_min, a.v_max), v_max=max(a.v_min, a.v_max),
                          r_minor=r_lo, r_major=r_hi, internal=a.internal, nominal=nominal, pitch=pitch, long=long_,
                          model_r=tuple([a.radius] + ([mate[1].radius] if mate is not None else [])),
                          model_pitch=pitch_))
    return out


def _coaxial(a, b, tol: float) -> bool:
    """Оси параллельны и совпадают (точка одной лежит на другой с допуском)."""
    if abs(sum(a.axis[i] * b.axis[i] for i in range(3))) < 0.999:
        return False
    q = [a.point[i] - b.point[i] for i in range(3)]
    t = sum(q[i] * b.axis[i] for i in range(3))
    return math.sqrt(max(sum(x * x for x in q) - t * t, 0.0)) <= tol


def _crest_fit(shape, t: Thread, r_c: float) -> Thread:
    """Один диаметр в модели — вершины это или впадины, решает само тело: у наружной резьбы за вершинами металла
    нет, у внутренней — внутри вершин пустота. Подбор по одному диаметру принимал ⌀24,13 наружного края детали
    p05322 за впадины M27 (заливка до ⌀27,5 раздувала деталь на треть); теперь это вершины M24×3."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_OUT
    if t.internal:
        if t.r_minor >= r_c * 0.98:
            return t
        probe = r_c * 0.97
    else:
        if t.r_major <= r_c * 1.02:
            return t
        probe = r_c * 1.03
    a = t.axis
    ref = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = (a[1] * ref[2] - a[2] * ref[1], a[2] * ref[0] - a[0] * ref[2], a[0] * ref[1] - a[1] * ref[0])
    n1 = math.sqrt(sum(x * x for x in e1)) or 1.0
    e1 = tuple(x / n1 for x in e1)
    e2 = (a[1] * e1[2] - a[2] * e1[1], a[2] * e1[0] - a[0] * e1[2], a[0] * e1[1] - a[1] * e1[0])
    vm = 0.5 * (t.v_min + t.v_max)
    try:
        clf = BRepClass3d_SolidClassifier(shape)
        for ang in (0.0, 1.3, 2.6, 3.9, 5.2):
            c, sn = math.cos(ang), math.sin(ang)
            q = gp_Pnt(*(t.point[i] + a[i] * vm + probe * (c * e1[i] + sn * e2[i]) for i in range(3)))
            clf.Perform(q, 1e-6)
            if clf.State() != TopAbs_OUT:
                return t
    except Exception:
        return t
    d = 2.0 * r_c
    # номинал — по диаметру вершин и по шагу витков модели, как и в threads()
    fit_p = (lambda n: 0.5 * abs(METRIC_THREAD[n][0] - t.model_pitch) / METRIC_THREAD[n][0]) if t.model_pitch > 0         else (lambda n: 0.0)
    if t.internal:                                   # вершины внутренней резьбы — её внутренний диаметр
        q = min(METRIC_THREAD, key=lambda n: abs(n - 1.0825 * METRIC_THREAD[n][0] - d) / n + fit_p(n))
        P = METRIC_THREAD[q][0]
        if abs(q - 1.0825 * P - d) > max(0.12 * d, 0.4):
            return replace(t, r_minor=r_c, r_major=r_c * 1.14, nominal=0, pitch=0.0)
        return replace(t, r_minor=r_c, r_major=q / 2.0, nominal=q, pitch=P)
    q = min(METRIC_THREAD, key=lambda n: abs(n - d) / n + fit_p(n))
    P = METRIC_THREAD[q][0]
    if abs(q - d) > max(0.12 * d, 0.4):
        return replace(t, r_major=r_c, r_minor=r_c * 0.86, nominal=0, pitch=0.0)
    return replace(t, r_major=r_c, r_minor=r_c - 0.6134 * P, nominal=q, pitch=P)


def refine_threads(shape, ths: list[Thread], cyls: list[Cylinder], size: float) -> list[Thread]:
    """Радиусы и длина резьбы — по модели, а не по стандарту. Стандарт даёт только обозначение.

    Резьбу часто моделируют полоской вершин (цилиндр, обходящий ось витками) и сплайновыми боковыми гранями
    витков. Полоска бывает короче резьбы: у заглушки p00015 она на 8,3 мм, а витки идут на 14,5 мм. Заливка по
    стандартным радиусам M22 и по длине полоски раздувала стержень до ⌀22 (тело +25 %), не доходила до впадин и
    оставляла последние витки зубьями; в разрезе сечение распадалось на задвоенные куски — штриховка рвалась.

    Боковые грани витков — сплайны вокруг той же оси с радиусами между впадинами и вершинами. По точкам на них:
    впадины — наименьший радиус, длина — их протяжённость вдоль оси. Фаска на торце (соосный конус той же
    стороны) из длины исключается: заливка до вершин срезала бы её."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_ON
    if not ths:
        return ths
    ths = [_crest_fit(shape, t, min(t.model_r) if t.internal else max(t.model_r))
           if (t.model_r and not t.long) else t for t in ths]
    splines = []
    for f in faces(shape):
        try:
            if "BSpline" not in str(BRepAdaptor_Surface(f).GetType()):
                continue
            bx = Bnd_Box()
            BRepBndLib.Add_s(f, bx)
            splines.append((f, bx.Get()))
        except Exception:
            continue
    if not splines:
        return ths

    def samples(f, t):
        ad = BRepAdaptor_Surface(f)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        out = []
        n = 9
        for i in range(n):
            for j in range(n):
                u, v = u0 + (u1 - u0) * i / (n - 1), v0 + (v1 - v0) * j / (n - 1)
                if BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1e-7).State() not in (TopAbs_IN, TopAbs_ON):
                    continue
                pt = ad.Value(u, v)
                q = (pt.X() - t.point[0], pt.Y() - t.point[1], pt.Z() - t.point[2])
                a = sum(q[k] * t.axis[k] for k in range(3))
                out.append((math.sqrt(max(sum(x * x for x in q) - a * a, 0.0)), a))
        return out

    res = []
    for t in ths:
        if t.long or not t.model_r:
            res.append(t)
            continue
        r_c = min(t.model_r) if t.internal else max(t.model_r)      # вершины витков в модели
        k = max(range(3), key=lambda i: abs(t.axis[i]))
        o_k = t.point[k]
        rs, ts = [], []
        for f, bb in splines:
            # грубый отбор по габариту: грань около оси резьбы и не дальше длины резьбы от неё
            ext = max(abs(bb[i] - t.point[i]) for i in range(3) if i != k)
            ext = max(ext, max(abs(bb[3 + i] - t.point[i]) for i in range(3) if i != k))
            if ext > 1.6 * max(t.model_r) + 1e-6:
                continue
            L = t.v_max - t.v_min
            lo_a = (bb[k] - o_k) * t.axis[k]
            hi_a = (bb[3 + k] - o_k) * t.axis[k]
            lo_a, hi_a = min(lo_a, hi_a), max(lo_a, hi_a)
            if hi_a < t.v_min - 2 * L or lo_a > t.v_max + 2 * L:
                continue
            pts = samples(f, t)
            if not pts:
                continue
            fr = [p[0] for p in pts]
            # боковая грань витка: все точки между впадинами и вершинами (глубина витка — до 30 % радиуса)
            if t.internal:
                ok = min(fr) >= r_c * 0.97 and max(fr) <= r_c * 1.3
            else:
                ok = max(fr) <= r_c * 1.03 and min(fr) >= r_c * 0.7
            if not ok:
                continue
            rs += fr
            ts += [p[1] for p in pts]
        if not rs:
            res.append(t)
            continue
        if t.internal:
            r_minor, r_major = r_c, max(max(rs), max(t.model_r))
        else:
            r_minor, r_major = min(min(rs), min(t.model_r)), r_c
        v0, v1 = min(t.v_min, min(ts)), max(t.v_max, max(ts))
        # фаски на торцах резьбы не заливать
        for c in cyls:
            if not c.conical or c.internal != t.internal or not _coaxial(c, t, 1e-3 * size):
                continue
            ca = sorted(((c.point[k] - o_k) * t.axis[k] + c.axis[k] * t.axis[k] * c.v_min,
                         (c.point[k] - o_k) * t.axis[k] + c.axis[k] * t.axis[k] * c.v_max))
            if ca[0] <= v0 < ca[1] < v1:
                v0 = ca[1]
            if v0 < ca[0] < v1 <= ca[1]:
                v1 = ca[0]
        if r_major - r_minor <= 1e-3 * r_major or v1 - v0 <= 0:
            res.append(t)
            continue
        res.append(replace(t, r_minor=r_minor, r_major=r_major, v_min=v0, v_max=v1))
    return res


def rifled_bores(shape, cyls: list[Cylinder], size: float) -> list[Thread]:
    """Нарезной канал (ствол): длинное отверстие, разрезанное нарезами на полосы, и вокруг его оси — десятки
    сплайновых граней нарезов. Это не резьба (шаг нарезов — сотни мм), но и рисовать витки нельзя: точный HLR на них
    не укладывается во время, лист строится полигональным без разреза, канал выходит месивом штрихов. На чертеже
    канал показывают гладким по полям нарезов, поэтому нарезы заливаются кольцом от полей до дна нарезов, без
    обозначения (Thread.long)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    def axis_k(c):
        return max(range(3), key=lambda i: abs(c.axis[i]))

    cands = [c for c in cyls if c.internal and not c.conical and abs(c.axis[axis_k(c)]) >= 0.999 and c.pieces >= 4
             and abs(c.v_max - c.v_min) >= 12.0 * c.radius]
    if not cands:
        return []
    # Грубый габарит (по полюсам сплайна) быстрый, но с запасом; точный — десятые доли секунды на грань (на
    # корпусе p01023 — 7 с на 60 граней). Точный считается только у граней, которые грубый не отсёк.
    splines = []
    for f in faces(shape):
        try:
            t = str(BRepAdaptor_Surface(f).GetType())
            if "BSpline" not in t and "Bezier" not in t:
                continue
            bx = Bnd_Box()
            BRepBndLib.Add_s(f, bx)
            splines.append([f, bx.Get(), None])
        except Exception:
            continue
    out = []
    if len(splines) < 4:
        return out

    def near(bb, c, k, lo_k, hi_k, lim):
        if bb[3 + k] < lo_k - 1e-6 or bb[k] > hi_k + 1e-6:
            return None
        a_, b_ = [i for i in range(3) if i != k]
        ext = max(abs(bb[a_] - c.point[a_]), abs(bb[3 + a_] - c.point[a_]),
                  abs(bb[b_] - c.point[b_]), abs(bb[3 + b_] - c.point[b_]))
        return ext if ext <= lim else None

    for c in cands:
        k = axis_k(c)
        lo_k = c.point[k] + c.axis[k] * min(c.v_min, c.v_max)
        hi_k = c.point[k] + c.axis[k] * max(c.v_min, c.v_max)
        rs, spans = [], []
        for sp in splines:
            if near(sp[1], c, k, lo_k, hi_k, 3.0 * c.radius) is None:
                continue
            if sp[2] is None:
                bx = Bnd_Box()
                BRepBndLib.AddOptimal_s(sp[0], bx, False, False)
                sp[2] = bx.Get()
            ext = near(sp[2], c, k, lo_k, hi_k, 1.35 * c.radius)
            if ext is not None:
                bb = sp[2]
                rs.append(ext)
                spans.append((max(bb[k], lo_k), min(bb[3 + k], hi_k)))
        if len(rs) < 4:
            continue
        # Нарезы идут по всему каналу. Длинное отверстие с резьбой или скруглениями на концах (вал p04722 — резьбы
        # по 16 мм на отверстии 383 мм, кольцо p01604 — скругления у проушин) тоже даёт сплайны у стенки, но
        # закрывают они малую долю длины; залить такое отверстие кольцом значило бы испортить деталь.
        covered, end = 0.0, lo_k
        for a, b in sorted(spans):
            if b > end:
                covered += b - max(a, end)
                end = b
        if covered < 0.6 * (hi_k - lo_k):
            continue
        r_groove = max(rs)
        if r_groove <= c.radius * 1.001:
            continue
        out.append(Thread(axis=c.axis, point=c.point, v_min=min(c.v_min, c.v_max), v_max=max(c.v_min, c.v_max),
                          r_minor=c.radius, r_major=r_groove * 1.01, internal=True, nominal=0, pitch=0.0, long=True))
    return out


def suppress_threads(shape, ths: list[Thread], unify: bool = True):
    """Заменить вычерченные витки гладкой поверхностью. Настоящий чертёж резьбу не рисует: по ГОСТ 2.311 и
    ISO 6410 её показывают условно — сплошной линией по одному диаметру и тонкой по другому, — а витки в
    проекции дают сотни рёбер, которые никто не образмеривает и которые невозможно прочитать.

    У внутренней резьбы впадины заполняются кольцом между внутренним и наружным диаметрами: остаётся чистое
    отверстие по внутреннему диаметру, как и положено показывать сплошной линией. У наружной резьбы
    добавляется цилиндр наружного диаметра — остаётся чистый стержень.

    Резьба без распознанного номинала (ручьи шкива, накатка) не трогается: подменить их гладкой поверхностью
    значило бы потерять геометрию детали."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.TopTools import TopTools_ListOfShape
    orig = shape
    fills, used_ths, bores = [], [], []
    for t in ths:
        if not t.nominal and not t.long:
            continue
        try:
            h = t.v_max - t.v_min
            if h <= 0:
                continue
            base = gp_Pnt(*(t.point[i] + t.axis[i] * t.v_min for i in range(3)))
            ax = gp_Ax2(base, gp_Dir(*t.axis))
            # чуть дальше вершин наружной резьбы и впадин внутренней: пояски ровно на радиусе заливки оставались
            # лоскутами — поперечными полосками в отверстии M2,5 детали p03834. Нарезной канал вырезается
            # по r_major точно: трубка должна лечь в вырез без зазора.
            rod = BRepPrimAPI_MakeCylinder(ax, t.r_major * (1.0 if t.long else 1.002), h).Shape()
            # И у внутренней, и у наружной резьбы заливка — кольцо между впадинами и вершинами витков. Сплошной
            # цилиндр у наружной резьбы заливал всё внутри: у ствола с резьбой на конце закрывался канал.
            r_in = t.r_minor if t.internal else t.r_minor * 0.98
            bore_ax = gp_Ax2(gp_Pnt(*(t.point[i] + t.axis[i] * (t.v_min - 0.01 * h) for i in range(3))),
                             gp_Dir(*t.axis))
            bore = BRepPrimAPI_MakeCylinder(bore_ax, r_in, h * 1.02).Shape()
            cut = BRepAlgoAPI_Cut(rod, bore)
            cut.Build()
            if not cut.IsDone():
                continue
            fill = cut.Shape()
            if t.internal:
                # Внутренняя резьба и нарезной канал: кольцо поверх вершин витков оставляло стенку отверстия
                # лоскутами вершин и заливки — поверхность одна, но швы винтовые, склейка граней их не берёт: в
                # канале ствола p05486 по всей длине шли кресты штрихов, в отверстии M2,5 детали p03834 —
                # поперечные полоски. Поэтому стенка отверстия строится заново одной гранью (см. _rebore).
                bores.append((rod, fill, bore, t))
                continue
            fills.append(fill)
            used_ths.append(t)
        except Exception:
            continue
    # Отверстия — первыми, по две операции на все резьбы сразу (по одной на резьбу большой корпус считался бы
    # минутами). Не вышло — обычная резьба заливается кольцом, как раньше.
    # Склейка граней после нарезного канала не делается: на стволе p05486 она не заканчивалась и за 10 минут
    # (и пока нарезы на месте, и после вставки трубки вместе с заливками резьб); трубка и так одна грань.
    bored, rifled = 0, False
    if bores:
        res = _rebore(shape, bores)
        if res is not None and _only_added(shape, res) and _holes_open(shape, res, [b[-1] for b in bores]) \
                and _not_bloated(shape, res, [b[-1] for b in bores]):
            shape, bored = res, len(bores)
            rifled = any(b[-1].long for b in bores)
        else:
            for b in bores:
                t = b[-1]
                if not t.long:
                    fills.append(b[1])
                    used_ths.append(t)
                    continue
                res = _rebore(shape, [b])
                if res is not None and _only_added(shape, res) and _holes_open(shape, res, [t]) \
                        and _not_bloated(shape, res, [t]):
                    shape, bored, rifled = res, bored + 1, True
    # Все заливки вливаются в тело одной булевой операцией: по одной на резьбу корпус в 2800 граней с двадцатью
    # резьбами считался 9 минут (каждое слияние заново разбирает всё тело) и уходил в таймаут.
    done = 0
    if fills:
        try:
            args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
            args.Append(shape)
            for f in fills:
                tools.Append(f)
            fuse = BRepAlgoAPI_Fuse()
            fuse.SetArguments(args)
            fuse.SetTools(tools)
            fuse.Build()
            if fuse.IsDone() and _only_added(shape, fuse.Shape()) and _holes_open(shape, fuse.Shape(), used_ths) \
                    and _not_bloated(shape, fuse.Shape(), used_ths):
                shape, done = fuse.Shape(), len(fills)
        except Exception:
            pass
    if fills and not done and len(fills) <= 4:
        # общее слияние отбраковано (одна неудачная заливка портит всё): по одной, пока резьб немного
        for f in fills:
            try:
                fuse = BRepAlgoAPI_Fuse(shape, f)
                fuse.Build()
                if fuse.IsDone() and _only_added(shape, fuse.Shape()) and _holes_open(shape, fuse.Shape(), used_ths) \
                        and _not_bloated(shape, fuse.Shape(), used_ths):
                    shape = fuse.Shape()
                    done += 1
            except Exception:
                continue
    if done or bored:
        shape = _drop_new_voids(orig, shape)
    if (done or bored) and unify and not rifled and _n_faces(shape) <= UNIFY_MAX_FACES:
        try:
            # объединение оставляет швы: поверхность бывшей резьбы распадается на десятки лоскутов, и проекция
            # снова даёт кашу рёбер. Склейка граней одной поверхности возвращает её в один цилиндр.
            from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
            # без слияния сплайнов (третий флаг): оно на части тел возвращало тело меньшего объёма, склейка
            # отбрасывалась, и пояски резьбы оставались десятками граней — чёрной полосой на листе
            uni = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
            uni.Build()
            if _only_added(shape, uni.Shape()):
                shape = uni.Shape()
        except Exception:
            pass
    return shape, done + bored


# Склейка граней по всему телу на корпусе в 2800 граней шла больше 10 минут, и деталь уходила в таймаут; такому
# телу оставляем швы на месте бывшей резьбы — это несколько лишних рёбер, а не потерянный лист. Порог ловит не всё:
# на теле в 461 грань склейка тоже висела больше 20 минут, поэтому повторный заход после таймаута (unify=False)
# склейку не делает вовсе.
UNIFY_MAX_FACES = 1500


def _n_faces(shape) -> int:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    n, exp = 0, TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        n += 1
        exp.Next()
    return n


def _rebore(shape, bores):
    """Стенка внутренней резьбы — одной гранью (см. suppress_threads). bores: (стержень по впадинам, трубка от
    вершин до впадин, сверло по вершинам, резьба). Обычная резьба заливается стержнем и сверлится заново: вставка
    трубки в вырез оставляла тело, на котором классификатор точки шёл в 20 раз медленнее, и разбор элементов
    корпуса p01023 занимал 2 минуты вместо 3 с. Нарезной канал — наоборот, вырезается стержнем и получает трубку:
    сплошной стержень поверх сотен сплайнов нарезов ствола p05486 сливался дольше 10 минут. Каждая группа — две
    операции на все резьбы сразу. None — булева операция не удалась."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.TopTools import TopTools_ListOfShape
    plain = [b for b in bores if not b[-1].long]
    rifled = [b for b in bores if b[-1].long]
    steps = []
    if plain:
        steps += [(BRepAlgoAPI_Fuse, plain, 0), (BRepAlgoAPI_Cut, plain, 2)]
    if rifled:
        steps += [(BRepAlgoAPI_Cut, rifled, 0), (BRepAlgoAPI_Fuse, rifled, 1)]
    try:
        for op, group, k in steps:
            args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
            args.Append(shape)
            for b in group:
                tools.Append(b[k])
            alg = op()
            alg.SetArguments(args)
            alg.SetTools(tools)
            alg.Build()
            if not alg.IsDone():
                return None
            shape = alg.Shape()
        return shape
    except Exception:
        return None


def _n_shells(shape) -> int:
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    n, exp = 0, TopExp_Explorer(shape, TopAbs_SHELL)
    while exp.More():
        n += 1
        exp.Next()
    return n


def _drop_new_voids(before, after):
    """Заливка по оценённым впадинам может не лечь вплотную к проточке у резьбы, и внутри металла остаётся
    замкнутая пустота: у виброопоры p05322 — поясок ⌀20, который планировщик принял за отверстие «⌀20H7, глуб.
    19,5». Новые пустоты убираются: тело пересобирается по наружной оболочке. Если пустоты были в модели, тело не
    трогается — их не отличить от новых."""
    try:
        if _n_shells(before) != 1 or _n_shells(after) <= 1:
            return after
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
        from OCP.BRepClass3d import BRepClass3d
        from OCP.TopoDS import TopoDS
        from .occ_io import single_solid
        solid = TopoDS.Solid_s(single_solid(after))
        mk = BRepBuilderAPI_MakeSolid(BRepClass3d.OuterShell_s(solid))
        mk.Build()
        if not mk.IsDone():
            return after
        res = mk.Solid()
        return res if _only_added(before, res) else after
    except Exception:
        return after


def _not_bloated(before, after, ths) -> bool:
    """Заливка резьбы добавляет объём впадин — примерно половину кольца между впадинами и вершинами. Если
    добавилось почти всё кольцо, залито не то (радиусы по стандарту, а не по модели: заглушка p00015 прибавила 25 %
    объёма), и такое тело брать нельзя."""
    from .occ_io import volume
    try:
        ring = 0.0
        for t in ths:
            r_in = t.r_minor if t.internal else 0.98 * t.r_minor
            ring += math.pi * ((1.002 * t.r_major) ** 2 - r_in ** 2) * (t.v_max - t.v_min)
        return volume(after) - volume(before) <= 0.8 * ring + 1e-9
    except Exception:
        return False


def _holes_open(before, after, ths) -> bool:
    """После заливки отверстие должно остаться отверстием: точка на оси посередине резьбы, бывшая вне материала,
    вне материала и остаётся. Иначе заливка легла в само отверстие (неверные радиусы, сплошной цилиндр у наружной
    резьбы на трубе) и закрыла его — у ствола p05486 так пропадал канал."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
    for t in ths:
        v = 0.5 * (t.v_min + t.v_max)
        p = gp_Pnt(*(t.point[i] + t.axis[i] * v for i in range(3)))
        try:
            was = BRepClass3d_SolidClassifier(before, p, 1e-6).State()
            now = BRepClass3d_SolidClassifier(after, p, 1e-6).State()
        except Exception:
            return False
        if was == TopAbs_OUT and now == TopAbs_IN:
            return False
    return True


def _only_added(before, after) -> bool:
    """Заливка резьбы только добавляет материал: габарит и объём не могут уменьшиться. На части тел булева
    операция или склейка граней возвращает обрывок тела (от детали 16×14×6 оставался кусок 4×4×2,5), и лист
    выходил с пустым главным видом — такой результат отбрасывается, деталь рисуется с витками."""
    from .occ_io import bbox, single_solid, volume
    try:
        after = single_solid(after)
        b0, b1 = bbox(before), bbox(after)
        tol = 1e-3 * max(b0[3 + i] - b0[i] for i in range(3))
        if any(b1[i] > b0[i] + tol or b1[3 + i] < b0[3 + i] - tol for i in range(3)):
            # Габарит сплайновых граней считается по полюсам и бывает завышен: у заглушки p00015 грани витков
            # «выходили» за торец на 0,66 мм, после заливки их нет — габарит сжимается без потери материала.
            # Спорный случай решает сам потерянный материал: исходное тело минус новое.
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
            lost = BRepAlgoAPI_Cut(before, after)
            lost.Build()
            if not lost.IsDone() or volume(lost.Shape()) > 1e-4 * volume(before):
                return False
        return volume(after) >= volume(before) * 0.999
    except Exception:
        return False


# ==================================================================== назначение: роль, посадка, шероховатость

# Ряд проходных отверстий под крепёж (ГОСТ 11284 / ISO 273, средний ряд): такому отверстию допуск не назначают.
CLEARANCE = {2.4: 2, 2.8: 2.5, 3.4: 3, 4.5: 4, 5.5: 5, 6.6: 6, 9.0: 8, 11.0: 10, 13.5: 12, 15.5: 14,
             17.5: 16, 20.0: 18, 22.0: 20, 26.0: 24}
# Ряд Ra40 предпочтительных чисел: посадку назначают на диаметр из ряда, а не на 23,47
PREFERRED = (3, 3.5, 4, 4.5, 5, 5.5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 20, 22, 24, 25, 26, 28, 30,
             32, 35, 36, 38, 40, 42, 45, 48, 50, 52, 55, 56, 60, 63, 65, 70, 71, 75, 80, 85, 90, 95, 100, 110,
             120, 125, 130, 140, 150, 160, 180, 200, 220, 250)
# Квалитет → наибольшая допустимая шероховатость, мкм. Ra грубее допуска физически не даёт размер выдержать.
RA_BY_GRADE = {6: 0.8, 7: 1.6, 8: 3.2, 9: 6.3, 11: 12.5}
RA_FREE = 6.3


def _near(v: float, row, rel: float = 0.02) -> float | None:
    q = min(row, key=lambda x: abs(x - v))
    return q if abs(q - v) <= max(rel * v, 0.05) else None


def assign_roles(feats: list[Feature], size: float, rng=None) -> list[Feature]:
    """Роль элемента, а из неё — посадка и шероховатость.

    Из STEP назначение элемента не извлечь: там только геометрия. Но по ней можно судить обоснованно. Сквозное
    отверстие с диаметром из ряда под крепёж — проходное, допуска ему не ставят. Глубокая расточка ТОЧНО
    стандартного диаметра — посадочная. Допуск на ⌀24,7 не ставят: проектная поверхность имеет круглый размер,
    а 24,7 получается из чужой модели и функции не несёт.

    Посадок на детали немного — одна-три: столько поверхностей реально сопрягается. Поэтому кандидаты
    ранжируются по «функциональности» (крупная и длинная поверхность важнее) и берутся только первые.

    Важно не угадать «как было у конструктора», а быть непротиворечивым: шероховатость не грубее, чем допускает
    квалитет, посадка стоит там, где осмысленна, и не стоит там, где не нужна."""
    import random
    rng = rng or random.Random(0)
    out, cand = [], []
    for f in feats:
        if f.kind not in ("hole", "boss"):
            out.append(f)
            continue
        d = f.d
        if f.kind == "hole" and f.through and _near(d, CLEARANCE.keys(), 0.04) is not None and f.depth < 6 * d:
            out.append(replace(f, role="clearance", ra=RA_FREE))   # проходное под болт: допуска не требует
            continue
        exact = _near(d, PREFERRED, 0.004) is not None              # круглый размер, а не то, что вышло из модели
        deep = f.depth >= (0.6 * d if f.kind == "hole" else 0.5 * d)
        big = d >= 0.05 * size
        if exact and deep and big:
            cand.append(len(out))
        out.append(replace(f, role="free", ra=RA_FREE))
    cand.sort(key=lambda i: -(out[i].d * out[i].depth))
    for i in cand[:rng.choice((1, 2, 2, 3))]:
        f = out[i]
        fit = rng.choice(("H7", "H7", "H8")) if f.kind == "hole" else rng.choice(("h6", "g6", "h6", "k6"))
        out[i] = replace(f, role="fit", fit=fit, ra=RA_BY_GRADE.get(int(fit[-1]), 3.2))
    return out


# ==================================================================== базы

@dataclass(frozen=True)
class Datum:
    """База. Для призматической детали — плоская грань, для тела вращения — ось или торец."""
    letter: str
    kind: str                       # plane | axis
    axis: Vec3                      # нормаль плоскости либо направление оси
    w: float                        # положение вдоль нормали (у оси не используется)
    area: float = 0.0
    out: float = 0.0                # +1: материал по −axis (наружу смотрит +axis), −1: наоборот, 0: неизвестно


def datums(shape, rotational: bool, cyls=None) -> list[Datum]:
    """Система баз из геометрии.

    У тела вращения база A — ось: относительно неё задают биения ступеней; база B — торец, от которого идёт
    осевая простановка. У призматической детали базы — три взаимно перпендикулярные плоские грани в порядке
    убывания площади: так деталь и ставят в приспособление, сначала самой большой плоскостью.

    Без баз рамка допуска формы ссылаться не на что, поэтому GD&T без этого шага невозможен."""
    if rotational:
        ax = next((c.axis for c in (cyls or []) if c.full and not c.internal and abs(c.axis[0]) > 0.999), (1.0, 0.0, 0.0))
        ends = _plane_groups(shape)
        face = max((g for g in ends if abs(abs(sum(a * b for a, b in zip(g["n"], ax))) - 1.0) < 1e-3),
                   key=lambda g: g["area"], default=None)
        out = [Datum("A", "axis", tuple(ax), 0.0)]
        if face is not None:
            out.append(Datum("B", "plane", tuple(face["n"]), face["w"], face["area"], _side(face)))
        return out
    groups = sorted(_plane_groups(shape), key=lambda g: -g["area"])
    out, used = [], []
    for g in groups:
        if len(out) >= 3:
            break
        if any(abs(sum(a * b for a, b in zip(g["n"], u))) > 0.1 for u in used):
            continue                                         # база должна быть перпендикулярна уже выбранным
        used.append(g["n"])
        out.append(Datum("ABC"[len(out)], "plane", tuple(g["n"]), g["w"], g["area"], _side(g)))
    return out


def _side(g: dict) -> float:
    """В какую сторону смотрит база наружу из материала: по знаку суммы площадей граней, ориентированных по нормали.
    Нужна, чтобы треугольник базы стоял снаружи детали, а не уходил ножкой в материал."""
    s = g.get("side", 0.0)
    return 0.0 if abs(s) < 0.5 * g["area"] else (1.0 if s > 0 else -1.0)


def _plane_groups(shape) -> list[dict]:
    """Плоские грани, сведённые по (нормаль, смещение): одна плоскость детали — одна запись с суммарной площадью."""
    from .brep import _area, _canonical
    groups: dict = {}
    for f in faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            if ad.GetType() != GeomAbs_Plane:
                continue
            pl = ad.Plane()
            d, o = pl.Axis().Direction(), pl.Location()
            n, _ = _canonical((d.X(), d.Y(), d.Z()))
            w = sum(a * b for a, b in zip(n, (o.X(), o.Y(), o.Z())))
            key = (*(round(c, 3) for c in n), round(w, 2))
            g = groups.setdefault(key, {"n": n, "w": w, "area": 0.0, "side": 0.0})
            a = _area(f)
            g["area"] += a
            # внешняя нормаль грани: нормаль плоскости, развёрнутая по ориентации грани в теле
            sgn = -1.0 if f.Orientation() == TopAbs_REVERSED else 1.0
            if not pl.Direct():
                sgn = -sgn
            g["side"] += a * sgn * (1.0 if d.X() * n[0] + d.Y() * n[1] + d.Z() * n[2] > 0 else -1.0)
        except Exception:
            continue
    return list(groups.values())


def sheet_semantics(feats: list[Feature], dtms: list[Datum], rotational: bool, rng=None) -> dict:
    """Что должно попасть на лист помимо размеров: базы, шероховатость функциональных поверхностей и одна рамка
    допуска формы, осмысленная для этого типа детали.

    У тела вращения задают биение относительно оси: это то, что проверяют на контрольных центрах. У призматической
    детали — положение группы отверстий относительно комплекта баз и перпендикулярность главной расточки к базовой
    плоскости. Рамка ссылается только на базы, которые на листе действительно обозначены."""
    import random
    rng = rng or random.Random(0)
    fits = [f for f in feats if f.role == "fit"]
    letters = [d.letter for d in dtms]
    # У рамки есть «target» — элемент, к которому она относится. Раньше стрелка рамки шла в правый край габарита
    # вида и в половине случаев указывала в пустоту; теперь лист ставит рамку только туда, где этот элемент есть.
    fcf = None
    cyl = lambda f: {"type": "cyl", "d": f.d, "axis": f.axis, "point": f.point, "v_min": f.v_min, "v_max": f.v_max,
                     "internal": f.kind == "hole"}
    if rotational and letters:
        bosses = [f for f in feats if f.kind == "boss" and f.axis is not None and f.d > 0]
        # Ось-база задаётся самой длинной ступенью; биение назначается другой ступени. Биение той же поверхности,
        # что задаёт базу, относительно неё самой ничего не проверяет (отмечено проверкой глазами).
        base = max(bosses, key=lambda f: f.v_max - f.v_min) if bosses else None
        rest = [f for f in bosses if f is not base]
        face = next((d for d in dtms if d.kind == "plane"), None)
        targets = [cyl(f) for f in sorted(rest, key=lambda f: -f.d)] + ([{"type": "plane", "datum": face}] if face else [])
        # нет другой ступени — торцевое биение торца относительно оси: тоже проверяемый допуск
        fcf = {"kind": "runout", "value": rng.choice((0.02, 0.03, 0.05)), "datums": [letters[0]],
               "target": targets[0] if targets else None, "targets": targets}
    elif letters:
        holes = [f for f in feats if f.kind == "hole" and f.role == "clearance"]
        fit_holes = [f for f in fits if f.kind == "hole"]
        if len(holes) >= 3 and len(letters) >= 3:
            ds = [round(f.d, 2) for f in holes]
            d0 = max(set(ds), key=ds.count)                     # самая многочисленная группа отверстий
            fcf = {"kind": "position", "value": rng.choice((0.2, 0.25, 0.3)), "datums": letters[:3],
                   "target": {"type": "hole", "d": d0}}
        elif fit_holes:
            f = max(fit_holes, key=lambda f: f.d)
            fcf = {"kind": "perpendicularity", "value": rng.choice((0.02, 0.05)), "datums": [letters[0]],
                   "target": {**cyl(f), "type": "hole"}}
        else:
            # ни посадок, ни группы проходных отверстий: остаётся плоскостность базовой плоскости — она годится
            # любой детали с плоской базой и на производственном чертеже стоит почти всегда
            plane = next((d for d in dtms if d.kind == "plane"), None)
            fcf = {"kind": "flatness", "value": rng.choice((0.05, 0.1, 0.2)), "datums": [],
                   "target": {"type": "plane", "datum": plane} if plane else None}
    return {
        "datums": dtms,
        "fits": [{"axis": f.axis, "point": f.point, "v_min": f.v_min, "v_max": f.v_max,
                  "d": f.d, "ra": f.ra, "kind": f.kind} for f in fits],
        "fcf": fcf,
    }
