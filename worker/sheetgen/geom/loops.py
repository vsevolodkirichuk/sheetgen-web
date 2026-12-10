# -*- coding: utf-8 -*-
"""
Замкнутые контуры вида с ролями (loops стадии 3 эталона):
    outline — внешний очерк вида;  thru — отверстие насквозь вдоль взгляда (пустота внутри очерка);
    feature — замкнутый видимый контур, который не очерк и не сквозной: карман, бобышка, глухое отверстие, паз.

Ход: видимые sharp / outline примитивы → ломаные → узлы (unary_union со snap-rounding: концы HLR сходятся лишь
до ~1e-7, без сетки polygonize теряет грани) → грани (polygonize) → у каждой грани луч вдоль взгляда через
внутреннюю точку (IntCurvesFace): тело не задето — пустота. Касание и промах перепроверяются второй и третьей точкой.
    outline = граница {материал + пустоты, окружённые материалом};  thru = внешние границы связных пустот;
    feature = МАКСИМАЛЬНЫЕ замкнутые кривые: (А) цепочки примитивов, сомкнутые концами и не выходящие на очерк
    (окружность, прямоугольник кармана — даже если к ним примыкают или их пересекают другие линии), (Б) внешние
    границы вложенных островов линий (дырки граней материала). Грани, нарезанные линиями с Т-примыканием (ступени
    вала, части кармана), идут только при sub_faces=True с пометкой "sub_face": true — в эталоне тимлида такие
    линии живут в edges, а не в loops.
Подготовка линий: прямая ломаная (окружность с ребра) считается отрезком, ломаная на окружности (кромка отверстия
в цилиндре) — дугой; дуги одной окружности дискретизуются на общей угловой решётке, иначе наложившиеся дуги дают
сотни граней-щепок. Если очерк не сошёлся (не один или не накрывает все линии), вторая попытка на сетке ×10.
Куски после узлования привязаны к исходным примитивам (по середине и концам куска), поэтому контур отдаётся
исходными типами: соседние куски одного примитива склеены в один line / arc, стыки — аналитическое пересечение
примитивов, при касании — исходный конец примитива. Все контуры обходятся ПРОТИВ часовой, включая thru; начало —
самый левый (затем нижний) стык. Площадь точная (хорды + сегменты дуг), у окружности πr².

Ошибок наружу нет: что построилось, то и возвращается; проблемы дописываются строками в список warnings, если он
передан (вид без замкнутых линий → [] и запись в warnings). Входные примитивы не меняются, результат детерминирован.
"""
from __future__ import annotations

import math
import time

import numpy as np
import shapely
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
from OCP.IntCurvesFace import IntCurvesFace_Intersector, IntCurvesFace_ShapeIntersector
from OCP.IntCurveSurface import IntCurveSurface_Tangent
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .hlr import view_y

Vec3 = tuple[float, float, float]

MAX_PRIMS_FEATURES = 5000          # выше — feature не строятся (только outline / thru)
SLIVER = 1e-5                      # доля size²: грани и контуры мельче не считаются
RAY_INDEX_FACES = 150              # тел с большим числом граней лучи идут через индекс рамок граней
_ROLE_ORDER = {"outline": 0, "thru": 1, "feature": 2}
_NEIGHBOURS = [(dx, dy, dr) for dx in (0, -1, 1) for dy in (0, -1, 1) for dr in (0, -1, 1)]


class RayCaster:
    """Луч вдоль взгляда: задевает ли он тело. До RAY_INDEX_FACES граней — IntCurvesFace_ShapeIntersector целиком.
    У него цена луча растёт линейно с числом граней (плита с тысячами отверстий — миллисекунды на луч), поэтому
    дальше у каждой грани свой IntCurvesFace_Intersector, а кандидаты берутся из индекса рамок граней в кадре вида."""

    def __init__(self, shape, size: float):
        self.tol = max(size * 1e-7, 1e-7)
        self.faces = []
        exp = TopExp_Explorer(shape, TopAbs_FACE)
        while exp.More():
            self.faces.append(TopoDS.Face_s(exp.Current()))
            exp.Next()
        self.whole = None
        if len(self.faces) <= RAY_INDEX_FACES:
            self.whole = IntCurvesFace_ShapeIntersector()
            self.whole.Load(shape, self.tol)
        else:
            self.corners = []
            for f in self.faces:
                b = Bnd_Box()
                BRepBndLib.Add_s(f, b, False)
                x0, y0, z0, x1, y1, z1 = b.Get()
                self.corners.append([(xx, yy, zz) for xx in (x0, x1) for yy in (y0, y1) for zz in (z0, z1)])
            self.corners = np.array(self.corners)                           # (граней, 8, 3)
            self.per_face: dict[int, IntCurvesFace_Intersector] = {}
            self.trees: dict[tuple, shapely.STRtree] = {}

    @staticmethod
    def _grade(it) -> int:
        """0 — луч мимо; 2 — уверенное попадание (точка внутри грани, луч её протыкает); 1 — только касания:
        точка на границе грани (луч идёт по стенке отверстия, по ребру) либо луч касателен к поверхности."""
        n = it.NbPnt()
        for i in range(1, n + 1):
            if it.State(i) == TopAbs_IN and it.Transition(i) != IntCurveSurface_Tangent:
                return 2
        return 1 if n else 0

    def hit(self, uv, z: Vec3, x: Vec3, y: Vec3) -> int:
        u, v = float(uv[0]), float(uv[1])
        lin = gp_Lin(gp_Pnt(u * x[0] + v * y[0], u * x[1] + v * y[1], u * x[2] + v * y[2]), gp_Dir(*z))
        if self.whole is not None:
            self.whole.Perform(lin, -math.inf, math.inf)
            return self._grade(self.whole)
        tree = self.trees.get((z, x))
        if tree is None:
            cu, cv = self.corners @ np.array(x, dtype=float), self.corners @ np.array(y, dtype=float)
            pad = 10 * self.tol
            tree = self.trees[(z, x)] = shapely.STRtree(shapely.box(cu.min(axis=1) - pad, cv.min(axis=1) - pad,
                                                                    cu.max(axis=1) + pad, cv.max(axis=1) + pad))
        best = 0
        for k in tree.query(shapely.Point(u, v)).tolist():
            it = self.per_face.get(k)
            if it is None:
                it = self.per_face[k] = IntCurvesFace_Intersector(self.faces[k], self.tol)
            it.Perform(lin, -math.inf, math.inf)
            best = max(best, self._grade(it))
            if best == 2:
                break
        return best


def make_intersector(shape, size: float) -> RayCaster:
    """Лучевой пересекатель тела. Строится за миллисекунды, но при трёх видах одной детали его можно построить
    один раз и передать в build_loops(intersector=...)."""
    return RayCaster(shape, size)


def build_loops(prims: list[dict], shape, z: Vec3, x: Vec3, size: float, warnings: list | None = None,
                sub_faces: bool = False, intersector=None, stats: dict | None = None, small_rays: bool = False,
                smooth: bool = False, grid_mults: tuple = (1, 10), snap_ends: bool = False) -> list[dict]:
    """Контуры вида. prims — выход hlr.project (лучше с "eid" из plan.views; без него eid = None), кадр z / x тот же,
    что у проекции, size — габарит детали (от него допуски; 0 — взять по примитивам).
    Элемент: {"id": "loop1", "role": "outline" | "thru" | "feature", "area": мм², "depth_hint": None,
              "circle": {"eid", "c": [x, y], "r"}                       # контур — одна полная окружность
              | "segs": [{"t": "line", "eid", "p1", "p2"}, {"t": "arc", "eid", "p1", "p2", "c", "r", "ccw"},
                         {"t": "polyline", "eid", "pts"}]}              # по порядку, встык, против часовой
    Порядок: outline, thru, feature; внутри роли — по убыванию площади, затем слева направо, снизу вверх.
    warnings — если передан список, в него дописываются строки о проблемах (пусто — всё чисто);
    snap_ends — висящий конец, лежащий ближе 0,2 % габарита к чужой линии, дотягивается до ближайшей точки на ней
    (у редкой HLR-ломаной хорда отстоит от кривой, и продление по касательной её не пересекает — эталон разметки);
    grid_mults — множители сетки по попыткам (по умолчанию обычная, затем ×10, если очерк не сошёлся);
    smooth — строить и по видимым гладким рёбрам (касательный стык граней): у торца, касающегося цилиндра
    (вырожденная грань-тор), ребро очерка гладкое, и без него очерк не замыкается (эталон разметки, вторая попытка);
    small_rays — мелкие грани (меньше порога площади) тоже проверять лучом, голосование соседей — только если луч
    лишь касается (эталон разметки: тонкая перемычка 0,2 мм иначе уходит «наружу» и силуэт рвётся на части;
    планировщик зовёт без него, лист не меняется);
    sub_faces — добавить грани, нарезанные линиями с Т-примыканием ("sub_face": true); intersector — общий
    make_intersector(shape, size) на несколько видов одной детали; stats — словарь под времена этапов и счётчики."""
    warn = warnings if warnings is not None else []
    st = stats if stats is not None else {}
    tries = []
    for mult in grid_mults:                                                 # очерк не сошёлся — вторая попытка на сетке ×10
        w: list[str] = []
        b = None
        try:
            b = _Builder(prims, shape, z, x, size, w, st, intersector, mult)
            b.small_rays = small_rays
            b.smooth = smooth
            b.snap_ends = snap_ends
            loops = b.run(sub_faces)
            score = b.score(loops)
            intersector = b.inter
        except Exception as e:                                              # страховка: наружу не бросаем
            w.append(f"контуры не построены: {type(e).__name__}: {str(e).splitlines()[0][:120] if str(e) else ''}")
            loops, score = [], (False, -10 ** 9, 0.0)
        tries.append((score, loops, w, mult))
        if score[0] or b is None or not hasattr(b, "src_lines"):
            break
    score, loops, w, mult = max(tries, key=lambda t: t[0])                  # при равенстве — первая попытка
    st["attempts"] = len(tries)
    if mult != 1:
        w.insert(0, "линии вида не замкнулись на обычной сетке, контуры построены на сетке ×10")
    warn.extend(w)
    if loops and not score[0]:
        warn.append("очерк сомнителен: он не один либо не накрывает все видимые линии (разрывы в проекции HLR)")
    for lp in loops:
        lp.pop("_bb", None)
    return loops


# ---------------------------------------------------------------------------------------------- дискретизация

def _grid(size: float) -> float:
    """Шаг сетки snap-rounding: степень десяти в пределах size·(2e-5 … 2e-4), круглые координаты остаются круглыми."""
    return 10.0 ** math.floor(math.log10(max(size, 1e-3) * 2e-4))


def _n_full(r: float, sag: float) -> int:
    if r <= sag * 2:
        return 12
    return int(min(2000, max(12, math.ceil(math.pi / math.acos(1.0 - sag / r)))))


def _sample(q: dict, sag: float) -> np.ndarray:
    """Ломаная по геометрии примитива. Дуги одной окружности берут углы с общей решётки k·Δ (плюс свои концы):
    наложившиеся дуги тогда совпадают вершина в вершину и после узлования сливаются в одну линию."""
    t = q["type"]
    if t == "line":
        return np.array([q["p0"], q["p1"]], dtype=float)
    if t == "polyline":
        return np.array(q["pts"], dtype=float)
    r = q["r"]
    n = _n_full(r, sag)
    step = 2 * math.pi / n
    if t == "circle":
        ang = np.arange(n + 1) * step
    else:
        a0 = math.radians(q["a0"])
        a1 = a0 + math.radians((q["a1"] - q["a0"]) % 360.0 or 360.0)
        k0, k1 = math.ceil(a0 / step + 1e-3), math.floor(a1 / step - 1e-3)
        ang = np.r_[a0, np.arange(k0, k1 + 1) * step, a1]
    a = np.column_stack([q["c"][0] + r * np.cos(ang), q["c"][1] + r * np.sin(ang)])
    if t == "circle":
        a[-1] = a[0]
    return a


def _geometry(p: dict, tol: float, size: float) -> dict | None:
    """Проверенная геометрия примитива. Ломаная, лежащая на прямой или на окружности (HLR отдаёт ломаной
    окружность с ребра и седловую кромку отверстия в цилиндре), дальше считается отрезком или дугой."""
    t = p.get("type")
    if t == "line":
        q = {"type": "line", "p0": [float(p["p0"][0]), float(p["p0"][1])], "p1": [float(p["p1"][0]), float(p["p1"][1])]}
        ok = all(map(math.isfinite, q["p0"] + q["p1"])) and math.dist(q["p0"], q["p1"]) > 1e-9
        return q if ok else None
    if t in ("circle", "arc"):
        q = {"type": t, "c": [float(p["c"][0]), float(p["c"][1])], "r": float(p["r"])}
        if t == "arc":
            q["a0"], q["a1"] = float(p["a0"]), float(p["a1"])
        ok = all(math.isfinite(v) for k, v in q.items() if k not in ("type", "c")) and all(map(math.isfinite, q["c"])) and q["r"] > 0
        return q if ok else None
    if t != "polyline":
        return None
    a = np.asarray(p["pts"], dtype=float).reshape(-1, 2)
    if len(a) > 1:
        a = a[np.r_[True, np.abs(np.diff(a, axis=0)).max(axis=1) > 1e-12]]
    if len(a) < 2 or not np.isfinite(a).all():
        return None
    d = a[-1] - a[0]
    L = math.hypot(*d)
    if L > 1e-9:                                                            # прямая?
        off = np.abs((a[:, 0] - a[0, 0]) * d[1] - (a[:, 1] - a[0, 1]) * d[0]) / L
        along = ((a[:, 0] - a[0, 0]) * d[0] + (a[:, 1] - a[0, 1]) * d[1]) / L
        if off.max() <= tol and along.min() >= -tol and along.max() <= L + tol:
            return {"type": "line", "p0": a[0].tolist(), "p1": a[-1].tolist()}
    if len(a) >= 5:                                                         # окружность? (алгебраическая подгонка)
        m = a.mean(axis=0)
        b = a - m
        try:
            sol = np.linalg.lstsq(np.column_stack([b, np.ones(len(b))]), -(b ** 2).sum(axis=1), rcond=None)[0]
            c = -0.5 * sol[:2]
            r = math.sqrt(max(float(c @ c - sol[2]), 0.0))
            if 0 < r < 1e3 * size and np.abs(np.hypot(*(b - c).T) - r).max() <= tol:
                arc = _arc_through(a, (c + m).tolist(), r)
                if arc is not None:
                    arc["_fit"] = True                                      # общий центр берётся у настоящей окружности
                    return arc
        except Exception:
            pass
    return {"type": "polyline", "pts": a.tolist()}


def _arc_through(a: np.ndarray, c: list, r: float) -> dict | None:
    """Дуга окружности (c, r) по вершинам ломаной: направление и размах — по развёрнутым углам вершин."""
    ang = np.unwrap(np.arctan2(a[:, 1] - c[1], a[:, 0] - c[0]))
    sweep = float(ang[-1] - ang[0])
    if abs(sweep) < 1e-6 or not np.all(np.diff(ang) * np.sign(sweep) > -1e-9):
        return None
    if abs(sweep) >= 2 * math.pi - 1e-3:
        return {"type": "circle", "c": c, "r": r}
    a0, a1 = (ang[0], ang[-1]) if sweep > 0 else (ang[-1], ang[0])
    return {"type": "arc", "c": c, "r": r, "a0": math.degrees(a0) % 360.0, "a1": math.degrees(a1) % 360.0}


def _signed_area(a: np.ndarray) -> float:
    return 0.5 * float(np.dot(a[:-1, 0], a[1:, 1]) - np.dot(a[1:, 0], a[:-1, 1]))


def _centroid(a: np.ndarray, area: float) -> tuple[float, float]:
    w = a[:-1, 0] * a[1:, 1] - a[1:, 0] * a[:-1, 1]
    return (float(((a[:-1, 0] + a[1:, 0]) * w).sum() / (6 * area)), float(((a[:-1, 1] + a[1:, 1]) * w).sum() / (6 * area)))


# ---------------------------------------------------------------------------------------- стыки примитивов

def _foot(p: dict, q):
    """Ближайшая к q точка на носителе примитива (бесконечная прямая / полная окружность); у ломаной — сама q."""
    t = p["type"]
    if t == "line":
        ax, ay = p["p0"]; dx, dy = p["p1"][0] - ax, p["p1"][1] - ay
        d2 = dx * dx + dy * dy
        if d2 < 1e-18:
            return q
        s = ((q[0] - ax) * dx + (q[1] - ay) * dy) / d2
        return (ax + s * dx, ay + s * dy)
    if t in ("arc", "circle"):
        cx, cy = p["c"]; vx, vy = q[0] - cx, q[1] - cy
        d = math.hypot(vx, vy)
        if d < 1e-12:
            return q
        return (cx + vx / d * p["r"], cy + vy / d * p["r"])
    return q


_ILL = 0.02                        # sin угла пересечения, ниже которого оно считается касанием (≈1°)


def _line_circle(ln: dict, ci: dict, q):
    """(точка, надёжно ли). При касании точка пересечения плывёт как √погрешности — она ненадёжна."""
    ax, ay = ln["p0"]; dx, dy = ln["p1"][0] - ax, ln["p1"][1] - ay
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return None, False
    ux, uy = dx / length, dy / length
    cx, cy = ci["c"]; r = ci["r"]
    s = (cx - ax) * ux + (cy - ay) * uy
    fx, fy = ax + s * ux, ay + s * uy                                       # основание перпендикуляра из центра
    h2 = r * r - ((fx - cx) ** 2 + (fy - cy) ** 2)
    if h2 <= (_ILL * r) ** 2:
        return (fx, fy), False
    h = math.sqrt(h2)
    c1, c2 = (fx + h * ux, fy + h * uy), (fx - h * ux, fy - h * uy)
    return (c1 if math.dist(c1, q) <= math.dist(c2, q) else c2), True


def _circle_circle(a: dict, b: dict, q):
    (ax, ay), (bx, by) = a["c"], b["c"]
    d = math.hypot(bx - ax, by - ay)
    if d < 1e-9:                                                            # одна окружность: две дуги встык
        return _foot(a, q), False
    ux, uy = (bx - ax) / d, (by - ay) / d
    s = (d * d + a["r"] ** 2 - b["r"] ** 2) / (2 * d)
    h2 = a["r"] ** 2 - s * s
    mx, my = ax + s * ux, ay + s * uy
    if h2 <= (_ILL * min(a["r"], b["r"])) ** 2:
        return (mx, my), False
    h = math.sqrt(h2)
    c1, c2 = (mx - h * uy, my + h * ux), (mx + h * uy, my - h * ux)
    return (c1 if math.dist(c1, q) <= math.dist(c2, q) else c2), True


def _ends(p: dict | None) -> list:
    t = (p or {}).get("type")
    if t == "line":
        return [p["p0"], p["p1"]]
    if t == "arc":
        return [[p["c"][0] + p["r"] * math.cos(math.radians(a)), p["c"][1] + p["r"] * math.sin(math.radians(a))]
                for a in (p["a0"], p["a1"])]
    if t == "polyline":
        return [p["pts"][0], p["pts"][-1]]
    return []


def _joint(a: dict | None, b: dict | None, q, tol: float):
    """Точка стыка двух примитивов рядом с узлом сетки q. Надёжное аналитическое пересечение; при касании
    (паз-овал: отрезок переходит в дугу) и у дуг одной окружности — исходный конец примитива, он у HLR точный;
    иначе проекция q на аналитический примитив. Результат дальше tol от q отбрасывается (остаётся q)."""
    ta, tb = (a or {}).get("type"), (b or {}).get("type")
    r, sure = None, False
    try:
        if ta == "line" and tb == "line":
            x1, y1 = a["p0"]; x2, y2 = a["p1"]; x3, y3 = b["p0"]; x4, y4 = b["p1"]
            den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
            if abs(den) > _ILL * math.hypot(x2 - x1, y2 - y1) * math.hypot(x4 - x3, y4 - y3):
                s = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
                r, sure = (x1 + s * (x2 - x1), y1 + s * (y2 - y1)), True
            else:
                r = _foot(a, q)
        elif ta == "line" and tb in ("arc", "circle"):
            r, sure = _line_circle(a, b, q)
        elif tb == "line" and ta in ("arc", "circle"):
            r, sure = _line_circle(b, a, q)
        elif ta in ("arc", "circle") and tb in ("arc", "circle"):
            r, sure = _circle_circle(a, b, q)
        elif ta in ("line", "arc", "circle"):
            r = _foot(a, q)
        elif tb in ("line", "arc", "circle"):
            r = _foot(b, q)
        if not sure:                                                        # отрезок точнее дуги, дуга точнее ломаной
            rank = {"line": 0, "arc": 1, "polyline": 2}
            ends = [(rank[p["type"]], math.dist(e, q), e) for p in (a, b) for e in _ends(p)]
            ends = [e for e in ends if e[1] <= tol]
            if ends:
                r = min(ends, key=lambda e: (e[0], e[1]))[2]
    except Exception:
        r = None
    if r is None or not (math.isfinite(r[0]) and math.isfinite(r[1])) or math.dist(r, q) > tol:
        return (float(q[0]), float(q[1]))
    return (float(r[0]), float(r[1]))


# ------------------------------------------------------------------------------------------------ построитель

class _Builder:
    def __init__(self, prims, shape, z, x, size, warn, stats, intersector, grid_mult: int = 1):
        self.warn, self.stats, self.grid_mult = warn, stats, grid_mult
        self.shape, self.z, self.x = shape, tuple(map(float, z)), tuple(map(float, x))
        self.y = view_y(self.z, self.x)
        self.inter = intersector
        self.all_prims = prims or []
        self.ray_errors = 0
        self.size = float(size) if size and math.isfinite(size) and size > 0 else 0.0

    def _tick(self, name: str):
        now = time.perf_counter()
        self.stats[name] = self.stats.get(name, 0.0) + now - self._t
        self._t = now

    # -------------------------------------------------------------------------------------------- 1. линии
    def _prepare(self) -> bool:
        src = []
        for p in self.all_prims:
            try:
                if p.get("style") != "visible" or p.get("edge") not in (("sharp", "outline", "smooth")
                                                                        if getattr(self, "smooth", False) else ("sharp", "outline")):
                    continue
                src.append(p)
            except Exception:
                continue
        if not self.size:
            xs = [v for p in src for v in _rough_extent(p)]
            self.size = (max(xs) - min(xs)) if xs else 1.0
        self.g = g = _grid(self.size) * self.grid_mult
        self.thr = SLIVER * self.size ** 2
        keep, geo = [], []                                                  # geo: геометрия для стыков и типа сегмента
        for p in src:
            try:
                q = _geometry(p, g * 0.25, self.size)
            except Exception:
                q = None
            if q is None:
                self.warn.append(f"примитив пропущен: {p.get('eid') or p.get('type')}")
                continue
            keep.append(p); geo.append(q)
        self._share_carriers(geo)
        pts = [_sample(q, g * 0.25) for q in geo]
        self.src, self.geo, n = keep, geo, len(keep)
        self.stats["n_prims"] = n
        if n == 0:
            self.warn.append("нет видимых sharp / outline примитивов")
            return False

        # концы, сошедшиеся ближе 1.5 шага, сводятся в одну точку; одинокий конец (ножка Т-примыкания)
        # продлевается на 2.5 шага, чтобы наверняка пересечь перекладину; хвост за ней polygonize отбросит
        closed = [q["type"] == "circle" or (len(a) > 3 and math.dist(a[0], a[-1]) <= g) for q, a in zip(geo, pts)]
        for a, c in zip(pts, closed):
            if c:
                a[-1] = a[0]
        ends = [(i, k) for i in range(n) if not closed[i] for k in (0, -1)]
        self.end_cluster = {}                                               # (примитив, 0 | -1) → номер узла концов
        self.cluster_size = []
        if ends:
            ep = np.array([pts[i][k] for i, k in ends])
            tree = shapely.STRtree(shapely.points(ep))
            a_idx, b_idx = tree.query(shapely.points(ep), predicate="dwithin", distance=1.5 * g)
            parent = list(range(len(ends)))

            def find(v):
                while parent[v] != v:
                    parent[v] = parent[parent[v]]
                    v = parent[v]
                return v
            for u, v in zip(a_idx.tolist(), b_idx.tolist()):
                ru, rv = find(u), find(v)
                if ru != rv:
                    parent[max(ru, rv)] = min(ru, rv)
            roots: dict[int, int] = {}
            members: dict[int, list[int]] = {}
            for e in range(len(ends)):
                members.setdefault(find(e), []).append(e)
            for root, mem in members.items():
                cid = roots.setdefault(root, len(roots))
                rep = min(mem, key=lambda e: (geo[ends[e][0]]["type"] != "line", e))    # отрезок точнее дуги
                for e in mem:
                    i, k = ends[e]
                    pts[i][k] = ep[rep]
                    self.end_cluster[(i, k)] = cid
            self.cluster_size = [0] * len(roots)
            for e in range(len(ends)):
                self.cluster_size[self.end_cluster[ends[e]]] += 1
            ext = max(2.5 * g, 1.5 * max(self.size * 2e-4, 0.01))          # перекладина-ломаная отстоит от кривой на прогиб HLR
            snap = {}
            if getattr(self, "snap_ends", False):
                # висящий конец → ближайшая точка чужой линии ближе 0,2 % габарита (с перехлёстом на шаг сетки)
                lines0 = shapely.linestrings(np.vstack(pts), indices=np.repeat(np.arange(n), [len(a) for a in pts]))
                ltree = shapely.STRtree(lines0)
                lim = 2e-3 * self.size
                for i in range(n):
                    if closed[i]:
                        continue
                    for k in (0, -1):
                        if self.cluster_size[self.end_cluster[(i, k)]] != 1:
                            continue
                        P = shapely.points(pts[i][k])
                        best = None
                        for j in ltree.query(P, predicate="dwithin", distance=lim).tolist():
                            if j == i:
                                continue
                            dj = shapely.distance(P, lines0[j])
                            if best is None or dj < best[0]:
                                best = (dj, j)
                        if best is not None and best[0] > 1e-12:
                            Q = np.asarray(shapely.get_coordinates(shapely.shortest_line(P, lines0[best[1]]))[-1])
                            d = Q - pts[i][k]
                            L = math.hypot(*d)
                            snap[(i, k)] = Q + d / L * g if L > 1e-12 else None
            for i in range(n):
                if closed[i]:
                    continue
                a = pts[i]
                head = tail = None
                if self.cluster_size[self.end_cluster[(i, 0)]] == 1:
                    d = a[0] - a[1]; L = math.hypot(*d)
                    head = snap.get((i, 0)) if snap.get((i, 0)) is not None else (a[0] + d / L * ext if L > 1e-12 else None)
                if self.cluster_size[self.end_cluster[(i, -1)]] == 1:
                    d = a[-1] - a[-2]; L = math.hypot(*d)
                    tail = snap.get((i, -1)) if snap.get((i, -1)) is not None else (a[-1] + d / L * ext if L > 1e-12 else None)
                if head is not None or tail is not None:
                    pts[i] = np.vstack([x for x in (head, a, tail) if x is not None])
        self.closed = closed
        counts = np.array([len(a) for a in pts])
        self.src_lines = shapely.linestrings(np.vstack(pts), indices=np.repeat(np.arange(n), counts))
        return True

    def _share_carriers(self, geo: list[dict]):
        """Окружности и дуги с совпавшими (до шага сетки) центром и радиусом получают общие c и r — иначе решётки
        дискретизации не совпадут. Короткая ломаная (3–4 вершины), все вершины которой лежат на такой окружности,
        становится её дугой."""
        g = self.g
        cells: dict[tuple, tuple] = {}
        carriers = []
        order = sorted((i for i, q in enumerate(geo) if q["type"] in ("arc", "circle")),
                       key=lambda i: (geo[i].get("_fit", False), i))
        for i in order:
            q = geo[i]
            key = (round(q["c"][0] / (2 * g)), round(q["c"][1] / (2 * g)), round(q["r"] / (2 * g)))
            near = (cells.get((key[0] + dx, key[1] + dy, key[2] + dr)) for dx, dy, dr in _NEIGHBOURS)
            hit = next((c for c in near if c and abs(c[0] - q["c"][0]) <= g and abs(c[1] - q["c"][1]) <= g
                        and abs(c[2] - q["r"]) <= g), None)
            if hit is None:
                hit = cells[key] = (q["c"][0], q["c"][1], q["r"])
                carriers.append(hit)
            elif q["type"] == "arc":                                        # углы концов — уже относительно общего центра
                e0, e1 = ([q["c"][0] + q["r"] * math.cos(math.radians(a)), q["c"][1] + q["r"] * math.sin(math.radians(a))]
                          for a in (q["a0"], q["a1"]))
                q["a0"] = math.degrees(math.atan2(e0[1] - hit[1], e0[0] - hit[0])) % 360.0
                q["a1"] = math.degrees(math.atan2(e1[1] - hit[1], e1[0] - hit[0])) % 360.0
            q["c"], q["r"] = [hit[0], hit[1]], hit[2]
        if not carriers:
            return
        car = np.array(carriers)
        for i, q in enumerate(geo):
            if q["type"] != "polyline" or len(q["pts"]) > 4 or len(q["pts"]) < 3:
                continue
            a = np.array(q["pts"])
            dev = np.abs(np.hypot(a[:, None, 0] - car[None, :, 0], a[:, None, 1] - car[None, :, 1]) - car[None, :, 2]).max(axis=0)
            k = int(dev.argmin())
            if dev[k] <= 0.5 * g:
                arc = _arc_through(a, [float(car[k, 0]), float(car[k, 1])], float(car[k, 2]))
                if arc is not None and arc["type"] == "arc":
                    geo[i] = arc

    # ------------------------------------------------------------------------------------ 2. узлы и грани
    def _node(self) -> bool:
        g = self.g
        try:
            merged = shapely.unary_union(self.src_lines, grid_size=g)
        except Exception as e:
            self.warn.append(f"snap-rounding не прошёл ({type(e).__name__}), узлы без сетки")
            try:
                merged = shapely.unary_union(shapely.set_precision(self.src_lines, g))
            except Exception as e2:
                self.warn.append(f"узлование не удалось: {type(e2).__name__}")
                return False
        parts = shapely.get_parts(merged)
        parts = parts[(shapely.get_type_id(parts) == 1) & (shapely.length(parts) > 0)]
        if len(parts) == 0:
            self.warn.append("после узлования линий нет")
            return False
        self.pieces = parts
        pc, pidx = shapely.get_coordinates(parts, return_index=True)
        cnt = np.bincount(pidx, minlength=len(parts))
        self.p_off = np.r_[0, np.cumsum(cnt)]
        self.pc = pc
        self.p_len = shapely.length(parts)
        kx = np.rint(pc[:, 0] / g).astype(np.int64); ky = np.rint(pc[:, 1] / g).astype(np.int64)
        self.kmin = (int(kx.min()) - 2, int(ky.min()) - 2)
        self.pkey = ((kx - self.kmin[0]) << 32) | (ky - self.kmin[1])

        faces = shapely.get_parts(shapely.polygonize(list(parts)))
        faces = faces[shapely.get_type_id(faces) == 3]
        if len(faces) == 0:
            self.warn.append("видимые линии не замыкаются ни в одну грань")
            return False
        self.faces = faces
        self.f_area = shapely.area(faces)
        return True

    def _adjacency(self):
        """Кто слева и справа у каждого куска; заодно кольца граней как последовательности (кусок, направление)."""
        off, key = self.p_off, self.pkey.tolist()
        first: dict[tuple[int, int], tuple[int, int, int]] = {}
        n = len(self.pieces)
        for i in range(n):
            s, e = int(off[i]), int(off[i + 1]) - 1
            first[(key[s], key[s + 1])] = (i, 1, e - s)
            first[(key[e], key[e - 1])] = (i, -1, e - s)
        self.node_a = [key[int(off[i])] for i in range(n)]
        self.node_b = [key[int(off[i + 1]) - 1] for i in range(n)]
        self.left = [-1] * n
        self.right = [-1] * n

        rings, r_face = shapely.get_rings(self.faces, return_index=True)
        ccw = shapely.is_ccw(rings)
        rc, r_idx = shapely.get_coordinates(rings, return_index=True)
        rk = (((np.rint(rc[:, 0] / self.g).astype(np.int64) - self.kmin[0]) << 32)
              | (np.rint(rc[:, 1] / self.g).astype(np.int64) - self.kmin[1]))
        r_off = np.r_[0, np.cumsum(np.bincount(r_idx, minlength=len(rings)))]
        self.face_rings: list[list] = [[] for _ in range(len(self.faces))]   # [внешнее, дырки…]; None — не разобрано
        bad = 0
        for j in range(len(rings)):
            f = int(r_face[j])
            exterior = not self.face_rings[f]
            seq = _walk(rk[r_off[j]:r_off[j + 1]].tolist(), first)
            self.face_rings[f].append(seq)
            if seq is None:
                bad += 1
                continue
            on_left = bool(ccw[j]) == exterior                              # грань слева по ходу кольца
            for pid, d in seq:
                if on_left == (d > 0):
                    self.left[pid] = f
                else:
                    self.right[pid] = f
        if bad:
            self.warn.append(f"кольца граней не разложены на куски: {bad}")

    # ------------------------------------------------------------------------------ 3. материал или пустота
    def _classify(self):
        nf = len(self.faces)
        big = np.flatnonzero(self.f_area >= self.thr)
        material = np.ones(nf, dtype=bool)
        if self.inter is None:
            try:
                self.inter = make_intersector(self.shape, self.size)
            except Exception as e:
                self.warn.append(f"тело недоступно для лучей ({type(e).__name__}): пустоты не отличить, все грани считаются материалом")
                big = big[:0]
        rays = 0
        if len(big):
            polys = self.faces[big]
            p0 = shapely.get_coordinates(shapely.point_on_surface(polys))
            for n_, f in enumerate(big.tolist()):
                # Уверенное попадание (луч протыкает грань тела внутри её границ) — сразу материал. Промах и касание
                # (луч по стенке отверстия, по ребру) перепроверяются второй точкой, при разногласии — третьей.
                # Итог: материал, если промахов нет, либо промах один и есть уверенное попадание.
                casts = [self._hit(p0[n_])]
                if casts[0] != 2:
                    for frac, vertical in ((0.37, True), (0.71, False)):
                        if len(casts) == 2 and (casts == [0, 0] or sorted(casts) == [1, 2]):
                            break
                        q = _scan_points(polys[n_:n_ + 1], frac, vertical)[0]
                        if q is not None:
                            casts.append(self._hit(q))
                    material[f] = casts.count(0) == 0 or (casts.count(2) >= 1 and casts.count(0) <= 1)
                    if len(casts) == 3:
                        self.stats["ray_conflicts"] = self.stats.get("ray_conflicts", 0) + 1
                rays += len(casts)
        self.stats["rays"] = rays
        if self.ray_errors:
            self.warn.append(f"лучей со сбоем OCC: {self.ray_errors} — такие грани считаются материалом")
        # мелкая грань — чей сосед по длине общей границы перевешивает
        small = np.flatnonzero(self.f_area < self.thr).tolist()
        if small and getattr(self, "small_rays", False) and self.inter is not None:
            # точный режим: уверенное попадание — материал, два промаха — не материал; касание — голосованием ниже
            polys_s = self.faces[small]
            ps = shapely.get_coordinates(shapely.point_on_surface(polys_s))
            undecided = []
            for n_, f in enumerate(small):
                c0 = self._hit(ps[n_])
                if c0 == 2:
                    material[f] = True
                    continue
                if c0 == 0:
                    q = _scan_points(polys_s[n_:n_ + 1], 0.5, True)[0]
                    if q is None or self._hit(q) == 0:
                        material[f] = False
                        continue
                undecided.append(f)
            self.stats["small_rays"] = len(small)
            small = undecided
        if small:
            sm = set(small)
            w = {f: [0.0, 0.0] for f in small}                              # [материал, пустота / снаружи]
            for pid in range(len(self.pieces)):
                l, r = self.left[pid], self.right[pid]
                for a, b in ((l, r), (r, l)):
                    if a in sm and b not in sm and a != b:
                        w[a][0 if (b >= 0 and material[b]) else 1] += float(self.p_len[pid])
            for f in small:
                material[f] = w[f][0] >= w[f][1]
        self.material = material

    def _hit(self, uv) -> int:
        try:
            return self.inter.hit(uv, self.z, self.x, self.y)
        except Exception:                                                   # сбой OCC на одном луче: считаем касанием
            self.ray_errors += 1
            return 1

    def _regions(self):
        """Класс грани: 1 материал, 2 пустота внутри очерка, 0 снаружи. Пустота, выходящая наружу хотя бы одним
        куском, — не отверстие (такое даёт только сбой проекции), она считается наружной областью."""
        nf = len(self.faces)
        parent = list(range(nf))

        def find(v):
            while parent[v] != v:
                parent[v] = parent[parent[v]]
                v = parent[v]
            return v
        mat = self.material
        for l, r in zip(self.left, self.right):
            if l >= 0 and r >= 0 and not mat[l] and not mat[r]:
                a, b = find(l), find(r)
                if a != b:
                    parent[max(a, b)] = min(a, b)
        open_roots = set()
        for l, r in zip(self.left, self.right):
            if (l < 0) != (r < 0):
                f = l if l >= 0 else r
                if not mat[f]:
                    open_roots.add(find(f))
        cls = [1 if mat[f] else (0 if find(f) in open_roots else 2) for f in range(nf)]
        lost = sum(float(self.f_area[f]) for f in range(nf) if cls[f] == 0)
        if lost > 10 * self.thr:
            self.warn.append(f"пустая область открыта наружу, площадь {lost:.3f}: очерк обходит её")
        self.cls = cls
        self.comp = [find(f) for f in range(nf)]

    # ----------------------------------------------------------------------------------- 4. обход границ
    def _dir_out(self, code: int):
        pid, fwd = code >> 1, not (code & 1)
        s, e = int(self.p_off[pid]), int(self.p_off[pid + 1]) - 1
        a, b = (self.pc[s], self.pc[s + 1]) if fwd else (self.pc[e], self.pc[e - 1])
        return math.atan2(b[1] - a[1], b[0] - a[0])

    def _dir_in(self, code: int):
        pid, fwd = code >> 1, not (code & 1)
        s, e = int(self.p_off[pid]), int(self.p_off[pid + 1]) - 1
        a, b = (self.pc[e - 1], self.pc[e]) if fwd else (self.pc[s + 1], self.pc[s])
        return math.atan2(b[1] - a[1], b[0] - a[0])

    def _trace(self, oriented: list[int], what: str) -> list[list[tuple[int, int]]]:
        """Кольца из ориентированных кусков (область слева). В узле, где сходятся несколько колец, берётся первый
        кусок по часовой от обратного входящего направления — кольцо не перескакивает на соседнюю область."""
        starts: dict[int, list[int]] = {}
        for c in oriented:
            pid = c >> 1
            starts.setdefault(self.node_b[pid] if c & 1 else self.node_a[pid], []).append(c)
        used: set[int] = set()
        out, broken = [], 0
        for c0 in oriented:
            if c0 in used:
                continue
            chain, cur = [c0], c0
            used.add(c0)
            ok = False
            for _ in range(len(oriented) + 1):
                pid = cur >> 1
                node = self.node_a[pid] if cur & 1 else self.node_b[pid]
                cands = [c for c in starts.get(node, ()) if c == c0 or c not in used]
                if not cands:
                    break
                if len(cands) == 1:
                    nxt = cands[0]
                else:
                    back = self._dir_in(cur) + math.pi
                    nxt = min(cands, key=lambda c: ((back - self._dir_out(c)) % (2 * math.pi)) or 2 * math.pi)
                if nxt == c0:
                    ok = True
                    break
                chain.append(nxt); used.add(nxt); cur = nxt
            if ok:
                out.append([(c >> 1, -1 if c & 1 else 1) for c in chain])
            else:
                broken += 1
        if broken:
            self.warn.append(f"{what}: незамкнутых цепочек границы {broken}")
        return out

    def _coords(self, seq) -> np.ndarray:
        chunks = []
        for pid, d in seq:
            a = self.pc[int(self.p_off[pid]):int(self.p_off[pid + 1])]
            chunks.append(a[:-1] if d > 0 else a[::-1][:-1])
        a = np.vstack(chunks)
        return np.vstack([a, a[:1]])

    def _boundaries(self):
        cls = self.cls
        side = lambda f: cls[f] if f >= 0 else 0
        out_codes, thru_codes = [], []
        for pid in range(len(self.pieces)):
            l, r = side(self.left[pid]), side(self.right[pid])
            if (l > 0) != (r > 0):
                out_codes.append(pid * 2 + (0 if l > 0 else 1))             # внутренность очерка слева
            elif (l == 2) != (r == 2):
                thru_codes.append(pid * 2 + (0 if l == 2 else 1))           # пустота слева
        found = []                                                          # (роль, куски, координаты, площадь со знаком, sub_face)
        for seq in self._trace(out_codes, "очерк"):
            c = self._coords(seq); a = _signed_area(c)
            if a > 0:
                found.append(("outline", seq, c, a, False))
            elif abs(a) > self.thr:
                self.warn.append("внутри очерка осталась наружная область — пропущена")
        for seq in self._trace(thru_codes, "сквозные"):
            c = self._coords(seq); a = _signed_area(c)
            if a > 0:
                found.append(("thru", seq, c, a, False))
            elif abs(a) > self.thr:                                         # остров материала внутри отверстия
                found.append(("outline", seq, c, a, False))
                self.warn.append("остров материала внутри сквозного отверстия: отдан вторым outline")
        return found

    # ---------------------------------------------------------------------------------------- 5. feature
    def _features(self, sub_faces: bool):
        found = []
        # (Б) дырки граней материала = внешние границы вложенных островов линий
        for f, rings in enumerate(self.face_rings):
            if self.cls[f] != 1:
                continue
            for k, seq in enumerate(rings):
                if seq is None or (k == 0 and not sub_faces):
                    continue
                c = self._coords(seq)
                found.append(("feature", seq, c, _signed_area(c), k == 0))
        # (А) цепочки примитивов, сомкнутые концами
        for chain in self._closed_chains():
            seq = self._chain_to_seq(chain)
            if seq is not None:
                c = self._coords(seq)
                found.append(("feature", seq, c, _signed_area(c), False))
        return found

    def _closed_chains(self) -> list[list[int]]:
        n = len(self.src)
        out = [[i] for i in range(n) if self.closed[i]]
        by_cluster: dict[int, list[tuple[int, int]]] = {}
        for (i, k), cid in self.end_cluster.items():
            by_cluster.setdefault(cid, []).append((i, k))
        seen = set()
        for i0 in range(n):
            if self.closed[i0] or i0 in seen:
                continue
            chain, i, k = [i0], i0, -1
            ok = False
            for _ in range(n + 1):
                mem = by_cluster.get(self.end_cluster.get((i, k), -1), [])
                if len(mem) != 2:
                    break
                j, kj = mem[0] if mem[1] == (i, k) else mem[1]
                if j == i:                                                  # оба конца одного примитива — не цепочка
                    break
                if j == i0:
                    ok = kj == 0
                    break
                if j in seen or j in chain:
                    break
                chain.append(j)
                i, k = j, (-1 if kj == 0 else 0)
            seen.update(chain)
            if ok and len(chain) >= 2:
                out.append(chain)
        return out

    def _chain_to_seq(self, chain: list[int]):
        """Куски примитивов цепочки → замкнутая последовательность. None, если цепочка не вся лежит на материале
        или куски не выстраиваются в простой цикл."""
        pids = [pid for i in chain for pid in self.by_src.get(i, ()) if self.left[pid] >= 0 or self.right[pid] >= 0]
        if not pids:
            return None
        side = lambda f: self.cls[f] if f >= 0 else 0
        if any(side(self.left[p]) == 0 or side(self.right[p]) == 0 for p in pids):     # кусок на очерке: это не feature,
            return None                                                                # иначе у вала одна ступень из трёх
        if any(side(self.left[p]) != 1 and side(self.right[p]) != 1 for p in pids):
            return None
        at: dict[int, list[int]] = {}
        for p in pids:
            at.setdefault(self.node_a[p], []).append(p)
            at.setdefault(self.node_b[p], []).append(p)
        if any(len(v) != 2 for v in at.values()):
            return None
        seq, cur, node = [], pids[0], self.node_a[pids[0]]
        for _ in range(len(pids)):
            d = 1 if self.node_a[cur] == node else -1
            seq.append((cur, d))
            node = self.node_b[cur] if d > 0 else self.node_a[cur]
            a, b = at[node]
            cur = b if a == cur else a
            if cur == pids[0]:
                break
        return seq if len(seq) == len(pids) and node == self.node_a[pids[0]] else None

    # --------------------------------------------------------------------------- 6. привязка к примитивам
    def _map_sources(self):
        """У каждого куска — список исходных примитивов, на которых он лежит целиком (середина и оба конца), лучший
        первым: ближе, затем аналитический раньше ломаной, затем по порядку."""
        g, n = self.g, len(self.pieces)
        tol = 1.5 * g
        mid = shapely.line_interpolate_point(self.pieces, 0.5, normalized=True)
        tree = shapely.STRtree(self.src_lines)
        pi, si = tree.query(mid, predicate="dwithin", distance=tol)
        a_pts = shapely.points(self.pc[self.p_off[:-1]]); b_pts = shapely.points(self.pc[self.p_off[1:] - 1])
        lines = self.src_lines[si]
        d = np.maximum.reduce([shapely.distance(mid[pi], lines), shapely.distance(a_pts[pi], lines),
                               shapely.distance(b_pts[pi], lines)])
        rank = np.array([p["type"] == "polyline" for p in self.geo], dtype=np.int64)[si]
        bucket = np.floor(d / (0.5 * g)).astype(np.int64)
        order = np.lexsort((si, rank, bucket, pi))
        cands: list[list[int]] = [[] for _ in range(n)]
        for k in order.tolist():
            if d[k] <= tol:
                cands[int(pi[k])].append(int(si[k]))
        lost = 0
        for pid in range(n):
            if not cands[pid]:
                near = tree.nearest(mid[pid])
                if near is not None and shapely.distance(mid[pid], self.src_lines[int(near)]) <= 4 * g:
                    cands[pid].append(int(near))
                elif self.left[pid] >= 0 or self.right[pid] >= 0:
                    lost += 1
        if lost:
            self.warn.append(f"куски без исходного примитива: {lost}")
        self.p_cands = cands
        self.p_src = [c[0] if c else -1 for c in cands]
        self.by_src: dict[int, list[int]] = {}
        for pid, i in enumerate(self.p_src):
            self.by_src.setdefault(i, []).append(pid)

    # ------------------------------------------------------------------------------------- 7. сборка segs
    def _assemble(self, role: str, seq, coords: np.ndarray, extra: dict | None = None) -> dict | None:
        area_ring = _signed_area(coords)
        if area_ring < 0:                                                   # всё отдаём против часовой
            seq = [(pid, -d) for pid, d in reversed(seq)]
            coords = coords[::-1]
            area_ring = -area_ring
        n = len(seq)
        # источники жадно от самого длинного куска: короткий кусок у перекрёстка лежит сразу на двух примитивах
        k0 = max(range(n), key=lambda k: float(self.p_len[seq[k][0]]))
        seq = seq[k0:] + seq[:k0]
        srcs, cur = [], self.p_src[seq[0][0]]
        for pid, _ in seq:
            if cur not in self.p_cands[pid]:
                cur = self.p_src[pid]
            srcs.append(cur)
        k = n - 1                                                           # хвост, принадлежащий первой группе
        while k > 0 and srcs[k] == srcs[0]:
            k -= 1
        shift = (k + 1) % n
        seq, srcs = seq[shift:] + seq[:shift], srcs[shift:] + srcs[:shift]
        groups: list[list[int]] = []
        for i in range(n):
            if groups and srcs[i] == srcs[groups[-1][0]]:
                groups[-1].append(i)
            else:
                groups.append([i])
        base = {"id": "", "role": role, "area": 0.0, "depth_hint": None}
        if extra:
            base.update(extra)
        prim = lambda gi: self.geo[srcs[groups[gi][0]]] if srcs[groups[gi][0]] >= 0 else None
        eid_of = lambda gi: self.src[srcs[groups[gi][0]]].get("eid") if srcs[groups[gi][0]] >= 0 else None

        if len(groups) == 1:
            p = prim(0)
            if p is not None and p["type"] == "circle":
                base["area"] = math.pi * p["r"] ** 2
                base["circle"] = {"eid": eid_of(0), "c": [float(p["c"][0]), float(p["c"][1])], "r": float(p["r"])}
                return base
            base["area"] = area_ring
            pts = self._group_pts(seq, groups[0])
            pts[-1] = pts[0]
            base["segs"] = [{"t": "polyline", "eid": eid_of(0), "pts": pts.tolist()}]
            return base

        m = len(groups)
        tol = 4 * self.g
        joints = []                                                         # стык перед группой gi
        for gi in range(m):
            pid, d = seq[groups[gi][0]]
            q = self.pc[int(self.p_off[pid])] if d > 0 else self.pc[int(self.p_off[pid + 1]) - 1]
            joints.append(_joint(prim(gi - 1), prim(gi), q, tol))
        start = min(range(m), key=lambda gi: (round(joints[gi][0], 9), round(joints[gi][1], 9)))
        segs, exact, verts = [], 0.0, []
        for step in range(m):
            gi = (start + step) % m
            p, p1, p2 = prim(gi), joints[gi], joints[(gi + 1) % m]
            eid = eid_of(gi)
            t = p["type"] if p else "polyline"
            if t == "line":
                segs.append({"t": "line", "eid": eid, "p1": list(p1), "p2": list(p2)})
                verts.append(p1)
            elif t in ("arc", "circle"):
                gp = self._group_pts(seq, groups[gi])
                c, r = p["c"], float(p["r"])
                ang = np.unwrap(np.arctan2(gp[:, 1] - c[1], gp[:, 0] - c[0]))
                sweep = float(ang[-1] - ang[0])
                ccw = sweep > 0
                a1 = math.atan2(p1[1] - c[1], p1[0] - c[0]); a2 = math.atan2(p2[1] - c[1], p2[0] - c[0])
                th = ((a2 - a1) if ccw else (a1 - a2)) % (2 * math.pi)
                if abs(th - abs(sweep)) > math.pi:                          # почти полный оборот между близкими стыками
                    th += 2 * math.pi if th < abs(sweep) else -2 * math.pi
                exact += (1 if ccw else -1) * 0.5 * r * r * (th - math.sin(th))
                segs.append({"t": "arc", "eid": eid, "p1": list(p1), "p2": list(p2),
                             "c": [float(c[0]), float(c[1])], "r": r, "ccw": bool(ccw)})
                verts.append(p1)
            else:
                gp = self._group_pts(seq, groups[gi])
                gp[0], gp[-1] = p1, p2
                segs.append({"t": "polyline", "eid": eid, "pts": gp.tolist()})
                verts.extend(map(tuple, gp[:-1].tolist()))
        va = np.array(verts + [verts[0]], dtype=float)
        exact += _signed_area(va)
        perim = float(np.hypot(*np.diff(coords, axis=0).T).sum())
        if abs(exact - area_ring) > 1e-6 * area_ring + 0.5 * self.g * perim:      # хорды внутри дуг + сдвиг узлов на сетку
            self.warn.append(f"{role}: площадь по сегментам {exact:.4f} расходится с кольцом {area_ring:.4f}, взята по кольцу")
            exact = area_ring
        base["area"] = exact
        base["segs"] = segs
        return base

    def _group_pts(self, seq, idxs) -> np.ndarray:
        chunks = []
        for n_, i in enumerate(idxs):
            pid, d = seq[i]
            a = self.pc[int(self.p_off[pid]):int(self.p_off[pid + 1])]
            a = a if d > 0 else a[::-1]
            chunks.append(a if n_ == 0 else a[1:])
        return np.vstack(chunks).astype(float)

    def score(self, loops: list[dict]) -> tuple:
        """(очерк один и накрывает все линии, −число очерков, площадь очерков) — чем больше, тем лучше."""
        outs = [lp for lp in loops if lp["role"] == "outline"]
        if not outs or not hasattr(self, "src_lines"):
            return (False, -10 ** 6, 0.0)
        bb = shapely.total_bounds(self.src_lines)
        lo = np.array([lp["_bb"][:2] for lp in outs]).min(axis=0); hi = np.array([lp["_bb"][2:] for lp in outs]).max(axis=0)
        tol = max(4 * self.g, 1e-3 * self.size) + max(2.5 * self.g, 1.5 * max(self.size * 2e-4, 0.01))
        covered = bool(np.all(np.abs(np.r_[lo, hi] - bb) <= tol))
        return (covered and len(outs) == 1, -len(outs), sum(lp["area"] for lp in outs))

    # ------------------------------------------------------------------------------------------------ run
    def run(self, sub_faces: bool) -> list[dict]:
        self._t = time.perf_counter()
        if not self._prepare():
            return []
        self._tick("t_sample")
        if not self._node():
            return []
        self._tick("t_node")
        self._adjacency()
        self._tick("t_adjacency")
        self.stats["n_pieces"], self.stats["n_faces"] = len(self.pieces), len(self.faces)
        self._classify()
        self._tick("t_rays")
        self._regions()
        found = self._boundaries()
        self._tick("t_trace")
        self._map_sources()
        self._tick("t_sources")
        if len(self.src) > MAX_PRIMS_FEATURES:
            self.warn.append(f"примитивов {len(self.src)} > {MAX_PRIMS_FEATURES}: feature не строятся")
        else:
            try:
                found += self._features(sub_faces)
            except Exception as e:
                self.warn.append(f"feature не построены: {type(e).__name__}: {e}")
        self._tick("t_features")

        # дубли: тот же набор кусков либо те же площадь, рамка и центр тяжести (кольцо обошло мелкую грань с другой стороны)
        loops, seen_sets = [], set()
        seen_geo: dict[tuple, list] = {}
        tol_box = 4 * self.g + math.sqrt(self.thr) * 0.1
        for role, seq, c, area, is_sub in sorted(found, key=lambda it: (_ROLE_ORDER[it[0]], it[4])):
            if abs(area) < self.thr:
                continue
            key = frozenset(pid for pid, _ in seq)
            if key in seen_sets:
                continue
            box = (c[:, 0].min(), c[:, 1].min(), c[:, 0].max(), c[:, 1].max()) + _centroid(c, area)
            cell = (math.floor(box[4] / tol_box), math.floor(box[5] / tol_box))
            near = [it for dx in (-1, 0, 1) for dy in (-1, 0, 1) for it in seen_geo.get((cell[0] + dx, cell[1] + dy), ())]
            if any(abs(abs(area) - a2) <= self.thr and max(abs(u - v) for u, v in zip(box, b2)) <= tol_box for a2, b2 in near):
                continue
            seen_sets.add(key); seen_geo.setdefault(cell, []).append((abs(area), box))
            try:
                lp = self._assemble(role, seq, c, {"sub_face": True} if is_sub else None)
            except Exception as e:
                self.warn.append(f"{role}: контур не собран: {type(e).__name__}: {e}")
                lp = None
            if lp is not None:
                lp["_box"] = box
                loops.append(lp)
        loops.sort(key=lambda lp: (_ROLE_ORDER[lp["role"]], -round(lp["area"], 6), round(lp["_box"][0], 6), round(lp["_box"][1], 6)))
        for i, lp in enumerate(loops):
            lp["id"] = f"loop{i + 1}"
            lp["_bb"] = lp.pop("_box")[:4]
        self._tick("t_assemble")
        return loops


# ------------------------------------------------------------------------------------------------ помощники

def _rough_extent(p: dict) -> list[float]:
    try:
        t = p["type"]
        if t == "line":
            return [p["p0"][0], p["p1"][0], p["p0"][1], p["p1"][1]]
        if t in ("circle", "arc"):
            return [p["c"][0] - p["r"], p["c"][0] + p["r"], p["c"][1] - p["r"], p["c"][1] + p["r"]]
        if t == "polyline":
            return [v for q in p["pts"] for v in q]
    except Exception:
        pass
    return []


def _walk(keys: list[int], first: dict) -> list[tuple[int, int]] | None:
    """Кольцо грани → последовательность (кусок, направление). Кольца polygonize собраны из целых кусков,
    остаётся найти вершину, с которой начинается кусок."""
    n = len(keys) - 1
    if n < 2:
        return None
    ring = keys[:-1]
    s = next((j for j in range(n) if (ring[j], ring[(j + 1) % n]) in first), None)
    if s is None:
        return None
    out, steps, j = [], 0, s
    while steps < n:
        item = first.get((ring[j % n], ring[(j + 1) % n]))
        if item is None:
            return None
        out.append((item[0], item[1]))
        j += item[2]; steps += item[2]
    return out if steps == n else None


def _scan_points(polys, frac: float, vertical: bool) -> list:
    """Внутренняя точка на секущей прямой (доля frac габарита грани): середина самого длинного отрезка внутри."""
    b = shapely.bounds(polys)
    if vertical:
        c = b[:, 0] + frac * (b[:, 2] - b[:, 0])
        seg = np.stack([np.column_stack([c, b[:, 1] - 1.0]), np.column_stack([c, b[:, 3] + 1.0])], axis=1)
    else:
        c = b[:, 1] + frac * (b[:, 3] - b[:, 1])
        seg = np.stack([np.column_stack([b[:, 0] - 1.0, c]), np.column_stack([b[:, 2] + 1.0, c])], axis=1)
    try:
        inter = shapely.intersection(polys, shapely.linestrings(seg))
    except Exception:
        return [None] * len(polys)
    out = []
    for geom in inter:
        parts = [q for q in shapely.get_parts(geom) if q.geom_type == "LineString" and q.length > 0]
        if not parts:
            out.append(None)
            continue
        best = max(parts, key=lambda q: q.length)
        m = best.interpolate(0.5, normalized=True)
        out.append((m.x, m.y))
    return out
