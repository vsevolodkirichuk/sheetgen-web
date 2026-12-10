# -*- coding: utf-8 -*-
"""
Знаки шероховатости, обозначения баз и рамки допусков формы — по распознанным элементам, а не наугад.

Случайный знак Ra на случайной грани делает лист похожим на чертёж, но читать его нельзя: шероховатость обязана
стоять на той поверхности, которую обрабатывают точно, база — на той грани, от которой деталь ставят в
приспособление, а рамка допуска — ссылаться на существующую базу. Здесь всё это берётся из geom/features.py:
роли элементов (`assign_roles`) и система баз (`datums`).

Каждый знак привязан к линии контура, а не к габариту вида. Раньше треугольник базы и стрелка рамки ставились на
край габаритной рамки вида: у круглой или скошенной детали они висели в воздухе (рамка — в половине случаев,
в среднем в 14 мм от детали), а треугольник базы ложился основанием поперёк плоскости и обозначал соседнюю
грань. Теперь:
  * база — основанием на видимом отрезке своей плоскости (или на выносной линии, её продолжающей), ножкой наружу
    из материала: сторона материала взята из ориентации граней тела (Datum.out);
  * шероховатость — остриём на поверхности; если поверхность смотрит вверх или вправо, знак стоит прямо на ней,
    иначе — на полке выноски со стрелкой, упёртой в поверхность (ГОСТ 2.309, ISO 1302);
  * рамка допуска — под полкой выноски ⌀ того отверстия, к которому относится (позиционный допуск,
    перпендикулярность), или выноской со стрелкой на поверхность (плоскостность, биение). Элемента на листе нет —
    рамка не ставится: рамка со стрелкой в пустоту хуже, чем никакой.

Раскладка одна и та же для всех стандартов, различается только оформление: у ГОСТ знак шероховатости с полкой и
надписью «Ra 1,6», у ASME — голое число.
"""
from __future__ import annotations

import math

from ..draw.text import text_width
from ..plan.dims import view_axes


def _fmt(v: float, style) -> str:
    return f"{v:g}".replace(".", style.decimal)


# ==================================================================== геометрия вида

def _tol(b) -> float:
    x0, y0, x1, y1 = b.geom_bbox
    return max(0.05, 2e-3 * max(x1 - x0, y1 - y0))


def _surface(b, vertical: bool, u: float, tol: float) -> list:
    """Видимые отрезки контура на прямой x=u (vertical) или y=u: слитые интервалы [lo, hi] вдоль прямой,
    от длинного к короткому."""
    ivs = []
    for p in b.prims:
        if p.get("layer") != "visible" or p["type"] != "line":
            continue
        a, c = p["p1"], p["p2"]
        if vertical and abs(a[0] - u) < tol and abs(c[0] - u) < tol:
            ivs.append(sorted((a[1], c[1])))
        elif not vertical and abs(a[1] - u) < tol and abs(c[1] - u) < tol:
            ivs.append(sorted((a[0], c[0])))
    ivs.sort()
    out = []
    for lo, hi in ivs:
        if out and lo <= out[-1][1] + tol:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return sorted(out, key=lambda iv: -(iv[1] - iv[0]))


def _pt(vertical: bool, u: float, t: float) -> list:
    return [u, t] if vertical else [t, u]


def _bb(pts) -> tuple:
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _free(boxes, box) -> bool:
    return not any(not (box[2] <= o[0] or o[2] <= box[0] or box[3] <= o[1] or o[3] <= box[1]) for o in boxes)


def _enclosed(b, box) -> bool:
    """Место внутри контура детали (или внутри отверстия): лучи из центра во все четыре стороны упираются в
    видимую геометрию. Проверка «рамка не задевает линий» этого не видит — рамка, целиком поместившаяся между
    образующими выступа, линий не касается, но стоит на материале."""
    from .compose import _vis_segments, _seg_cross, _seg_circle
    x0, y0, x1, y1 = b.geom_bbox
    c = [0.5 * (box[0] + box[2]), 0.5 * (box[1] + box[3])]
    if not (x0 < c[0] < x1 and y0 < c[1] < y1):
        return False
    far = [[x0 - 1.0, c[1]], [x1 + 1.0, c[1]], [c[0], y0 - 1.0], [c[0], y1 + 1.0]]
    segs = _vis_segments(b)
    for f in far:
        hit = any((kind == "s" and u and v and _seg_cross(c, f, u, v)) or (kind == "c" and _seg_circle(c, f, u, v))
                  for kind, u, v in segs)
        if not hit:
            return False
    return True


def _busy(b, box) -> bool:
    """Задета видимая геометрия или размерные, выносные линии и выноски: знак поверх них нечитаем. Место внутри
    контура тоже занято."""
    from .compose import _geom_hits, _seg_hits
    if _geom_hits(b, box) or _enclosed(b, box):
        return True
    for p in b.prims:
        if p.get("layer") in ("dim", "ext", "leader") and p["type"] == "line" and _seg_hits(p["p1"], p["p2"], box, pad=0.0):
            return True
    return False


def _path_blocked(b, boxes, pts, tip_clear: float = 0.0, lines: bool = True) -> bool:
    """Ломаная выноски задевает чужие надписи, знаки, размерные и выносные линии. Остриё (первая точка) не должно
    лежать в чужом знаке: иначе стрелка шероховатости упирается в треугольник базы на той же грани."""
    from .compose import _seg_hits, _seg_cross
    if tip_clear > 0:
        P = pts[0]
        if not _free(boxes, (P[0] - tip_clear, P[1] - tip_clear, P[0] + tip_clear, P[1] + tip_clear)):
            return True
    for a, c in zip(pts, pts[1:]):
        if any(_seg_hits(a, c, o, pad=0.3) for o in boxes):
            return True
        if not lines:
            continue                                            # мягкий проход: пересекать размерные линии можно
        for p in b.prims:
            if p.get("layer") in ("dim", "ext", "leader") and p["type"] == "line" and _seg_cross(a, c, p["p1"], p["p2"]):
                return True
    return False


def _crosses(b, a, c) -> bool:
    from .compose import _leader_crosses
    return _leader_crosses(b, a, c)


def _side_by_space(b, P, n) -> list:
    """Сторона без материала, когда ориентация грани неизвестна: куда пробный луч пересекает меньше линий."""
    from .compose import _vis_segments, _seg_cross
    x0, y0, x1, y1 = b.geom_bbox
    L = 0.5 * max(x1 - x0, y1 - y0)
    best, arg = None, n
    for sgn in (1.0, -1.0):
        d = [n[0] * sgn, n[1] * sgn]
        a = [P[0] + d[0] * 0.3, P[1] + d[1] * 0.3]
        c = [P[0] + d[0] * L, P[1] + d[1] * L]
        k = sum(1 for kind, u, v in _vis_segments(b) if kind == "s" and u and v and _seg_cross(a, c, u, v))
        if best is None or k < best:
            best, arg = k, d
    return arg


def _sym(b, owner, kind, strokes, fills, boxes) -> None:
    pts = [q for s in strokes + fills for q in s]
    bbox = list(_bb(pts))
    b.prims.append({"type": "symbol", "layer": "thin", "owner": owner, "kind": kind,
                    "strokes": strokes, "fills": fills, "bbox": bbox})
    boxes.append(tuple(bbox))


def _text(b, owner, raw, center, angle, size, w, boxes, role) -> None:
    from .compose import _text as t
    t(b, owner, raw, center, angle, size, w, boxes, role=role)


def _arrow(b, style, owner, tip, d) -> None:
    b.prims.append({"type": "arrow", "layer": "leader", "owner": owner, "tip": list(tip), "dir": list(d),
                    "len": style.arrow_len, "w": style.arrow_w, "style": "filled"})


def _line(b, owner, a, c, layer="leader") -> None:
    b.prims.append({"type": "line", "layer": layer, "owner": owner, "p1": list(a), "p2": list(c)})


def _plane_in_view(b, d, au, su, av, sv):
    """Плоскость базы в виде: (vertical, u, наружу n) или None, если плоскость видна не ребром."""
    k = max(range(3), key=lambda i: abs(d.axis[i]))
    if abs(d.axis[k]) < 0.99:
        return None
    sgn = d.axis[k] / abs(d.axis[k])
    if k == au:
        return True, su * d.w * sgn * b.scale, ([su * d.out * sgn, 0.0] if d.out else None)
    if k == av:
        return False, sv * d.w * sgn * b.scale, ([0.0, sv * d.out * sgn] if d.out else None)
    return None


def _positions(lo: float, hi: float, half: float) -> list:
    """Места вдоль отрезка: середина, затем ближе к концам; знак целиком на отрезке."""
    out = []
    for f in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9):
        t = lo + (hi - lo) * f
        if t - half >= lo and t + half <= hi:
            out.append(t)
    return out


# ==================================================================== базы

def drop_unused_datums(blocks, sem: dict) -> int:
    """База без ссылки из рамки допуска ничего не задаёт (ГОСТ 2.308, ISO 5459): её обозначение снимается. Базы
    ставятся до рамки (рамке нужно знать, какие буквы есть на листе), поэтому лишние убираются после."""
    if sem is None:
        return 0
    used = set(sem.get("_fcf_letters") or ())
    drop = {own for letter, (vid, own) in (sem.get("datum_owner") or {}).items() if letter not in used}
    if not drop:
        return 0
    for b in blocks:
        b.prims[:] = [p for p in b.prims if p.get("owner") not in drop]
    return len(drop)


def place_datums(b, style, fp, boxes: list, sem: dict) -> None:
    """Первый проход по всем видам: обозначения баз. Рамка допуска ставится только после того, как известно,
    какие базы на лист реально попали — ссылка на ненарисованную базу это нарушение ГОСТ 2.308 и Y14.5."""
    if sem is None or b.view.kind in ("iso", "detail"):
        return
    (au, su), (av, sv) = view_axes(b.view)
    h = style.text_h
    name = b.view.id[2:].lower()
    drawn = sem.setdefault("drawn", set())
    n = sem.setdefault("_n", {})
    for d in sem.get("datums", ()):
        if d.letter in drawn:
            continue
        n[name] = n.get(name, 0) + 1
        owner = f"{name}.an{n[name]}"
        if d.kind == "axis":
            ok = _axis_datum(b, style, fp, boxes, owner, d, au, h)
        else:
            ok = _plane_datum(b, style, fp, boxes, owner, d, au, su, av, sv, h)
        if ok:
            drawn.add(d.letter)
            sem.setdefault("datum_owner", {})[d.letter] = (b.view.id, owner)


def _plane_datum(b, style, fp, boxes, owner, d, au, su, av, sv, h) -> bool:
    pv = _plane_in_view(b, d, au, su, av, sv)
    if pv is None:
        return False                                            # плоскость параллельна листу или наклонна
    vertical, u, nrm = pv
    s = 1.8 * h
    half = 0.35 * s + 0.3
    for lo, hi in _surface(b, vertical, u, _tol(b)):
        n = nrm or _side_by_space(b, _pt(vertical, u, 0.5 * (lo + hi)), [1.0, 0.0] if vertical else [0.0, 1.0])
        for t in _positions(lo, hi, half):                      # основанием на самом контуре
            if _datum_at(b, style, fp, boxes, owner, d.letter, _pt(vertical, u, t), n, h):
                return True
        for end, sgn in ((hi, 1.0), (lo, -1.0)):                # на выносной линии, продолжающей поверхность
            for g in (1.5, 3.0, 5.0):
                t = end + sgn * (half + g)
                ext = [_pt(vertical, u, end + sgn * style.ext_gap), _pt(vertical, u, t + sgn * (half + 1.0))]
                if _datum_at(b, style, fp, boxes, owner, d.letter, _pt(vertical, u, t), n, h, ext=ext):
                    return True
    return False


def _axis_datum(b, style, fp, boxes, owner, d, au, h) -> bool:
    """База-ось (ГОСТ 2.308): треугольник основанием на осевой линии, за торцом детали; осевая продлевается под
    него. Раньше треугольник вставал поперёк оси у края габарита."""
    k = max(range(3), key=lambda i: abs(d.axis[i]))
    if abs(d.axis[k]) < 0.99 or k != au:
        return False                                            # ось должна идти вдоль горизонтали вида
    x0, y0, x1, y1 = b.geom_bbox
    if not (y0 - 1 <= 0.0 <= y1 + 1):
        return False
    # Сначала — на продолжение размерной линии ⌀ поверхности вращения (ГОСТ 2.308, ISO 5459): треугольник у конца
    # размерной линии, основанием на выносной. Треугольник на продлённой осевой за торцом читается неоднозначно.
    letter = d.letter
    dias = sorted((q for q in getattr(b, "linear_dims", ()) if q.kind == "diameter" and q.linear_dia),
                  key=lambda q: -q.value)
    for dm in dias:
        lines = [p for p in b.prims if p.get("owner") == dm.id and p.get("layer") == "dim" and p["type"] == "line"]
        if not lines:
            continue
        ends = [q for p in lines for q in (p["p1"], p["p2"])]
        pa, pb = min(ends, key=lambda q: q[1]), max(ends, key=lambda q: q[1])
        for T, o in ((pb, pa), (pa, pb)):
            L = math.dist(T, o)
            if L < 1e-6:
                continue
            n = [(T[0] - o[0]) / L, (T[1] - o[1]) / L]
            if _datum_at(b, style, fp, boxes, owner, letter, list(T), n, h):
                return True
    s = 1.8 * h
    half = 0.35 * s + 0.3
    for x_end, sgn in ((x1, 1.0), (x0, -1.0)):
        for g in (3.0, 5.0, 8.0):
            t = x_end + sgn * (half + g)
            ext = [[x_end + sgn * 1.0, 0.0], [t + sgn * (half + 1.0), 0.0]]
            for n in ([0.0, 1.0], [0.0, -1.0]):
                if _datum_at(b, style, fp, boxes, owner, d.letter, [t, 0.0], n, h, ext=ext, ext_layer="center"):
                    return True
    return False


def _datum_at(b, style, fp, boxes, owner, letter, P, n, h, ext=None, ext_layer="thin") -> bool:
    """Треугольник основанием в точке P на поверхности (или её продолжении), ножка и рамка с буквой — по n."""
    s = 1.8 * h
    t = [-n[1], n[0]]
    p = lambda a, c: [P[0] + n[0] * a + t[0] * c, P[1] + n[1] * a + t[1] * c]
    tri = [p(0.0, -0.35 * s), p(0.0, 0.35 * s), p(0.55 * s, 0.0)]
    stem = [p(0.55 * s, 0.0), p(1.2 * s, 0.0)]
    frame = [p(1.2 * s, -0.5 * s), p(2.2 * s, -0.5 * s), p(2.2 * s, 0.5 * s), p(1.2 * s, 0.5 * s), p(1.2 * s, -0.5 * s)]
    fb = _bb(frame)
    sb = _bb([p(0.15 * s, -0.36 * s), p(1.2 * s, 0.36 * s)])   # треугольник и ножка без основания на контуре
    if not _free(boxes, fb) or not _free(boxes, sb) or _busy(b, fb) or _busy(b, sb):
        return False
    if ext is not None:
        if _busy(b, _bb([[ext[0][0] + t[0] * 0.2, ext[0][1] + t[1] * 0.2], [ext[1][0] - t[0] * 0.2, ext[1][1] - t[1] * 0.2]])):
            return False
        _line(b, owner, ext[0], ext[1], layer=ext_layer)
    _sym(b, owner, "datum", [stem, frame], [tri], boxes)
    _text(b, owner, letter, p(1.7 * s, 0.0), 0.0, h, text_width(letter, fp, h), boxes, "datum")
    return True


# ==================================================================== шероховатость и рамка

def place(b, style, fp, boxes: list, sem: dict) -> int:
    """Второй проход: шероховатость и рамка допуска. Возвращает число поставленных обозначений."""
    if sem is None or b.view.kind in ("iso", "detail"):
        return 0
    (au, su), (av, sv) = view_axes(b.view)
    h = style.text_h
    name = b.view.id[2:].lower()
    n = sem.setdefault("_n", {})                                # счётчик общий с проходом баз: иначе владельцы
                                                                # совпадут и знаки склеятся в одну сущность эталона
    def owner() -> str:
        n[name] = n.get(name, 0) + 1
        return f"{name}.an{n[name]}"

    placed = 0
    done = sem.setdefault("_ra_fits", set())
    for i, f in enumerate(sem.get("fits", ())[:2]):             # шероховатость функциональных поверхностей
        if i in done or not f.get("ra"):
            continue
        if _fit_roughness(b, style, fp, boxes, owner, f, au, su, av, sv, h):
            done.add(i)
            placed += 1

    if not sem.get("fits") and not sem.get("_ra_done"):         # иначе — на базовой плоскости
        for d in sem.get("datums", ()):
            if d.kind != "plane" or d.letter not in sem.get("drawn", set()):
                continue
            if _plane_roughness(b, style, fp, boxes, owner, d, au, su, av, sv, h):
                sem["_ra_done"] = True
                placed += 1
                break

    fcf = sem.get("fcf")
    if fcf and not sem.get("_fcf_done"):
        want = fcf.get("datums") or []
        letters = [q for q in want if q in sem.get("drawn", set())]
        # допуск формы (плоскостность, круглость) баз не требует; допуск расположения без базы недопустим
        form_only = fcf["kind"] in ("flatness", "circularity", "straightness", "cylindricity")
        if (letters or form_only and not want) and _fcf(b, style, fp, boxes, owner, {**fcf, "datums": letters}, au, su, av, sv, h):
            sem["_fcf_done"] = True
            sem["_fcf_letters"] = list(letters)
            placed += 1
    return placed


def _rough_parts(style, fp, h, val: float):
    from .annot import roughness_strokes
    label = _fmt(val, style) if style.standard == "ASME" else f"Ra {_fmt(val, style)}"
    tw = text_width(label, fp, h * 0.8)
    strokes = roughness_strokes(h)
    top = strokes[0][2]
    if style.standard != "ASME":
        strokes = strokes + [[top, [top[0] + tw + 1.5, top[1]]]]
        tc = [top[0] + 0.75 + tw * 0.5, top[1] + 0.6 + h * 0.4]
    else:
        tc = [-0.9 * h, 1.4 * h + 0.6 + h * 0.4]
    return label, tw, strokes, tc


def _rough_direct(b, style, fp, boxes, owner_fn, P, n, val, h) -> bool:
    """Знак остриём на поверхности. Стандарты требуют читать знак снизу или справа — значит, так ставится только
    на поверхность, обращённую вверх или вправо."""
    if n[1] > 0.99:
        ang = 0.0
    elif n[0] > 0.99:
        ang = -90.0
    else:
        return False
    label, tw, strokes, tc = _rough_parts(style, fp, h, val)
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    rot = lambda pts: [[q[0] * c - q[1] * s + P[0], q[0] * s + q[1] * c + P[1]] for q in pts]
    st = [rot(q) for q in strokes]
    tcc = rot([tc])[0]
    bw, bh = (tw, h) if not ang else (h, tw)
    tb = [[tcc[0] - bw * 0.5, tcc[1] - bh * 0.5], [tcc[0] + bw * 0.5, tcc[1] + bh * 0.5]]
    pts = [q for sq in st for q in sq]
    full = _bb(pts + tb)
    body = _bb([q for q in pts if (q[0] - P[0]) * n[0] + (q[1] - P[1]) * n[1] > 0.4] + tb)   # без острия на линии
    if not _free(boxes, full) or _busy(b, body) or _path_blocked(b, boxes, [P], tip_clear=0.5 * h):
        return False
    own = owner_fn()
    _sym(b, own, "roughness", st, [], boxes)
    _text(b, own, label, tcc, 90.0 if ang else 0.0, h * 0.8, tw, boxes, "roughness")
    return True


def _rough_leader(b, style, fp, boxes, owner_fn, P, n, val, h) -> bool:
    """Знак на полке выноски: стрелка упирается в поверхность, выноска уходит от неё по нормали (с отклонением,
    если прямо занято), знак стоит остриём на полке (ISO 1302, ГОСТ 2.309). Сначала ищется место, где выноска не
    пересекает контур; не нашлось — берётся первое свободное."""
    label, tw, strokes, tc = _rough_parts(style, fp, h, val)
    xs = [q[0] for sq in strokes for q in sq]
    left, right = -min(xs), max(xs)
    found, fallback = None, None
    for L in (3.0 * h, 5.0 * h, 8.0 * h, 12.0 * h):
        for da in (0.0, 30.0, -30.0, 55.0, -55.0):
            ca, sa = math.cos(math.radians(da)), math.sin(math.radians(da))
            d = [n[0] * ca - n[1] * sa, n[0] * sa + n[1] * ca]
            Q = [P[0] + d[0] * L, P[1] + d[1] * L]
            sx = 1.0 if d[0] >= -1e-9 else -1.0
            V = [Q[0] + left + 1.0, Q[1]] if sx > 0 else [Q[0] - right - 1.0, Q[1]]
            R_ = [Q[0] + sx * (left + right + 2.0), Q[1]]
            st = [[[q[0] + V[0], q[1] + V[1]] for q in sq] for sq in strokes]
            tcc = [tc[0] + V[0], tc[1] + V[1]]
            full = _bb([q for sq in st for q in sq] + [[tcc[0] - tw * 0.5, tcc[1] - h * 0.5], [tcc[0] + tw * 0.5, tcc[1] + h * 0.5], R_])
            if not _free(boxes, full) or _busy(b, full) or _path_blocked(b, boxes, [P, Q, R_], tip_clear=style.arrow_len):
                continue
            cand = (d, Q, R_, st, tcc)
            if not _crosses(b, P, Q):
                found = cand
                break
            fallback = fallback or cand
        if found:
            break
    best = found or fallback
    if best is None:
        return False
    d, Q, R_, st, tcc = best
    own = owner_fn()
    _arrow(b, style, own, P, [-d[0], -d[1]])
    _line(b, own, P, Q)
    _line(b, own, Q, R_)
    _sym(b, own, "roughness", st, [], boxes)
    _text(b, own, label, tcc, 0.0, h * 0.8, tw, boxes, "roughness")
    return True


def _roughness_at(b, style, fp, boxes, owner_fn, P, n, val, h, allow_direct=True) -> bool:
    if allow_direct and _rough_direct(b, style, fp, boxes, owner_fn, P, n, val, h):
        return True
    return _rough_leader(b, style, fp, boxes, owner_fn, P, n, val, h)


def _plane_roughness(b, style, fp, boxes, owner_fn, d, au, su, av, sv, h) -> bool:
    """Знак шероховатости на базовой плоскости: её обрабатывают точно, и на производственном чертеже она
    почти всегда несёт требование к чистоте, даже если посадок на детали нет."""
    pv = _plane_in_view(b, d, au, su, av, sv)
    if pv is None:
        return False
    vertical, u, nrm = pv
    for lo, hi in _surface(b, vertical, u, _tol(b)):
        n = nrm or _side_by_space(b, _pt(vertical, u, 0.5 * (lo + hi)), [1.0, 0.0] if vertical else [0.0, 1.0])
        for t in _positions(lo, hi, 0.3):
            if _roughness_at(b, style, fp, boxes, owner_fn, _pt(vertical, u, t), n, 3.2, h):
                return True
    return False


def _generatrix(b, f, au, su, av, sv):
    """Видимые образующие цилиндра в виде: [(P, наружу-из-материала n)], от длинной к короткой."""
    ax = f.get("axis")
    if not ax:
        return []
    k = max(range(3), key=lambda i: abs(ax[i]))
    if abs(ax[k]) < 0.99 or k not in (au, av):
        return []
    S, tol = b.scale, _tol(b)
    pt = f.get("point") or (0.0, 0.0, 0.0)
    out = []
    lo_v, hi_v = sorted((pt[k] + f["v_min"], pt[k] + f["v_max"]))
    if k == au:                                                 # ось вдоль горизонтали: образующие горизонтальны
        yc = sv * pt[av] * S
        span = sorted((su * lo_v * S, su * hi_v * S))
        for sg in (1.0, -1.0):
            y = yc + sg * 0.5 * f["d"] * S
            for lo, hi in _surface(b, False, y, tol):
                a, c = max(lo, span[0]), min(hi, span[1])
                if c - a > 1.0:
                    n = [0.0, sg] if not f.get("internal") else [0.0, -sg]
                    out.append((c - a, [0.5 * (a + c), y], n))
    else:
        xc = su * pt[au] * S
        span = sorted((sv * lo_v * S, sv * hi_v * S))
        for sg in (1.0, -1.0):
            x = xc + sg * 0.5 * f["d"] * S
            for lo, hi in _surface(b, True, x, tol):
                a, c = max(lo, span[0]), min(hi, span[1])
                if c - a > 1.0:
                    n = [sg, 0.0] if not f.get("internal") else [-sg, 0.0]
                    out.append((c - a, [x, 0.5 * (a + c)], n))
    return [(P, n) for _, P, n in sorted(out, key=lambda t: -t[0])]


def _fit_roughness(b, style, fp, boxes, owner_fn, f, au, su, av, sv, h) -> bool:
    """Знак шероховатости на образующей функциональной поверхности. Образующая отверстия видна только в разрезе;
    на обычном виде она штриховая, и знак на ней стоял бы внутри материала — такой вид пропускается."""
    f = {**f, "internal": f.get("kind") == "hole"}
    for P, n in _generatrix(b, f, au, su, av, sv):
        if _roughness_at(b, style, fp, boxes, owner_fn, P, n, f["ra"], h, allow_direct=not f["internal"]):
            return True
    if f["internal"]:
        return _rough_on_callout(b, style, fp, boxes, owner_fn, f, h)
    return False


def _rough_on_callout(b, style, fp, boxes, owner_fn, f, h) -> bool:
    """Образующая отверстия нигде не видна (разреза через него нет) — знак шероховатости ставится на продолжение
    полки выноски его ⌀ (ГОСТ 2.309: знак допускается на полке линии-выноски, относящейся к поверхности). Без
    этого посадочное отверстие оставалось без Ra: на 30 листах знаков шероховатости стало 10 вместо 33."""
    for c in getattr(b, "callouts", ()):
        d = c["dim"]
        if d.kind != "diameter" or abs(d.value - f["d"]) > max(0.02, 0.01 * f["d"]):
            continue
        shelf = next((p for p in b.prims if p.get("owner") == d.id and p.get("layer") == "leader" and p["type"] == "line"
                      and abs(p["p1"][1] - p["p2"][1]) < 1e-6), None)
        if shelf is None:
            continue
        label, tw, strokes, tc = _rough_parts(style, fp, h, f["ra"])
        xs = [q[0] for sq in strokes for q in sq]
        left, right = -min(xs), max(xs)
        y = shelf["p1"][1]
        x_end = shelf["p2"][0]
        sx = 1.0 if shelf["p2"][0] >= shelf["p1"][0] else -1.0
        V = [x_end + sx * (left + 1.5) if sx > 0 else x_end - right - 1.5, y]
        st = [[[q[0] + V[0], q[1] + V[1]] for q in sq] for sq in strokes]
        tcc = [tc[0] + V[0], tc[1] + V[1]]
        R_ = [V[0] + sx * (right + 1.0) if sx > 0 else V[0] - left - 1.0, y]
        full = _bb([q for sq in st for q in sq] + [[tcc[0] - tw * 0.5, tcc[1] - h * 0.5], [tcc[0] + tw * 0.5, tcc[1] + h * 0.5], R_])
        if not _free(boxes, full) or _busy(b, full):
            continue
        own = owner_fn()
        _line(b, own, [x_end, y], R_)                            # полка продлевается под знак
        _sym(b, own, "roughness", st, [], boxes)
        _text(b, own, label, tcc, 0.0, h * 0.8, tw, boxes, "roughness")
        return True
    return False


def _fcf_geom(style, fp, fcf, h):
    s = 1.8 * h
    val = ("⌀" if fcf["kind"] == "position" else "") + _fmt(fcf["value"], style)
    letters = fcf.get("datums") or []
    w_val = text_width(val, fp, h) + 2.0
    widths = [s, w_val] + [text_width(q, fp, h) + 1.6 for q in letters]
    return s, val, letters, widths


def _fcf_draw(b, style, fp, boxes, own, fcf, x_left, yc, h) -> None:
    from .annot import gdt_strokes
    s, val, letters, widths = _fcf_geom(style, fp, fcf, h)
    cells = [x_left]
    for w in widths:
        cells.append(cells[-1] + w)
    frame = [[[cells[0], yc - s / 2], [cells[-1], yc - s / 2], [cells[-1], yc + s / 2], [cells[0], yc + s / 2], [cells[0], yc - s / 2]]]
    frame += [[[cx, yc - s / 2], [cx, yc + s / 2]] for cx in cells[1:-1]]
    frame += gdt_strokes(fcf["kind"], [cells[0] + s / 2, yc], s)
    _sym(b, own, "gdt", frame, [], boxes)
    b.prims[-1]["gdt"] = {"characteristic": fcf["kind"], "tolerance": val, "datums": list(letters)}
    _text(b, own, val, [0.5 * (cells[1] + cells[2]), yc], 0.0, h, widths[1] - 2.0, boxes, "gdt")
    for i, q in enumerate(letters):
        _text(b, own, q, [0.5 * (cells[2 + i] + cells[3 + i]), yc], 0.0, h, widths[2 + i] - 1.6, boxes, "gdt")


def _fcf(b, style, fp, boxes, owner_fn, fcf: dict, au, su, av, sv, h) -> bool:
    """Рамка допуска у своего элемента: под полкой выноски ⌀ отверстия или выноской со стрелкой на поверхность.
    Целей может быть несколько (ступени по убыванию ⌀, затем торец): берётся первая, для которой нашлось место."""
    for tgt in fcf.get("targets") or [fcf.get("target")]:
        if tgt and _fcf_one(b, style, fp, boxes, owner_fn, fcf, tgt, au, su, av, sv, h):
            return True
    return False


def _fcf_one(b, style, fp, boxes, owner_fn, fcf: dict, tgt, au, su, av, sv, h) -> bool:
    s, val, letters, widths = _fcf_geom(style, fp, fcf, h)
    W = sum(widths)
    if tgt["type"] == "hole":
        return _fcf_under_callout(b, style, fp, boxes, owner_fn, fcf, tgt, s, W, h)
    pts = []
    if tgt["type"] == "plane" and tgt.get("datum") is not None:
        pv = _plane_in_view(b, tgt["datum"], au, su, av, sv)
        if pv is not None:
            vertical, u, nrm = pv
            for lo, hi in _surface(b, vertical, u, _tol(b)):
                n = nrm or _side_by_space(b, _pt(vertical, u, 0.5 * (lo + hi)), [1.0, 0.0] if vertical else [0.0, 1.0])
                pts += [(_pt(vertical, u, t), n) for t in _positions(lo, hi, 0.3)]
    elif tgt["type"] == "cyl":
        pts = _generatrix(b, tgt, au, su, av, sv)
    for P, n in pts:
        if _fcf_leader(b, style, fp, boxes, owner_fn, fcf, P, n, s, W, h):
            return True
    return False


def _fcf_under_callout(b, style, fp, boxes, owner_fn, fcf, tgt, s, W, h) -> bool:
    """Рамка под полкой выноски ⌀ отверстия (ГОСТ 2.308, ISO 1101: рамка присоединяется к размеру элемента).
    Выноска резьбы не подходит: на ней номинал резьбы, а не диаметр отверстия, и совпадение по числу ложное."""
    for c in getattr(b, "callouts", ()):
        d = c["dim"]
        if d.kind != "diameter" or abs(d.value - tgt["d"]) > max(0.02, 0.01 * tgt["d"]):
            continue
        shelf = next((p for p in b.prims if p.get("owner") == d.id and p.get("layer") == "leader" and p["type"] == "line"
                      and abs(p["p1"][1] - p["p2"][1]) < 1e-6), None)
        if shelf is None:
            continue
        y = shelf["p1"][1]
        xa, xb = sorted((shelf["p1"][0], shelf["p2"][0]))
        top = y - (0.5 * h + 1.0 if not style.leader_shelf else 0.0)   # ASME: надпись на уровне полки — рамка под ней
        for x_left in (xa, xb - W):
            box = (x_left, top - s, x_left + W, top)
            if not _free(boxes, box) or _busy(b, (box[0], box[1], box[2], box[3] - 0.05)):
                continue
            own = owner_fn()
            _fcf_draw(b, style, fp, boxes, own, fcf, x_left, top - 0.5 * s, h)
            if style.leader_shelf and (x_left < xa or x_left + W > xb):
                _line(b, own, [min(xa, x_left), y], [max(xb, x_left + W), y])   # полка короче рамки: дотянуть
            return True
    return _fcf_under_linear(b, style, fp, boxes, owner_fn, fcf, tgt, s, W, h)


def _fcf_under_linear(b, style, fp, boxes, owner_fn, fcf, tgt, s, W, h) -> bool:
    """⌀ отверстия проставлен линейным размером между образующими: рамка встаёт вплотную под его числом
    (ISO 1101, ГОСТ 2.308 — рамка при размерном числе относит допуск к оси элемента)."""
    ids = {getattr(d, "id", None) for d in getattr(b, "linear_dims", ())
           if d.kind == "diameter" and abs(d.value - tgt["d"]) <= max(0.02, 0.01 * tgt["d"])}
    for p in b.prims:
        if p["type"] != "text" or p.get("owner") not in ids or p.get("role") != "dim" or p.get("angle", 0.0) != 0.0:
            continue
        x0, y0, x1, y1 = p["bbox"]
        for top, x_left in ((y0 - 0.6, x0), (y0 - 0.6, x1 - W), (y1 + 0.6 + s, x0)):
            box = (x_left, top - s, x_left + W, top)
            if _free(boxes, box) and not _busy(b, box):
                _fcf_draw(b, style, fp, boxes, owner_fn(), fcf, x_left, top - 0.5 * s, h)
                return True
    return False


def _fcf_leader(b, style, fp, boxes, owner_fn, fcf, P, n, s, W, h) -> bool:
    """Стрелка перпендикулярно поверхности, выноска по нормали, рамка на её конце (или над/под изломом). Сначала
    ищется место, где выноска не пересекает размерных линий; не нашлось — разрешается их пересечь (у торца обычно
    стоят ряды размеров, и строгое правило оставляло деталь без рамки допуска вовсе), но не надписи."""
    for strict in (True, False):
        for L in (6.0, 9.0, 13.0, 18.0, 25.0, 35.0) + (() if strict else (48.0, 62.0, 80.0)):
            Q = [P[0] + n[0] * L, P[1] + n[1] * L]
            if abs(n[0]) > 0.5:                                 # выноска горизонтальна: рамка продолжает её или над/под изломом
                x_left = Q[0] if n[0] > 0 else Q[0] - W
                placements = [(x_left, Q[1], None)]
                for dy in (1.5 * s, -1.5 * s, 3.0 * s, -3.0 * s):
                    placements.append((x_left, Q[1] + dy, [Q[0], Q[1] + dy]))
            else:                                               # выноска вертикальна: рамка сбоку от её конца
                placements = [(Q[0] + 2.0, Q[1], [Q[0] + 2.0, Q[1]]), (Q[0] - 2.0 - W, Q[1], [Q[0] - 2.0, Q[1]])]
            for x_left, yc, bend in placements:
                box = (x_left, yc - 0.5 * s, x_left + W, yc + 0.5 * s)
                path = [P, Q] + ([bend] if bend is not None else [])
                if not _free(boxes, box) or _busy(b, box) or _crosses(b, P, Q)                         or _path_blocked(b, boxes, path, tip_clear=style.arrow_len, lines=strict):
                    continue
                own = owner_fn()
                _fcf_draw(b, style, fp, boxes, own, fcf, x_left, yc, h)
                _arrow(b, style, own, P, [-n[0], -n[1]])
                _line(b, own, P, Q)
                if bend is not None:
                    _line(b, own, Q, bend)
                return True
    return False
