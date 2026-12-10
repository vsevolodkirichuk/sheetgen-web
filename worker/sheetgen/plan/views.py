# -*- coding: utf-8 -*-
"""
Выбор видов. Тело сначала ставится в каноническое положение (главный вид — взгляд вдоль −Y, широкая сторона по X),
после этого кадры видов фиксированы и совпадают с FORMATS.md тимлида:
    front: наблюдатель в −Y;  top: в +Z;  left (вид слева): в −X;  right: в +X.
Логика главного вида перенесена из cad-3dto2d (choose_view_frames) и дополнена телами вращения (ось по X).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..geom import brep, features, hlr, occ_io, section

Vec3 = tuple[float, float, float]

FRAMES: dict[str, tuple[Vec3, Vec3]] = {        # kind → (z на наблюдателя, x вправо)
    "front": ((0, -1, 0), (1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "left": ((-1, 0, 0), (0, -1, 0)),
    "right": ((1, 0, 0), (0, 1, 0)),
}
_AX = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass
class ViewGeom:
    id: str                       # V_front, V_top, V_left, V_AA …
    kind: str                     # front | top | left | right | section
    z: Vec3
    x: Vec3
    prims: list[dict]             # примитивы вида, мм, с полем "eid"
    marks: list[dict]             # заготовки осевых: {"kind": "cross", "c", "r"} | {"kind": "axis", "p0", "p1"}
    bbox: tuple
    base_kind: str = ""           # для разреза: на месте какого вида он стоит
    depth: float | None = None    # для разреза: положение плоскости вдоль z
    parent: str | None = None     # вид, на котором рисуется след секущей плоскости
    label: str | None = None
    meta: dict = field(default_factory=dict)


def canonical_pose(shape):
    """Повернуть тело: главный вид смотрит вдоль −Y, по X идёт ось вращения либо самая широкая сторона."""
    shape = brep.align_to_frame(shape, brep.principal_frame(shape))
    box = occ_io.bbox(shape)
    ext = [box[3 + i] - box[i] for i in range(3)]
    cyls = brep.cylinders(shape)
    rot_axis = _rotation_axis(cyls, ext)
    if rot_axis is None:
        rot_axis = brep.revolution_axis(shape, ext)              # профиль из дуг: полных цилиндров нет
    if rot_axis is not None:
        ax_x = rot_axis
        rest = [i for i in range(3) if i != ax_x]
        ax_y = rest[0]
    else:
        areas = brep.planar_area_by_axis(shape)
        front = max(areas, key=lambda k: areas[k])
        if areas[front] <= 0:
            front = min(range(3), key=lambda i: ext[i])
        view_area = lambda a: [ext[i] for i in range(3) if i != a][0] * [ext[i] for i in range(3) if i != a][1]
        best = max(range(3), key=view_area)
        if view_area(front) < 0.75 * view_area(best):
            front = best
        ax_y = front
        rest = [i for i in range(3) if i != ax_y]
        ax_x = rest[0] if ext[rest[0]] >= ext[rest[1]] else rest[1]
    ax_z = 3 - ax_x - ax_y
    ex, ey = _AX[ax_x], _AX[ax_y]
    ez = (ex[1] * ey[2] - ex[2] * ey[1], ex[2] * ey[0] - ex[0] * ey[2], ex[0] * ey[1] - ex[1] * ey[0])
    assert abs(abs(ez[ax_z]) - 1.0) < 1e-9
    shape = brep.align_to_frame(shape, (ex, ey, ez)) if (ax_x, ax_y) != (0, 1) else shape
    return shape, rot_axis is not None


def _axes_to_show(cyls, size: float) -> set:
    """Направления осей отверстий, ради которых стоит держать вид. Мелкие и одиночные отверстия вид не требуют:
    их образмеривают выноской на том виде, где они и так видны."""
    # Раньше мелкие отверстия (радиус < 2 % габарита) вида не требовали — предполагалось, что их образмерят
    # выноской там, где они видны. Но сбоку отверстие видно только штриховыми образующими (или не видно вовсе,
    # если штриховые выключены), и замер на 150 деталях показал: 23 из 39 необразмеренных диаметров — отверстия,
    # у которых нет вида вдоль оси. Теперь вид нужен на каждое направление полных отверстий.
    # Но вид на КАЖДОЕ направление обходился дорого: вид вдоль вала с десятью поперечными отверстиями считался в
    # HLR больше часа (p04722). Мелкие отверстия, видимые сбоку, теперь получают ⌀ между образующими, так что вид
    # нужен направлению с заметными отверстиями: радиус от 1 % габарита и вес не меньше 5 % главного направления.
    weight: dict[int, float] = {}
    for c in cyls:
        if not c.internal or c.conical or not c.full or c.radius < 0.01 * size:
            continue
        k = max(range(3), key=lambda i: abs(c.axis[i]))
        if abs(c.axis[k]) < 0.999:
            continue
        weight[k] = weight.get(k, 0.0) + c.radius * max(c.v_max - c.v_min, 1e-6)
    if not weight:
        return set()
    top = max(weight.values())
    return {k for k, w in weight.items() if w >= 0.05 * top}


DATUM_GLYPHS = set("ABCАВС")                                     # латиница баз и кириллица того же вида


def _free_letter(style, i: int) -> str:
    """i-я буква разрезов и выносных, которая не совпадает по начертанию с буквами баз A, B, C: «A» у базы и
    «А-А» у разреза на одном листе ГОСТ 2.308 и 2.305 запрещают (одна буква — одно обозначение)."""
    free = [q for q in style.letters if q not in DATUM_GLYPHS]
    return free[i] if i < len(free) else style.letters[i]


def _lost_in_section(cyls, z, depth: float) -> int:
    """Сколько отверстий вдоль взгляда разрез на глубине depth срежет целиком (они в отброшенной половине)."""
    k = max(range(3), key=lambda i: abs(z[i]))
    sign = 1.0 if z[k] > 0 else -1.0
    plane = sign * depth
    n = 0
    for c in cyls:
        if not c.internal or c.conical or not c.full or abs(c.axis[k]) < 0.999:
            continue
        a, b = sorted((c.point[k] + c.axis[k] * c.v_min, c.point[k] + c.axis[k] * c.v_max))
        if (sign > 0 and a >= plane - 1e-6) or (sign < 0 and b <= plane + 1e-6):
            n += 1
    return n


def _rotation_axis(cyls, ext) -> int | None:
    """Ось тела вращения: вдоль неё идут полные наружные цилиндры, покрывающие почти весь габарит, и
    поперечные размеры равны между собой."""
    for k in range(3):
        # полный — по охвату окружности, а не по сумме углов кусков: наружная дуга R18 коуша p04460, разрезанная
        # канавкой на две полосы по 180°, в сумме давала «полный цилиндр» и деталь уходила в тела вращения
        outer = [c for c in cyls if c.full and c.angle_cover >= 5.5 and not c.internal and abs(c.axis[k]) > 0.999]
        if not outer:
            continue
        rmax = max(c.radius for c in outer)
        others = [ext[i] for i in range(3) if i != k]
        if abs(others[0] - others[1]) < 0.02 * max(others) and abs(2 * rmax - max(others)) < 0.05 * max(others):
            return k
    return None


def build_views(shape, rotational: bool, style, rng: random.Random, poly: bool = False) -> tuple[list[ViewGeom], dict]:
    box = occ_io.bbox(shape)
    size = max(box[3 + i] - box[i] for i in range(3))
    cyls = brep.cylinders(shape)
    try:
        rib_walls = features.ribs(shape, size)               # рёбра: в продольном разрезе их не штрихуют
    except Exception:
        rib_walls = []

    kinds = ["front"]
    side = "left" if style.projection == "first" else "right"
    if rotational:
        kinds += [side] if rng.random() < 0.8 else []            # вид с торца; вид сверху у тела вращения повторяет главный
    else:
        second = "top" if rng.random() < 0.6 else side
        kinds.append(second)
        if rng.random() < 0.35:
            kinds.append(side if second == "top" else "top")

    # Отверстие читается только на виде, вдоль оси которого смотрит наблюдатель: там оно окружность с ⌀ и
    # центром. Если все оси отверстий смотрят в одну сторону, двух видов хватает; если в разные — нужен вид на
    # каждое направление, иначе часть элементов не образмерить ниоткуда. Число видов должно определяться
    # деталью, а не жребием.
    need = _axes_to_show(cyls, size)
    for k in ("front", "top", "left" if style.projection == "first" else "right"):
        ax = max(range(3), key=lambda i: abs(FRAMES[k][0][i]))
        if ax in need and not any(max(range(3), key=lambda i: abs(FRAMES[q][0][i])) == ax for q in kinds):
            kinds.append(k)

    # разрез ставится на место одного из видов, если внутри есть что показывать
    sec_kind, sec = None, None
    options = []
    rot_axis = max((c for c in cyls if c.full and abs(c.axis[0]) > 0.999), default=None,
                   key=lambda c: (not c.internal, c.radius)) if rotational else None
    for k in (["front"] if rotational else list(kinds)):
        ch = section.choose_depth(cyls, box, FRAMES[k][0], shape)
        if rot_axis is not None:
            # тело вращения режут только по оси: плоскость через радиальное отверстие проходила в стенке, и ствол
            # в разрезе выходил сплошной штриховкой без канала
            z_ = FRAMES[k][0]
            kz = max(range(3), key=lambda i: abs(z_[i]))
            ch = ((1.0 if z_[kz] > 0 else -1.0) * rot_axis.point[kz], ch[1] if ch else 0.0)
        if ch is not None:
            options.append((-_lost_in_section(cyls, FRAMES[k][0], ch[0]), ch[1], k, ch[0]))
    # У полой детали разрез не вопрос вкуса: без него вся внутренняя геометрия остаётся штриховой, а штриховку
    # никто не образмеривает — лист выходит нечитаемым и неизготовимым. Глубокое внутреннее отверстие делает
    # разрез обязательным.
    hollow = any(c.internal and not c.conical and (c.v_max - c.v_min) >= 0.3 * size for c in cyls)
    if options and (hollow or rng.random() < (0.85 if rotational else 0.6)):
        # Разрез заменяет вид своего направления и отбрасывает половину детали со стороны наблюдателя, а штриховых
        # в разрезе нет. Отверстия вдоль взгляда, целиком лежащие в отброшенной половине, пропадают с листа вместе
        # с ⌀ и положением. Поэтому сначала — вариант, который отверстий не теряет, и только потом — самый глубокий.
        _, _, sec_kind, depth = max(options)
        parent = next((k for k in kinds if k != sec_kind), None)
        if parent is None:                                # разрезу нужен вид, на котором виден след плоскости
            parent = side if (rotational or sec_kind == "top") else "top"
            kinds.append(parent)
        sec = (sec_kind, depth, parent)

    views: list[ViewGeom] = []
    from ..geom.merge import _plen
    seen = {"visible": 0.0, "hidden": 0.0}                     # длины рёбер до фильтра штриховых: признак полости
    for k in kinds:
        z, x = FRAMES[k]
        if sec and k == sec[0]:
            prims = section.make_section(shape, z, x, sec[1], box, size, poly=poly, ribs=rib_walls, rot_axis=_axis_of(rot_axis))
            if prims is None and rot_axis is None:
                # плоскость через середину паза на части тел не режется (коллектор p01975): тогда — прежнее место,
                # через ось отверстия, лишь бы разрез был
                alt = section.choose_depth(cyls, box, z)
                if alt is not None and abs(alt[0] - sec[1]) > 1e-6:
                    prims = section.make_section(shape, z, x, alt[0], box, size, poly=poly, ribs=rib_walls)
                    if prims is not None:
                        sec = (sec[0], alt[0], sec[2])
            ex_ = getattr(style, "extra", {})
            p_half = ex_.get("p_half", 0.5 if style.standard == "GOST" else 0.3)
            if prims is not None and rotational and k == "front" and rng.random() < p_half:
                # соединение половины вида с половиной разреза: граница — ось, обозначения секущей не нужно (ГОСТ 2.305)
                ac = max((c for c in cyls if c.full and abs(c.axis[0]) > 0.999), default=None,
                 key=lambda c: (not c.internal, c.radius))      # ось вращения — самый большой наружный цилиндр, а не отверстие фланца
                v0 = hlr.to_view_2d(ac.point, z, x)[1] if ac else 0.0
                outer = [q for q in hlr.project(shape, z, x, size, poly=poly, smooth=style.show_smooth) if q["style"] == "visible"]
                half = clip_halfplane(outer, v0, True) + clip_halfplane(prims, v0, False)
                hv = _view("V_front", "section", z, x, half, cyls, base_kind="front", depth=sec[1], parent=None, label=None)
                hv.meta["half"] = True
                hv.meta["half_v"] = float(v0)                  # граница вида и разреза — ось вращения (для эталона)
                views.append(hv)
                continue
            if prims is not None:
                prims = _snap_to_cylinders(prims, cyls, z, x, size, poly=poly)
                letter = _free_letter(style, 0)
                views.append(_view(f"V_{letter}{letter}", "section", z, x, prims, cyls, base_kind=k, depth=sec[1],
                                   parent=f"V_{sec[2]}", label=letter))
                continue
        raw = hlr.project(shape, z, x, size, poly=poly, smooth=style.show_smooth)
        raw_poly = poly
        if not poly and hlr.prims_bbox(raw) is None:
            # точный HLR на части тел отдаёт пустую проекцию, полигональный на тех же телах работает
            raw = hlr.project(shape, z, x, size, poly=True, smooth=style.show_smooth)
            raw_poly = True
        prims = _snap_to_cylinders(raw, cyls, z, x, size, poly=raw_poly)
        for q in prims:
            if q.get("style") in seen and q["type"] in ("line", "arc", "circle", "polyline"):
                seen[q["style"]] += _plen(q)
        if not style.show_hidden:
            prims = [p for p in prims if p["style"] != "hidden"]
        views.append(_view(f"V_{k}", k, z, x, prims, cyls, base_kind=k))
    # Полость, которую не выдал признак «длинное внутреннее отверстие» (ступица колеса, сплайновая полость поршня),
    # видна по факту: штриховых рёбер больше 30 % всех. Без разреза внутреннее остаётся штриховым и не образмеривается
    # (M8; проверка глазами назвала это второй по частоте причиной неизготовимого листа).
    if sec is None and seen["hidden"] > 0.3 * (seen["hidden"] + seen["visible"]):
        if not options:                                          # полость без цилиндров (поршень, литой корпус): через середину
            z0 = FRAMES["front"][0]
            k0 = max(range(3), key=lambda i: abs(z0[i]))
            sg = 1.0 if z0[k0] > 0 else -1.0
            options = [(0, 0.0, "front", sg * 0.5 * (box[k0] + box[3 + k0]))]
        _, _, k_s, depth_s = max(options)
        i_s = next((i for i, v in enumerate(views) if v.base_kind == k_s), None)
        parent = next((v.base_kind for v in views if v.base_kind != k_s), None)
        if i_s is not None and parent is not None:
            z, x = FRAMES[k_s]
            prims = section.make_section(shape, z, x, depth_s, box, size, poly=poly, ribs=rib_walls, rot_axis=_axis_of(rot_axis))
            if prims is None and rot_axis is None:
                alt = section.choose_depth(cyls, box, z)             # то же: прежнее место, если новое не режется
                if alt is not None and abs(alt[0] - depth_s) > 1e-6:
                    prims = section.make_section(shape, z, x, alt[0], box, size, poly=poly, ribs=rib_walls)
                    if prims is not None:
                        depth_s = alt[0]
            if prims is not None:
                prims = _snap_to_cylinders(prims, cyls, z, x, size, poly=poly)
                letter = _free_letter(style, 0)
                views[i_s] = _view(f"V_{letter}{letter}", "section", z, x, prims, cyls, base_kind=k_s, depth=depth_s,
                                   parent=f"V_{parent}", label=letter)
                sec = (k_s, depth_s, parent)
    if rng.random() < getattr(style, "extra", {}).get("p_iso", 0.05):   # изометрия в углу листа: без размеров, в стадию 3 не идёт
        k = 3 ** -0.5
        zi, xi = (k, -k, k), (2 ** -0.5, 2 ** -0.5, 0.0)
        prims = [p for p in hlr.project(shape, zi, xi, size, poly=poly, smooth=True) if p["style"] == "visible"]
        iso = _view("V_iso", "iso", zi, xi, prims, [], base_kind="iso")
        iso.marks = []
        views.append(iso)
    views = [v for v in views if v.bbox is not None]            # HLR изредка отдаёт пустую проекцию: такой вид не рисуем
    ex = getattr(style, "extra", {})
    # длинную тонкую деталь (профиль, вал, рейка) чертят с разрывом всегда: иначе ради длины весь лист уходит в мелкий
    # масштаб, и сечение нечитаемо
    ext_ = sorted(box[3 + i] - box[i] for i in range(3))
    slender = ext_[2] > 6.0 * max(ext_[1], 1e-6)
    if rng.random() < ex.get("p_break", 0.6) or slender:
        _find_break(views, size)
    # Выносной элемент размеров не получает (планировщик ставит их на основные виды), а выносной элемент без
    # единого размера — ошибка листа (отмечена проверкой глазами на 5 листах из 40). Пока размеры на него не
    # переносятся, по умолчанию он не строится.
    roll = rng.random()                                         # бросок остаётся: иначе сдвинутся все следующие решения
    if ex.get("detail_with_dims") and roll < ex.get("p_detail", 0.25):
        det = _find_detail(views, size, style)
        if det is not None:
            views.append(det)
    if not views or views[0].base_kind != "front":
        raise RuntimeError("пустая проекция главного вида")
    for v in views:
        if v.parent and v.parent not in {q.id for q in views}:
            v.parent = None
    info = {"bbox": box, "size": size, "rotational": rotational, "n_cyl": len(cyls)}
    return views, info


def _snap_to_cylinders(prims: list, cyls, z, x, size: float, poly: bool = False) -> list:
    """Кромка отверстия, выходящего на кривую поверхность, в проекции вдоль оси отверстия — точная окружность, но HLR
    отдаёт её сплайном. Ломаная, все точки которой лежат на окружности цилиндра МОДЕЛИ, заменяется дугой: иначе у
    такого отверстия нет ни ⌀, ни центра. Подгонка окружности «вслепую» давала ложные дуги, поэтому сверяемся с телом.

    poly=True — проекция полигональным HLR: там вообще все окружности приходят россыпью хорд (у p00005 в разрезе
    2103 отрезка по 0,2 мм и ни одной дуги), и лист оставался без единого ⌀ и R. Хорды сначала собираются в дуги."""
    from ..geom.merge import merge_view
    tol = max(size * 3e-4, 0.01)
    face_on = [(hlr.to_view_2d(c.point, z, x), c.radius) for c in cyls
               if not c.conical and abs(sum(a * b for a, b in zip(c.axis, z))) > 0.999]
    if not face_on:
        return prims
    changed = False
    if poly:
        prims, changed = _chords_to_arcs(prims, face_on, max(size * 2e-3, 0.02))
    out = []
    for p in prims:
        if p["type"] != "polyline" or len(p["pts"]) < 4:
            out.append(p)
            continue
        # концы ломаной сварка (geom/merge.weld) могла сдвинуть к соседнему ребру на радиус сварки — с окружностью
        # сверяются внутренние точки, концы — с допуском сварки, иначе кромка отверстия перестаёт узнаваться
        weld_tol = max(size * 8e-4, 8e-3) + tol
        hit = next(((c0, r) for c0, r in face_on if all(abs(math.dist(q, c0) - r) < tol for q in p["pts"][1:-1])
                    and all(abs(math.dist(q, c0) - r) < weld_tol for q in (p["pts"][0], p["pts"][-1]))), None)
        if hit is None:
            out.append(p)
            continue
        c0, r = hit
        ang = [math.degrees(math.atan2(q[1] - c0[1], q[0] - c0[0])) for q in p["pts"]]
        turn = sum(((b - a + 180.0) % 360.0) - 180.0 for a, b in zip(ang, ang[1:]))
        base = {k: v for k, v in p.items() if k not in ("type", "pts")}
        if abs(turn) > 359.0:
            out.append({"type": "circle", "c": list(c0), "r": r, **base})
        elif abs(turn) > 1.0:
            a0, a1 = (ang[0], ang[-1]) if turn > 0 else (ang[-1], ang[0])
            out.append({"type": "arc", "c": list(c0), "r": r, "a0": a0 % 360.0, "a1": a1 % 360.0, **base})
        changed = True
    if not changed:
        return prims
    regions = [p for p in out if p["type"] == "hatch_region"]
    return merge_view([p for p in out if p["type"] != "hatch_region"], size) + regions


def _chords_to_arcs(prims: list, face_on: list, defl: float) -> tuple[list, bool]:
    """Хорды полигонального HLR, лежащие на окружности цилиндра модели, → дуги и окружности.

    Хорда узнаётся строго: оба конца на окружности (с допуском на прогиб сетки defl) и длина не больше хорды,
    которую даёт такой прогиб. Длинный отрезок с концами на окружности — это настоящая лыска, он остаётся."""
    tol = 1.2 * defl
    groups: dict[tuple, list] = {}
    rest = []
    for p in prims:
        if p["type"] != "line":
            rest.append(p)
            continue
        a, b = p["p0"], p["p1"]
        L = math.dist(a, b)
        hit = None
        for i, (c0, r) in enumerate(face_on):
            if abs(math.dist(a, c0) - r) < tol and abs(math.dist(b, c0) - r) < tol                     and L <= max(2.6 * math.sqrt(2.0 * r * defl), 0.35 * r) and L < 1.2 * r:
                hit = i
                break
        if hit is None:
            rest.append(p)
        else:
            groups.setdefault((hit, p.get("style"), p.get("edge")), []).append(p)
    if not groups:
        return _chain_chords(rest, defl), True
    out = _chain_chords(rest, defl)
    for (i, style, edge), chords in groups.items():
        c0, r = face_on[i]
        ang = lambda q: math.degrees(math.atan2(q[1] - c0[1], q[0] - c0[0])) % 360.0
        # интервалы по углу: хорда покрывает дугу между углами своих концов (меньшую из двух)
        ivs = []
        for p in chords:
            a0, a1 = ang(p["p0"]), ang(p["p1"])
            if (a1 - a0) % 360.0 > 180.0:
                a0, a1 = a1, a0
            span = (a1 - a0) % 360.0
            if a0 + span <= 360.0:
                ivs.append((a0, a0 + span))
            else:
                ivs += [(a0, 360.0), (0.0, a0 + span - 360.0)]
        ivs.sort()
        merged = []
        for s0, s1 in ivs:
            if merged and s0 <= merged[-1][1] + 0.5:
                merged[-1][1] = max(merged[-1][1], s1)
            else:
                merged.append([s0, s1])
        if len(merged) >= 2 and merged[0][0] <= 0.5 and merged[-1][1] >= 359.5:     # склейка через 0°
            first = merged.pop(0)
            merged[-1][1] = first[1] + 360.0
        base = {k: v for k, v in chords[0].items() if k not in ("type", "p0", "p1")}
        for s0, s1 in merged:
            if s1 - s0 >= 359.0:
                out.append({**base, "type": "circle", "c": list(c0), "r": r})
            else:
                out.append({**base, "type": "arc", "c": list(c0), "r": r, "a0": s0 % 360.0, "a1": s1 % 360.0})
    return out, True


def _chain_chords(prims: list, defl: float) -> list:
    """Оставшиеся хорды полигонального HLR (очерки скруглений сбоку, конусы, сплайны) → ломаные. Цепочка идёт
    через узлы, где сходятся ровно две короткие хорды одного стиля с плавным поворотом (< 25°). Настоящее короткое
    ребро — фаска — стыкуется с соседями под большим углом и остаётся отрезком."""
    short = 12.0 * defl
    lines = [p for p in prims if p["type"] == "line" and math.dist(p["p0"], p["p1"]) <= short]
    if len(lines) < 3:
        return prims
    ids = {id(p) for p in lines}
    rest = [p for p in prims if id(p) not in ids]
    key = lambda q: (round(q[0] / (0.01 * defl)), round(q[1] / (0.01 * defl)))
    node: dict[tuple, list] = {}
    for n, p in enumerate(lines):
        node.setdefault((key(p["p0"]), p.get("style")), []).append(n)
        node.setdefault((key(p["p1"]), p.get("style")), []).append(n)
    used = [False] * len(lines)

    def smooth(pts_a, pts_b) -> bool:
        ux, uy = pts_a[1][0] - pts_a[0][0], pts_a[1][1] - pts_a[0][1]
        vx, vy = pts_b[1][0] - pts_b[0][0], pts_b[1][1] - pts_b[0][1]
        la, lb = math.hypot(ux, uy), math.hypot(vx, vy)
        return la > 0 and lb > 0 and (ux * vx + uy * vy) / (la * lb) > math.cos(math.radians(25.0))

    def grow(path, st):
        while True:
            nb = node.get((key(path[-1]), st), [])
            if len(nb) != 2:
                return path
            m = next((q for q in nb if not used[q]), None)
            if m is None:
                return path
            a, b = lines[m]["p0"], lines[m]["p1"]
            if key(b) == key(path[-1]):
                a, b = b, a
            if not smooth([path[-2], path[-1]], [a, b]):
                return path
            used[m] = True
            path = path + [list(b)]

    out = rest
    for n, p in enumerate(lines):
        if used[n]:
            continue
        used[n] = True
        st = p.get("style")
        path = grow([list(p["p0"]), list(p["p1"])], st)
        path = grow(path[::-1], st)
        if len(path) >= 3:
            out.append({**{k: v for k, v in p.items() if k not in ("type", "p0", "p1")}, "type": "polyline", "pts": path})
        else:
            out.append(p)
    return out


def _view(vid, kind, z, x, prims, cyls, **kw) -> ViewGeom:
    name = vid[2:].lower()
    for i, p in enumerate(prims):
        p["eid"] = f"{name}.e{i + 1}"
    bb = hlr.prims_bbox(prims)
    return ViewGeom(id=vid, kind=kind, z=z, x=x, prims=prims, marks=_center_marks(cyls, z, x, bb, kw.get("depth")),
                    bbox=bb, **kw)


def _center_marks(cyls, z, x, bb, depth) -> list[dict]:
    """Перекрестья у окружностей, видимых с торца, и осевые у цилиндров, видимых сбоку. Только полные цилиндры:
    дуга скругления профиля — не ось. Перенесено из cad-3dto2d/_centerlines."""
    crosses: dict[tuple, float] = {}
    axes: list[tuple] = []
    span = max(bb[2] - bb[0], bb[3] - bb[1]) if bb else float("inf")
    for c in cyls:
        if not c.full:
            continue
        if c.radius > 0.6 * span:
            # Цилиндр радиусом больше самого вида (почти плоская грань, смоделированная цилиндром R2700 у винта
            # длиной 34 мм): окружность на виде не нарисовать, а крест с плечами в радиус раздувал габарит вида
            # до 55 м, и раскладка уводила лист в 1:20 с видом в 2 мм.
            continue
        align = abs(sum(a * b for a, b in zip(c.axis, z)))
        if align > 0.95:
            q = hlr.to_view_2d(c.point, z, x)
            key = (round(q[0], 2), round(q[1], 2))
            crosses[key] = max(crosses.get(key, 0.0), c.radius)
        elif align < 0.05:
            if depth is not None and abs(sum(a * b for a, b in zip(c.point, z)) - depth) > c.radius:
                continue                                   # в разрезе ось только у того, что попало в плоскость
            p0, p1 = (hlr.to_view_2d(p, z, x) for p in c.axis_points())
            p0, p1 = _clamp(p0, p1, bb)
            if p0 is None:
                continue
            axes.append((p0, p1))
    out = [{"kind": "cross", "c": [cx, cy], "r": r} for (cx, cy), r in crosses.items()]
    out += [{"kind": "axis", "p0": list(a), "p1": list(b)} for a, b in _dedupe_axes(axes)]
    return out


def _dedupe_axes(segs):
    """Соосные цилиндры (цековки) дают одну ось: объединить коллинеарные перекрывающиеся отрезки."""
    out: list[list] = []
    for a, b in segs:
        horiz = abs(b[0] - a[0]) >= abs(b[1] - a[1])
        lo, hi = sorted((a[0], b[0])) if horiz else sorted((a[1], b[1]))
        c = a[1] if horiz else a[0]
        for item in out:
            if item[0] == horiz and abs(item[1] - c) < 0.05:
                item[2], item[3] = min(item[2], lo), max(item[3], hi)
                break
        else:
            out.append([horiz, c, lo, hi])
    return [((lo, c), (hi, c)) if horiz else ((c, lo), (c, hi)) for horiz, c, lo, hi in out]


def _len(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _clamp(a, b, bb):
    """Отрезок a–b, обрезанный рамкой вида (Лианг–Барски): параметрический диапазон грани бывает длиннее тела."""
    if bb is None:
        return a, b
    x0, y0, x1, y1 = bb
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return None, None
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None, None
    return (a[0] + t0 * dx, a[1] + t0 * dy), (a[0] + t1 * dx, a[1] + t1 * dy)


# ------------------------------------------------------------ вид с разрывом

def _find_break(views: list, size: float) -> None:
    """Длинная деталь с однообразной серединой: на видах, где длина идёт по горизонтали, вырезается интервал (a, b).
    Внутри интервала допускаются только горизонтальные линии, проходящие его насквозь. Интервал общий для всех
    таких видов, иначе они перестанут совпадать по x."""
    long_views = [v for v in views if v.kind != "iso" and abs(v.x[0]) > 0.999]
    if not long_views:
        return
    x0 = min(v.bbox[0] for v in long_views)
    x1 = max(v.bbox[2] for v in long_views)
    height = max(v.bbox[3] - v.bbox[1] for v in long_views)
    length = x1 - x0
    if length < 3.0 * height:
        return
    tol = size * 1e-4
    blocked: list[tuple] = []
    for v in long_views:
        for p in v.prims:
            if p["type"] == "line" and abs(p["p0"][1] - p["p1"][1]) < tol:
                blocked += [(p["p0"][0], p["p0"][0]), (p["p1"][0], p["p1"][0])]     # концы горизонтали — события, сама она нет
                continue
            bb = hlr.prims_bbox([p])
            if bb:
                blocked.append((bb[0], bb[2]))
        for m in v.marks:
            if m["kind"] == "cross":
                blocked.append((m["c"][0] - m["r"], m["c"][0] + m["r"]))
    blocked.sort()
    best, reach = None, x0
    for lo, hi in blocked:
        if lo - reach > (best[1] - best[0] if best else 0.0):
            best = (reach, lo)
        reach = max(reach, hi)
    if best is None or best[1] - best[0] < 0.4 * length:
        return
    margin = 0.06 * length
    a, b = best[0] + margin, best[1] - margin
    for v in long_views:
        v.meta["break"] = (a, b, 0.035 * length)                  # (начало, конец, видимый зазор) в координатах вида


# ---------------------------------------------------------- выносной элемент

def _find_detail(views: list, size: float, style) -> "ViewGeom | None":
    """Мелкий элемент (малое скругление, короткая фаска) выносится в увеличенном масштабе: область-круг на родителе."""
    best = None
    for v in views:
        if v.kind not in ("front", "top", "left", "right", "section"):
            continue
        for p in v.prims:
            if p.get("style") != "visible":
                continue
            if p["type"] == "arc" and p["r"] < 0.02 * size:
                feat, c = p["r"], p["c"]
            elif p["type"] == "line" and abs(p["p0"][0] - p["p1"][0]) > 1e-6 and abs(p["p0"][1] - p["p1"][1]) > 1e-6:
                feat = math.dist(p["p0"], p["p1"])
                c = [0.5 * (p["p0"][0] + p["p1"][0]), 0.5 * (p["p0"][1] + p["p1"][1])]
                if feat > 0.025 * size:
                    continue
            else:
                continue
            if best is None or feat < best[0]:
                best = (feat, list(c), v)
    if best is None:
        return None
    feat, c, parent = best
    if parent.meta.get("break") and parent.meta["break"][0] - 0.1 * size < c[0] < parent.meta["break"][1] + 0.1 * size:
        return None
    rad = max(5.0 * feat, 0.035 * size)
    prims = _clip_to_circle(parent.prims, c, rad)
    if len(prims) < 2:
        return None
    letter = _free_letter(style, 1)
    det = _view(f"V_det{letter}", "detail", parent.z, parent.x, prims, [], base_kind="detail", parent=parent.id, label=letter)
    det.bbox = (c[0] - rad, c[1] - rad, c[0] + rad, c[1] + rad)
    det.meta.update(center=c, radius=rad)
    parent.meta.setdefault("details", []).append({"c": c, "r": rad, "label": letter, "eid": f"{parent.id[2:].lower()}.det1"})
    return det


def _clip_to_circle(prims: list, c, rad: float) -> list:
    out = []
    for p in prims:
        if p["type"] == "hatch_region":
            continue
        base = {"style": p["style"], "edge": p.get("edge", "sharp"), "src_eid": p.get("eid")}
        if p["type"] == "line":
            (x0, y0), (x1, y1) = p["p0"], p["p1"]
            dx, dy, fx, fy = x1 - x0, y1 - y0, x0 - c[0], y0 - c[1]
            A, B, C = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - rad * rad
            disc = B * B - 4 * A * C
            if A < 1e-18 or disc <= 0:
                continue
            t0, t1 = max(0.0, (-B - math.sqrt(disc)) / (2 * A)), min(1.0, (-B + math.sqrt(disc)) / (2 * A))
            if t1 - t0 > 1e-6:
                out.append({"type": "line", "p0": [x0 + dx * t0, y0 + dy * t0], "p1": [x0 + dx * t1, y0 + dy * t1], **base})
            continue
        pts = hlr.arc_points({**p, "a0": 0.0, "a1": 360.0}, 360) if p["type"] == "circle" else \
            hlr.arc_points(p, 360) if p["type"] == "arc" else p["pts"]
        if p["type"] == "circle":
            pts = pts + pts[:1]
        run: list = []
        for q in pts + [None]:
            if q is not None and math.dist(q, c) <= rad:
                run.append(list(q))
                continue
            if len(run) >= 2:
                out.append({"type": "polyline", "pts": run, **base})
            run = []
    return out


# ------------------------------------------------- половина вида + половина разреза

def _axis_of(c) -> tuple | None:
    """Ось тела вращения для запасного разреза (section._plane_section): (точка, направление)."""
    return (tuple(c.point), tuple(c.axis)) if c is not None else None


def clip_halfplane(prims: list, v0: float, upper: bool) -> list:
    """Часть примитивов по одну сторону горизонтали v = v0 (upper: v ≥ v0). Отрезки и дуги режутся точно."""
    sgn = 1.0 if upper else -1.0
    inside = lambda q: sgn * (q[1] - v0) >= -1e-9
    out = []
    for p in prims:
        t = p["type"]
        if t == "line":
            a, b = p["p0"], p["p1"]
            if inside(a) and inside(b):
                out.append(p)
            elif inside(a) != inside(b):
                k = (v0 - a[1]) / (b[1] - a[1])
                m = [a[0] + k * (b[0] - a[0]), v0]
                q = dict(p)
                q["p0"], q["p1"] = (a, m) if inside(a) else (m, b)
                if math.dist(q["p0"], q["p1"]) > 1e-6:
                    out.append(q)
        elif t in ("circle", "arc"):
            c, r = p["c"], p["r"]
            a0, a1 = (0.0, 360.0) if t == "circle" else (p["a0"], p["a0"] + ((p["a1"] - p["a0"]) % 360.0 or 360.0))
            cuts = [a0, a1]
            if abs(v0 - c[1]) < r:
                base = math.degrees(math.asin((v0 - c[1]) / r))
                for ang in (base, 180.0 - base):
                    for kk in (-1, 0, 1, 2):
                        a = ang + 360.0 * kk
                        if a0 < a < a1:
                            cuts.append(a)
            cuts = sorted(set(cuts))
            for s0, s1 in zip(cuts, cuts[1:]):
                am = math.radians(0.5 * (s0 + s1))
                if s1 - s0 > 1e-6 and inside([c[0] + r * math.cos(am), c[1] + r * math.sin(am)]):
                    if t == "circle" and s1 - s0 >= 359.999:
                        out.append(p)
                    else:
                        out.append({**{k2: v for k2, v in p.items() if k2 != "type"}, "type": "arc", "a0": s0 % 360.0, "a1": s1 % 360.0})
        elif t == "polyline":
            run = []
            pts = p["pts"]
            for a, b in zip(pts, pts[1:] + [None]):
                if inside(a):
                    run.append(a)
                if b is not None and inside(a) != inside(b):
                    k = (v0 - a[1]) / (b[1] - a[1])
                    run.append([a[0] + k * (b[0] - a[0]), v0])
                    if inside(a):
                        if len(run) >= 2:
                            out.append({**p, "pts": run})
                        run = []
            if len(run) >= 2:
                out.append({**p, "pts": run})
        elif t == "hatch_region":
            from shapely.geometry import Polygon, box
            try:
                poly = Polygon(p["loops"][0], p["loops"][1:]).buffer(0)
                xs = [q[0] for q in p["loops"][0]]
                ys = [q[1] for q in p["loops"][0]]
                clip = box(min(xs) - 1, v0, max(xs) + 1, max(ys) + 1) if upper else box(min(xs) - 1, min(ys) - 1, max(xs) + 1, v0)
                part = poly.intersection(clip)
                for g in getattr(part, "geoms", [part]):
                    if g.geom_type == "Polygon" and g.area > 0:
                        out.append({"type": "hatch_region", "loops": [list(map(list, g.exterior.coords))] + [list(map(list, r.coords)) for r in g.interiors]})
            except Exception:
                pass
    return [{k2: v for k2, v in q.items() if k2 != "eid"} for q in out]
