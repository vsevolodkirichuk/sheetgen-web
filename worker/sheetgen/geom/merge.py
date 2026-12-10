# -*- coding: utf-8 -*-
"""
Чистка проекции: HLR режет одну физическую линию на куски и дублирует совпадающие рёбра.
  * коллинеарные куски отрезков склеиваются в один отрезок (штрих-пунктир не должен рваться);
  * куски одной окружности склеиваются в дугу или полную окружность;
  * невидимая линия под видимой снимается (правило черчения).
Алгебра отрезков перенесена из cad-3dto2d/views.py, дуги добавлены.
"""
from __future__ import annotations

import math

_EDGE_RANK = {"sharp": 0, "outline": 1, "smooth": 2}      # при склейке побеждает более «настоящее» ребро


def merge_view(prims: list[dict], size: float) -> list[dict]:
    tol = max(size * 1e-4, 1e-3)
    out: list[dict] = []
    vis_lines, vis_arcs = {}, {}
    for style in ("visible", "hidden"):
        group = [p for p in prims if p.get("style") == style]
        lines = _merge_lines([p for p in group if p["type"] == "line"], tol, gap=tol * 2)
        arcs = _merge_arcs([p for p in group if p["type"] in ("arc", "circle")], tol)
        if style == "visible":
            vis_lines, vis_arcs = lines, arcs
        else:
            lines = _subtract(lines, vis_lines, min_len=max(size * 5e-3, 0.3))
            arcs = _subtract(arcs, vis_arcs, min_len=2.0, arcs=True)          # для дуг длина в градусах
        out += [_line_prim(k, iv, style) for k, ivs in lines.items() for iv in ivs]
        out += [_arc_prim(k, iv, style) for k, ivs in arcs.items() for iv in ivs]
        out += [p for p in group if p["type"] == "polyline" and _poly_len(p["pts"]) > tol * 5]
    return weld(out, size)


# ----------------------------------------------------------------- отрезки

def _line_key(a, b, tol):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return None
    ux, uy = dx / length, dy / length
    if ux < -1e-9 or (abs(ux) <= 1e-9 and uy < 0):
        ux, uy = -ux, -uy
    c = a[0] * uy - a[1] * ux                                   # смещение прямой от начала координат
    key = (round(ux, 4), round(uy, 4), round(c / tol))
    t0, t1 = a[0] * ux + a[1] * uy, b[0] * ux + b[1] * uy
    return key, (min(t0, t1), max(t0, t1)), (ux, uy, c)


def _merge_lines(lines: list[dict], tol: float, gap: float) -> dict:
    groups: dict[tuple, dict] = {}
    for p in lines:
        item = _line_key(p["p0"], p["p1"], tol)
        if item is None:
            continue
        key, iv, geom = item
        g = groups.setdefault(key, {"geom": geom, "ivs": []})
        g["ivs"].append((iv[0], iv[1], p.get("edge", "sharp")))
    out = {}
    for key, g in groups.items():
        merged = _union(g["ivs"], gap)
        merged = [m for m in merged if m[1] - m[0] > tol * 5]
        if merged:
            out[(key, g["geom"])] = merged
    return out


def _line_prim(key, iv, style) -> dict:
    (_, (ux, uy, c)) = key
    s, e, kind = iv
    return {"type": "line", "p0": [s * ux + c * uy, s * uy - c * ux], "p1": [e * ux + c * uy, e * uy - c * ux],
            "style": style, "edge": kind}


# ------------------------------------------------------------------- дуги

def _merge_arcs(arcs: list[dict], tol: float) -> dict:
    groups: dict[tuple, dict] = {}
    for p in arcs:
        key = (round(p["c"][0] / tol), round(p["c"][1] / tol), round(p["r"] / tol))
        g = groups.setdefault(key, {"geom": (p["c"][0], p["c"][1], p["r"]), "ivs": []})
        kind = p.get("edge", "sharp")
        if p["type"] == "circle":
            g["ivs"].append((0.0, 360.0, kind))
            continue
        a0 = p["a0"] % 360.0
        span = (p["a1"] - p["a0"]) % 360.0
        if span < 1e-9:
            continue
        if a0 + span <= 360.0:
            g["ivs"].append((a0, a0 + span, kind))
        else:                                                   # дуга через 0°: два интервала
            g["ivs"].append((a0, 360.0, kind))
            g["ivs"].append((0.0, a0 + span - 360.0, kind))
    out = {}
    for key, g in groups.items():
        if not g["ivs"]:
            continue                                            # все дуги группы нулевого хода (p02470): пустая группа
        merged = _union(g["ivs"], gap=0.05)
        if len(merged) >= 2 and merged[0][0] <= 0.05 and merged[-1][1] >= 359.95:     # склейка через 0°
            first, last = merged[0], merged[-1]
            merged = merged[1:-1] + [(last[0], first[1] + 360.0, _best(first[2], last[2]))]
        if merged:
            out[(key, g["geom"])] = merged
    return out


def _arc_prim(key, iv, style) -> dict:
    (_, (cx, cy, r)) = key
    s, e, kind = iv
    if e - s >= 359.9:
        return {"type": "circle", "c": [cx, cy], "r": r, "style": style, "edge": kind}
    return {"type": "arc", "c": [cx, cy], "r": r, "a0": s % 360.0, "a1": e % 360.0, "style": style, "edge": kind}


# ------------------------------------------------------------ общая алгебра

def _best(a: str, b: str) -> str:
    return a if _EDGE_RANK.get(a, 0) <= _EDGE_RANK.get(b, 0) else b


def _union(ivs: list[tuple], gap: float) -> list[tuple]:
    ivs = sorted(ivs)
    out = []
    s, e, kind = ivs[0]
    for s2, e2, k2 in ivs[1:]:
        if s2 <= e + gap:
            if e2 > e:
                e = e2
            kind = _best(kind, k2)
        else:
            out.append((s, e, kind))
            s, e, kind = s2, e2, k2
    out.append((s, e, kind))
    return out


def _cut_intervals(spans: list[tuple], covers: list[tuple]) -> list[tuple]:
    for v0, v1, _ in sorted(covers):
        nxt = []
        for s0, s1, k in spans:
            if v1 <= s0 or v0 >= s1:
                nxt.append((s0, s1, k))
                continue
            if v0 > s0:
                nxt.append((s0, v0, k))
            if v1 < s1:
                nxt.append((v1, s1, k))
        spans = nxt
    return spans


def _subtract(hidden: dict, visible: dict, min_len: float, arcs: bool = False) -> dict:
    """Снять с невидимых интервалов то, что накрыто видимыми на той же прямой / окружности."""
    def unwrap(ivs):                       # у дуг интервал мог уйти за 360° при склейке через ноль
        out = []
        for s0, s1, k in ivs:
            out += [(s0, 360.0, k), (0.0, s1 - 360.0, k)] if (arcs and s1 > 360.0) else [(s0, s1, k)]
        return out

    vis_by_key = {k[0]: ivs for k, ivs in visible.items()}
    out = {}
    for k, ivs in hidden.items():
        left = _cut_intervals(unwrap(ivs), unwrap(vis_by_key.get(k[0], [])))
        if arcs:
            left = _rewrap(left)
        left = [sp for sp in left if sp[1] - sp[0] >= min_len]
        if left:
            out[k] = left
    return out


def _rewrap(spans: list[tuple]) -> list[tuple]:
    """Куски дуги, разведённые unwrap на (s, 360) и (0, e), — снова одна дуга через 0°. Без этого каждая невидимая
    окружность и дуга через 0° выходила в эталоне двумя кусками со стыком на горизонтали через центр."""
    spans = sorted(spans)
    if len(spans) >= 2 and spans[0][0] <= 0.05 and spans[-1][1] >= 359.95:
        first, last = spans[0], spans[-1]
        spans = spans[1:-1] + [(last[0], first[1] + 360.0, _best(first[2], last[2]))]
    return spans


def _poly_len(pts) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


# ------------------------------------------------------------------- сварка концов

def weld(prims: list[dict], size: float) -> list[dict]:
    """Свести концы рёбер, которые должны сходиться, но разошлись на доли миллиметра.

    Откуда разрывы: склейка выше выбрасывает куски короче 5·tol (на их месте в контуре остаётся дырка), канонизация
    прямой по ключу сдвигает отрезок на долю tol, а HLR на сплайнах сам отдаёт концы, не попадающие друг в друга.
    Глазом на листе этого не видно, но в эталоне контур не замыкается, а при толстом пере на углу видна щель.

    Свободный конец — тот, что не касается ни чужого конца, ни чужого ребра. Свободные концы в радиусе R сводятся
    в одну точку: две прямые — в точку пересечения (горизонталь остаётся горизонталью), прямая и дуга — в точку
    пересечения прямой с окружностью, иначе — к концу дуги. Одиночный свободный конец прямой продлевается до ребра,
    в которое упирается (Т-стык), остальные — притягиваются к ближайшей точке соседнего ребра."""
    tol = max(size * 1e-4, 1e-3)
    eps, R = tol * 0.1, tol * 8.0
    prims = [dict(p) for p in prims]
    idx = [i for i, p in enumerate(prims) if p["type"] in ("line", "arc", "polyline", "circle")]
    if len(idx) < 2:
        return prims
    grid: dict[tuple, list] = {}
    cell = R
    for i in idx:
        # ребро заносится в клетки вдоль самой линии, а не по габариту: у окружности радиусом 100 мм габарит при
        # клетке 0,2 мм — миллион клеток, и сварка одного вида шла 11 секунд
        cells = set()
        for q in _trace(prims[i], cell * 0.5):
            gx, gy = int(math.floor(q[0] / cell)), int(math.floor(q[1] / cell))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    cells.add((gx + dx, gy + dy))
        for c in cells:
            grid.setdefault(c, []).append(i)

    def near(pt):
        return set(grid.get((int(math.floor(pt[0] / cell)), int(math.floor(pt[1] / cell))), ()))

    ends = [(i, k, _end(prims[i], k)) for i in idx if prims[i]["type"] != "circle" for k in (0, 1)]
    free = []
    for i, k, pt in ends:
        if not any(j != i and _pdist(prims[j], pt) < eps for j in near(pt)):
            free.append((i, k, pt))
    if not free:
        return prims

    # кластеры свободных концов разных рёбер
    parent = list(range(len(free)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    fgrid: dict[tuple, list] = {}
    for n, (i, k, pt) in enumerate(free):
        fgrid.setdefault((int(math.floor(pt[0] / cell)), int(math.floor(pt[1] / cell))), []).append(n)
    for n, (i, k, pt) in enumerate(free):
        gx, gy = int(math.floor(pt[0] / cell)), int(math.floor(pt[1] / cell))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for m in fgrid.get((gx + dx, gy + dy), ()):
                    if m > n and free[m][0] != i and math.dist(free[m][2], pt) <= R:
                        parent[find(m)] = find(n)
    clusters: dict[int, list] = {}
    for n in range(len(free)):
        clusters.setdefault(find(n), []).append(free[n])

    moves: list[tuple[int, int, list]] = []
    drop: set[int] = set()
    for members in clusters.values():
        if len(members) >= 2:
            owners = [i for i, _, _ in members]
            twice = {i for i in owners if owners.count(i) > 1}
            # Оба конца ребра в одном узле. Короткое ребро (обрывок) стягивается в точку. Длинное — почти замкнутая
            # дуга или ломаная, чьи концы сошлись через соседей, — остаётся как есть: выбросить его значило потерять
            # скругление вместе с его размером R.
            short = {i for i in twice if _plen(prims[i]) < 2 * R}
            drop |= short
            members = [m for m in members if m[0] not in twice]
            if len(members) < 2:
                continue
            t = _target(prims, members, R)
            moves += [(i, k, t) for i, k, _ in members]
            continue
        i, k, pt = members[0]
        t = _snap_single(prims, i, k, pt, near, R, eps)
        if t is not None:
            moves.append((i, k, t))
    for i, k, t in moves:
        if i not in drop:
            _set_end(prims[i], k, t)
    return [p for n, p in enumerate(prims) if n not in drop]


def _end(p, k):
    t = p["type"]
    if t == "line":
        return list(p["p1"] if k else p["p0"])
    if t == "polyline":
        return list(p["pts"][-1] if k else p["pts"][0])
    a = math.radians(p["a1"] if k else p["a0"])
    return [p["c"][0] + p["r"] * math.cos(a), p["c"][1] + p["r"] * math.sin(a)]


def _set_end(p, k, t):
    typ = p["type"]
    if typ == "line":
        p["p1" if k else "p0"] = list(t)
    elif typ == "polyline":
        pts = [list(q) for q in p["pts"]]
        pts[-1 if k else 0] = list(t)
        p["pts"] = pts
    elif typ == "arc":
        p["a1" if k else "a0"] = math.degrees(math.atan2(t[1] - p["c"][1], t[0] - p["c"][0])) % 360.0


def _dir_out(p, k):
    """Направление от ребра наружу через конец k."""
    if p["type"] == "line":
        a, b = (p["p0"], p["p1"]) if k else (p["p1"], p["p0"])
    elif p["type"] == "polyline":
        a, b = (p["pts"][-2], p["pts"][-1]) if k else (p["pts"][1], p["pts"][0])
    else:
        return None
    L = math.dist(a, b)
    return None if L < 1e-12 else [(b[0] - a[0]) / L, (b[1] - a[1]) / L]


def _target(prims, members, R):
    lines = [(i, k, pt) for i, k, pt in members if prims[i]["type"] == "line"]
    arcs = [(i, k, pt) for i, k, pt in members if prims[i]["type"] == "arc"]
    cen = [sum(m[2][0] for m in members) / len(members), sum(m[2][1] for m in members) / len(members)]
    if arcs:
        a = prims[arcs[0][0]]
        t = arcs[0][2]
        if lines:
            i, k, pt = lines[0]
            hit = _line_circle(pt, _dir_out(prims[i], k), a["c"], a["r"], t)
            if hit is not None and math.dist(hit, t) <= R:
                t = hit
        return t
    if len(lines) >= 2:
        sxx = sxy = syy = bx = by = 0.0
        for i, k, pt in lines:
            d = _dir_out(prims[i], k)
            if d is None:
                continue
            m00, m01, m11 = 1 - d[0] * d[0], -d[0] * d[1], 1 - d[1] * d[1]
            sxx += m00; sxy += m01; syy += m11
            bx += m00 * pt[0] + m01 * pt[1]; by += m01 * pt[0] + m11 * pt[1]
        det = sxx * syy - sxy * sxy
        if abs(det) > 1e-6:
            t = [(syy * bx - sxy * by) / det, (sxx * by - sxy * bx) / det]
            if all(math.dist(t, pt) <= 2 * R for _, _, pt in members):
                return t
        return cen
    if lines:
        return lines[0][2]                                       # прямая стоит, ломаные подходят к ней
    return cen


def _snap_single(prims, i, k, pt, near, R, eps):
    p = prims[i]
    cand = [j for j in near(pt) if j != i]
    if p["type"] == "line":
        # конец не дотянут — продлить; перехлёстнут через ребро — подрезать: берётся ближайшее пересечение
        # прямой с соседним ребром в обе стороны, но подрезка не длиннее половины самого отрезка
        d = _dir_out(p, k)
        half = 0.5 * math.dist(p["p0"], p["p1"])
        best = None
        for j in cand:
            for t in _ray_hits(pt, d, prims[j]):
                if eps < abs(t) <= R and t > -half and (best is None or abs(t) < abs(best)):
                    best = t
        if best is not None:
            return [pt[0] + d[0] * best, pt[1] + d[1] * best]
    best, arg = R, None
    for j in cand:
        q = _closest(prims[j], pt)
        if q is not None and math.dist(q, pt) < best:
            best, arg = math.dist(q, pt), q
    return arg


def _line_circle(p, d, c, r, near_pt):
    if d is None:
        return None
    fx, fy = p[0] - c[0], p[1] - c[1]
    b = fx * d[0] + fy * d[1]
    disc = b * b - (fx * fx + fy * fy - r * r)
    if disc < 0:
        return None
    s = math.sqrt(disc)
    hits = [[p[0] + d[0] * t, p[1] + d[1] * t] for t in (-b - s, -b + s)]
    return min(hits, key=lambda q: math.dist(q, near_pt))


def _in_span(p, ang):
    if p["type"] == "circle":
        return True
    span = (p["a1"] - p["a0"]) % 360.0 or 360.0
    return (ang - p["a0"]) % 360.0 <= span + 1e-9


def _segs(p):
    if p["type"] == "line":
        return [(p["p0"], p["p1"])]
    if p["type"] == "polyline":
        return list(zip(p["pts"], p["pts"][1:]))
    return []


def _seg_closest(a, b, pt):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 < 1e-24 else max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / L2))
    return [a[0] + u * dx, a[1] + u * dy]


def _closest(p, pt):
    if p["type"] in ("line", "polyline"):
        qs = [_seg_closest(a, b, pt) for a, b in _segs(p)]
        return min(qs, key=lambda q: math.dist(q, pt)) if qs else None
    if p["type"] in ("arc", "circle"):
        c, r = p["c"], p["r"]
        ang = math.degrees(math.atan2(pt[1] - c[1], pt[0] - c[0])) % 360.0
        if _in_span(p, ang):
            a = math.radians(ang)
            return [c[0] + r * math.cos(a), c[1] + r * math.sin(a)]
        return min((_end(p, 0), _end(p, 1)), key=lambda q: math.dist(q, pt))
    return None


def _pdist(p, pt) -> float:
    q = _closest(p, pt)
    return math.dist(q, pt) if q is not None else 1e18


def _ray_hits(o, d, p):
    out = []
    if p["type"] in ("line", "polyline"):
        for a, b in _segs(p):
            ex, ey = b[0] - a[0], b[1] - a[1]
            den = d[0] * ey - d[1] * ex
            if abs(den) < 1e-12:
                continue
            wx, wy = a[0] - o[0], a[1] - o[1]
            t = (wx * ey - wy * ex) / den
            u = (wx * d[1] - wy * d[0]) / den
            if -1e-9 <= u <= 1 + 1e-9:
                out.append(t)
    elif p["type"] in ("arc", "circle"):
        c, r = p["c"], p["r"]
        fx, fy = o[0] - c[0], o[1] - c[1]
        b = fx * d[0] + fy * d[1]
        disc = b * b - (fx * fx + fy * fy - r * r)
        if disc >= 0:
            s = math.sqrt(disc)
            for t in (-b - s, -b + s):
                q = [o[0] + d[0] * t, o[1] + d[1] * t]
                if _in_span(p, math.degrees(math.atan2(q[1] - c[1], q[0] - c[0])) % 360.0):
                    out.append(t)
    return out


def _plen(p) -> float:
    if p["type"] in ("line", "polyline"):
        return sum(math.dist(a, b) for a, b in _segs(p))
    span = 360.0 if p["type"] == "circle" else ((p["a1"] - p["a0"]) % 360.0 or 360.0)
    return math.radians(span) * p["r"]


def _trace(p, step: float) -> list:
    """Точки вдоль ребра с шагом не больше step."""
    t = p["type"]
    if t in ("line", "polyline"):
        out = []
        for a, b in _segs(p):
            n = max(1, int(math.dist(a, b) / step) + 1)
            out += [[a[0] + (b[0] - a[0]) * s / n, a[1] + (b[1] - a[1]) * s / n] for s in range(n + 1)]
        return out
    span = 360.0 if t == "circle" else ((p["a1"] - p["a0"]) % 360.0 or 360.0)
    a0 = 0.0 if t == "circle" else p["a0"]
    n = max(2, int(math.radians(span) * p["r"] / step) + 1)
    return [[p["c"][0] + p["r"] * math.cos(math.radians(a0 + span * s / n)),
             p["c"][1] + p["r"] * math.sin(math.radians(a0 + span * s / n))] for s in range(n + 1)]


def _pbox(p):
    t = p["type"]
    if t == "line":
        xs, ys = [p["p0"][0], p["p1"][0]], [p["p0"][1], p["p1"][1]]
    elif t == "polyline":
        xs, ys = [q[0] for q in p["pts"]], [q[1] for q in p["pts"]]
    else:
        xs, ys = [p["c"][0] - p["r"], p["c"][0] + p["r"]], [p["c"][1] - p["r"], p["c"][1] + p["r"]]
    return min(xs), min(ys), max(xs), max(ys)
