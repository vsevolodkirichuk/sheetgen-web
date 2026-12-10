# -*- coding: utf-8 -*-
"""
Планировщик размеров по координатным уровням. Цель — ПОЛНЫЙ лист: каждая координата каждого видимого элемента
выражается через размеры листа. Неполнота допустима только как намеренный дефект (defect_rate) с меткой в эталоне.

Уровень — значение координаты вдоль оси детали, на котором лежит что-то образмериваемое: грань (линия вида,
перпендикулярная оси), центр отверстия, край габарита, вершина наклонной линии, точка касания скругления.
Одна ось видна на двух видах, поэтому уровни сводятся в общую таблицу по осям X, Y, Z, и размер ставится один раз —
на виде, где оба уровня видны лучше. Порядок:
  1. зависимые уровни находятся заранее и линейных размеров не получают: точка касания = грань ± R, катет фаски =
     грань ± c, отверстия на окружности центров = центр ± D/2·cos/sin, вершина наклонной линии = через угол;
  2. остальные уровни оси получают n−1 линейный размер по схеме «от базы / цепью / симметрично»;
  3. окружности и дуги получают ⌀ и R с количеством, резьбовые отверстия — обозначение резьбы;
  4. по графу зависимостей каждому уровню выписывается выражение от базы (эталон стадии 3).
У тела вращения радиальные оси равноправны: уровни по Y берут выражения уровней по Z.
"""
from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass, field

from . import levelgraph, mst
from ..export.expr import evaluate

CLS_EXTREME, CLS_FACE, CLS_CENTER, CLS_POINT = 1, 2, 3, 4

# диаметр отверстия под резьбу → обозначение (метрическая с крупным шагом; дюймовая UNC)
TAP_MM = {2.5: ("M3", "0,5"), 3.3: ("M4", "0,7"), 4.2: ("M5", "0,8"), 5.0: ("M6", "1"), 6.8: ("M8", "1,25"), 8.5: ("M10", "1,5"),
          10.2: ("M12", "1,75"), 14.0: ("M16", "2"), 17.5: ("M20", "2,5")}
TAP_INCH = {2.705: ("#6-32 UNC", 3.505), 3.454: ("#8-32 UNC", 4.166), 3.797: ("#10-24 UNC", 4.826), 5.105: ("1/4-20 UNC", 6.35),
            6.528: ("5/16-18 UNC", 7.938), 7.938: ("3/8-16 UNC", 9.525), 10.716: ("1/2-13 UNC", 12.7)}
FITS_HOLE, FITS_SHAFT = ["H7", "H7", "H8", "H9", "H11", "F8", "K7"], ["h6", "h7", "g6", "f7", "k6", "js6", "h9", "h11"]


@dataclass
class Dim:
    id: str
    view: str
    kind: str                       # linear | diameter | radius | chamfer | angular | thread
    value: float                    # мм (у углового — градусы)
    p1: list
    p2: list                        # linear: измеряемые точки; выноска: центр и точка касания; угловой: вершина и точка на 1-м луче
    measures: list
    dir: str | None = None          # h | v
    count: int = 1
    callout: bool = False           # выноска с полкой, а не размерная линия
    param: str = ""
    alt1: list = field(default_factory=list)
    alt2: list = field(default_factory=list)
    p3: list | None = None          # угловой: точка на 2-м луче
    angle: float | None = None      # фаска: угол, градусы
    tol: dict | None = None         # {"type": "sym", "v"} | {"type": "limits", "up", "lo"} | {"type": "fit", "code"}
    text: str | None = None         # готовая строка (резьба)
    linear_dia: bool = False        # ⌀ проставлен линейным размером между образующими (тело вращения)
    levels: tuple | None = None     # (ключ уровня, ключ уровня) — ребро графа уровней, см. plan/levelgraph.py
    reference: bool = False         # справочный размер: замыкает цепь, в скобках и со сноской
    origin: str = ""                # каким шагом простановки размер создан — для разбора, чей размер плохой
    on_arc: bool = False            # ⌀ на дуге ≥180°: выноска строится по нормали к самой дуге, как у радиуса
    depth: float = 0.0              # глухое отверстие / резьба: глубина пишется в выноске («глуб. 15»)
    boss: bool = False              # ⌀ наружного цилиндра (штифт, бобышка): количество «4×», не «4 отв.»
    cone: dict | None = None        # угол конуса: p1 — вершина, p2/p3 — концы образующих у основания; near — до малого торца


@dataclass
class Plan:
    dims: list
    params: dict
    level_expr: dict                # (ось, ключ уровня) → выражение для (координата − база)
    origin: list
    relations: list
    stats: dict
    marks: dict = field(default_factory=dict)        # id вида → добавочные осевые: окружности центров, дуги резьбы
    radius_expr: dict = field(default_factory=dict)  # eid окружности / дуги → выражение радиуса
    defects: list = field(default_factory=list)
    level_info: dict = field(default_factory=dict)
    no_dim: dict = field(default_factory=dict)       # eid окружности / дуги → почему размера нет по замыслу
    threads: list = field(default_factory=list)      # резьбы для условного изображения: ось, длина, вершины, впадины


def _axis_of(v) -> tuple[int, float]:
    k = max(range(3), key=lambda i: abs(v[i]))
    return k, (1.0 if v[k] > 0 else -1.0)


def view_axes(view) -> tuple[tuple[int, float], tuple[int, float]]:
    """(ось детали, знак) для горизонтали и вертикали вида."""
    z, x = view.z, view.x
    y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
    return _axis_of(x), _axis_of(y)


def int_expr(k: int) -> str:
    """Целое через разрешённые в контракте литералы 0, 1, 2."""
    return str(k) if k <= 2 else "(" + "+".join(["2"] * (k // 2) + (["1"] if k % 2 else [])) + ")"


class _Ctx:
    """Общее состояние планировщика: таблица уровней, зависимости, счётчики."""

    def __init__(self, plan: Plan, tol: float):
        self.plan, self.tol = plan, tol
        self.rng = random.Random(0)                  # ставится в plan_dimensions: выбор «снять или справочный»
        self.levels: dict[int, dict[int, dict]] = {0: {}, 1: {}, 2: {}}
        self.depends: dict[tuple, object] = {}       # (ось, ключ) → f(expr) -> выражение | None
        self.dep_src: dict[tuple, list] = {}         # (ось, ключ) → ключи уровней, через которые он выражен
        self.dropped: set[tuple] = set()             # уровни, снятые фильтрами «мелкий» и «перегруженная ось»
        self.covered: set[tuple] = set()
        self.radius_param: dict[tuple, str] = {}     # (id вида, ключ радиуса) → параметр
        self.cyl_r: dict[tuple, str] = {}            # (ось, ключ центра, ось, ключ центра, ключ радиуса) → выражение радиуса
        self.axis_circles: list = []                 # окружности на оси вращения: их ⌀ стоит на продольном виде
        self._radii: list = []

    def key(self, w: float) -> int:
        return round(w / self.tol)

    def find(self, axis: int, w: float):
        k = self.key(w)
        return next((self.levels[axis][q] for q in (k, k - 1, k + 1) if q in self.levels[axis]), None)

    def kof(self, lv: dict) -> tuple:
        return (lv["axis"], self.key(lv["w"]))

    def level(self, axis, w, cls, vid, anchor, hidden=False):
        lv = self.find(axis, w)
        if lv is None:
            lv = self.levels[axis][self.key(w)] = {"w": w, "cls": cls, "anchors": {}, "len": 0.0, "hidden": hidden, "axis": axis}
        lv["cls"] = min(lv["cls"], cls)
        lv["hidden"] = lv["hidden"] and hidden
        lv["anchors"].setdefault(vid, []).append(anchor)
        lv["len"] = max(lv["len"], anchor.get("len", 0.0))
        if not anchor.get("arc_end"):                            # конец дуги часто лишь граница видимости, не вершина детали
            lv["line_len"] = max(lv.get("line_len", 0.0), anchor.get("len", 0.0))
        return lv

    def depend(self, key: tuple, fn, *src) -> None:
        """Зависимый уровень: выражается через уровни src и линейного размера не получает. Источники пишутся
        отдельно от замыкания — по ним строится граф уровней (plan/levelgraph.py)."""
        self.depends[key] = fn
        self.dep_src[key] = [s for s in src if s is not None and s != key]

    def rkey(self, r: float) -> int:
        """Номер группы радиусов. Сравнение с допуском, а не округление: иначе одинаковые окружности разъезжаются
        по границе округления («47×⌀7» и отдельно «⌀7»)."""
        for i, rc in enumerate(self._radii):
            if abs(rc - r) < min(self.tol, max(0.01, 0.004 * r)):   # радиусы из HLR точные: допуск уже, чем у уровней
                return i
        self._radii.append(r)
        return len(self._radii) - 1

    def cyl_lookup(self, c):
        """Выражение радиуса цилиндра, если он уже образмерен выноской на виде с торца."""
        ax = max(range(3), key=lambda i: abs(c.axis[i]))
        if abs(c.axis[ax]) < 0.999:
            return None
        a, b = [i for i in range(3) if i != ax]
        rk, ka, kb = self.rkey(c.radius), self.key(c.point[a]), self.key(c.point[b])
        for da in (0, -1, 1):
            for db in (0, -1, 1):
                for k in ((a, ka + da, b, kb + db, rk), (b, kb + db, a, ka + da, rk)):
                    if k in self.cyl_r:
                        return self.cyl_r[k]
        return None

    def new_param(self, value, src, kind="dimension", prefix="d") -> str:
        p = self.plan.params
        name = f"{prefix}_{sum(1 for k in p if k.startswith(prefix + '_')) + 1}"
        p[name] = {"value": round(value, 4), "kind": kind, "src": src}
        return name

    def new_dim(self, **kw) -> Dim:
        import inspect
        f = inspect.currentframe().f_back
        while f is not None and f.f_code.co_name in ("linear", "pair", "<lambda>", "new_dim"):
            f = f.f_back                                  # linear/pair — общие обёртки, интересен шаг простановки
        kw.setdefault("origin", f.f_code.co_name if f else "")
        d = Dim(id=f"d{len(self.plan.dims) + 1}", **kw)
        self.plan.dims.append(d)
        return d


def plan_dimensions(views, info: dict, cyls, style, rng: random.Random, defect_rate: float = 0.0, feats=(),
                    threads=()) -> Plan:
    size = info["size"]
    tol = max(size * 1e-3, 0.02)
    plan = Plan(dims=[], params={}, level_expr={}, origin=[0.0, 0.0, 0.0], relations=[],
                stats={"tol": tol, "levels": 0, "levels_dimensioned": 0, "levels_inferred": 0})
    cx = _Ctx(plan, tol)
    cx.rng = rng
    geom_views = [v for v in views if v.kind not in ("iso", "detail")]
    rot_c = None
    if info.get("rotational"):
        ac = max((c for c in cyls if c.full and abs(c.axis[0]) > 0.999), default=None,
                 key=lambda c: (not c.internal, c.radius))      # ось вращения — самый большой наружный цилиндр, а не отверстие фланца
        rot_c = (ac.point[1], ac.point[2]) if ac else (0.0, 0.0)
    _collect_levels(cx, geom_views, size)
    if rot_c is not None:
        _tooth_pattern(cx, geom_views, cyls, rot_c, style)
    _circles_and_arcs(cx, geom_views, cyls, style, rng, size, rot_c)
    _cylinder_silhouettes(cx, cyls)
    _tangent_points(cx, geom_views)
    _cone_angles(cx, geom_views, cyls, size)
    _chamfers_and_angles(cx, geom_views, size, rotational=rot_c is not None)
    _arc_line_points(cx, geom_views)

    per_view = {v.id: 0 for v in views}
    view_by_id = {v.id: v for v in views}
    expr: dict[tuple, str] = {}

    def best_view(la, lb):
        common = [vid for vid in la["anchors"] if vid in lb["anchors"]]
        if not common:
            return None

        def score(vid):
            anc = la["anchors"][vid] + lb["anchors"][vid]
            return (any(a.get("hidden", False) for a in anc), -sum(a.get("len", 0) > 0 for a in anc), per_view[vid])
        return min(common, key=score)

    def linear(axis, la, lb, dia=None, view=None):
        cyl, dia = dia, dia is not None
        inner = la["cls"] != CLS_EXTREME or lb["cls"] != CLS_EXTREME
        if defect_rate and inner and rng.random() < defect_rate:
            plan.defects.append({"kind": "missing_linear", "axis": "XYZ"[axis], "levels": [round(la["w"], 4), round(lb["w"], 4)]})
            return None
        # вид задан — размер встаёт на нём (шаг ряда окон — там, где найден ряд: на соседнем виде у тех же уровней
        # может стоять другой ряд с другим шагом, и «14×50» на нём читается как ошибка)
        vid = view if view is not None and view in la["anchors"] and view in lb["anchors"] else best_view(la, lb)
        if vid is None:
            return None
        (au, _), _ = view_axes(view_by_id[vid])
        a1, a2 = la["anchors"][vid], lb["anchors"][vid]
        b1, b2 = _pick(a1), _pick(a2)
        d = cx.new_dim(view=vid, kind="diameter" if dia else "linear", value=abs(lb["w"] - la["w"]), p1=b1["pts"][0],
                       p2=b2["pts"][0], dir="h" if au == axis else "v", linear_dia=dia,
                       measures=[{"ref": b1["eid"], "at": b1["at"]}, {"ref": b2["eid"], "at": b2["at"]}],
                       alt1=[q for a in a1 for q in a["pts"]], alt2=[q for a in a2 for q in a["pts"]])
        if cyl is not None:
            # линия вида может отстоять от образующей на допуск; у конуса радиус переменный — берётся замеренный
            d.value = abs(lb["w"] - la["w"]) if cyl.conical else 2.0 * cyl.radius
        d.levels = (cx.kof(la), cx.kof(lb))
        d.param = cx.new_param(d.value, d.id)
        per_view[vid] += 1
        if cyl is not None:
            _external_thread(cx, d, cyl, view_by_id[vid], info["bbox"], style, rng)
        return d

    from ..geom.hlr import to_view_2d
    why = plan.stats.setdefault("hole_side", {})                 # почему отверстию сбоку не поставлен ⌀: разбор
    side_dia: dict[tuple, str] = {}                              # (вид, ось, радиус) → выражение радиуса первого такого ⌀
    note = lambda k: why.__setitem__(k, why.get(k, 0) + 1)
    for c in cyls:
        # и отверстия, и наружные бобышки: посадочная бобышка ⌀25 h6, видимая только сбоку, иначе оставалась без ⌀
        # (7 из 24 посадочных поверхностей на 40 листах)
        # полный — по настоящему охвату: дуга R18 коуша p04460 из двух полос по 180° в сумме углов «полная»
        if not c.full or getattr(c, "angle_cover", 2 * math.pi) < 5.5 or c.conical or (not c.internal and rot_c is not None):
            continue
        ax = max(range(3), key=lambda i: abs(c.axis[i]))
        a_, b_ = [i for i in range(3) if i != ax]
        rk = cx.rkey(c.radius)
        if abs(c.axis[ax]) < 0.999:
            note("oblique")
            continue
        if any(k[4] == rk and {k[0], k[2]} == {a_, b_} and abs(k[1] - cx.key(c.point[k[0]])) <= 1
               and abs(k[3] - cx.key(c.point[k[2]])) <= 1 for k in cx.cyl_r):
            continue                                             # уже образмерено выноской на виде с торца
        if rot_c is not None and ax == 0:
            continue                                             # соосные отверстия тела вращения идут парами уровней со знаком ⌀
        reason = "no_levels"
        for axis in (a_, b_):
            lo_l, hi_l = cx.find(axis, c.point[axis] - c.radius), cx.find(axis, c.point[axis] + c.radius)
            if lo_l is None or hi_l is None:
                continue
            if (cx.kof(lo_l) in cx.depends) or (cx.kof(hi_l) in cx.depends):
                reason = "depends"
                continue
            vid = best_view(lo_l, hi_l)
            if vid is None:
                reason = "no_common_view"
                continue
            if any(a.get("hidden") for a in lo_l["anchors"][vid] + hi_l["anchors"][vid]):
                reason = "hidden"
                continue
            v = view_by_id[vid]
            (au_, su_), (av_, sv_) = view_axes(v)
            k_ = 0 if axis == au_ else 1                          # осевая отверстия перпендикулярна измеряемой оси вида
            want = (su_ if k_ == 0 else sv_) * c.point[axis]
            mark = next((i for i, m in enumerate(v.marks) if m["kind"] == "axis" and abs(m["p0"][k_] - m["p1"][k_]) < 1e-6
                         and abs(m["p0"][k_] - want) < tol), None)
            if mark is None:
                # осевой на виде нет (её срезал габарит вида или разрез) — ⌀ всё равно ставится, центр тогда
                # выражается не через осевую, а обычным порядком; одинаковому отверстию — один раз на вид
                if (vid, ax, rk) in side_dia:
                    reason = "shared_no_mark"
                    break
                d = linear(axis, lo_l, hi_l, dia=c)
                reason = "ok_no_mark" if d is not None else "no_axis_mark"
                if d is not None:
                    side_dia[(vid, ax, rk)] = f"{d.param}/2"
                    break
                continue
            m = v.marks[mark]
            centre = cx.level(axis, c.point[axis], CLS_CENTER, vid, {"eid": f"{vid[2:].lower()}.c{mark + 1}", "at": "axis",
                                                                     "pts": [list(m["p0"]), list(m["p1"])], "len": 0.0})
            # Одинаковые отверстия, видимые сбоку, получают ⌀ один раз: остальные берут то же выражение радиуса.
            # Иначе 12 отверстий ⌀0,6 в разрезе давали 9 одинаковых размеров с разными допусками (p00031).
            shared = side_dia.get((vid, ax, rk))
            if shared is not None:
                for lv, op in ((lo_l, "-"), (hi_l, "+")):
                    cx.depend(cx.kof(lv), lambda e, kc=cx.kof(centre), op=op, r_expr=shared: (
                        None if e.get(kc) is None else f"{e[kc]} {op} {r_expr}"), cx.kof(centre))
                reason = "shared"
                break
            d = linear(axis, lo_l, hi_l, dia=c)
            if d is None:
                reason = "linear_none"
                continue
            reason = "ok"
            thread = _thread(2 * c.radius, style, rng) if 2 * c.radius <= 0.25 * size and rng.random() < 0.6 else None
            r_expr = f"{d.param}/2"
            if thread is not None:
                d.kind, d.text = "thread", thread[0]
                plan.params[d.param]["value"] = d.value = thread[1]
                r_expr = cx.new_param(c.radius, d.id, kind="standard", prefix="std")
                plan.params[r_expr]["how"] = f"радиус отверстия под резьбу {thread[0]}"
            for lv, op in ((lo_l, "-"), (hi_l, "+")):
                cx.depend(cx.kof(lv), lambda e, kc=cx.kof(centre), op=op, r_expr=r_expr: (None if e.get(kc) is None else f"{e[kc]} {op} {r_expr}"),
                          cx.kof(centre))
            side_dia[(vid, ax, rk)] = r_expr
            break
        note(reason)
    _hidden_holes(cx, geom_views, cyls)
    _cones_and_ends(cx, geom_views, cyls, linear, best_view, view_by_id, size)
    _axis_to_midpoint(cx)
    _polar_features(cx, geom_views, size, style)
    _patterns(cx, geom_views, size, linear, style)
    for axis in (0, 2, 1):
        if rot_c is not None and axis == 1:                       # радиальные оси равноправны: сначала выражения двойников
            plan.origin[1] = rot_c[0] + (plan.origin[2] - rot_c[1])
            for k1, l in cx.levels[1].items():
                twin = cx.find(2, rot_c[1] + (l["w"] - rot_c[0])) or cx.find(2, rot_c[1] - (l["w"] - rot_c[0]))
                if twin is not None and (cx.kof(twin) in expr or cx.kof(twin) in cx.depends):
                    cx.covered.add((1, k1))
                    cx.depend((1, k1), lambda e, kt=cx.kof(twin): e.get(kt), cx.kof(twin))
        free = [l for k, l in cx.levels[axis].items() if (axis, k) not in cx.depends and (axis, k) not in cx.covered]
        lv = sorted((l for l in free if l["cls"] <= CLS_CENTER or l.get("line_len", 0.0) >= 0.06 * size), key=lambda l: l["w"])
        cap = 2 * style.max_dims_per_side + 2
        if len(lv) > cap:                                        # перегруженная ось: первыми уходят вершины и штриховые уровни
            rank = lambda l: (l["cls"] == CLS_EXTREME, l["cls"] <= CLS_CENTER and not l["hidden"], l["len"])
            keep = sorted(lv, key=rank, reverse=True)[:cap]
            ids = {id(l) for l in keep}
            cx.dropped.update(cx.kof(l) for l in lv if id(l) not in ids)
            lv = sorted(keep, key=lambda l: l["w"])
        kept: list = []
        for l in lv:                                             # уровни ближе 1,2 % габарита: человек образмерит один
            # ...кроме двух краёв габарита: у листовой детали толщина 1,5 мм при длине 175 мм — меньше 1,2 %, и
            # слияние краёв оставляло лист без толщины, то есть без габарита по этой оси вовсе
            if kept and l["cls"] == CLS_EXTREME and kept[-1]["cls"] == CLS_EXTREME:
                kept.append(l)
                continue
            if kept and l["w"] - kept[-1]["w"] < 0.012 * size:
                rank = lambda q: (q["cls"] == CLS_EXTREME, q["cls"] <= CLS_CENTER, not q["hidden"], q["len"])
                if rank(l) > rank(kept[-1]):
                    cx.dropped.add(cx.kof(kept[-1]))
                    kept[-1] = l
                else:
                    cx.dropped.add(cx.kof(l))
                continue
            kept.append(l)
        ids = {id(l) for l in kept}
        cx.dropped.update(cx.kof(l) for l in free if id(l) not in ids)   # сюда же уровни, не прошедшие отбор по длине линии
        lv = kept
        plan.stats["levels"] += len(lv)
        plan.stats["levels_minor"] = plan.stats.get("levels_minor", 0) + len(free) - len(lv)
        if not lv:
            continue
        if rot_c is not None and axis == 1:
            # У тела вращения уровни по Y берут выражения двойников по Z и уходят в covered, поэтому свободными
            # могут остаться только внутренние уровни. Уровень, стоящий в начале отсчёта оси, добавляется к ним
            # якорем: без него базой станет внутренний уровень, получит выражение «0» — и вся ось уедет на
            # расстояние от него до начала отсчёта.
            anchor = cx.find(1, plan.origin[1])
            if anchor is not None and cx.kof(anchor) in expr and all(anchor is not l for l in lv):
                lv = sorted(lv + [anchor], key=lambda l: l["w"])
        if len(lv) == 1:
            if not (rot_c is not None and axis == 1):
                plan.origin[axis] = lv[0]["w"]
                expr[cx.kof(lv[0])] = "0"
            elif abs(lv[0]["w"] - plan.origin[1]) <= tol:
                expr[cx.kof(lv[0])] = "0"                        # начало отсчёта по Y задано двойником по Z
            continue
        lo, hi = lv[0], lv[-1]
        mid = 0.5 * (lo["w"] + hi["w"])
        mirror = {id(l): next((m for m in lv if m is not l and abs((m["w"] - mid) + (l["w"] - mid)) < tol), None) for l in lv}
        inner = [l for l in lv[1:-1] if abs(l["w"] - mid) > tol]
        paired = sum(mirror[id(l)] is not None for l in inner)
        sym_ok = len(inner) >= 2 and paired >= 0.6 * len(inner)
        # Ось, симметричная целиком, простановку «от базы» не терпит: размер от края к образующей цилиндра
        # читается как половина, а ⌀ получается только при образмеривании пары зеркальных уровней (_is_dia).
        full_sym = len(inner) >= 2 and paired == len(inner)
        r = rng.random()
        p_base, p_chain, _ = style.scheme_probs
        scheme = "sym" if sym_ok and (full_sym or r > p_base + p_chain or (info.get("rotational") and axis != 0)) else \
                 ("chain" if r > p_base and len(lv) >= 3 else "base")
        base = lo if rng.random() < 0.7 else hi
        if rot_c is not None and axis == 1:
            base = lo                                             # база по Y уже выбрана симметрично базе по Z
            if abs(plan.origin[1] - lo["w"]) > tol:
                base = min(lv, key=lambda l: abs(l["w"] - plan.origin[1]))
        plan.origin[axis] = base["w"] if not (rot_c is not None and axis == 1) else plan.origin[1]
        sgn = 1.0 if base is lo else -1.0
        if abs(base["w"] - plan.origin[axis]) > tol:
            # база не совпала с началом отсчёта оси: выражение «0» было бы ложью на эту разницу, а честного
            # выражения для неё нет. Ось остаётся без базы — её уровни уйдут в inferred со своими значениями.
            plan.stats["axis_unanchored"] = plan.stats.get("axis_unanchored", 0) + 1
            continue
        dist: dict[int, str] = {id(base): "0"}                  # расстояние уровня от базы, неотрицательное

        def pair(a, b):
            """Размер между парой уровней → его выражение. Диаметр цилиндра, у которого уже есть выноска ⌀, не повторяется."""
            cyl = _is_dia(cyls, axis, a, b, tol, rot_c)
            r_e = cx.cyl_lookup(cyl) if cyl is not None else None
            if r_e is not None:
                return f"2*({r_e})"
            dm = linear(axis, a, b, dia=cyl)
            return dm.param if dm is not None else None

        # Остовное дерево вместо трёх схем: форма дерева и есть схема, а веса ребёр отвечают за то, чтобы
        # размеры цеплялись за конструктивные пары уровней и выходили круглыми (plan/mst.py).
        base_i = lv.index(base)
        # полный набор координат оси, вместе с отсеянными из остова: по нему ищется симметрия
        all_w = sorted(q["w"] for q in cx.levels[axis].values() if q["cls"] <= CLS_CENTER)
        tree = mst.build(lv, base_i, tol, lambda a, b: _is_dia(cyls, axis, a, b, tol, rot_c),
                         lambda l: mirror.get(id(l)),
                         is_half=lambda a, b: (_is_radius(cyls, axis, a, b, tol, rot_c) is not None
                                               or _mirrored(all_w, a, b, tol)))
        if sym_ok:
            plan.relations.append({"type": "symmetric", "axis": "XYZ"[axis], "about": round(mid, 4)})
        for u, v_ in mst.walk(tree, base_i, len(lv)):
            a, b = (lv[u], lv[v_]) if lv[u]["w"] < lv[v_]["w"] else (lv[v_], lv[u])
            pe = pair(a, b)
            if pe is None or id(lv[u]) not in dist:
                continue
            up = dist[id(lv[u])]
            far = abs(lv[v_]["w"] - base["w"]) > abs(lv[u]["w"] - base["w"])
            dist[id(lv[v_])] = pe if up == "0" and far else (f"{up} + {pe}" if far else f"{up} - {pe}")
        plan.stats["mst_edges"] = plan.stats.get("mst_edges", 0) + len(tree)
        # Раньше уровень, не покрытый схемой, получал размер прямо от базы, без разбора. Тем самым добор
        # возвращал на лист ровно те рёбра, которые остов только что запретил как полуразмеры. Теперь опорный
        # уровень выбирается: не полуразмер, не радиус вместо ⌀, не повтор уже проставленного места, и из
        # оставшихся — тот, где значение круглее и ближе.
        kw = {cx.kof(q): q["w"] for q in lv}
        span = lambda a, b: (round(min(a, b) / tol), round(max(a, b) / tol))
        used = {span(kw[d.levels[0]], kw[d.levels[1]]) for d in plan.dims
                if d.levels and d.levels[0] in kw and d.levels[1] in kw}
        for l in lv:                                             # чего схема не покрыла — от уже выраженного уровня
            if id(l) in dist:
                continue
            ok = [q for q in lv if id(q) in dist and abs(q["w"] - l["w"]) > tol
                  and _is_radius(cyls, axis, q, l, tol, rot_c) is None and not _half_pair(lv, q, l, tol)
                  and span(q["w"], l["w"]) not in used]      # не повторять уже проставленное место
            ok.sort(key=lambda q: (mst.nonround(abs(q["w"] - l["w"])), abs(q["w"] - l["w"])))
            for q in ok + [base]:
                if id(q) not in dist:
                    continue
                a, b = (q, l) if q["w"] < l["w"] else (l, q)
                pe = pair(a, b)
                if pe is None:
                    continue
                up = dist[id(q)]
                far = abs(l["w"] - base["w"]) > abs(q["w"] - base["w"])
                dist[id(l)] = pe if up == "0" and far else (f"{up} + {pe}" if far else f"{up} - {pe}")
                used.add(span(q["w"], l["w"]))
                break
        for l in lv:
            if id(l) in dist:
                e = dist[id(l)]
                expr[cx.kof(l)] = e if (sgn > 0 or e == "0") else f"-({e})"
                plan.stats["levels_dimensioned"] += 1
            else:
                plan.stats["levels_inferred"] += 1
        # Габарит оси. Остов даёт цепь, но общего размера в ней может не оказаться, а габарит на чертеже нужен всегда
        # (M5: у 30 % листов его не было). Оба края уже выражены цепью — значит, габарит замкнул бы её: он ставится
        # справочным «(86,9*)» (ГОСТ 2.307, ASME Y14.5 — reference) и в выражения не входит.
        if lo["cls"] == CLS_EXTREME and hi["cls"] == CLS_EXTREME and id(lo) in dist and id(hi) in dist                 and not any(d.levels and set(d.levels) == {cx.kof(lo), cx.kof(hi)} for d in plan.dims)                 and _is_dia(cyls, axis, lo, hi, tol, rot_c) is None:
            dm = linear(axis, lo, hi)
            if dm is not None:
                dm.reference, dm.levels = True, None
                plan.stats["overall_ref"] = plan.stats.get("overall_ref", 0) + 1

    def resolve() -> int:
        """Зависимые уровни разрешаются до неподвижной точки: цепочка «грань → касательная → конец дуги» бывает
        длиннее нескольких звеньев, и фиксированное число проходов обрывало её на середине."""
        added = 0
        for _ in range(len(cx.depends) + 1):
            grew = 0
            for k2, fn in cx.depends.items():
                if k2 in expr:
                    continue
                e = fn(expr)
                if e is not None:
                    expr[k2] = e
                    grew += 1
            added += grew
            if not grew:
                break
        return added

    resolve()
    for _ in range(4):                                           # замыкание пропусков, затем новый проход зависимостей
        if not _close_gaps(cx, expr, linear, size, cyls):
            break
        resolve()
    _derive_offsets(cx, expr, size)                              # вывод вершин через уже проставленные величины
    resolve()
    for vid, q in cx.axis_circles:                                # радиус окружности торца — половина ⌀ с продольного вида
        dm = next((d for d in plan.dims if d.linear_dia and abs(d.value - 2 * q["r"]) < 2 * tol), None)
        if dm is not None:
            plan.radius_expr[q["eid"]] = f"{dm.param}/2"
        else:                                                    # на продольном виде этой ступени не видно: ⌀ остаётся на торце
            d = cx.new_dim(view=vid, kind="diameter", value=2 * q["r"], p1=list(q["c"]), p2=[q["c"][0] + q["r"], q["c"][1]],
                           callout=True, measures=[{"ref": q["eid"], "at": "circle"}])
            d.param = cx.new_param(d.value, d.id)
            plan.radius_expr[q["eid"]] = f"{d.param}/2"
    _feature_backstop(cx, geom_views, feats)
    _hole_depths(cx, geom_views, feats)
    _thread_callouts(cx, geom_views, threads)
    _thread_marks(cx, geom_views, threads)
    _mark_no_dim(cx, geom_views, cyls, feats)
    _dedup_dims(cx, expr, size)
    _drop_mirrored(cx, geom_views, expr)
    _merge_equal(cx, geom_views, expr, style)
    plan.level_expr = expr
    plan.level_info = {(a, k): (l["cls"], round(l["len"] / size, 4), l["hidden"], (a, k) in cx.depends, (a, k) in cx.covered)
                       for a in range(3) for k, l in cx.levels[a].items()}     # для диагностики полноты
    plan.stats["dims"] = len(plan.dims)
    plan.stats["depends"] = len(cx.depends)
    _tolerances(plan.dims, style, rng, cyls, feats)
    plan.stats["graph"] = levelgraph.analyse(cx, plan)
    return plan


# ==================================================================== сбор уровней

def _collect_levels(cx: _Ctx, views, size: float) -> None:
    tol = cx.tol
    for hidden in (False, True):                                 # сначала видимое; штриховое — только новые уровни
        for v in views:
            (au, su), (av, sv) = view_axes(v)
            for p in v.prims:
                if p["type"] == "hatch_region" or (p.get("style") == "hidden") != hidden or p.get("edge") == "smooth":
                    continue
                t, eid = p["type"], p["eid"]
                if t == "line":
                    (x0, y0), (x1, y1) = p["p0"], p["p1"]
                    ln = math.hypot(x1 - x0, y1 - y0)
                    anchor = {"eid": eid, "at": "line", "pts": [[x0, y0], [x1, y1]], "len": ln, "hidden": hidden}
                    cls = CLS_FACE if ln >= 0.03 * size else CLS_POINT      # короткая линия — кромка фаски или скругления
                    ends = lambda axis, s, k: [cx.level(axis, s * q[k], CLS_POINT, v.id, {"eid": eid, "at": nm, "pts": [list(q)],
                                                                                         "len": ln if ln >= 0.08 * size else 0.0})
                                               for nm, q in (("p1", p["p0"]), ("p2", p["p1"]))] if not hidden else None
                    if abs(x1 - x0) < tol * 0.2:
                        if not hidden or (cx.find(au, su * x0) is None and ln > 0.08 * size):
                            cx.level(au, su * x0, cls, v.id, anchor, hidden)
                            ends(av, sv, 1)                         # концы линии — уровни по другой оси
                    elif abs(y1 - y0) < tol * 0.2:
                        if not hidden or (cx.find(av, sv * y0) is None and ln > 0.08 * size):
                            cx.level(av, sv * y0, cls, v.id, anchor, hidden)
                            ends(au, su, 0)
                    elif not hidden:
                        for name, q in (("p1", p["p0"]), ("p2", p["p1"])):
                            cx.level(au, su * q[0], CLS_POINT, v.id, {"eid": eid, "at": name, "pts": [list(q)], "len": ln})
                            cx.level(av, sv * q[1], CLS_POINT, v.id, {"eid": eid, "at": name, "pts": [list(q)], "len": ln})
                elif t in ("circle", "arc"):
                    c = p["c"]
                    if hidden and not (t == "circle" and (cx.find(au, su * c[0]) is None or cx.find(av, sv * c[1]) is None)):
                        continue
                    big = t == "circle" or (p["a1"] - p["a0"]) % 360.0 >= 179.0
                    a = {"eid": eid, "at": "center", "pts": [list(c)], "hidden": hidden}
                    cx.level(au, su * c[0], CLS_CENTER if big else CLS_POINT, v.id, a, hidden)
                    cx.level(av, sv * c[1], CLS_CENTER if big else CLS_POINT, v.id, a, hidden)
                    if t == "arc":
                        for name, ang in (("p1", p["a0"]), ("p2", p["a1"])):
                            q = [c[0] + p["r"] * math.cos(math.radians(ang)), c[1] + p["r"] * math.sin(math.radians(ang))]
                            arc_len = p["r"] * math.radians((p["a1"] - p["a0"]) % 360.0)
                            cx.level(au, su * q[0], CLS_POINT, v.id, {"eid": eid, "at": name, "pts": [q], "len": arc_len, "arc_end": True})
                            cx.level(av, sv * q[1], CLS_POINT, v.id, {"eid": eid, "at": name, "pts": [q], "len": arc_len, "arc_end": True})
            if not hidden:                                       # края габарита
                bb = v.bbox
                for axis, s, k in ((au, su, 0), (av, sv, 1)):
                    for val in (bb[k], bb[k + 2]):
                        a = _extreme_anchor(v.prims, k, val, tol)
                        if a is not None:
                            cx.level(axis, s * val, CLS_EXTREME, v.id, a)
                        lv = cx.find(axis, s * val)
                        if lv is not None:
                            lv["cls"] = CLS_EXTREME


# ==================================================================== окружности, дуги, резьбы, окружности центров

def _circles_and_arcs(cx: _Ctx, views, cyls, style, rng, size: float = 0.0, rot_c=None) -> None:
    plan, tol = cx.plan, cx.tol
    hole_radii = {cx.rkey(c.radius) for c in cyls if c.internal and c.full}
    note_r: str | None = None
    for v in views:
        circles: dict[int, list] = {}
        arcs: dict[int, list] = {}
        # Окружность, которую другое ребро разрезало на дуги (часть видна, часть закрыта), — всё равно отверстие:
        # иначе из 24 отверстий фланца считалось 23, равномерность рушилась, и вместо окружности центров выходило
        # 25 декартовых размеров. Дуги одного центра и радиуса, в сумме замыкающие окружность, идут как окружность.
        pieces: dict[tuple, list] = {}
        for p in v.prims:
            if p["type"] == "arc" and p.get("edge") != "smooth":
                pieces.setdefault((round(p["c"][0] / tol), round(p["c"][1] / tol), round(p["r"] / tol)), []).append(p)
        whole = set()
        for key, ps in pieces.items():
            vis = [q for q in ps if q.get("style") == "visible"]
            if vis and sum((q["a1"] - q["a0"]) % 360.0 for q in ps) >= 358.0:
                q0 = max(vis, key=lambda q: (q["a1"] - q["a0"]) % 360.0)
                circles.setdefault(cx.rkey(q0["r"]), []).append({"c": q0["c"], "r": q0["r"], "eid": q0["eid"], "type": "circle",
                                                                   "edge": "sharp", "style": "visible"})
                whole.update(id(q) for q in ps)
        for p in v.prims:
            if p.get("style") != "visible" or p.get("edge") == "smooth" or id(p) in whole:
                continue
            if p["type"] == "circle" and p.get("edge") == "sharp":
                circles.setdefault(cx.rkey(p["r"]), []).append(p)
            elif p["type"] == "arc" and (p["a1"] - p["a0"]) % 360.0 >= (5.0 if p.get("edge") == "sharp" else 30.0):
                arcs.setdefault(cx.rkey(p["r"]), []).append(p)     # очерк сферы или тора тоже получает R
        name = v.id[2:].lower()
        from ..geom.hlr import to_view_2d
        face_on = [(to_view_2d(c.point, v.z, v.x), c) for c in cyls if not c.conical and abs(sum(a * b for a, b in zip(c.axis, v.z))) > 0.999]
        on_axis = lambda q: rot_c is not None and abs(v.z[0]) > 0.999 and math.dist(q["c"], to_view_2d((0.0, rot_c[0], rot_c[1]), v.z, v.x)) < 2 * tol
        for rk, group in sorted(circles.items(), key=lambda kv: -kv[0]):
            # окружность без своего цилиндра — кромка фаски или скругления: ⌀ ей не ставят, она задана фаской
            group = [q for q in group if any(abs(c.radius - q["r"]) < 2 * tol and math.dist(c0, q["c"]) < 2 * tol for c0, c in face_on)]
            if rot_c is not None and any(abs(w.x[0]) > 0.999 for w in views):
                deferred = [q for q in group if on_axis(q)]
                cx.axis_circles += [(v.id, q) for q in deferred]
                group = [q for q in group if not on_axis(q)]
            if not group:
                continue
            p = max(group, key=lambda q: (q["c"][1], q["c"][0]))
            d = cx.new_dim(view=v.id, kind="diameter", value=2 * p["r"], p1=list(p["c"]), p2=[p["c"][0] + p["r"], p["c"][1]],
                           count=len(group), callout=True, measures=[{"ref": q["eid"], "at": "circle"} for q in group])
            d.boss = not any(c.internal and abs(c.radius - p["r"]) < 2 * tol and math.dist(c0, p["c"]) < 2 * tol
                             for c0, c in face_on)
            # резьба: только небольшие отверстия не на оси вращения и не всегда — 5,0 это и сверло под M6, и обычное Ø5
            may_thread = rk in hole_radii and 2 * p["r"] <= 0.25 * size and not any(on_axis(q) for q in group) and rng.random() < 0.6
            thread = _thread(2 * p["r"], style, rng) if may_thread else None
            if thread is not None:
                d.kind, d.text, d.value = "thread", thread[0], thread[1]
                for q in group:                                  # условное изображение — на всех видах (_thread_marks)
                    c = next((c for c0, c in face_on if abs(c.radius - q["r"]) < 2 * tol and math.dist(c0, q["c"]) < 2 * tol), None)
                    if c is not None and thread[1] / 2.0 > c.radius:
                        plan.threads.append({"axis": c.axis, "point": c.point, "v": (c.v_min, c.v_max),
                                             "crest": c.radius, "root": thread[1] / 2.0, "internal": True})
            d.param = cx.new_param(d.value, d.id)
            if d.count > 1:
                plan.params[f"n_{d.id}"] = {"value": d.count, "kind": "count", "src": d.id}
            r_expr = f"{d.param}/2"
            if thread is not None:                               # нарисован диаметр отверстия под резьбу: он берётся из стандарта
                r_expr = cx.new_param(p["r"], d.id, kind="standard", prefix="std")
                plan.params[r_expr]["how"] = f"радиус отверстия под резьбу {thread[0]}"
            (au, su), (av, sv) = view_axes(v)
            for q in group:
                plan.radius_expr[q["eid"]] = r_expr
                cx.cyl_r[(au, cx.key(su * q["c"][0]), av, cx.key(sv * q["c"][1]), rk)] = r_expr
            _pcd(cx, v, group, d)
        total = sum(len(g) for g in arcs.values())
        # Дуги одного радиуса, но разного охвата — разные элементы: остаток отверстия (больше 185°) получает ⌀ и
        # «отв.», скругление — R. Одной группой они шли все под ⌀: у коуша p04460 дуга отверстия ⌀18 и два
        # скругления R9 дали «3 отв. ⌀18».
        split: dict = {}
        for rk, group in arcs.items():
            for q in group:
                split.setdefault((rk, (q["a1"] - q["a0"]) % 360.0 > 185.0), []).append(q)
        for (rk, _), group in sorted(split.items(), key=lambda kv: -len(kv[1])):
            p = group[0]
            same_as_note = note_r is not None and abs(plan.stats.get("note_radius", -1.0) - p["r"]) < tol
            # «Неуказанные радиусы» — это скругления: мелкие дуги с разными центрами. Куски одной окружности (18 дуг
            # впадин шестерни p05257 вокруг её центра) и крупные дуги примечанием не задают — там выходило «R8» на
            # колесе ⌀20, а эталон писал дугам радиус 8 вместо настоящего.
            n_centers = len({(round(q["c"][0] / tol), round(q["c"][1] / tol)) for q in group})
            fillet_like = n_centers >= 4 and (size <= 0 or p["r"] <= 0.05 * size)
            # жребий тянется при тех же условиях, что и раньше: иначе сдвигается поток случайных чисел и меняются
            # допуски на всех листах — сравнение прогонов тонет в шуме
            draw = rng.random() if (not same_as_note and note_r is None and len(group) >= 4 and total >= 6) else 1.0
            if same_as_note or (note_r is None and fillet_like and draw < 0.5):
                if note_r is None:                               # «неуказанные радиусы R…» уходит в примечания листа
                    rv = _round_note(p["r"])                     # в примечании пишут круглое число, не R8,372
                    if abs(rv - p["r"]) > 0.02 * p["r"]:
                        rv = round(p["r"], 1)                    # но только если оно и есть этот радиус
                    note_r = cx.new_param(rv, "notes", kind="note")
                    plan.stats["note_radius"] = rv
                par = note_r
            else:
                am = math.radians(p["a0"] + 0.5 * ((p["a1"] - p["a0"]) % 360.0))
                # Дуга от 180° задаётся диаметром (ГОСТ 2.307, ISO 129-1): «R25» у расточки, от которой осталось
                # больше половины окружности, читается как ошибка.
                # ровно 180° — торец паза: у него R (ширину паза задаёт размер), «⌀» и «отв.» на нём читались как отверстия
                big = max((q["a1"] - q["a0"]) % 360.0 for q in group) > 185.0
                d = cx.new_dim(view=v.id, kind="diameter" if big else "radius", value=p["r"] * (2.0 if big else 1.0),
                               p1=list(p["c"]),
                               p2=[p["c"][0] + p["r"] * math.cos(am), p["c"][1] + p["r"] * math.sin(am)],
                               # элементов столько, сколько разных центров: окружность, разрезанная на три дуги, — это
                               # одно отверстие, а не «3 отв. ⌀18» (коуш p04460)
                               count=len({(round(q["c"][0] / tol), round(q["c"][1] / tol)) for q in group}),
                               callout=True, measures=[{"ref": q["eid"], "at": "arc"} for q in group], on_arc=big)
                d.param = cx.new_param(d.value, d.id)
                par = f"{d.param}/2" if big else d.param
            cx.radius_param[(v.id, rk)] = par
            for q in group:
                plan.radius_expr[q["eid"]] = par


def _thread(dia: float, style, rng) -> tuple[str, float] | None:
    """Отверстие с диаметром под нарезание резьбы → (обозначение, наружный диаметр резьбы)."""
    if style.units == "inch":
        return next((val for d0, val in TAP_INCH.items() if abs(dia - d0) < 0.03), None)
    for d0, (name, pitch) in TAP_MM.items():
        if abs(dia - d0) < 0.03:
            form = rng.choice([name, name, f"{name}×{pitch}", f"{name}-6H"])
            return (form if style.decimal == "," else form.replace(",", ".")), float(name[1:])
    return None


def _pcd(cx: _Ctx, v, group: list, hole_dim: Dim) -> None:
    """Три и больше равных отверстий равномерно на одной окружности: ⌀ окружности центров вместо линейных положений."""
    plan, tol, n = cx.plan, cx.tol, len(group)
    if n < 3:
        return
    c0 = [sum(q["c"][0] for q in group) / n, sum(q["c"][1] for q in group) / n]
    rr = [math.hypot(q["c"][0] - c0[0], q["c"][1] - c0[1]) for q in group]
    R = sum(rr) / n
    if R < 4 * tol or max(abs(r - R) for r in rr) > 2 * tol:
        return
    ang = sorted(math.degrees(math.atan2(q["c"][1] - c0[1], q["c"][0] - c0[0])) % 360.0 for q in group)
    step = 360.0 / n
    if any(abs(((b - a) % 360.0) - step) > 0.5 for a, b in zip(ang, ang[1:] + ang[:1])):
        return
    (au, su), (av, sv) = view_axes(v)
    lu, lw = cx.find(au, su * c0[0]), cx.find(av, sv * c0[1])
    if lu is None or lw is None:
        return                                                   # центр окружности центров на листе ничем не задан
    name = v.id[2:].lower()
    marks = plan.marks.setdefault(v.id, [])
    eid = f"{name}.pcd{sum(1 for m in marks if m['kind'] == 'pcd') + 1}"
    marks.append({"kind": "pcd", "eid": eid, "c": c0, "r": R})
    a_lead = math.radians(ang[0] + step / 2)
    d = cx.new_dim(view=v.id, kind="diameter", value=2 * R, p1=list(c0),
                   p2=[c0[0] + R * math.cos(a_lead), c0[1] + R * math.sin(a_lead)], callout=True, measures=[{"ref": eid, "at": "circle"}])
    d.param = cx.new_param(d.value, d.id)
    plan.radius_expr[eid] = f"{d.param}/2"
    n_par = f"n_{hole_dim.id}"
    phase = ang[0] % step
    if phase < 0.3 or step - phase < 0.3:
        ph = None
    elif abs(phase - step / 2) < 0.3:
        ph = f"360/{n_par}/2"
    else:
        ph = cx.new_param(phase, d.id, kind="inferred", prefix="i")
        plan.params[ph].update(how="начальный угол отверстий на окружности центров", sigma=1.0)
    plan.relations.append({"type": "pattern", "kind": "polar", "count": n, "of": [q["eid"] for q in group], "about": eid})
    for q in group:
        a = math.degrees(math.atan2(q["c"][1] - c0[1], q["c"][0] - c0[0])) % 360.0
        kk = round((a - (phase if ph else 0.0)) / step) % n
        a_e = f"360/{n_par}*{int_expr(kk)}" if kk else "0"
        a_e = a_e if ph is None else (ph if a_e == "0" else f"{a_e} + {ph}")
        for axis, s, val, centre, fn in ((au, su, q["c"][0], lu, "cos"), (av, sv, q["c"][1], lw, "sin")):
            lv = cx.find(axis, s * val)
            if lv is None or lv is centre:
                continue                                         # отверстие на оси: его уровень и есть уровень центра
            k2 = cx.kof(lv)
            cx.covered.add(k2)

            def f(expr, kc=cx.kof(centre), fn=fn, a_e=a_e, sign="+" if s > 0 else "-", par=d.param):
                c_e = expr.get(kc)
                return None if c_e is None else f"{c_e} {sign} {par}/2*{fn}(radians({a_e}))"
            cx.depend(k2, f, cx.kof(centre))


def _axis_to_midpoint(cx: _Ctx) -> None:
    """Ось симметрии детали линейных размеров не получает: расстояние от края до осевой — это половина габарита,
    а на листе должен стоять полный размер (⌀ у цилиндра, полная ширина у симметричной детали). Уровень осевой
    объявляется выводимым — серединой габарита, — и из простановки выпадает; крайние уровни получают общий размер,
    который `_is_dia` при наличии цилиндра превращает в ⌀.

    Ось определяется строго: уровень ровно посередине между двумя крайними уровнями своей оси. Центр отверстия
    под это не подходит (он не посередине габарита), поэтому положение отверстий не страдает."""
    for axis in range(3):
        levels = cx.levels[axis]
        if len(levels) < 3:
            continue
        ws = sorted(levels.values(), key=lambda l: l["w"])
        lo, hi = ws[0], ws[-1]
        if lo["cls"] != CLS_EXTREME or hi["cls"] != CLS_EXTREME:
            continue
        mid = 0.5 * (lo["w"] + hi["w"])
        c = cx.find(axis, mid)
        # класс уровня не важен: ось симметрии бывает и центром окружности, и вершиной. Важно, чтобы уровень
        # стоял ТОЧНО в середине — выражение (lo+hi)/2 иначе разойдётся с геометрией на это смещение.
        if c is None or c is lo or c is hi or abs(c["w"] - mid) > 0.2 * cx.tol:
            continue
        key = cx.kof(c)
        if key in cx.depends:
            continue
        klo, khi = cx.kof(lo), cx.kof(hi)
        cx.depend(key, lambda e, a=klo, b=khi: (
            None if e.get(a) is None or e.get(b) is None else f"(({e[a]}) + ({e[b]}))/2"), klo, khi)
        cx.plan.stats["axis_midpoint"] = cx.plan.stats.get("axis_midpoint", 0) + 1


def _polar_features(cx: _Ctx, views, size: float, style) -> None:
    """Пазы, спицы, вырезы, повторённые по окружности с равным шагом: «6 пазов равномерно» + ⌀ окружности центров
    + размеры одного элемента. Раньше такой массив получал десятки декартовых координат вершин и концов дуг
    каждого элемента — проверка глазами назвала это в трёх пакетах из четырёх. Уровни остальных элементов массива
    из простановки снимаются (covered): их положение задаёт окружность центров и число элементов."""
    from ..geom.merge import _plen
    tol = cx.tol
    n_found = 0
    for v in views:
        (au, su), (av, sv) = view_axes(v)
        conts = [c for c in _inner_contours(v, tol) if not c.get("circle") and c["prims"]]
        groups: dict[tuple, list] = {}
        for c in conts:
            pts = []
            for p in c["prims"]:
                if p["type"] == "line":
                    pts += [p["p0"], p["p1"]]
                elif p["type"] == "polyline":
                    pts += [p["pts"][0], p["pts"][-1]]
                elif p["type"] == "arc":
                    pts += [[p["c"][0] + p["r"] * math.cos(math.radians(a)), p["c"][1] + p["r"] * math.sin(math.radians(a))]
                            for a in (p["a0"], p["a1"])]
            if not pts:
                continue
            c["cen"] = [sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)]
            perim = sum(_plen(p) for p in c["prims"])
            key = (round(perim / (4 * tol)), sum(p["type"] == "line" for p in c["prims"]), sum(p["type"] == "arc" for p in c["prims"]))
            groups.setdefault(key, []).append(c)
        for key, cs in groups.items():
            n = len(cs)
            if n < 3:
                continue
            c0 = [sum(c["cen"][0] for c in cs) / n, sum(c["cen"][1] for c in cs) / n]
            rr = [math.dist(c["cen"], c0) for c in cs]
            R = sum(rr) / n
            if R < 4 * tol or max(abs(r - R) for r in rr) > 2 * tol + 0.01 * R:
                continue
            ang = sorted(math.degrees(math.atan2(c["cen"][1] - c0[1], c["cen"][0] - c0[0])) % 360.0 for c in cs)
            step = 360.0 / n
            if any(abs(((b - a) % 360.0) - step) > 1.0 for a, b in zip(ang, ang[1:] + ang[:1])):
                continue
            lu, lw = cx.find(au, su * c0[0]), cx.find(av, sv * c0[1])
            if lu is None or lw is None:
                continue                                         # центр массива на листе ничем не задан
            rep = min(cs, key=lambda c: (-c["cen"][1], c["cen"][0]))
            name = v.id[2:].lower()
            marks = cx.plan.marks.setdefault(v.id, [])
            eid = f"{name}.pcd{sum(1 for m in marks if m['kind'] == 'pcd') + 1}"
            marks.append({"kind": "pcd", "eid": eid, "c": c0, "r": R})
            a_lead = math.atan2(rep["cen"][1] - c0[1], rep["cen"][0] - c0[0]) + math.radians(step / 2)
            d = cx.new_dim(view=v.id, kind="diameter", value=2 * R, p1=list(c0),
                           p2=[c0[0] + R * math.cos(a_lead), c0[1] + R * math.sin(a_lead)], callout=True,
                           measures=[{"ref": eid, "at": "circle"}])
            d.param = cx.new_param(d.value, d.id)
            cx.plan.radius_expr[eid] = f"{d.param}/2"
            if style.lang == "ru":
                word = ("паз", "паза", "пазов") if rep.get("role") == "thru" else ("элемент", "элемента", "элементов")
                w = word[0] if n % 10 == 1 and n % 100 != 11 else (word[1] if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else word[2])
                text = f"{n} {w} равномерно"
            else:
                text = f"{n}X EQ SP"
            nd = cx.new_dim(view=v.id, kind="note", value=float(n), p1=list(rep["cen"]), p2=list(rep["cen"]), callout=True,
                            measures=[{"ref": p.get("eid"), "at": "contour"} for p in rep["prims"][:1]])
            nd.text = text
            cx.plan.params[f"n_{nd.id}"] = {"value": n, "kind": "count", "src": nd.id}
            cx.plan.relations.append({"type": "pattern", "kind": "polar", "count": n,
                                      "of": [p.get("eid") for c in cs for p in c["prims"][:1]], "about": eid})
            # уровни остальных элементов — только те, что держатся исключительно на их рёбрах
            others = {p.get("eid") for c in cs if c is not rep for p in c["prims"]}
            for axis in (au, av):
                for kk, lv in cx.levels[axis].items():
                    eids = {a.get("eid") for anc in lv["anchors"].values() for a in anc}
                    if eids and eids <= others and lv is not lu and lv is not lw:
                        cx.covered.add((axis, kk))
            for c in cs:                                         # элементы массива не идут в ряды и одиночки
                c["polar"] = True
            v.meta.setdefault("polar_eids", set()).update(others)
            for k, ax, sg in ((0, au, su), (1, av, sv)):          # опорный элемент: размер и положение обязательны
                for val in (rep["bbox"][k], rep["bbox"][k + 2]):
                    lv = cx.find(ax, sg * val)
                    if lv is not None:
                        lv["required"] = True
            n_found += 1
    cx.plan.stats["polar_patterns"] = n_found


def _hole_depths(cx: _Ctx, views, feats) -> None:
    """Глубина глухого отверстия и резьбы — в выноске его ⌀ («⌀11, глуб. 15», «M5, глуб. 10»). Без неё глухое
    отверстие на листе неотличимо от сквозного: проверка глазами на 40 листах назвала это самым частым пропуском."""
    from ..geom.hlr import to_view_2d
    vby = {v.id: v for v in views}
    tol = cx.tol
    n = 0
    for d in cx.plan.dims:
        if not d.callout or d.kind not in ("diameter", "thread") or d.view not in vby:
            continue
        v = vby[d.view]
        for f in feats:
            if getattr(f, "kind", "") != "hole" or f.through or f.depth <= 0 or f.axis is None or f.point is None:
                continue
            if abs(sum(a * b for a, b in zip(f.axis, v.z))) < 0.999:
                continue
            c2 = to_view_2d(f.point, v.z, v.x)
            if math.dist(c2, d.p1) > 2 * tol:
                continue
            dia = d.value if d.kind == "diameter" else None
            if dia is not None and abs(f.d - dia) > max(2 * tol, 0.01 * dia):
                continue
            d.depth = round(f.depth, 2)
            n += 1
            break
    cx.plan.stats["hole_depths"] = n


def _cones_and_ends(cx: _Ctx, views, cyls, linear, best_view, view_by_id, size: float) -> None:
    """Внутренние конусы (камора ствола, зенковка, конус под центр) и торцы внутренних поверхностей.

    Конус получает ⌀ у обоих концов, выраженные через ось, — до этого шага для конусов не ставилось ничего: «⌀ между
    образующими» пропускал конические поверхности, а распознавание диаметра знает только цилиндры. Торцы внутренних
    цилиндров и конусов (дно каморы, ступень расточки) помечаются обязательными уровнями: у детали длиной 971 мм
    фильтр «линия короче 3–6 % габарита» срезал их все, и камора оставалась без длины. Не больше 12 таких уровней
    на ось, чтобы деталь с десятками отверстий не обросла размерами."""
    tol = cx.tol
    n_cone = 0
    per_axis = {0: 0, 1: 0, 2: 0}
    inner = sorted((c for c in cyls if c.internal and c.full), key=lambda c: -c.radius)
    for c in inner:
        k = max(range(3), key=lambda i: abs(c.axis[i]))
        if abs(c.axis[k]) < 0.999:
            continue
        for v_end in (c.v_min, c.v_max):                          # торцы — обязательные уровни
            if per_axis[k] >= 12:
                break
            lv = cx.find(k, c.point[k] + c.axis[k] * v_end)
            if lv is not None and not lv.get("required") and cx.kof(lv) not in cx.depends:
                lv["required"] = True
                per_axis[k] += 1
        if not c.conical:
            continue
        a_, b_ = [i for i in range(3) if i != k]
        for r_e in sorted({round(c.r_max, 6), round(c.r_min, 6)}, reverse=True):
            if r_e < 2 * tol:
                continue
            for axis in (a_, b_):
                lo_l, hi_l = cx.find(axis, c.point[axis] - r_e), cx.find(axis, c.point[axis] + r_e)
                if lo_l is None or hi_l is None or lo_l is hi_l:
                    continue
                if cx.kof(lo_l) in cx.depends or cx.kof(hi_l) in cx.depends:
                    continue
                vid = best_view(lo_l, hi_l)
                if vid is None or any(a.get("hidden") for a in lo_l["anchors"][vid] + hi_l["anchors"][vid]):
                    continue
                v = view_by_id[vid]
                (au_, su_), (av_, sv_) = view_axes(v)
                k_ = 0 if axis == au_ else 1
                want = (su_ if k_ == 0 else sv_) * c.point[axis]
                mark = next((i for i, m in enumerate(v.marks) if m["kind"] == "axis" and abs(m["p0"][k_] - m["p1"][k_]) < 1e-6
                             and abs(m["p0"][k_] - want) < tol), None)
                d = linear(axis, lo_l, hi_l, dia=c)
                if d is None:
                    continue
                cx.plan.params[d.param]["value"] = round(d.value, 4)
                if mark is not None:                               # концы — через ось: центр ± ⌀/2
                    m = v.marks[mark]
                    centre = cx.level(axis, c.point[axis], CLS_CENTER, vid, {"eid": f"{vid[2:].lower()}.c{mark + 1}",
                                      "at": "axis", "pts": [list(m["p0"]), list(m["p1"])], "len": 0.0})
                    for lv, op in ((lo_l, "-"), (hi_l, "+")):
                        cx.depend(cx.kof(lv), lambda e, kc=cx.kof(centre), op=op, r_expr=f"{d.param}/2": (
                            None if e.get(kc) is None else f"{e[kc]} {op} {r_expr}"), cx.kof(centre))
                n_cone += 1
                break
    cx.plan.stats["cone_dims"] = n_cone
    cx.plan.stats["end_levels"] = sum(per_axis.values())


def _hidden_holes(cx: _Ctx, views, cyls) -> None:
    """Отверстие, которое ни на одном виде не видно ни окружностью, ни образующими, получает ⌀ выноской на штриховую
    окружность. Ставить размер на невидимый контур нежелательно (ГОСТ 2.307 — как исключение, ISO 129 и ASME
    Y14.5 — когда иначе нельзя), но отверстие без диаметра изготовить нельзя вовсе. Одинаковые отверстия одного
    вида идут одной выноской с количеством («4 отв. ⌀15»), как и видимые."""
    from ..geom.hlr import to_view_2d
    tol = cx.tol
    groups: dict[tuple, list] = {}
    for c in cyls:
        if not c.full or c.conical or not c.internal:
            continue
        ax = max(range(3), key=lambda i: abs(c.axis[i]))
        if abs(c.axis[ax]) < 0.999 or cx.cyl_lookup(c) is not None:
            continue
        if any(d.linear_dia and abs(d.value - 2 * c.radius) < 2 * tol for d in cx.plan.dims):
            continue
        for v in views:
            if abs(sum(p * q for p, q in zip(c.axis, v.z))) < 0.999:
                continue
            c2 = to_view_2d(c.point, v.z, v.x)
            hit = [p for p in v.prims if p["type"] in ("circle", "arc") and p.get("style") == "hidden"
                   and abs(p["r"] - c.radius) < 2 * tol and math.dist(p["c"], c2) < 2 * tol]
            if hit:
                g = groups.setdefault((v.id, cx.rkey(c.radius)), [])
                if all(math.dist(q[0]["c"], hit[0]["c"]) > 2 * tol for q in g):      # один цилиндр — одна позиция
                    g.append(hit)
                break
    vby = {v.id: v for v in views}
    n = 0
    for (vid, rk), items in groups.items():
        v = vby[vid]
        q = items[0][0]
        allp = [p for hit in items for p in hit]
        d = cx.new_dim(view=vid, kind="diameter", value=2 * q["r"], p1=list(q["c"]), p2=[q["c"][0] + q["r"], q["c"][1]],
                       callout=True, count=len(items), measures=[{"ref": p["eid"], "at": "circle"} for p in allp])
        d.param = cx.new_param(d.value, d.id)
        if d.count > 1:
            cx.plan.params[f"n_{d.id}"] = {"value": d.count, "kind": "count", "src": d.id}
        (au, su), (av, sv) = view_axes(v)
        for p in allp:
            cx.plan.radius_expr[p["eid"]] = f"{d.param}/2"
        for hit in items:
            cc = hit[0]["c"]
            cx.cyl_r[(au, cx.key(su * cc[0]), av, cx.key(sv * cc[1]), rk)] = f"{d.param}/2"
        n += 1
    cx.plan.stats["hidden_hole_dims"] = n


# ==================================================================== окна, пазы, карманы

def _inner_contours(v, tol: float) -> list[dict]:
    """Замкнутые внутренние контуры вида: окна, пазы, карманы. Контур — компонента видимых рёбер, у которой в
    каждом узле сходятся ровно два ребра; наружный очерк (касается габарита вида) и одиночные окружности
    (у них свой ⌀) не в счёт. Узлы совпадают точно: концы уже сварены в geom/merge.weld."""
    eps = max(tol * 0.05, 1e-6)
    key = lambda q: (round(q[0] / eps), round(q[1] / eps))
    items = []
    x0, y0, x1, y1 = v.bbox
    circles = []
    for p in v.prims:
        if p.get("style") == "visible" and p["type"] == "circle" and p.get("edge", "sharp") == "sharp":
            c, r = p["c"], p["r"]
            if x0 + tol < c[0] - r and c[0] + r < x1 - tol and y0 + tol < c[1] - r and c[1] + r < y1 - tol:
                # отверстие — тоже элемент ряда: у перфорированной пластины 117 отверстий получали каждое свою
                # привязку, размеры выстраивались лесенкой на 5 м, и лист уходил в 1:20
                circles.append({"bbox": (c[0] - r, c[1] - r, c[0] + r, c[1] + r), "prims": [p], "centers": [c],
                                "circle": True, "sig": ("circle", round(r / tol))})
        if p.get("style") != "visible" or p.get("edge") == "smooth" or p["type"] not in ("line", "arc", "polyline"):
            continue
        if p["type"] == "line":
            a, b = p["p0"], p["p1"]
        elif p["type"] == "polyline":
            a, b = p["pts"][0], p["pts"][-1]
        else:
            a = [p["c"][0] + p["r"] * math.cos(math.radians(p["a0"])), p["c"][1] + p["r"] * math.sin(math.radians(p["a0"]))]
            b = [p["c"][0] + p["r"] * math.cos(math.radians(p["a1"])), p["c"][1] + p["r"] * math.sin(math.radians(p["a1"]))]
        items.append((p, key(a), key(b)))
    deg: dict[tuple, int] = {}
    parent: dict[tuple, tuple] = {}

    def find(k):
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    for _, ka, kb in items:
        deg[ka] = deg.get(ka, 0) + 1
        deg[kb] = deg.get(kb, 0) + 1
        parent[find(ka)] = find(kb)
    comps: dict[tuple, list] = {}
    for it in items:
        comps.setdefault(find(it[1]), []).append(it)
    out = circles
    W, H = x1 - x0, y1 - y0
    for p in v.prims:
        # Островки материала в разрезе (рычаги, зубья гребёнки, перемычки) — тоже элементы ряда: у DIP-переключателя
        # десять рычагов 1,5 мм получали размеры вразнобой, «1,5» пять раз и «1 / 0,99», а высоты рычага не было.
        # Основная область сечения (шире половины вида или больше четверти его площади) — не островок.
        if p["type"] != "hatch_region" or not p.get("loops"):
            continue
        pts = p["loops"][0]
        bb = (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts))
        w_, h_ = bb[2] - bb[0], bb[3] - bb[1]
        if w_ > 0.5 * W or h_ > 0.5 * H and w_ > 0.25 * W or w_ * h_ > 0.25 * W * H:
            continue
        out.append({"bbox": bb, "prims": [], "centers": [], "island": True,
                    "sig": ("island", round(w_ / tol), round(h_ / tol), len(p["loops"]))})
    loops_ = v.meta.get("loops") if v.meta.get("loops") is not None else v.meta.get("plan_loops")
    if loops_ is not None:
        # Грани вида из geom/loops.py: сквозные окна и карманы, в том числе те, к которым примыкают другие линии
        # (уступ, ребро) — поиск по изолированным компонентам их не видел: из 62 внутренних контуров на 30 листах
        # он находил единицы.
        by_eid = {p.get("eid"): p for p in v.prims}
        for lp in loops_:
            if lp["role"] not in ("thru", "feature") or "segs" not in lp:
                continue
            pts, prims, centers = [], [], []
            for sg in lp["segs"]:
                pts += [sg[k] for k in ("p1", "p2") if k in sg] + sg.get("pts", [])
                if sg.get("eid") in by_eid:
                    prims.append(by_eid[sg["eid"]])
                if sg["t"] == "arc":
                    centers.append(sg["c"])
            if not pts:
                continue
            bb = (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts))
            if bb[0] <= x0 + tol and bb[1] <= y0 + tol and bb[2] >= x1 - tol and bb[3] >= y1 - tol:
                continue
            inside = [c for c in centers if bb[0] - tol <= c[0] <= bb[2] + tol and bb[1] - tol <= c[1] <= bb[3] + tol]
            out.append({"bbox": bb, "prims": prims, "centers": inside, "role": lp["role"],
                        "sig": (round((bb[2] - bb[0]) / tol), round((bb[3] - bb[1]) / tol),
                                sum(sg["t"] == "line" for sg in lp["segs"]), sum(sg["t"] == "arc" for sg in lp["segs"]))})
        return out
    for members in comps.values():
        nodes = {k for _, ka, kb in members for k in (ka, kb)}
        if len(members) < 2 or any(deg[k] != 2 for k in nodes):
            continue
        prims = [m[0] for m in members]
        if all(p["type"] == "arc" for p in prims) and len({(round(p["c"][0] / tol), round(p["c"][1] / tol), round(p["r"] / tol)) for p in prims}) == 1:
            continue                                             # окружность из дуг: это отверстие, у него ⌀
        from ..geom.hlr import prims_bbox
        bb = prims_bbox(prims)
        if bb[0] <= x0 + tol or bb[1] <= y0 + tol or bb[2] >= x1 - tol or bb[3] >= y1 - tol:
            continue                                             # касается габарита — это очерк или вырез с края
        arcs = [p for p in prims if p["type"] == "arc"]
        # центр дуги — опорный уровень, только если он внутри самого контура (конец паза, скругление угла окна):
        # центр дуги R200 выреза лежит далеко за деталью, и его привязка уводила размер в пустоту под видом
        inside = [p["c"] for p in arcs if bb[0] - tol <= p["c"][0] <= bb[2] + tol and bb[1] - tol <= p["c"][1] <= bb[3] + tol]
        out.append({"bbox": bb, "prims": prims, "centers": inside,
                    "sig": (round((bb[2] - bb[0]) / tol), round((bb[3] - bb[1]) / tol),
                            sum(p["type"] == "line" for p in prims), len(arcs))})
    return out


def _patterns(cx: _Ctx, views, size: float, linear, style) -> None:
    """Окна и пазы получают размеры так, как их ставит конструктор: одно окно — ширина, высота и привязка к базе,
    ряд одинаковых окон — шаг «(N−1)×p=L» от первого до последнего; остальные окна выражаются через первое и шаг.

    Без этого шага мелкие окна не образмеривались вовсе: уровни от линий короче 3–6 % габарита планировщик считает
    вершинами, уровни ближе 1,2 % габарита сливает, а на перегруженной оси срезает лишние. У профиля длиной 830 мм
    ряд окон 15×10 терял всё — и размеры окна, и шаг, и количество. Замер на 300 листах: из 500 некруглых
    внутренних контуров не образмерен хотя бы с одной стороны 441.

    Опорные уровни (края первого окна, центры его дуг) помечаются required: замыкание пропусков (_close_gaps)
    даёт им размер от ближайшего выраженного уровня, минуя фильтры читаемости."""
    tol = cx.tol
    done: set = set()
    n_pat = n_single = 0
    # Одиночных контуров на плате или корпусе бывают десятки (микросхемы, разъёмы, бобышки): обязательный размер
    # каждому давал сотню размеров, раскладка ужимала масштаб до 1:20, и вид превращался в точку. Одиночный контур
    # обязателен, только если он не мелкий, и не больше десяти самых крупных на лист.
    # Каждый добавленный размер отнимает место на листе, и раскладка платит за него масштабом: без лимитов у
    # плотной детали добавлялось 30–40 размеров, лист уходил с 4:1 на 1:1 (вид 308 → 77 мм), а то и в 1:20.
    # Поэтому одиночных контуров — не больше четырёх крупных, рядов — не больше шести на лист, и на виде, где
    # контуров и так больше двенадцати, одиночные не добавляются вовсе.
    MAX_SINGLE, MIN_SINGLE, MAX_GROUPS, DENSE = 4, 0.08 * size, 6, 12
    singles_left = [MAX_SINGLE]
    groups_left = [MAX_GROUPS]
    accepted: set = set()
    island_first: set = set()                                    # первые островки принятых рядов
    islands_left = [3]                                           # рядов островков на лист
    for v in views:
        (au, su), (av, sv) = view_axes(v)
        groups: dict[tuple, list] = {}
        islands: dict[tuple, list] = {}                          # островки разреза: свой лимит, окна не вытесняют
        pcds =[m for m in cx.plan.marks.get(v.id, []) if m["kind"] == "pcd"]
        for c in _inner_contours(v, tol):
            w_, h_ = c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]
            # порог щепки почти не зависит от длины детали: у рельса в 1700 мм допуск 1,7 мм, и паз шириной 6 мм
            # по «4 допуска» выпадал как щепка — 65 одинаковых пазов получали 130 размеров вместо шага
            if not c.get("circle") and (min(w_, h_) < 0.002 * size or max(w_, h_) < 0.004 * size):
                continue                                         # щепка (0,6×0,2 мм): не окно, а шов или кромка
            if c["prims"] and all(p.get("eid") in v.meta.get("polar_eids", ()) for p in c["prims"]):
                continue                                         # элемент кругового массива: у него своя простановка
            cc = [0.5 * (c["bbox"][0] + c["bbox"][2]), 0.5 * (c["bbox"][1] + c["bbox"][3])]
            if any(abs(math.dist(cc, m["c"]) - m["r"]) < 2 * tol for m in pcds):
                continue                                         # элемент на окружности центров (отверстие, гнездо под
                                                                 # гайку) уже привязан ей: шаг по X/Y сломал бы привязку
            (islands if c.get("island") else groups).setdefault(c["sig"], []).append(c)
        if sum(len(cs) for cs in groups.values()) > DENSE:
            groups = {k_: cs for k_, cs in groups.items() if len(cs) > 1}
        multi = sorted((k_ for k_, cs in groups.items() if len(cs) > 1),
                       key=lambda k_: -len(groups[k_]) * max(groups[k_][0]["bbox"][2] - groups[k_][0]["bbox"][0],
                                                             groups[k_][0]["bbox"][3] - groups[k_][0]["bbox"][1]))
        for k_ in multi[max(0, groups_left[0]):]:
            groups.pop(k_)
        groups_left[0] -= min(len(multi), max(0, groups_left[0]))
        big_singles = sorted((cs[0] for cs in groups.values() if len(cs) == 1),
                             key=lambda c: -max(c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]))
        allowed = {id(c) for c in big_singles
                   if max(c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]) >= MIN_SINGLE}
        isl = sorted((k_ for k_, cs in islands.items() if len(cs) >= 3), key=lambda k_: -len(islands[k_]))
        isl = isl[:max(0, islands_left[0])]
        islands_left[0] -= len(isl)
        groups.update({k_: islands[k_] for k_ in isl})
        for sig, cs in groups.items():
            # опорные значения контура по каждой оси — края габарита и центры дуг, в координатах детали
            def feats(c, k):
                vals = ([] if c.get("circle") else [c["bbox"][k], c["bbox"][k + 2]]) + [q[k] for q in c["centers"]]
                s = su if k == 0 else sv
                ax = au if k == 0 else av
                out = []
                for val in vals:
                    lv = cx.find(ax, s * val)
                    if lv is not None and all(lv is not o for o in out):
                        out.append(lv)
                return sorted(out, key=lambda l: l["w"])
            for k, ax, s in ((0, au, su), (1, av, sv)):
                ctr = lambda c: s * 0.5 * (c["bbox"][k] + c["bbox"][k + 2])
                cs_k = sorted(cs, key=ctr)
                rows: list[list] = []                            # ряды вдоль оси k: одинаковое положение по другой оси
                o = 1 - k
                for c in cs_k:
                    oc = 0.5 * (c["bbox"][o] + c["bbox"][o + 2])
                    row = next((r for r in rows if abs(r[0][0] - oc) < tol), None)
                    if row is None:
                        rows.append([(oc, c)])
                    else:
                        row.append((oc, c))
                for row in rows:
                    members = [c for _, c in row]
                    if members[0].get("island"):
                        # островок — только в ряду от трёх с равным шагом: два одинаковых островка — это стенки
                        # трубы в разрезе, у них ⌀ и толщина, а не шаг
                        # Поперёк ряда островок один в своей строке — ему нужен только размер (высота рычага)
                        # и привязка, их даёт первый островок ряда.
                        st = [ctr(b_) - ctr(a_) for a_, b_ in zip(members, members[1:])]
                        if len(members) == 1 and id(members[0]) in island_first:
                            pass
                        elif len(members) < 3 or st[0] < tol or any(abs(q - st[0]) > tol for q in st):
                            continue
                        else:
                            island_first.add(id(members[0]))
                    if len(cs) == 1 and members[0].get("circle"):
                        continue                                 # одиночное отверстие привязывает _close_gaps
                    if len(cs) == 1:                             # одиночный контур: только крупный и в пределах лимита
                        c0 = members[0]
                        if k == 0 and id(c0) in allowed and singles_left[0] > 0:
                            singles_left[0] -= 1
                            accepted.add(id(c0))
                        if id(c0) not in accepted:
                            continue
                    ref = feats(members[0], k)
                    if not ref:
                        continue
                    for lv in ref:                               # первое окно ряда: размер и привязка обязательны
                        lv["required"] = True
                    # Размер самого окна ставится прямо на нём, а не выходит разностью двух привязок: «30» между
                    # кромками окна, а не «830 − 730» от торца. Край с большей координатой выражается через размер.
                    e_lo = cx.find(ax, s * members[0]["bbox"][k])
                    e_hi = cx.find(ax, s * members[0]["bbox"][k + 2])
                    if not members[0].get("circle") and e_lo is not None and e_hi is not None and e_lo is not e_hi:
                        e_lo, e_hi = sorted((e_lo, e_hi), key=lambda l: l["w"])
                        size_key = (ax, cx.kof(e_lo), cx.kof(e_hi), "size")
                        if size_key not in done and cx.kof(e_hi) not in cx.depends:
                            done.add(size_key)
                            dw = linear(ax, e_lo, e_hi, view=v.id)
                            if dw is not None:
                                cx.depend(cx.kof(e_hi), lambda e, a=cx.kof(e_lo), pw=dw.param: (
                                    None if e.get(a) is None else f"{e[a]} + {pw}"), cx.kof(e_lo))
                                e_hi["required"] = False
                    if len(members) == 1:
                        n_single += 1
                        continue
                    steps = [ctr(b_) - ctr(a_) for a_, b_ in zip(members, members[1:])]
                    p = steps[0]
                    if p < tol or any(abs(q - p) > tol for q in steps):
                        continue                                 # шаг неравный: ряда нет, обязателен только первый
                    last = feats(members[-1], k)
                    if len(last) != len(ref):
                        continue
                    # шаг меряется между центрами, если у элемента есть центр дуги (проушина, паз): кромка первой
                    # проушины бывает на осевой детали, и размер «от кромки до кромки» читается как полуразмер
                    ctr_w = [s * q[k] for q in members[0]["centers"]]
                    j0 = next((j for j, lv in enumerate(ref) if any(abs(lv["w"] - w) <= tol for w in ctr_w)), 0)
                    sig_key = (ax, cx.kof(ref[j0]), cx.kof(last[j0]))
                    if sig_key in done:
                        continue
                    done.add(sig_key)
                    n = len(members) - 1
                    k_ref = {cx.kof(lv) for lv in ref}
                    free_m = [lv for c in members[1:] for lv in feats(c, k)
                              if cx.kof(lv) not in cx.depends and cx.kof(lv) not in k_ref]
                    if not free_m:
                        continue                                 # ряд уже выражен (окружность центров): шаг лишний
                    d = linear(ax, ref[j0], last[j0], view=v.id)
                    if d is None:
                        continue
                    from ..sheet.compose import fmt_value
                    times = "X " if style.standard == "ASME" else "×"
                    if n >= 2:
                        # шаг — с таким числом знаков, чтобы N×p сходилось с итогом: «4×2,5=10,2» читалось как ошибка
                        pv, st_ = d.value / n, style
                        from dataclasses import replace as _repl
                        dec = style.decimals
                        while dec < 3 and abs(round(pv, dec) * n - d.value) > 0.5 * 10 ** -style.decimals:
                            dec += 1
                        st_ = _repl(style, decimals=dec) if dec != style.decimals else style
                        d.text = f"{n}{times}{fmt_value(pv, st_)}={fmt_value(d.value, style)}"
                    k0 = cx.kof(ref[j0])
                    for i, c in enumerate(members[1:], start=1):
                        for j, lv in enumerate(feats(c, k)):
                            kk = cx.kof(lv)
                            if kk in cx.depends or kk == k0 or j >= len(ref):
                                continue
                            kr = cx.kof(ref[j])
                            step = d.param if i == n else f"{int_expr(i)}*{d.param}/{int_expr(n)}"
                            cx.depend(kk, lambda e, a=k0, b=kr, st=step: (
                                None if e.get(a) is None or e.get(b) is None else f"{e[b]} + {st}"), k0, kr)
                    n_pat += 1
    cx.plan.stats["patterns"] = n_pat
    cx.plan.stats["single_contours"] = n_single


# ==================================================================== зависимые уровни

def _cylinder_silhouettes(cx: _Ctx, cyls) -> None:
    """Образующие цилиндра на виде сбоку (сплошные или штриховые): уровень = центр ± r. Если отверстие уже
    образмерено выноской ⌀ на виде с торца, отдельные размеры его образующим не нужны."""
    for c in cyls:
        if not c.full or c.conical:
            continue
        ax = max(range(3), key=lambda i: abs(c.axis[i]))
        if abs(c.axis[ax]) < 0.999:
            continue
        a, b = [i for i in range(3) if i != ax]
        rk = cx.rkey(c.radius)
        ka, kb = cx.key(c.point[a]), cx.key(c.point[b])
        r_expr = next((cx.cyl_r[k] for k in ((a, ka + da, b, kb + db, rk) for da in (0, -1, 1) for db in (0, -1, 1)) if k in cx.cyl_r), None) \
            or next((cx.cyl_r[k] for k in ((b, kb + db, a, ka + da, rk) for da in (0, -1, 1) for db in (0, -1, 1)) if k in cx.cyl_r), None)
        if r_expr is None:
            continue
        for axis in (a, b):
            centre = cx.find(axis, c.point[axis])
            if centre is None:
                continue
            for sign in (1.0, -1.0):
                lv = cx.find(axis, c.point[axis] + sign * c.radius)
                if lv is None or lv is centre or lv["cls"] == CLS_EXTREME or cx.kof(lv) in cx.depends:
                    continue

                def f(expr, kc=cx.kof(centre), op="+" if sign > 0 else "-", r_expr=r_expr):
                    e = expr.get(kc)
                    return None if e is None else f"{e} {op} {r_expr}"
                cx.depend(cx.kof(lv), f, cx.kof(centre))



def _tangent_points(cx: _Ctx, views) -> None:
    """Точка касания скругления и его центр: координата = уровень грани ± R. Размер R на листе уже стоит."""
    for v in views:
        (au, su), (av, sv) = view_axes(v)
        for p in v.prims:
            if p.get("style") != "visible" or p["type"] != "arc":
                continue
            par = cx.radius_param.get((v.id, cx.rkey(p["r"])))
            if par is None:
                continue
            c, r = p["c"], p["r"]
            pts = [c] + [[c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a))] for a in (p["a0"], p["a1"])]
            for q in pts:
                for axis, s, val in ((au, su, q[0]), (av, sv, q[1])):
                    lv = cx.find(axis, s * val)
                    if lv is None or lv["cls"] < CLS_POINT or cx.kof(lv) in cx.depends:
                        continue
                    for sign in (1.0, -1.0):
                        base = cx.find(axis, lv["w"] - sign * r)
                        if base is not None and base["cls"] <= CLS_CENTER:
                            def f(expr, kb=cx.kof(base), op="+" if sign > 0 else "-", par=par):
                                e = expr.get(kb)
                                return None if e is None else f"{e} {op} {par}"
                            cx.depend(cx.kof(lv), f, cx.kof(base))
                            break


def _chamfers_and_angles(cx: _Ctx, views, size: float, rotational: bool = False) -> None:
    """Наклонная линия между горизонтальной и вертикальной гранью. Короткая — фаска «c×45°» / «c×30°», длинная —
    угловой размер. Размер фаски ставится ОДИН раз на лист (на виде, где она видна лучше), одинаковые собираются с
    количеством; самая частая мелкая фаска уходит в примечание «неуказанные фаски …», как и делает человек."""
    tol, plan = cx.tol, cx.plan
    known = lambda l: l is not None and l["cls"] <= CLS_CENTER
    free = lambda l: l is not None and l["cls"] != CLS_EXTREME and cx.kof(l) not in cx.depends
    groups: dict[tuple, dict] = {}                                # (катет, угол) → {id вида: [вхождения]}
    for v in views:
        (au, su), (av, sv) = view_axes(v)
        for p in v.prims:
            if p.get("style") != "visible" or p["type"] != "line" or p.get("edge") == "smooth":
                continue
            if p.get("eid") in getattr(cx, "cone_lines", ()):
                continue                                         # образующая конуса: у него ⌀ основания и угол (_cone_angles)
            du, dv = abs(p["p1"][0] - p["p0"][0]), abs(p["p1"][1] - p["p0"][1])
            if du < tol or dv < tol:
                continue
            ends = [(q, cx.find(au, su * q[0]), cx.find(av, sv * q[1])) for q in (p["p0"], p["p1"])]
            for (q1, u1, v1), (q2, u2, v2) in ((ends[0], ends[1]), (ends[1], ends[0])):
                # q1 лежит на горизонтальной грани (известна v), q2 — на вертикальной (известна u)
                if not (known(v1) and known(u2) and u1 is not None and v2 is not None and u1 is not u2 and v1 is not v2):
                    continue
                raw_ang = math.degrees(math.atan2(dv, du))
                std = next((a for a in (30.0, 45.0, 60.0) if abs(raw_ang - a) < 0.6), None)
                if math.hypot(du, dv) <= 0.2 * size and std is not None and (free(u1) or free(v2)):
                    ang = std
                    key = next((k for k in groups if k[1] == ang and abs(k[0] - du) < tol), (du, ang))
                    groups.setdefault(key, {}).setdefault(v.id, []).append((p, q1, q2, u1, v1, u2, v2))
                    break
                if not known(u1) and not known(v2):
                    _angular(cx, v, p, q1, q2, u1, v1, u2, v2)
                    break
    view_by_id = {v.id: v for v in views}
    tiny = [(sum(len(it) for it in g.values()), k) for k, g in groups.items() if abs(next(iter(g.values()))[0][2][0] - next(iter(g.values()))[0][1][0]) < min(0.015 * size, 2.0)]
    note_key = max(tiny)[1] if tiny else None                     # самая частая мелкая фаска — в примечание
    for key, by_view in groups.items():
        ang = key[1]
        vid = max(by_view, key=lambda k: (view_by_id[k].kind != "section", len(by_view[k])))
        items = by_view[vid]
        c = abs(items[0][2][0] - items[0][1][0])
        if key == note_key:
            c = _round_note(c)                               # «неуказанные фаски 0,53×45°» — тоже автопростановка
            par = cx.new_param(c, "notes", kind="note")
            plan.stats["note_chamfer"] = [c, ang]
        else:
            p, q1, q2, *_ = items[0]
            mid = [0.5 * (q1[0] + q2[0]), 0.5 * (q1[1] + q2[1])]
            n = len(items)
            if rotational and abs(view_by_id[vid].x[0]) > 0.999:
                n = max(1, n // 2)                                # у тела вращения одна фаска видна сверху и снизу от оси
            d = cx.new_dim(view=vid, kind="chamfer", value=c, angle=ang, p1=mid, p2=list(mid), count=n, callout=True,
                           measures=[{"ref": it[0]["eid"], "at": "line"} for it in items])
            d.param = par = cx.new_param(c, d.id)
        leg_v = par
        if ang != 45.0:
            a_par = cx.new_param(ang, par, prefix="a")
            leg_v = f"{par}*tan(radians({a_par}))"
        for v_id, its in by_view.items():
            (au, su), (av, sv) = view_axes(view_by_id[v_id])
            for (_, q1, q2, u1, v1, u2, v2) in its:
                for axis, s_, unknown, ref, val, ref_val, leg in ((au, su, u1, u2, q1[0], q2[0], par), (av, sv, v2, v1, q2[1], q1[1], leg_v)):
                    if not free(unknown):
                        continue

                    def f(expr, kr=cx.kof(ref), op="+" if s_ * (val - ref_val) > 0 else "-", leg=leg):
                        e = expr.get(kr)
                        return None if e is None else f"{e} {op} {leg}"
                    cx.depend(cx.kof(unknown), f, cx.kof(ref))


def _tooth_pattern(cx: _Ctx, views, cyls, rot_c, style) -> None:
    """Зубья, шлицы, накатка на теле вращения: сбоку их кромки дают пачку горизонтальных линий, которые не являются
    образующими соосных цилиндров. Размеров между ними не ставят — задают наружный диаметр, ширину венца и число
    зубьев. Такие уровни из простановки исключаются, на главный вид идёт выноска с числом зубьев."""
    tol = cx.tol
    coax = [c for c in cyls if abs(c.axis[0]) > 0.999 and abs(c.point[1] - rot_c[0]) < 2 * tol and abs(c.point[2] - rot_c[1]) < 2 * tol]
    radii = [c.radius for c in coax]
    groups: dict[int, set] = {}
    ext = [1e18, -1e18]
    for c in cyls:                                               # число зубьев — по угловым положениям одинаковых впадин в теле
        if abs(c.axis[0]) > 0.999 and c not in coax and not c.full:
            a = round(math.degrees(math.atan2(c.point[2] - rot_c[1], c.point[1] - rot_c[0])) * 2) / 2
            groups.setdefault(cx.rkey(c.radius), set()).add(a)
            ext = [min(ext[0], c.v_min), max(ext[1], c.v_max)]
    counts = [len(g) for g in groups.values() if len(g) >= 6]
    odd: dict[int, list] = {}
    for axis, centre in ((1, rot_c[0]), (2, rot_c[1])):
        for k, l in cx.levels[axis].items():
            delta = abs(l["w"] - centre)
            if l["cls"] > CLS_FACE or delta < 2 * tol or any(abs(delta - r) < 2 * tol for r in radii):
                continue
            odd.setdefault(round(delta / tol), []).append((axis, k, l))
    if not counts and len(odd) < 4:
        return                                                   # одна-две такие линии — лыска или шпоночный паз: образмериваются
    for items in odd.values():
        for axis, k, l in items:
            cx.covered.add((axis, k))
    cx.plan.stats["pattern_levels"] = sum(len(v) for v in odd.values())
    front = next((v for v in views if v.base_kind == "front"), None)
    if not counts or front is None:
        return
    z = min(counts)
    (au, su), (av, sv) = view_axes(front)
    mid_x = 0.5 * (ext[0] + ext[1])
    top = max([c.radius for c in coax if not c.internal and not c.full and c.v_min < mid_x < c.v_max]
              or [c.radius for c in coax if not c.internal and c.v_min < mid_x < c.v_max] or [0.0])
    p1 = [su * 0.5 * (ext[0] + ext[1]), sv * rot_c[1] + top]
    text = f"{z} TEETH" if style.standard == "ASME" else f"z={z}"
    d = cx.new_dim(view=front.id, kind="note", value=float(z), p1=p1, p2=list(p1), callout=True, text=text, measures=[])
    cx.plan.params[f"n_{d.id}"] = {"value": z, "kind": "count", "src": d.id}
    cx.plan.relations.append({"type": "pattern", "kind": "polar", "count": z, "of": [], "about": "axis"})


def _arc_line_points(cx: _Ctx, views) -> None:
    """Конец дуги на известной грани: вторая координата = центр ± sqrt(r² − (грань − центр)²)."""
    for v in views:
        (au, su), (av, sv) = view_axes(v)
        for p in v.prims:
            if p.get("style") != "visible" or p["type"] != "arc":
                continue
            r_par = cx.radius_param.get((v.id, cx.rkey(p["r"])))
            c, r = p["c"], p["r"]
            lc = (cx.find(au, su * c[0]), cx.find(av, sv * c[1]))
            if r_par is None or None in lc:
                continue
            for ang in (p["a0"], p["a1"]):
                q = [c[0] + r * math.cos(math.radians(ang)), c[1] + r * math.sin(math.radians(ang))]
                lq = (cx.find(au, su * q[0]), cx.find(av, sv * q[1]))
                for i, (axis, s) in enumerate(((au, su), (av, sv))):
                    j = 1 - i
                    unk, ref = lq[i], lq[j]
                    if unk is None or ref is None or unk["cls"] < CLS_POINT or cx.kof(unk) in cx.depends or ref["cls"] > CLS_CENTER:
                        continue
                    if abs(q[i] - c[i]) < cx.tol:
                        continue                                  # точка на уровне центра: отдельной зависимости не нужно

                    def f(expr, kc=cx.kof(lc[i]), kcj=cx.kof(lc[j]), kref=cx.kof(ref), op="+" if s * (q[i] - c[i]) > 0 else "-", r_par=r_par):
                        e_c, e_cj, e_ref = expr.get(kc), expr.get(kcj), expr.get(kref)
                        if None in (e_c, e_cj, e_ref):
                            return None
                        return f"{e_c} {op} sqrt(({r_par})**2 - (({e_ref}) - ({e_cj}))**2)"
                    cx.depend(cx.kof(unk), f, cx.kof(lc[i]), cx.kof(lc[j]), cx.kof(ref))


def _cone_angles(cx: _Ctx, views, cyls, size: float) -> None:
    """Коническая поверхность (не фаска): ⌀ у основания и угол конуса (разбор чертёжника, 07.10.2026; ГОСТ 2.320).
    Раньше конус получал ⌀ на обоих торцах, а угол — только случайно, как наклонная линия от горизонтали.

    Угол ставится между двумя образующими на виде, где ось конуса лежит в плоскости листа и обе образующие видны.
    ⌀ основания ставит общая простановка (пара уровней, симметричная оси), а один уровень малого торца выводится
    из основания, длины и угла: радиальный (r = R − L·tg(α/2)), если на нём нет других линий вдоль оси, иначе
    осевой — длина конуса (L = (R − r)/tg(α/2)), когда малый торец переходит в цилиндр со своим ⌀.
    Фаска (полуугол 30/45/60°, образующая не длиннее 0,2 габарита) остаётся «c×α», конец сверла не образмеривается."""
    from ..geom.hlr import to_view_2d
    tol = cx.tol
    cx.cone_lines = set()
    n_done = {"radial": 0, "axial": 0, "skipped": 0}
    for c in cyls:
        if not c.conical or not c.full:
            continue
        k = max(range(3), key=lambda i: abs(c.axis[i]))
        if abs(c.axis[k]) < 0.999:
            continue
        half = math.degrees(c.semi_angle)
        length = c.v_max - c.v_min
        gen = length / max(math.cos(c.semi_angle), 1e-9)
        if any(abs(half - a) < 0.6 for a in (30.0, 45.0, 60.0)) and gen <= 0.2 * size:
            continue                                             # фаска
        if c.internal and c.r_min < 2 * tol:
            continue                                             # конец сверла, зенковка без дна
        if half > 80.0 or c.r_max - c.r_min < 2 * tol or length < 2 * tol:
            continue
        if 2.0 * half < 5.0:
            # уклон (литейный, технологический), а не конус: угол 1–3° у отверстия ⌀5H7 (p01121) на листе только мешает,
            # такой элемент остаётся с двумя ⌀
            n_done["taper"] = n_done.get("taper", 0) + 1
            continue
        v_big = c.v_rmax
        v_small = c.v_min if abs(v_big - c.v_max) < abs(v_big - c.v_min) else c.v_max
        ax_big = c.point[k] + c.axis[k] * v_big
        ax_small = c.point[k] + c.axis[k] * v_small
        for v in views:
            if abs(sum(a * b for a, b in zip(c.axis, v.z))) > 1e-3:
                continue
            (au, su), (av, sv) = view_axes(v)
            if k not in (au, av):
                continue
            rk = av if au == k else au
            centre = c.point[rk]

            def q2(ax_w, r_w):                                    # точка вида по модельным координатам (ось, радиус)
                return [su * ax_w, sv * r_w] if au == k else [su * r_w, sv * ax_w]
            gens = {}
            for side in (1.0, -1.0):
                # образующая видна целиком или кусками (дальше её закрывают другие рёбра): соосные видимые отрезки,
                # их доля длины — интервал t от малого торца (0) к основанию (1)
                a_, b_ = q2(ax_small, centre + side * c.r_min), q2(ax_big, centre + side * c.r_max)
                L_ = math.dist(a_, b_)
                ux_, uy_ = (b_[0] - a_[0]) / L_, (b_[1] - a_[1]) / L_
                pieces = []
                for p in v.prims:
                    if p.get("style") != "visible" or p["type"] != "line":
                        continue
                    ts = []
                    for w in (p["p0"], p["p1"]):
                        if abs((w[0] - a_[0]) * uy_ - (w[1] - a_[1]) * ux_) > 2 * tol:
                            break
                        ts.append(((w[0] - a_[0]) * ux_ + (w[1] - a_[1]) * uy_) / L_)
                    if len(ts) == 2 and min(ts) > -2 * tol / L_ and max(ts) < 1 + 2 * tol / L_ and max(ts) - min(ts) > 2 * tol / L_:
                        pieces.append((max(0.0, min(ts)), min(1.0, max(ts)), p))
                if pieces and sum(b - a for a, b, _ in pieces) >= 0.3:
                    main = max(pieces, key=lambda it: it[1] - it[0])
                    gens[side] = (main[2], [main[0], main[1]], b_)
            if not gens:
                continue
            la_big, la_small = cx.find(k, ax_big), cx.find(k, ax_small)
            lr = {side: (cx.find(rk, centre + side * c.r_max), cx.find(rk, centre + side * c.r_min)) for side in gens}
            if None in (la_big, la_small) or any(None in pair for pair in lr.values()):
                continue

            def along_axis_lines(lv) -> bool:
                """На радиальном уровне есть линия вдоль оси конуса (образующая цилиндра) — уровень нужен ей."""
                for vid, anc in lv["anchors"].items():
                    vv = next((w for w in views if w.id == vid), None)
                    if vv is None:
                        continue
                    (au_, _), (av_, _) = view_axes(vv)
                    i_ax = 0 if au_ == k else (1 if av_ == k else None)
                    for a in anc:
                        if a.get("at") != "line" or i_ax is None or len(a.get("pts", ())) < 2:
                            continue
                        p0, p1 = a["pts"][0], a["pts"][1]
                        if abs(p0[1 - i_ax] - p1[1 - i_ax]) < tol and abs(p0[i_ax] - p1[i_ax]) > 2 * tol:
                            return True
                return False
            free = lambda lv: cx.kof(lv) not in cx.depends and cx.kof(lv) not in cx.covered and lv["cls"] != CLS_EXTREME
            # Уровни склеены планировщиком в пределах tol, а эталон 03 принимает выражение, только если оно вычисляется в
            # нарисованную координату с точностью eps (export/gt.py). Формула через угол умножает расхождение склейки
            # на tg полуугла (×4 у конуса 150°): у ёлочки фитинга p01621 выходило 0,1–3 мм. Поэтому угол ставится,
            # только если все уровни торцов — точно на торцах; иначе конус остаётся с двумя ⌀, как раньше.
            eps = 2e-3 + 2e-6 * size
            exact = abs(la_big["w"] - ax_big) <= eps and abs(la_small["w"] - ax_small) <= eps and all(
                abs(lr[s_][0]["w"] - (centre + s_ * c.r_max)) <= eps and abs(lr[s_][1]["w"] - (centre + s_ * c.r_min)) <= eps
                for s_ in gens)
            mode = None
            if not exact:
                n_done["inexact"] = n_done.get("inexact", 0) + 1
                continue
            if c.r_min >= 2 * tol and all(free(lr[s_][1]) and not along_axis_lines(lr[s_][1]) for s_ in gens):
                mode = "radial"                                  # у острого конуса малый торец — сама ось: её не выводят
            elif free(la_small) and cx.kof(la_small) != cx.kof(la_big):
                mode = "axial"
            if mode is None:
                n_done["skipped"] += 1
                continue
            # вершина конуса и концы образующих у основания — в координатах вида
            apex_ax = ax_big - (ax_big - ax_small) * c.r_max / (c.r_max - c.r_min)
            apex = q2(apex_ax, centre)
            near, far = c.r_min / math.sin(c.semi_angle), c.r_max / math.sin(c.semi_angle)
            if len(gens) == 2:                                   # угол конуса α — между образующими
                (g1, t1, b1), (g2, t2, b2) = gens[1.0], gens[-1.0]
                vis = [max(t1[0], t2[0]), min(t1[1], t2[1])]
                ang, tan_k = 2.0 * half, "/2"
                ms = [{"ref": g1["eid"], "at": "line"}, {"ref": g2["eid"], "at": "line"}]
                p2, p3 = b1, b2
            else:                                                # видна одна образующая: α/2 — от оси (ГОСТ 2.320)
                side = next(iter(gens))
                g1, vis, b1 = gens[side]
                ang, tan_k = half, ""
                axis_ref = next((f"{v.id[2:].lower()}.c{i + 1}" for i, m in enumerate(v.marks) if m["kind"] == "axis"
                                 and math.dist(*[[m[e][j] for j in (0, 1)] for e in ("p0", "p1")]) > 0
                                 and abs((m["p1"][0] - m["p0"][0]) * (apex[1] - m["p0"][1]) - (m["p1"][1] - m["p0"][1]) * (apex[0] - m["p0"][0]))
                                 <= tol * math.dist(m["p0"], m["p1"])), None)
                ms = [{"ref": g1["eid"], "at": "line"}] + ([{"ref": axis_ref, "at": "axis"}] if axis_ref else [])
                p2, p3 = q2(ax_big, centre), b1
                gens = {side: gens[side]}
            d = cx.new_dim(view=v.id, kind="angular", value=ang, p1=apex, p2=p2, p3=p3, measures=ms)
            d.cone = {"near": near, "far": far, "vis": vis, "half": len(ms) < 2 or ms[1]["at"] == "axis"}
            d.param = a_par = cx.new_param(ang, d.id, prefix="a")
            cx.cone_lines.update(g[0]["eid"] for g in gens.values())
            kab, kas = cx.kof(la_big), cx.kof(la_small)

            def checked(fn, lv, axis):
                """Вывод через угол наследует выражения торцевых уровней. Если планировщик выразил какой-то из них неверно
                (экспорт отбросил бы только его), формула размножила бы ошибку: на p01321 — 41 мм. Поэтому выражение
                проверяется по точным значениям; не сошлось — вывода нет, и уровень получает обычный размер (добор)."""
                def g(expr):
                    e = fn(expr)
                    if e is None:
                        return None
                    try:
                        vals = {k_: float(p_["value"]) for k_, p_ in cx.plan.params.items()}
                        if abs(evaluate(e, vals) - (lv["w"] - cx.plan.origin[axis])) > eps:
                            return None
                    except Exception:
                        return None
                    return e
                return g
            if mode == "radial":
                for side in gens:
                    big, small = lr[side]
                    op = "-" if side > 0 else "+"

                    def f(expr, kb=cx.kof(big), op=op, a_par=a_par, tan_k=tan_k):
                        e_b, e_ab, e_as = expr.get(kb), expr.get(kab), expr.get(kas)
                        if None in (e_b, e_ab, e_as):
                            return None
                        return f"{e_b} {op} abs(({e_ab}) - ({e_as}))*tan(radians({a_par}){tan_k})"
                    cx.depend(cx.kof(small), checked(f, small, rk), cx.kof(big), kab, kas)
            else:
                big, small = lr[next(iter(gens))]
                op = "+" if ax_small > ax_big else "-"

                def f(expr, kb=cx.kof(big), ks=cx.kof(small), op=op, a_par=a_par, tan_k=tan_k):
                    e_ab, e_b, e_s = expr.get(kab), expr.get(kb), expr.get(ks)
                    if None in (e_ab, e_b, e_s):
                        return None
                    return f"{e_ab} {op} abs(({e_b}) - ({e_s}))/tan(radians({a_par}){tan_k})"
                cx.depend(kas, checked(f, la_small, k), kab, cx.kof(big), cx.kof(small))
            n_done[mode] += 1
            break                                                # угол — один раз на конус, на первом подходящем виде
    cx.plan.stats["cone_angles"] = n_done


def _angular(cx: _Ctx, v, p, q1, q2, u1, v1, u2, v2) -> None:
    """Угол между наклонной линией и горизонталью. v2 остаётся обычным уровнем (получит линейный размер),
    а u1 выражается: u1 = u2 ∓ |v2 − v1| / tan(a)."""
    (au, su), _ = view_axes(v)
    du, dv = q2[0] - q1[0], q2[1] - q1[1]
    ang = math.degrees(math.atan2(abs(dv), abs(du)))
    if not 3.0 <= ang <= 87.0 or cx.kof(u1) in cx.depends:
        return
    ref = [q1[0] + (1.0 if du > 0 else -1.0) * abs(du), q1[1]]    # точка на горизонтальном луче из вершины q1
    other = (v1["anchors"].get(v.id) or [{"eid": p["eid"]}])[0]["eid"]
    # Тот же угол на этом виде уже проставлен — повтор элемента (зубья гребёнки p00494 давали 40 одинаковых «82,9°»
    # подряд): один размер с количеством «40×82,9°», уровни выражаются через его параметр. Совпадение — точное:
    # параметр общий, и расхождение в сотые градуса на длинной линии вывело бы уровень мимо нарисованного.
    same = next((d0 for d0 in cx.plan.dims if d0.kind == "angular" and d0.view == v.id and not getattr(d0, "cone", None)
                 and abs(d0.value - ang) < 1e-3), None)
    if same is not None:
        same.count += 1
        same.measures.append({"ref": p["eid"], "at": "line"})
        par = same.param
    else:
        d = cx.new_dim(view=v.id, kind="angular", value=ang, p1=list(q1), p2=ref, p3=list(q2),
                       measures=[{"ref": p["eid"], "at": "line"}, {"ref": other, "at": "line"}])
        d.param = par = cx.new_param(ang, d.id, prefix="a")

    def f(expr, ku2=cx.kof(u2), kv1=cx.kof(v1), kv2=cx.kof(v2), op="-" if su * du > 0 else "+", par=par):
        e_u2, e_v1, e_v2 = expr.get(ku2), expr.get(kv1), expr.get(kv2)
        return None if None in (e_u2, e_v1, e_v2) else f"{e_u2} {op} abs(({e_v2}) - ({e_v1}))/tan(radians({par}))"
    cx.depend(cx.kof(u1), f, cx.kof(u2), cx.kof(v1), cx.kof(v2))


def _derive_offsets(cx: _Ctx, expr: dict, size: float) -> int:
    """Уровень, отстоящий от выраженного ровно на величину, которая уже проставлена на листе (радиус скругления,
    катет фаски, радиус из примечания), выражается через неё, а не остаётся непрочитанным.

    Это обобщение правил «точка касания = грань ± R» и «вершина фаски = грань ± c»: те работают только вдоль
    оси и только от грани, а вершин у мелких элементов много больше. Размера на лист не добавляется — берётся
    то, что там уже есть, поэтому читаемость листа не страдает."""
    plan, tol = cx.plan, cx.tol
    # величины, которые читатель видит на листе: радиусы, катеты фасок, примечания
    known = [(v["value"], k) for k, v in plan.params.items()
             if v.get("kind") in ("dimension", "note", "standard") and 0 < v["value"] <= 0.35 * size]
    if not known:
        return 0
    added = 0
    for axis in range(3):
        levels = cx.levels[axis]
        anchored = [(l, expr[(axis, k)]) for k, l in levels.items()
                    if (axis, k) in expr and (axis, k) not in cx.depends]
        if not anchored:
            continue
        for k, l in levels.items():
            key = (axis, k)
            if key in expr or key in cx.covered:
                continue
            best = None
            # опора — только уровень с собственным размером: цепочка выводов копит ошибку сопоставления
            for b, be in anchored:
                d = l["w"] - b["w"]
                if abs(d) < tol:
                    continue
                for val, par in known:
                    # совпадение должно быть точным, а не в пределах допуска слияния уровней: тот у крупной
                    # детали доходит до 0,4 мм, и выражение разошлось бы с чертежом ровно на столько
                    if abs(abs(d) - val) <= min(0.01, 0.05 * tol) and (best is None or abs(d) < best[0]):
                        best = (abs(d), f"{be} + {par}" if d > 0 else f"{be} - {par}")
            if best is not None:
                expr[key] = best[1]
                added += 1
    plan.stats["derived_offsets"] = plan.stats.get("derived_offsets", 0) + added
    return added


def _close_gaps(cx: _Ctx, expr: dict, linear, size: float, cyls=()) -> int:
    """Уровень без выражения — это недостающий на листе размер: отверстие без положения, грань без привязки.
    Граф уровней такие уровни видит как отдельные компоненты связности, и `check_makeable` считает их дефектом
    M2. Каждый такой уровень получает размер до ближайшего уровня, выражение которого уже известно, — так
    компонента прирастает к остову, а не остаётся висеть.

    Берутся только грани, центры и края габарита: мелкие вершины (CLS_POINT) человек не образмеривает, да и
    лист от них зарастёт. Уровни, снятые фильтрами планировщика, тоже не трогаются — они пропущены сознательно."""
    added = 0
    for axis in range(3):
        levels = cx.levels[axis]
        # центр отверстия достаётся и из снятых фильтром: перегруженная ось роняет уровни ради читаемости листа,
        # но отверстие без положения изготовить нельзя, и это дороже лишней размерной линии
        is_hole = lambda l: any(a.get("at") == "center" for anc in l["anchors"].values() for a in anc)
        # длинная линия — это грань детали, даже если планировщик отнёс её к вершинам: без размера она
        # остаётся непрочитанной, а по ней деталь и режут
        long_line = lambda l: l.get("line_len", 0.0) >= 0.06 * size
        # Уровень, у которого правило вывода есть, но оно не разрешилось (источник сам без выражения), тоже
        # считается пропуском: замыкание идёт после разрешения зависимостей, так что отсутствие выражения здесь
        # означает, что правило не сработало и размер всё-таки нужен.
        gaps = [(k, l) for k, l in levels.items()
                if (axis, k) not in expr and (axis, k) not in cx.covered
                and (l["cls"] <= CLS_CENTER or long_line(l) or l.get("required"))
                and ((axis, k) not in cx.dropped or is_hole(l) or l.get("required"))]
        # Уровень с правилом вывода, чей источник сам закрывается в этом проходе, идёт последним: к его очереди
        # источник уже выражен, и правило разрешается на месте. Иначе он получал свой размер, цепь замыкалась
        # (кромка окна выражена и шириной окна, и привязкой к торцу), и _dedup_dims снимал лишний вместе с
        # привязкой всей строки. Если источник закрыть не удалось, уровень получает размер сам, как раньше.
        if not gaps:
            continue
        gap_keys = {(axis, k) for k, _ in gaps}
        waits = lambda k: (axis, k) in cx.depends and any(s in gap_keys for s in cx.dep_src.get((axis, k), ()))
        lvl = list(levels.values())
        all_w = sorted(q["w"] for q in lvl if q["cls"] <= CLS_CENTER)
        for k, l in sorted(gaps, key=lambda kv: (waits(kv[0]), kv[1]["w"])):
            if waits(k):
                e_dep = cx.depends[(axis, k)](expr)
                if e_dep is not None:
                    expr[(axis, k)] = e_dep
                    continue
            anchored = [q for kk, q in levels.items() if (axis, kk) in expr]
            if not anchored:
                break
            # опора должна делить с пропуском хотя бы один вид: иначе размер между ними негде нарисовать,
            # linear() вернёт None, и уровень так и останется непрочитанным
            shared = [q for q in anchored if set(q["anchors"]) & set(l["anchors"])]
            d = None
            half = lambda q: any(abs(m["w"] - 0.5 * (q["w"] + l["w"])) <= cx.tol
                                 for m in levels.values() if m is not q and m is not l)
            # Полуразмер ищется тремя способами: half — между опорой и пропуском лежит уровень-середина;
            # _half_pair — сам пропуск или опора и есть середина для какого-то третьего уровня; _is_radius —
            # это ось цилиндра и его образующая, то есть радиус там, где нужен ⌀.
            bad = lambda q: (half(q) or _half_pair(lvl, q, l, cx.tol) or _mirrored(all_w, q, l, cx.tol)
                             or _is_radius(cyls, axis, q, l, cx.tol) is not None)
            order = sorted(shared or anchored, key=lambda q: abs(q["w"] - l["w"]))
            # Сначала опоры без полуразмера, и только если таких нет — с ним: отверстие без положения
            # изготовить нельзя вовсе, а полуразмер хотя бы читается. Пропуск дороже кривого размера.
            for best in [q for q in order if not bad(q)] + [q for q in order if bad(q)]:
                if abs(best["w"] - l["w"]) < cx.tol:
                    continue
                a_, b_ = (best, l) if best["w"] < l["w"] else (l, best)
                d = linear(axis, a_, b_)
                if d is not None:
                    break
            if d is None:
                continue
            op = "+" if l["w"] > best["w"] else "-"
            expr[(axis, k)] = f"{expr[cx.kof(best)]} {op} {d.param}"
            added += 1
    cx.plan.stats["closed_gaps"] = cx.plan.stats.get("closed_gaps", 0) + added
    return added


def _thread_callouts(cx: _Ctx, views, threads) -> None:
    """Обозначение распознанной резьбы. Витки на чертеже заменены гладкой поверхностью (geom/features.py), и без
    обозначения деталь становится неизготовимой: по гладкому отверстию ⌀5 резьбу M6 не нарежешь.

    Обозначение ставится на диаметр, по которому резьбу и показывают: у внутренней это внутренний диаметр
    (сплошная линия по ГОСТ 2.311), у наружной — наружный."""
    plan, tol = cx.plan, cx.tol
    for t in threads:
        r = t.r_minor if t.internal else t.r_major
        d_ex = next((d for d in plan.dims if d.kind in ("diameter", "thread") and abs(d.value - 2 * r) < 3 * tol), None)
        if d_ex is not None:
            if d_ex.kind != "thread":
                d_ex.kind, d_ex.text = "thread", t.text     # ⌀5 у резьбового отверстия превращается в M6×1
                plan.stats["thread_named"] = plan.stats.get("thread_named", 0) + 1
            continue
        prim = None
        for v in views:
            for q in v.prims:
                if q.get("style") == "visible" and q["type"] == "circle" and abs(q["r"] - r) < 3 * tol:
                    prim = (v, q)
                    break
            if prim:
                break
        if prim is None:
            continue
        v, q = prim
        d = cx.new_dim(view=v.id, kind="thread", value=2 * r, p1=list(q["c"]), p2=[q["c"][0] + q["r"], q["c"][1]],
                       callout=True, text=t.text, measures=[{"ref": q["eid"], "at": "circle"}])
        d.param = cx.new_param(d.value, d.id)
        plan.radius_expr.setdefault(q["eid"], f"{d.param}/2")
        plan.stats["thread_named"] = plan.stats.get("thread_named", 0) + 1


def _thread_marks(cx: _Ctx, views, threads) -> None:
    """Условное изображение резьбы (ГОСТ 2.311, ISO 6410-1). Витки в теле заменены гладкой поверхностью по вершинам
    (geom/features.suppress_threads), сплошная основная линия по вершинам нарисована проекцией. Здесь добавляются
    тонкие линии по впадинам:
      * вдоль оси — две тонкие линии, симметрично оси, на длине резьбы. У внутренней резьбы — по наружному
        диаметру, у наружной — по внутреннему. В разрезе штриховка доведена до сплошной линии, тонкая идёт поверх.
        Тонкая линия ставится только там, где видна сплошная по вершинам с той же стороны оси: так она сама
        пропадает у невидимой резьбы, у отверстия в отброшенной части разреза и на половине вида у полуразреза;
      * с торца — тонкая дуга на 3/4 окружности, если окружность вершин видна.
    Разбор чертёжника (07.10.2026): в разрезе резьбовое отверстие было двумя линиями вместо четырёх."""
    from ..geom.hlr import to_view_2d
    plan, tol = cx.plan, cx.tol
    specs = list(plan.threads)
    for t in threads:                                            # резьба, вычерченная в модели витками
        specs.append({"axis": t.axis, "point": t.point, "v": (t.v_min, t.v_max), "internal": t.internal,
                      "crest": t.r_minor if t.internal else t.r_major, "root": t.r_major if t.internal else t.r_minor})
    seen, uniq = [], []
    for sp in specs:                                             # одна и та же резьба из двух источников — один раз
        key = (sp["internal"], round(sp["crest"] / tol), tuple(round(c / tol) for c in sp["point"]),
               tuple(round(c, 3) for c in sp["axis"]))
        if key not in seen and abs(sp["root"] - sp["crest"]) > 0.5 * tol:
            seen.append(key)
            uniq.append(sp)
    n_lines = n_arcs = 0
    for v in views:
        name = v.id[2:].lower()
        o2 = to_view_2d((0.0, 0.0, 0.0), v.z, v.x)
        for sp in uniq:
            ax, pt = sp["axis"], sp["point"]
            along = abs(sum(a * b for a, b in zip(ax, v.z)))
            c2 = to_view_2d(pt, v.z, v.x)
            if along > 0.999:                                    # с торца: дуга 3/4 по впадинам
                if any(q.get("style") == "visible" and q["type"] in ("circle", "arc") and abs(q["r"] - sp["crest"]) < 2 * tol
                       and math.dist(q["c"], c2) < 2 * tol and (q["type"] == "circle" or (q["a1"] - q["a0"]) % 360.0 > 180.0)
                       for q in v.prims):
                    marks = plan.marks.setdefault(v.id, [])
                    marks.append({"kind": "thread", "eid": f"{name}.t{len(marks) + 1}", "c": list(c2), "r": sp["root"],
                                  "crest": sp["crest"]})
                    n_arcs += 1
                continue
            if along > 1e-3:
                continue                                         # ось наклонна к виду: условного изображения нет
            e2 = to_view_2d(ax, v.z, v.x)
            d2 = [e2[0] - o2[0], e2[1] - o2[1]]
            ln = math.hypot(*d2)
            if ln < 0.5:
                continue
            d2 = [d2[0] / ln, d2[1] / ln]
            n2 = [-d2[1], d2[0]]
            v0, v1 = sorted(sp["v"])
            for side in (1.0, -1.0):
                # сплошные по вершинам с этой стороны оси: их интервалы вдоль оси
                ivs = []
                for q in v.prims:
                    if q.get("style") != "visible" or q["type"] != "line":
                        continue
                    rel = [[w[0] - c2[0], w[1] - c2[1]] for w in (q["p0"], q["p1"])]
                    offs = [r[0] * n2[0] + r[1] * n2[1] for r in rel]
                    if any(abs(o - side * sp["crest"]) > tol for o in offs):
                        continue
                    ts = sorted(r[0] * d2[0] + r[1] * d2[1] for r in rel)
                    a_, b_ = max(ts[0], v0), min(ts[1], v1)
                    if b_ - a_ > tol:
                        ivs.append([a_, b_])
                ivs.sort()
                merged = []
                for a_, b_ in ivs:
                    if merged and a_ <= merged[-1][1] + 2 * tol:
                        merged[-1][1] = max(merged[-1][1], b_)
                    else:
                        merged.append([a_, b_])
                for a_, b_ in merged:
                    if b_ - a_ < 0.2 * (v1 - v0):
                        continue                                  # огрызок сплошной у фаски — не резьба
                    off = side * sp["root"]
                    p0 = [c2[0] + a_ * d2[0] + off * n2[0], c2[1] + a_ * d2[1] + off * n2[1]]
                    p1 = [c2[0] + b_ * d2[0] + off * n2[0], c2[1] + b_ * d2[1] + off * n2[1]]
                    # от сплошной к тонкой: на листе зазор не меньше 0,8 мм (ГОСТ 2.311), его выставляет compose
                    out_ = 1.0 if sp["root"] > sp["crest"] else -1.0
                    marks = plan.marks.setdefault(v.id, [])
                    marks.append({"kind": "thread_ext", "eid": f"{name}.t{len(marks) + 1}", "p0": p0, "p1": p1,
                                  "gap": abs(sp["root"] - sp["crest"]), "off": [side * out_ * n2[0], side * out_ * n2[1]]})
                    n_lines += 1
    plan.stats["thread_marks"] = {"threads": len(uniq), "lines": n_lines, "arcs": n_arcs}


def _round_note(v: float) -> float:
    """Значение для примечания: ближайшее из ряда предпочтительных чисел. «Неуказанные радиусы R8,372» —
    признак автопростановки, на настоящем листе там стоит R8."""
    row = (0.2, 0.3, 0.5, 0.8, 1.0, 1.2, 1.6, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0, 25.0)
    return min(row, key=lambda q: abs(q - v))


def _mark_no_dim(cx: _Ctx, views, cyls, feats) -> None:
    """Почему у окружности или дуги нет размера. На настоящем чертеже размера не получают кромка фаски, торец
    конической грани, ступень цековки и зенковки, очерк скругления с гладкой кромкой — их положение задано
    основным размером элемента и примечанием. Причина пишется в эталон, чтобы приёмочная проверка отличала такой
    пропуск от забытого размера: без неё каждая фаска считается дефектом, и доля брака завышается вчетверо."""
    plan, tol = cx.plan, cx.tol
    steps = {round(sd, 3) for f in feats if f.kind in ("hole", "boss") for (sd, _, _) in (f.steps or ())}
    # торцы конуса, а не опорный радиус: сравнение строгое, произвольный допуск не нужен
    cone_r = [r for c in cyls if c.conical for r in (c.r_min, c.r_max)]
    for v in views:
        for q in v.prims:
            if q.get("style") != "visible" or q["type"] not in ("circle", "arc"):
                continue
            eid = q.get("eid")
            if eid is None or eid in plan.radius_expr or eid in plan.no_dim:
                continue
            d = 2 * q["r"]
            if any(abs(sd - d) < 2 * tol for sd in steps):
                plan.no_dim[eid] = "hole_step"                   # ступень цековки или зенковки
            elif any(abs(r - q["r"]) < 2 * tol for r in cone_r):
                plan.no_dim[eid] = "cone_edge"                   # торец конической грани: кромка фаски
            elif q.get("edge") == "smooth":
                plan.no_dim[eid] = "silhouette"                  # очерк скругления, а не ребро детали
    plan.stats["no_dim"] = len(plan.no_dim)


def _dedup_dims(cx: _Ctx, expr: dict, size: float) -> None:
    """Лишние размеры — те, что замыкают цикл в графе уровней: уровень оказывается определён дважды. Замкнутая
    размерная цепь запрещена и ЕСКД (один размер цепи не ставят либо помечают справочным), и ASME Y14.5.

    Близость значений признаком дубля не является: цепь из равных ступеней даёт четыре законных размера по 10,00.
    Признак ровно один — ребро, оба конца которого уже связаны другими нарисованными размерами.

    Ребро-цикл либо снимается с листа вместе со своим параметром, либо помечается справочным `(85*)`: так делает
    и человек. Уровни, выражавшиеся через снятый размер, теряют выражение и уходят в `inferred` со своим истинным
    значением — подставлять им параметр соседнего размера нельзя, эталон разошёлся бы с растром."""
    plan = cx.plan
    ends = {}                                                    # крайние уровни каждой оси: их связывает габарит
    for axis in range(3):
        if cx.levels[axis]:
            ws = sorted(cx.levels[axis].values(), key=lambda l: l["w"])
            ends[axis] = {cx.kof(ws[0]), cx.kof(ws[-1])}
    # габарит — главный размер листа: он входит в остов первым, и лишним тогда оказывается звено цепи, а не он
    spans_all = lambda d: d.levels is not None and set(d.levels) == ends.get(d.levels[0][0], set())
    quality = lambda d: (spans_all(d), d.tol is not None, d.count, d.kind != "linear",
                         -abs(d.value - round(d.value)))
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    drop, ref = set(), set()
    same: dict = {}                                              # id повтора → размер, который меряет то же самое
    edges: dict = {}
    for d in sorted(plan.dims, key=quality, reverse=True):       # лучшие рёбра входят в остов первыми
        if d.levels is None or d.levels[0] == d.levels[1]:
            continue
        e = (frozenset(d.levels), d.kind)
        if e in edges and d.param and edges[e].param:
            # Тот же промер между теми же уровнями — это не замкнутая цепь, а повтор: справочным «(⌀11,8*)» рядом с
            # «⌀11,8» он не становится (диск p02186), снимается всегда, а параметр заменяется оставленным.
            same[d.id] = edges[e]
            continue
        edges.setdefault(e, d)
        ra, rb = find(d.levels[0]), find(d.levels[1])
        if ra != rb:
            parent[ra] = rb
            continue
        (ref if cx.rng.random() < 0.35 else drop).add(d.id)      # лишний: справочным или вовсе снять
    if same:
        _substitute(cx, expr, {d.param: same[d.id].param for d in plan.dims if d.id in same})
        plan.dims[:] = [d for d in plan.dims if d.id not in same]
    for d in plan.dims:
        if d.id in ref:
            d.reference = True
    if not drop:
        plan.stats["dedup"] = 0
        plan.stats["reference"] = len(ref)
        return
    pars = {d.param for d in plan.dims if d.id in drop and d.param}
    plan.dims[:] = [d for d in plan.dims if d.id not in drop]
    for k in list(expr):                                         # уровень без размера: пусть уйдёт в inferred
        if any(_uses(expr[k], q) for q in pars):
            del expr[k]
    for k in list(plan.radius_expr):
        if any(_uses(plan.radius_expr[k], q) for q in pars):
            del plan.radius_expr[k]
    for q in pars:
        plan.params.pop(q, None)
    plan.stats["dedup"] = len(drop)
    plan.stats["reference"] = len(ref)


def _sym_lines(v, extra) -> tuple[list, list]:
    """Осевые линии вида: x вертикальных и y горизонтальных. Центровой крест даёт обе, ось — одну."""
    xs, ys = [], []
    for m in list(v.marks) + list(extra):
        if m.get("kind") == "cross":
            xs.append(m["c"][0])
            ys.append(m["c"][1])
        elif m.get("kind") == "axis":
            (x0, y0), (x1, y1) = m["p0"], m["p1"]
            if abs(x0 - x1) <= 1e-6 * max(1.0, abs(y1 - y0)):
                xs.append(x0)
            elif abs(y0 - y1) <= 1e-6 * max(1.0, abs(x1 - x0)):
                ys.append(y0)
    return xs, ys


def _drop_mirrored(cx: _Ctx, geom_views: list, expr: dict) -> None:
    """Зеркальный повтор: в одном виде два линейных размера одного направления и одной величины, концы которых
    симметричны относительно осевой линии вида. У шестигранной заглушки p00015 так стояли «19,1» и «19,1±0,03»,
    «11» и «11±0,02», «4,6» дважды — вторая половина симметричной детали. По ГОСТ 2.307 размер на чертеже
    ставят один раз, симметричный элемент читается по осевой. Равные значения разных элементов (десять пазов
    «0,9» на плите) повтором не считаются: концы у них не зеркальны.

    Снимается тот, что поставлен позже (раньше ставятся размеры основного плана, позже — дозакрытие разрывов).
    Уровень при этом не теряется: зеркальный промер равен оставленному, и в выражениях эталона параметр снятого
    размера заменяется параметром оставленного — уровень задан через симметрию. Размеры к центрам отверстий и дуг
    не снимаются: на листе отверстие должно остаться с положением (проверка M2)."""
    plan = cx.plan
    marks_by_view = getattr(plan, "marks", {}) or {}
    drop: dict = {}                                               # id снятого → оставленный размер
    for v in geom_views:
        xs, ys = _sym_lines(v, marks_by_view.get(v.id, []))
        span = max(v.bbox[2] - v.bbox[0], v.bbox[3] - v.bbox[1], 1e-9) if len(v.bbox) >= 4 else 1.0
        tol = 1e-3 * span
        # Ось симметрии детали — осевая через середину вида. Осевые отдельных отверстий симметрии не задают:
        # отверстия плиты p00446, «зеркальные» относительно соседнего отверстия, снимались и теряли положение.
        mid = (0.5 * (v.bbox[0] + v.bbox[2]), 0.5 * (v.bbox[1] + v.bbox[3]))
        xs = [c for c in xs if abs(c - mid[0]) <= 5 * tol]
        ys = [c for c in ys if abs(c - mid[1]) <= 5 * tol]
        if not xs and not ys:
            continue
        kept = []
        for d in plan.dims:
            if d.view != v.id or d.kind != "linear" or d.dir not in ("h", "v") or d.text:
                continue
            j = 0 if d.dir == "h" else 1
            cs = xs if j == 0 else ys
            a_, b_ = sorted((d.p1[j], d.p2[j]))
            twin = None
            if d.param and not any(m.get("at") == "center" for m in d.measures):
                for k2 in kept:
                    if abs(k2.value - d.value) > max(1e-3 * abs(d.value), tol) or not k2.param:
                        continue
                    a2, b2 = sorted((k2.p1[j], k2.p2[j]))
                    if abs(a_ - a2) <= tol and abs(b_ - b2) <= tol:
                        continue
                    if any(abs(a_ + b2 - 2 * c) <= 2 * tol and abs(b_ + a2 - 2 * c) <= 2 * tol for c in cs):
                        twin = k2
                        break
            if twin is not None:
                drop[d.id] = twin
            else:
                kept.append(d)
    plan.stats["mirror_dropped"] = len(drop)
    if not drop:
        return
    _substitute(cx, expr, {d.param: drop[d.id].param for d in plan.dims if d.id in drop})
    plan.dims[:] = [d for d in plan.dims if d.id not in drop]


def _merge_equal(cx: _Ctx, geom_views: list, expr: dict, style) -> None:
    """Одинаковые элементы — один размер с количеством. Ширины десяти одинаковых пазов, рёбер, прорезей получали
    каждый свой «0,5» (плита p00446: «0,5» восемь раз и «0,9» девять раз на двух видах). По ГОСТ 2.307 размер
    одинаковых элементов ставят один раз с числом элементов: «8×0,5».

    Одинаковыми считаются промеры одного вида, направления и величины, чьи опорные линии одинаковой длины (стенки
    одинаковых элементов, а не ступени вала по 10 мм), и которые не перекрываются. Нужно не меньше трёх. Размеры
    к центрам не трогаются — это положения, а не размеры элемента. Остальные промеры снимаются, в выражениях эталона
    их параметр заменяется параметром оставленного — величина та же."""
    plan = cx.plan
    sub: dict = {}
    drop: set = set()
    for v in geom_views:
        prim = {p.get("eid"): p for p in v.prims if p.get("eid")}
        span = max(v.bbox[2] - v.bbox[0], v.bbox[3] - v.bbox[1], 1e-9) if len(v.bbox) >= 4 else 1.0
        tol = 1e-3 * span

        def length(ref):
            p = prim.get(ref)
            if p is None or p["type"] != "line":
                return None
            return math.dist(p["p0"], p["p1"])
        groups: dict = {}
        for d in plan.dims:
            if (d.view != v.id or d.kind != "linear" or d.text or d.reference or not d.param or d.levels is None
                    or d.linear_dia or d.count != 1 or d.dir not in ("h", "v") or len(d.measures) != 2
                    or any(m.get("at") not in ("line", "p1", "p2") for m in d.measures)):
                continue
            ls = [length(m["ref"]) for m in d.measures]
            if None in ls or min(ls) < 2 * tol:
                continue
            q = 5 * tol
            key = (d.dir, round(d.value / tol), tuple(sorted(round(x / q) for x in ls)))
            groups.setdefault(key, []).append(d)
        for key, ds in groups.items():
            if len(ds) < 3:
                continue
            j = 0 if key[0] == "h" else 1
            iv = sorted(((min(d.p1[j], d.p2[j]), max(d.p1[j], d.p2[j]), d) for d in ds), key=lambda t: t[0])
            if any(b[0] < a[1] - tol for a, b in zip(iv, iv[1:])):
                continue                                         # вложенные или перекрытые — не ряд элементов
            keep = iv[0][2]
            for _, _, d in iv[1:]:
                sub[d.param] = keep.param
                drop.add(d.id)
            keep.count, keep.boss = len(ds), True               # «8×0,5», а не «8 отв. 0,5»
            keep.origin = (keep.origin + "+merge_equal").lstrip("+")
    plan.stats["merged_equal"] = len(drop)
    if not drop:
        return
    _substitute(cx, expr, sub)
    plan.dims[:] = [d for d in plan.dims if d.id not in drop]


def _substitute(cx: _Ctx, expr: dict, sub: dict) -> None:
    """Параметры снятых повторов заменяются в выражениях эталона параметрами оставленных размеров той же величины."""
    import re
    plan = cx.plan
    if not sub:
        return

    # имя целиком и за один проход: замена d_1 → d_5 без границ слова превращала и d_12 в d_52
    pat = re.compile(r"\b(" + "|".join(re.escape(q) for q in sorted(sub, key=len, reverse=True)) + r")\b")

    def swap(e):
        if not isinstance(e, str):
            return e
        return pat.sub(lambda m: sub[m.group(1)], e)
    for k in list(expr):
        expr[k] = swap(expr[k])
    for k in list(plan.radius_expr):
        plan.radius_expr[k] = swap(plan.radius_expr[k])
    for q in sub:
        plan.params.pop(q, None)


def _uses(e: str, par: str) -> bool:
    return isinstance(e, str) and par in _names(e)


def _names(e: str) -> set:
    import re
    return set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", e or ""))


def _feature_backstop(cx: _Ctx, views, feats) -> None:
    """Окружность, за которой стоит распознанный элемент (отверстие или бобышка), обязана получить ⌀, даже если
    ей не нашлось цилиндра, соосного направлению взгляда: у тора, поверхности вращения и оси, отклонённой от
    нормали вида, проверка _circles_and_arcs не срабатывает и размер теряется совсем.

    Кромки фасок и скруглений сюда не попадают: за ними нет элемента kind='hole'/'boss', и ⌀ им не ставят."""
    plan, tol = cx.plan, cx.tol
    holes = [f for f in feats if f.kind in ("hole", "boss") and f.axis]
    if not holes:
        return
    for v in views:
        groups: dict[int, list] = {}
        for p in v.prims:
            if p.get("style") != "visible" or p["type"] != "circle" or p.get("edge") != "sharp":
                continue
            if p.get("eid") in plan.radius_expr:
                continue
            along = lambda f: abs(abs(sum(a * b for a, b in zip(f.axis, v.z))) - 1.0) < 1e-3
            if not any(abs(f.d - 2 * p["r"]) < 2 * tol and along(f) for f in holes):
                continue
            groups.setdefault(cx.rkey(p["r"]), []).append(p)
        for group in groups.values():
            p = max(group, key=lambda q: (q["c"][1], q["c"][0]))
            d = cx.new_dim(view=v.id, kind="diameter", value=2 * p["r"], p1=list(p["c"]), p2=[p["c"][0] + p["r"], p["c"][1]],
                           count=len(group), callout=True, measures=[{"ref": q["eid"], "at": "circle"} for q in group])
            d.boss = any(f.kind == "boss" and abs(f.d - 2 * p["r"]) < 2 * tol for f in holes) and                 not any(f.kind == "hole" and abs(f.d - 2 * p["r"]) < 2 * tol for f in holes)
            d.param = cx.new_param(d.value, d.id)
            if d.count > 1:
                plan.params[f"n_{d.id}"] = {"value": d.count, "kind": "count", "src": d.id}
            for q in group:
                plan.radius_expr[q["eid"]] = f"{d.param}/2"
            plan.stats["backstop"] = plan.stats.get("backstop", 0) + 1
    _fillet_backstop(cx, views, feats)


def _fillet_backstop(cx: _Ctx, views, feats) -> None:
    """Дуга гладкой кромки — очерк скругления, а не ребро детали: R ей не ставят, но радиус у неё есть, и на листе
    он читается, если то же скругление где-то образмерено или ушло в «неуказанные радиусы». Распознанные
    скругления дают список радиусов детали, поэтому такой дуге назначается параметр уже существующего R того же
    размера, а если его нет — общий параметр примечания. Новых выносок на лист при этом не добавляется."""
    plan, tol = cx.plan, cx.tol
    radii = sorted({f.r for f in feats if f.kind == "fillet" and f.r > 0})
    if not radii:
        return
    by_rk: dict[int, str] = {}
    for (_vid, rk), par in cx.radius_param.items():
        by_rk.setdefault(rk, par)
    note: dict[int, str] = {}
    for v in views:
        for p in v.prims:
            if p.get("style") != "visible" or p["type"] not in ("arc", "circle") or p.get("eid") in plan.radius_expr:
                continue
            r = p["r"]
            if not any(abs(r - q) < max(2 * tol, 0.02 * max(r, 1e-9)) for q in radii):
                continue                                         # за дугой нет распознанного скругления: не трогаем
            rk = cx.rkey(r)
            par = by_rk.get(rk)
            if par is None:
                par = note.get(rk)
            if par is None:
                par = note[rk] = cx.new_param(r, "notes", kind="note")
                plan.params[par]["how"] = "скругление из примечания «неуказанные радиусы»"
            plan.radius_expr[p["eid"]] = par
            plan.stats["fillet_backstop"] = plan.stats.get("fillet_backstop", 0) + 1


# ==================================================================== допуски и посадки

def _tolerances(dims: list, style, rng, cyls, feats=()) -> None:
    """Посадка ставится не наугад, а на распознанную функциональную поверхность (geom/features.assign_roles):
    расточка под посадку получает H7, вал под сопряжение — h6/g6/k6, проходное отверстие не получает ничего.
    Остальные допуски — привычка автора, как и раньше."""
    p_tol, p_fit = style.extra.get("p_tol", 0.2), style.extra.get("p_fit", 0.3)
    holes = {round(2 * c.radius, 2) for c in cyls if c.internal and c.full}
    fits = {round(f.d, 2): f.fit for f in feats if getattr(f, "role", "") == "fit" and f.fit}
    clear = {round(f.d, 2) for f in feats if getattr(f, "role", "") == "clearance"}
    named = set()
    for d in dims:
        if d.kind != "diameter" or style.units != "mm":
            continue
        code = fits.get(round(d.value, 2))
        if code and round(d.value, 2) not in named:
            d.tol = {"type": "fit", "code": code}
            named.add(round(d.value, 2))
    for d in dims:
        if d.tol is not None or round(d.value, 2) in clear or d.text:
            continue                                              # проходному отверстию и шагу ряда допуск не ставят
        if d.kind == "diameter" and style.units == "mm" and d.value >= 3.0 and not fits and rng.random() < p_fit:
            d.tol = {"type": "fit", "code": rng.choice(FITS_HOLE if round(d.value, 2) in holes else FITS_SHAFT)}
        elif d.kind in ("linear", "diameter") and rng.random() < p_tol:
            step = rng.choice([0.01, 0.02, 0.05, 0.1, 0.1, 0.2, 0.5])
            step = min(step, max(0.01, round(0.05 * d.value, 2)))   # поле допуска соразмерно размеру: не «6,3 +1/−0,5»
            # и не точнее разумного квалитета: ±0,01 на 400 мм — IT3, такого на обычной детали не бывает (~IT8 снизу)
            step = max(step, round(0.0008 * d.value + 0.01, 2))
            form = rng.random()                                   # замер: ± 0,35; отклонения 0,40; предельные размеры парой 0,25
            if form < 0.35:
                d.tol = {"type": "sym", "v": step}
            else:
                up, lo = rng.choice([(step, 0.0), (0.0, -step), (2 * step, step), (step, -2 * step)])
                d.tol = {"type": "limits" if form < 0.75 or d.count > 1 else "limit_pair", "up": up, "lo": lo}


# ==================================================================== привязки

def _pick(anchors: list) -> dict:
    """Лучшая привязка уровня на виде: видимая лучше штриховой, длинная линия лучше центра, центр лучше точки."""
    rank = {"line": 0, "center": 1, "circle": 2, "arc": 2}
    return min(anchors, key=lambda a: (a.get("hidden", False), rank.get(a["at"], 3), -a.get("len", 0.0)))


def _extreme_anchor(prims, k, val, tol):
    """Привязка к краю габарита, когда на нём нет прямой: касательная точка дуги / окружности либо вершина."""
    for p in prims:
        if p.get("style") == "visible" and p["type"] == "line" and abs(p["p0"][k] - val) < tol and abs(p["p1"][k] - val) < tol:
            return None                                          # прямая на краю есть, она уже дала уровень
    for p in prims:
        if p.get("style") != "visible" or p["type"] not in ("circle", "arc"):
            continue
        for s in (-1.0, 1.0):
            if abs(p["c"][k] + s * p["r"] - val) < tol:
                pt = list(p["c"])
                pt[k] = val
                if p["type"] == "arc":                           # касательная точка должна лежать на самой дуге
                    a = math.degrees(math.atan2(pt[1] - p["c"][1], pt[0] - p["c"][0])) % 360.0
                    if (a - p["a0"]) % 360.0 > (p["a1"] - p["a0"]) % 360.0 + 0.5:
                        continue
                return {"eid": p["eid"], "at": p["type"], "pts": [pt]}
    for p in prims:
        if p.get("style") == "visible" and p["type"] == "line":
            for name, q in (("p1", p["p0"]), ("p2", p["p1"])):
                if abs(q[k] - val) < tol:
                    return {"eid": p["eid"], "at": name, "pts": [list(q)]}
    # Край габарита на сплайне (пружина, литая или штампованная деталь с кривыми очерками): без привязки к ломаной
    # край не становился уровнем, и габаритных размеров у такого вида не было вовсе.
    for p in prims:
        if p.get("style") == "visible" and p["type"] == "polyline":
            q = min(p["pts"], key=lambda q: abs(q[k] - val))
            if abs(q[k] - val) < tol:
                return {"eid": p["eid"], "at": "extreme", "pts": [list(q)]}
    return None


def _is_dia(cyls, axis, la, lb, tol, rot_c=None):
    """Пара уровней, симметричная относительно оси цилиндра того же радиуса, — это диаметр. Цилиндр должен быть полным
    либо соосным оси тела вращения (поверхность вершин зубьев состоит из кусков). Возвращает цилиндр."""
    r, mid = 0.5 * abs(lb["w"] - la["w"]), 0.5 * (lb["w"] + la["w"])
    coaxial = lambda c: rot_c is not None and abs(c.axis[0]) > 0.999 and abs(c.point[1] - rot_c[0]) < 2 * tol and abs(c.point[2] - rot_c[1]) < 2 * tol
    # Цилиндр, от которого осталось больше половины (прорезь, лыска), даёт обе образующие — это тоже ⌀. Охват —
    # настоящий, по окружности: полукруглый конец (180°) — это R и ширина, а не «⌀36h6» (коуш p04460, где две
    # полосы дуги R18 по 180° в сумме давали «полный» цилиндр).
    cover = lambda c: getattr(c, "angle_cover", 0.0) or c.angle_span
    hit = next((c for c in cyls if (cover(c) >= 5.5 or coaxial(c) or cover(c) >= math.pi + 0.1) and not c.conical
                and abs(c.axis[axis]) < 0.05 and abs(c.radius - r) < 2 * tol and abs(c.point[axis] - mid) < 2 * tol), None)
    if hit is None and rot_c is not None and axis in (1, 2) and abs(mid - rot_c[axis - 1]) < 2 * tol and r > tol:
        # В теле вращения пара, симметричная относительно его оси на соосном конусе (обод колеса p02186: 312,8,
        # 247,1), — тоже диаметр. Только соосная поверхность вращения: ширина паза или размер под ключ, тоже
        # симметричные оси, знак ⌀ не получают.
        hit = next((c for c in cyls if c.conical and coaxial(c) and c.r_min - 2 * tol <= r <= c.r_max + 2 * tol), None)
    return hit


def _is_radius(cyls, axis, la, lb, tol, rot_c=None):
    """Пара «ось цилиндра — его образующая»: на листе это радиус там, где должен стоять ⌀.

    От _is_dia отличается тем, что вторая образующая может вовсе не быть уровнем — скрыта, срезана разрезом
    или слилась с соседней гранью. Поэтому пара уровней такую ошибку не выдаёт, а цилиндр выдаёт."""
    r = abs(lb["w"] - la["w"])
    if r < tol:
        return None
    for c in cyls:
        if c.conical or abs(c.axis[axis]) >= 0.05 or abs(c.radius - r) >= 2 * tol:
            continue
        if abs(c.point[axis] - la["w"]) < 2 * tol or abs(c.point[axis] - lb["w"]) < 2 * tol:
            return c
    return None


def _mirrored(ws, la, lb, tol) -> bool:
    """Есть ли по другую сторону от одного из уровней двойник второго. ws — отсортированные координаты.

    Уровни для остова отбираются с фильтрами — мелкие вершины и часть штриховых отсеиваются, иначе лист
    зарастёт. Но отсеянный уровень с чертежа никуда не делся: он там нарисован, и размер до его двойника
    читается человеком как половина. Поэтому симметрия проверяется по полному набору уровней оси."""
    for target in (2.0 * lb["w"] - la["w"], 2.0 * la["w"] - lb["w"]):
        i = bisect.bisect_left(ws, target - tol)               # ws отсортирован: поиск двоичный, а не перебором
        if i < len(ws) and ws[i] <= target + tol:
            return True
    return False


def _half_pair(lv, la, lb, tol) -> bool:
    """Один из уровней — середина между вторым и каким-то третьим: размер читается как половина."""
    for m in lv:
        if m is la or m is lb:
            continue
        if abs(m["w"] - (2.0 * lb["w"] - la["w"])) <= tol or abs(m["w"] - (2.0 * la["w"] - lb["w"])) <= tol:
            return True
    return False


METRIC = {3: "0,5", 4: "0,7", 5: "0,8", 6: "1", 8: "1,25", 10: "1,5", 12: "1,75", 16: "2", 20: "2,5", 24: "3", 30: "3,5"}


def _external_thread(cx: "_Ctx", d: "Dim", cyl, view, box, style, rng) -> None:
    """Концевая наружная ступень с диаметром из метрического ряда иногда обозначается как резьба: M10 вместо ⌀10,
    тонкие линии по внутреннему диаметру. В теле резьба условная — как и в большинстве CAD-моделей."""
    nominal = round(2 * cyl.radius)
    if cyl.internal or cyl.conical or style.units != "mm" or abs(2 * cyl.radius - nominal) > 0.02 or nominal not in METRIC:
        return
    ax = max(range(3), key=lambda i: abs(cyl.axis[i]))
    at_end = abs(cyl.v_min - box[ax]) < 0.02 * (box[3 + ax] - box[ax]) or abs(cyl.v_max - box[3 + ax]) < 0.02 * (box[3 + ax] - box[ax])
    length = box[3 + ax] - box[ax]
    body_r = 0.5 * max(box[3 + i] - box[i] for i in range(3) if i != ax)
    if not at_end or (cyl.v_max - cyl.v_min) < 1.5 * cyl.radius or (cyl.v_max - cyl.v_min) > 0.6 * length \
            or cyl.radius > 0.7 * body_r or rng.random() > style.extra.get("p_ext_thread", 0.3):
        return                                                   # резьба — на хвостовике вала, а не на наружном диаметре детали
    name = f"M{nominal}"
    d.kind, d.text = "thread", rng.choice([name, name, f"{name}×{METRIC[nominal]}", f"{name}-6g"]).replace(",", style.decimal)
    # тонкие линии по впадинам — на всех видах (_thread_marks); внутренний диаметр — d − 1,0825·P (ГОСТ 24705)
    pitch = float(METRIC[nominal].replace(",", "."))
    cx.plan.threads.append({"axis": cyl.axis, "point": cyl.point, "v": (cyl.v_min, cyl.v_max),
                            "crest": cyl.radius, "root": 0.5 * (2 * cyl.radius - 1.0825 * pitch), "internal": False})
