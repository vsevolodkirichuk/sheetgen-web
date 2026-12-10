# -*- coding: utf-8 -*-
"""
Лист — это то, что видно на бумаге, а не рёбра B-rep. Проекция и склейка рёбер работают в миллиметрах детали и не знают
масштаба, поэтому на готовом листе остаются расхождения «эталон ≠ чертёж» (разбор эталона стадии 1, Лука, 07.10.2026):
  * двойники и дубли — два ребра модели ближе толщины линии (отверстие и фаска 0,05 мм, осевая под видимой
    кромкой, две осевые соосных отверстий): на бумаге один штрих, в эталоне два примитива;
  * ложные стыки — одна линия чертежа двумя кусками одного слоя, хотя в точке стыка больше ничего не кончается
    (граница половины вида и половины разреза, зазор, закрытый сваркой концов);
  * крошки — ребро короче пикселя растра.
Здесь это сводится на уровне листа, до разрывов под надписями и до нумерации примитивов. Пороги — в пикселях
растра этого листа: двойник ближе max(1 px, w/2), где w — толщина пера, стык — в пределах 0,5 px, крошка короче 1 px.

Примитив, вобравший чужие, несёт их список в "owners" (первый — свой owner). Сущность графа стадии 2, у которой
своего примитива не осталось, ссылается на вобравший; её роль — по слою, в котором она была нарисована
("absorbed": {owner: слой}). Стыки на концах, к которым привязан размер, не склеиваются: оценка стадии 2 берёт
координату привязки из примитивов сущности.
"""
from __future__ import annotations

import math

GEOM = ("visible", "hidden", "thin", "center")
RANK = {"visible": 0, "hidden": 1, "thin": 2, "center": 3}      # при наложении остаётся более важная линия
POINT_AT = ("p1", "p2", "end", "vertex", "extreme")


def tidy(prims: list[dict], style, pinned: set | None = None, measured: set | None = None) -> dict:
    """Свести примитивы листа к тому, что видно на растре. prims меняется на месте. pinned — owner'ы, к концам которых
    привязаны размеры (их стыки не склеиваются); measured — все owner'ы с привязками размеров: их геометрия при
    слиянии двойников не сдвигается больше чем на пиксель. Возвращает счётчики для meta."""
    px = 25.4 / style.dpi                                        # мм листа в одном пикселе растра
    width = {"visible": style.w_thick, "hidden": style.w_thin, "thin": style.w_thin, "center": style.w_thin}
    pinned = pinned or set()
    measured = (measured or set()) | pinned
    stats = {"line_twins": 0, "arc_twins": 0, "joins": 0, "arc_joins": 0, "crumbs": 0}
    views: dict = {}
    for i, p in enumerate(prims):
        if p.get("view") and p.get("layer") in GEOM and p["type"] in ("line", "arc", "circle", "polyline") and not p.get("gaps"):
            views.setdefault(p["view"], []).append(i)
    drop: set[int] = set()
    add: list[dict] = []
    for vid, idx in views.items():
        group = [prims[i] for i in idx]
        guard = _Guard(px, pinned, measured)
        new_lines, gone = _line_twins(group, px, width, stats, guard)
        new_arcs, gone_a = _arc_twins(group, px, width, stats, guard)
        keep = [p for p in group if id(p) not in gone and id(p) not in gone_a]
        keep = keep + new_lines + new_arcs
        keep = _joins(keep, px, pinned, stats)
        keep = _crumbs(keep, px, measured, stats)
        drop.update(idx)
        add.append((idx[0], keep))
    if not drop:
        return stats
    # порядок примитивов сохраняется: вид остаётся на месте своего первого примитива
    out, first = [], {i0: keep for i0, keep in add}
    for i, p in enumerate(prims):
        if i in first:
            out.extend(first[i])
        if i not in drop:
            out.append(p)
    prims[:] = out
    return stats


# ------------------------------------------------------------------ общее

def _owners(p) -> list:
    return list(p.get("owners") or [p.get("owner")])


def _absorb(dst: dict, src: dict, layer: str | None = None) -> None:
    """dst вбирает owner'ы src. Если слой другой — запоминается, как сущность была нарисована."""
    own = _owners(dst)
    for o in _owners(src):
        if o not in own:
            own.append(o)
            lay = (src.get("absorbed") or {}).get(o, layer or src.get("layer"))
            if lay != dst.get("layer"):
                dst.setdefault("absorbed", {})[o] = lay
    for o, lay in (src.get("absorbed") or {}).items():
        if o not in own:
            own.append(o)
        if lay != dst.get("layer"):
            dst.setdefault("absorbed", {})[o] = lay
    if len(own) > 1:
        dst["owners"] = own


def _union(ivs: list, gap: float) -> list:
    ivs = sorted(ivs)
    out = []
    for s, e in ivs:
        if out and s <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def _minus(ivs: list, cover: list) -> list:
    for c0, c1 in cover:
        nxt = []
        for s, e in ivs:
            if c1 <= s or c0 >= e:
                nxt.append([s, e])
                continue
            if c0 > s:
                nxt.append([s, c0])
            if c1 < e:
                nxt.append([c1, e])
        ivs = nxt
    return ivs


def _overlap(a, b) -> float:
    return min(a[1], b[1]) - max(a[0], b[0])


class _Grid:
    def __init__(self, cell: float):
        self.cell, self.cells = cell, {}

    def key(self, q):
        return int(math.floor(q[0] / self.cell)), int(math.floor(q[1] / self.cell))

    def add(self, n: int, pts) -> None:
        seen = set()
        for q in pts:
            gx, gy = self.key(q)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    k = (gx + dx, gy + dy)
                    if k not in seen:
                        seen.add(k)
                        self.cells.setdefault(k, []).append(n)

    def near(self, q) -> list:
        return self.cells.get(self.key(q), [])


def _find(parent, a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a


class _Guard:
    """Привязки размеров. Оценка стадии 2 и аудит берут координату привязки из примитивов сущности, поэтому сущность с
    привязкой может войти в двойника, только если её геометрия остаётся на месте: она важнее соседа или целиком его
    накрывает, либо сдвиг не больше пикселя и её концы ни к чему не привязаны."""

    def __init__(self, px, pinned, measured):
        self.px, self.pinned, self.measured = px, pinned, measured

    def ok(self, a, b, off: float, contains) -> bool:
        """a, b — примитивы; off — их расхождение; contains(x, y) — ход y лежит внутри хода x."""
        meas = lambda x: any(o in self.measured for o in _owners(x))
        pin = lambda x: any(o in self.pinned for o in _owners(x))
        keeps = lambda x, y: RANK[x["layer"]] < RANK[y["layer"]] or (RANK[x["layer"]] == RANK[y["layer"]] and contains(x, y))
        if off <= self.px:
            # сдвиг в пределах пикселя: координата линии цела, нужны только концы у привязанных к ним
            return all(keeps(x, y) for x, y in ((a, b), (b, a)) if pin(x))
        if meas(a) and meas(b):
            return False                                         # одна из двух сдвинется на сам зазор двойника
        return all(keeps(x, y) for x, y in ((a, b), (b, a)) if meas(x))

    def meas(self, x) -> bool:
        return any(o in self.measured for o in _owners(x))

    def first(self, x) -> tuple:
        return (any(o in self.measured for o in _owners(x)),)


# ------------------------------------------------------------------ отрезки

def _frame(p):
    (x1, y1), (x2, y2) = p["p1"], p["p2"]
    L = math.hypot(x2 - x1, y2 - y1)
    if L < 1e-12:
        return None
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    if ux < -1e-12 or (abs(ux) <= 1e-12 and uy < 0):
        ux, uy = -ux, -uy
    return ux, uy, L


def _line_rel(a, b, fa, fb, px):
    """Расхождение двух почти параллельных отрезков и «ход y внутри хода x» — для защиты привязок."""
    a_, b_, la = (a, b, fa) if fa[2] >= fb[2] else (b, a, fb)
    off = max(abs((w[0] - a_["p1"][0]) * la[1] - (w[1] - a_["p1"][1]) * la[0]) for w in (b_["p1"], b_["p2"]))
    t = lambda w: (w[0] - a_["p1"][0]) * la[0] + (w[1] - a_["p1"][1]) * la[1]
    iv = {id(a): sorted((t(a["p1"]), t(a["p2"]))), id(b): sorted((t(b["p1"]), t(b["p2"])))}
    inside = lambda x, y: iv[id(x)][0] <= iv[id(y)][0] + 0.5 * px and iv[id(y)][1] <= iv[id(x)][1] + 0.5 * px
    return off, inside


def _line_twins(group: list, px: float, width: dict, stats: dict, guard: _Guard):
    """Параллельные отрезки ближе max(1 px, w/2) с перекрытием: на перекрытии остаётся важнейший слой."""
    lines = [p for p in group if p["type"] == "line" and _frame(p) is not None]
    if len(lines) < 2:
        return [], set()
    fr = [_frame(p) for p in lines]
    grid = _Grid(max(4.0 * px, 0.5))
    for n, p in enumerate(lines):
        L = fr[n][2]
        k = max(1, int(L / grid.cell))
        grid.add(n, [[p["p1"][0] + (p["p2"][0] - p["p1"][0]) * i / k, p["p1"][1] + (p["p2"][1] - p["p1"][1]) * i / k]
                     for i in range(k + 1)])
    parent = list(range(len(lines)))
    comp = {n: [n] for n in range(len(lines))}
    linked = False
    for n, p in enumerate(lines):
        ux, uy, L = fr[n]
        cand = set()
        for q in (p["p1"], p["p2"], [(p["p1"][0] + p["p2"][0]) / 2, (p["p1"][1] + p["p2"][1]) / 2]):
            cand.update(grid.near(q))
        for m in cand:
            if m <= n:
                continue
            q = lines[m]
            vx, vy, L2 = fr[m]
            thr = max(px, 0.5 * max(width[p["layer"]], width[q["layer"]]))
            # обе точки короткого — у прямой длинного
            a, b, la = (p, q, (ux, uy)) if L >= L2 else (q, p, (vx, vy))
            off = max(abs((w[0] - a["p1"][0]) * la[1] - (w[1] - a["p1"][1]) * la[0]) for w in (b["p1"], b["p2"]))
            if off > thr:
                continue
            t = lambda w: (w[0] - a["p1"][0]) * la[0] + (w[1] - a["p1"][1]) * la[1]
            ia, ib = sorted((t(a["p1"]), t(a["p2"]))), sorted((t(b["p1"]), t(b["p2"])))
            if _overlap(ia, ib) <= px:
                continue
            rn, rm = _find(parent, n), _find(parent, m)
            if rn == rm:
                continue
            # защита привязок — для всех пар двух сливаемых групп, а не только для этой: иначе две образующие с
            # размером сходятся в одну через третью линию без размера
            if not all(guard.ok(lines[x], lines[y], *_line_rel(lines[x], lines[y], fr[x], fr[y], px))
                       for x in comp[rn] for y in comp[rm] if guard.meas(lines[x]) or guard.meas(lines[y])):
                continue
            parent[rm] = rn
            comp[rn] += comp.pop(rm)
            linked = True
    if not linked:
        return [], set()
    groups: dict = {}
    for n in range(len(lines)):
        groups.setdefault(_find(parent, n), []).append(n)
    new, gone = [], set()
    for members in groups.values():
        if len(members) < 2:
            continue
        ref = min(members, key=lambda n: (RANK[lines[n]["layer"]], -fr[n][2]))
        ux, uy, _ = fr[ref]
        o = lines[ref]["p1"]
        t = lambda w: (w[0] - o[0]) * ux + (w[1] - o[1]) * uy
        iv = {n: sorted((t(lines[n]["p1"]), t(lines[n]["p2"]))) for n in members}
        covered: list = []
        pieces_all = []
        for rank in sorted({RANK[lines[n]["layer"]] for n in members}):
            mem = [n for n in members if RANK[lines[n]["layer"]] == rank]
            own_iv = _union([iv[n] for n in mem], 0.5 * px)
            left = [s for s in _minus(own_iv, covered) if s[1] - s[0] > px]
            base = lines[max(mem, key=lambda n: (guard.first(lines[n]), fr[n][2]))]
            # кусок кладётся на прямую своего самого длинного представителя (с привязкой размера — в первую очередь)
            b0 = base["p1"]
            tb = t(b0)
            for s, e in left:
                q = {k: v for k, v in base.items() if k not in ("owners", "absorbed", "p1", "p2")}
                q["p1"] = [b0[0] + (s - tb) * ux, b0[1] + (s - tb) * uy]
                q["p2"] = [b0[0] + (e - tb) * ux, b0[1] + (e - tb) * uy]
                q["owner"] = None
                hits = [n for n in mem if _overlap(iv[n], [s, e]) > 0.5 * px]
                hits.sort(key=lambda n: (lines[n] is not base, -fr[n][2]))
                for n in hits:
                    if q["owner"] is None:
                        q["owner"] = lines[n].get("owner")
                        if lines[n].get("owners") or lines[n].get("absorbed"):
                            _absorb(q, lines[n])
                    else:
                        _absorb(q, lines[n])
                if q["owner"] is None:
                    q["owner"] = base.get("owner")
                pieces_all.append((q, [s, e], rank))
            covered = _union(covered + own_iv, 0.5 * px)
        # сущность, от которой не осталось ни куска, — к куску, который её накрыл
        kept = {o for q, _, _ in pieces_all for o in _owners(q)}
        for n in members:
            if any(o not in kept for o in _owners(lines[n])):
                best = max(pieces_all, key=lambda it: (_overlap(it[1], iv[n]), -it[2]), default=None)
                if best is not None:
                    _absorb(best[0], lines[n])
                    kept.update(_owners(lines[n]))
        new += [q for q, _, _ in pieces_all]
        gone.update(id(lines[n]) for n in members)
        stats["line_twins"] += len(members) - 1
    return new, gone


# ------------------------------------------------------------------ дуги и окружности

def _span(p) -> list:
    if p["type"] == "circle":
        return [0.0, 360.0]
    a0 = p["a0"] % 360.0
    sw = (p["a1"] - p["a0"]) % 360.0
    return [a0, a0 + (sw if sw > 1e-9 else 360.0)]


def _ang_ivs(s) -> list:
    """Интервал в градусах → куски в [0, 360)."""
    a, b = s
    if b - a >= 360.0 - 1e-9:
        return [[0.0, 360.0]]
    a %= 360.0
    b = a + (s[1] - s[0])
    return [[a, b]] if b <= 360.0 else [[a, 360.0], [0.0, b - 360.0]]


def _ang_overlap(s1, s2) -> float:
    return sum(max(0.0, _overlap(x, y)) for x in _ang_ivs(s1) for y in _ang_ivs(s2))


def _arc_rel(a, b, px):
    r = max(a["r"], b["r"], 1e-9)
    inside = lambda x, y: _ang_overlap(_span(x), _span(y)) >= (_span(y)[1] - _span(y)[0]) - math.degrees(0.5 * px / r)
    return math.dist(a["c"], b["c"]) + abs(a["r"] - b["r"]), inside


def _arc_twins(group: list, px: float, width: dict, stats: dict, guard: _Guard):
    arcs = [p for p in group if p["type"] in ("arc", "circle") and p["r"] > 1e-9]
    if len(arcs) < 2:
        return [], set()
    grid = _Grid(max(2.0 * px, 0.2))
    for n, p in enumerate(arcs):
        grid.add(n, [p["c"]])
    parent = list(range(len(arcs)))
    comp = {n: [n] for n in range(len(arcs))}
    linked = False
    for n, p in enumerate(arcs):
        for m in grid.near(p["c"]):
            if m <= n:
                continue
            q = arcs[m]
            thr = max(px, 0.5 * max(width[p["layer"]], width[q["layer"]]))
            if math.dist(p["c"], q["c"]) > thr or abs(p["r"] - q["r"]) > thr:
                continue
            # дуги близки по всей длине: смещение центра и разница радиусов вместе не больше порога
            if math.dist(p["c"], q["c"]) + abs(p["r"] - q["r"]) > thr:
                continue
            r = max(p["r"], q["r"])
            if math.radians(_ang_overlap(_span(p), _span(q))) * r <= px:
                continue
            rn, rm = _find(parent, n), _find(parent, m)
            if rn == rm:
                continue
            if not all(guard.ok(arcs[x], arcs[y], *_arc_rel(arcs[x], arcs[y], px))
                       for x in comp[rn] for y in comp[rm] if guard.meas(arcs[x]) or guard.meas(arcs[y])):
                continue
            parent[rm] = rn
            comp[rn] += comp.pop(rm)
            linked = True
    if not linked:
        return [], set()
    groups: dict = {}
    for n in range(len(arcs)):
        groups.setdefault(_find(parent, n), []).append(n)
    new, gone = [], set()
    for members in groups.values():
        if len(members) < 2:
            continue
        span = {n: _span(arcs[n]) for n in members}
        sweep = lambda n: span[n][1] - span[n][0]
        covered: list = []
        pieces_all = []
        for rank in sorted({RANK[arcs[n]["layer"]] for n in members}):
            mem = [n for n in members if RANK[arcs[n]["layer"]] == rank]
            base = arcs[max(mem, key=lambda n: (guard.first(arcs[n]), sweep(n) * arcs[n]["r"]))]
            own_iv = _union([iv for n in mem for iv in _ang_ivs(span[n])], math.degrees(0.5 * px / base["r"]))
            left = [s for s in _minus(own_iv, covered) if math.radians(s[1] - s[0]) * base["r"] > px]
            left = _wrap_join(left)
            for s, e in left:
                q = {k: v for k, v in base.items() if k not in ("owners", "absorbed", "a0", "a1", "type")}
                if e - s >= 359.9:
                    q["type"] = "circle"
                else:
                    q.update(type="arc", a0=s % 360.0, a1=e % 360.0)
                q["owner"] = None
                hits = [n for n in mem if _ang_overlap(span[n], [s, e]) * math.pi / 180.0 * base["r"] > 0.5 * px]
                hits.sort(key=lambda n: (arcs[n] is not base, -sweep(n) * arcs[n]["r"]))
                for n in hits:
                    if q["owner"] is None:
                        q["owner"] = arcs[n].get("owner")
                        if arcs[n].get("owners") or arcs[n].get("absorbed"):
                            _absorb(q, arcs[n])
                    else:
                        _absorb(q, arcs[n])
                if q["owner"] is None:
                    q["owner"] = base.get("owner")
                pieces_all.append((q, [s, e], rank))
            covered = _union(covered + own_iv, 0.0)
        kept = {o for q, _, _ in pieces_all for o in _owners(q)}
        for n in members:
            if any(o not in kept for o in _owners(arcs[n])):
                best = max(pieces_all, key=lambda it: (_ang_overlap(it[1], span[n]), -it[2]), default=None)
                if best is not None:
                    _absorb(best[0], arcs[n])
                    kept.update(_owners(arcs[n]))
        new += [q for q, _, _ in pieces_all]
        gone.update(id(arcs[n]) for n in members)
        stats["arc_twins"] += len(members) - 1
    return new, gone


def _wrap_join(ivs: list) -> list:
    ivs = sorted(ivs)
    if len(ivs) >= 2 and ivs[0][0] <= 1e-6 and ivs[-1][1] >= 360.0 - 1e-6:
        first, last = ivs[0], ivs[-1]
        ivs = ivs[1:-1] + [[last[0], first[1] + 360.0]]
    return ivs


# ------------------------------------------------------------------ голые стыки

def _ends(p) -> list:
    t = p["type"]
    if t == "line":
        return [p["p1"], p["p2"]]
    if t == "arc":
        return [_arc_pt(p, p["a0"]), _arc_pt(p, p["a1"])]
    if t == "polyline":
        return [p["pts"][0], p["pts"][-1]]
    return []


def _arc_pt(p, a):
    return [p["c"][0] + p["r"] * math.cos(math.radians(a)), p["c"][1] + p["r"] * math.sin(math.radians(a))]


def _joins(prims: list, px: float, pinned: set, stats: dict) -> list:
    """Два куска одной прямой или окружности, одного слоя, стыкуются концами, и в точке стыка больше ничего не
    кончается — на листе это одна линия. Склеиваются, пока есть что склеивать."""
    eps = 0.5 * px
    changed = True
    while changed:
        changed = False
        grid = _Grid(max(4.0 * px, 0.2))
        for n, p in enumerate(prims):
            grid.add(n, _ends(p))

        def ends_at(q, skip):
            return [m for m in grid.near(q) if m not in skip and any(math.dist(e, q) <= 2 * eps for e in _ends(prims[m]))]
        dead = set()
        for n, p in enumerate(prims):
            if n in dead or p["type"] not in ("line", "arc") or any(o in pinned for o in _owners(p)):
                continue
            for k, e in enumerate(_ends(p)):
                cand = [m for m in ends_at(e, {n} | dead)]
                if len(cand) != 1:
                    continue                                      # в точке кончается ещё что-то (или ничего)
                m = cand[0]
                q = prims[m]
                if q["type"] != p["type"] or q.get("layer") != p.get("layer") or any(o in pinned for o in _owners(q)):
                    continue
                merged = _join_two(p, q, e, eps)
                if merged is None:
                    continue
                prims[n] = merged
                grid.add(n, _ends(merged))                       # дальний конец соседа теперь у n: проверка «голого» стыка
                dead.add(m)
                stats["joins" if p["type"] == "line" else "arc_joins"] += 1
                changed = True
                break
        if dead:
            prims = [p for i, p in enumerate(prims) if i not in dead]
    return prims


def _join_two(p, q, e, eps):
    if p["type"] == "line":
        fp, fq = _frame(p), _frame(q)
        if fp is None or fq is None:
            return None
        far_p = p["p2"] if math.dist(p["p1"], e) <= 2 * eps else p["p1"]
        far_q = q["p2"] if math.dist(q["p1"], e) <= 2 * eps else q["p1"]
        L = math.dist(far_p, far_q)
        if L < 1e-12:
            return None
        ux, uy = (far_q[0] - far_p[0]) / L, (far_q[1] - far_p[1]) / L
        # стык лежит на прямой «дальний конец — дальний конец», и куски не налезают друг на друга
        if abs((e[0] - far_p[0]) * uy - (e[1] - far_p[1]) * ux) > eps:
            return None
        if abs(math.dist(far_p, e) + math.dist(e, far_q) - L) > 2 * eps:
            return None
        r = {k: v for k, v in p.items() if k not in ("p1", "p2")}
        r["p1"], r["p2"] = list(far_p), list(far_q)
        _absorb(r, q)
        return r
    if math.dist(p["c"], q["c"]) > eps or abs(p["r"] - q["r"]) > eps:
        return None
    ap = _arc_pt(p, p["a1"])
    if math.dist(ap, e) <= 2 * eps and math.dist(_arc_pt(q, q["a0"]), e) <= 2 * eps:
        a0, a1 = p["a0"], p["a0"] + ((p["a1"] - p["a0"]) % 360.0) + ((q["a1"] - q["a0"]) % 360.0)
    elif math.dist(_arc_pt(p, p["a0"]), e) <= 2 * eps and math.dist(_arc_pt(q, q["a1"]), e) <= 2 * eps:
        a0, a1 = q["a0"], q["a0"] + ((q["a1"] - q["a0"]) % 360.0) + ((p["a1"] - p["a0"]) % 360.0)
    else:
        return None                                              # куски идут навстречу — это не продолжение
    r = {k: v for k, v in p.items() if k not in ("a0", "a1", "type")}
    if a1 - a0 >= 359.9:
        r["type"] = "circle"
    else:
        r.update(type="arc", a0=a0 % 360.0, a1=a1 % 360.0)
    _absorb(r, q)
    return r


# ------------------------------------------------------------------ крошки

def _plen(p) -> float:
    t = p["type"]
    if t == "line":
        return math.dist(p["p1"], p["p2"])
    if t == "arc":
        return math.radians((p["a1"] - p["a0"]) % 360.0) * p["r"]
    if t == "polyline":
        return sum(math.dist(a, b) for a, b in zip(p["pts"], p["pts"][1:]))
    return 2 * math.pi * p["r"]


def _crumbs(prims: list, px: float, measured: set, stats: dict) -> list:
    """Ребро короче пикселя растра на листе не видно. Убирается; концы соседей сводятся в его середину, его сущность
    переходит к соседу. Крошка с привязкой размера остаётся: координату привязки берут из её примитива."""
    out = list(prims)
    crumbs = [p for p in out if p["type"] in ("line", "arc", "polyline") and _plen(p) < px
              and not any(o in measured for o in _owners(p))]
    if not crumbs:
        return out
    gone = set()
    for c in crumbs:
        ends = _ends(c)
        mid = [(ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2]
        touch = []
        for q in out:
            if q is c or id(q) in gone or q["type"] not in ("line", "arc", "polyline"):
                continue
            if any(o in measured for o in _owners(q)):
                continue                                         # концы примитива с привязкой размера не двигаются
            for k, e in enumerate(_ends(q)):
                if min(math.dist(e, w) for w in ends) <= px:
                    touch.append((q, k))
        for q, k in touch:
            _move_end(q, k, mid)
        if touch:
            host = max((q for q, _ in touch), key=_plen)
            _absorb(host, c)
        gone.add(id(c))
        stats["crumbs"] += 1
    return [p for p in out if id(p) not in gone]


def _move_end(p, k, t) -> None:
    if p["type"] == "line":
        p["p2" if k else "p1"] = list(t)
    elif p["type"] == "polyline":
        pts = [list(w) for w in p["pts"]]
        pts[-1 if k else 0] = list(t)
        p["pts"] = pts
    elif p["type"] == "arc":
        p["a1" if k else "a0"] = math.degrees(math.atan2(t[1] - p["c"][1], t[0] - p["c"][0])) % 360.0
