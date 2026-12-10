# -*- coding: utf-8 -*-
"""
Эталоны по стадиям конвейера (harness_demo/FORMATS.md) из того же списка примитивов, что и картинка:
  01_vector.json      — примитивы в пикселях растра, y вниз, 11 слоёв;
  02_graph.json       — виды, сущности, размеры с привязками (measures) и ссылками src на примитивы стадии 1;
  03_geometry2d.json  — геометрия видов в мм, координаты — выражения над параметрами (размерами листа);
  pseudo_blueprint.json — виды в формате блока 2, чтобы по листу сразу считалась наша метрика.
Отступления от контракта помечены в README: у ломаных (сплайны, эллипсы) координаты числовые ("numeric": true).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np

from ..draw.render import pixel_size, to_px
from ..plan.dims import view_axes
from ..sheet.compose import dim_text
from .expr import ExprError, evaluate, names, neg

LAYER_01 = {"cutplane_arrow": "thin", "text": None}


def export_all(sheet, views, plan, out_dir: Path, source: dict, shape=None, size: float = 0.0) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    vector = vector_01(sheet)
    graph = graph_02(sheet, views, plan, vector)
    geom = geometry_03(sheet, views, plan, shape, size)
    _dump(out_dir / "01_vector.json", vector)
    _dump(out_dir / "02_graph.json", graph)
    _dump(out_dir / "03_geometry2d.json", geom)
    _dump(out_dir / "pseudo_blueprint.json", pseudo_blueprint(views, source))
    comp = geometry_03.completeness
    return {"n_primitives": len(vector["primitives"]), "n_entities": len(graph["entities"]), "n_dimensions": len(graph["dimensions"]),
            "n_params": len(geom["params"]), "n_inferred": sum(1 for p in geom["params"].values() if p["kind"] == "inferred"),
            "n_loops": sum(len(v["loops"]) for v in geom["views"].values()), "loop_warnings": len(geometry_03.loop_warnings),
            "coords": comp["coords"], "coords_inferred": comp["inferred"],
            # выражений уровней, отклонённых проверкой «вычисляется в нарисованную координату» (склейка уровней)
            "coords_rejected": comp.get("rejected", 0),
            "measures_rebound": getattr(graph_02, "rebound", 0), "angle_sides": dict(getattr(graph_02, "angles", {})),
            "faces": dict(faces_stats),
            "completeness": round(1 - comp["inferred"] / max(1, comp["coords"]), 4)}


def _dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# ------------------------------------------------------------------ стадия 1

def printed_text(sheet):
    """Строка так, как она нарисована: знаки, которых нет в шрифте листа, render заменяет ближайшими (draw/text.py),
    и эталон обязан нести то же, что видит читатель («HRC 40...45», а не «HRC 40…45»)."""
    from ..draw.text import _fallback, printable, resolve_font
    try:
        fp = resolve_font(sheet.style.fonts, getattr(sheet.style, "font_weight", "normal"))
    except Exception:
        return lambda s: s
    return lambda s: printable(s, _fallback(fp, s)) if s else s


def vector_01(sheet) -> dict:
    wpx, hpx = pixel_size(sheet)
    k = wpx / sheet.w                                            # пикселей в мм
    px = lambda q: [round(v, 2) for v in to_px(sheet, q)]
    shown = printed_text(sheet)
    out = []
    for p in sheet.prims:
        t, layer = p["type"], LAYER_01.get(p["layer"], p["layer"])
        q = {"id": p["id"], "type": t, "owner": p.get("owner"), "view": p.get("view")}
        if p.get("owners"):                                  # примитив вобрал двойников и стыки (sheet/drawn.py)
            q["owners"] = list(p["owners"])
        if layer:
            q["layer"] = layer
        if p.get("gaps"):                                    # доли линии, прерванные под размерным числом
            q["gaps"] = p["gaps"]
        if t == "line":
            q.update(p1=px(p["p1"]), p2=px(p["p2"]))
        elif t == "circle":
            q.update(c=px(p["c"]), r=round(p["r"] * k, 2))
        elif t == "arc":                                         # против часовой в мм = по часовой на экране
            a0, a1 = math.radians(p["a0"]), math.radians(p["a1"])
            at = lambda a: [p["c"][0] + p["r"] * math.cos(a), p["c"][1] + p["r"] * math.sin(a)]
            q.update(p1=px(at(a0)), p2=px(at(a1)), r=round(p["r"] * k, 2), large=int((p["a1"] - p["a0"]) % 360.0 > 180.0),
                     sweep=0, c=px(p["c"]))
        elif t == "polyline":
            q.update(pts=[px(w) for w in p["pts"]], closed=False)
        elif t == "arrow":
            q.update(tip=px(p["tip"]), dir=[round(p["dir"][0], 4), round(-p["dir"][1], 4)], len=round(p["len"] * k, 2),
                     w=round(p["len"] * p["w"] / 3.0 * k, 2), layer=layer)
            # форма, как её рисует draw/render._arrow: без неё засечку или точку не восстановить по острию и длине
            shape = p.get("style", "filled")
            q["shape"] = shape
            st_ = sheet.style
            if shape == "tick":
                ang = math.radians(getattr(st_, "tick_angle", 45.0))
                d = p["dir"]
                u = [d[0] * math.cos(ang) - d[1] * math.sin(ang), d[0] * math.sin(ang) + d[1] * math.cos(ang)]
                h = p["len"] * getattr(st_, "tick_len", 0.6)
                q["stroke"] = [px([p["tip"][0] - u[0] * h, p["tip"][1] - u[1] * h]), px([p["tip"][0] + u[0] * h, p["tip"][1] + u[1] * h])]
            elif shape in ("dot", "dot_hollow"):
                q["r"] = round(p["len"] * getattr(st_, "dot_r", 0.22) * k, 2)
            elif shape == "box":
                q["r"] = round(p["len"] * 0.30 * k, 2)
        elif t == "text":
            x0, y0, x1, y1 = p["bbox"]
            a, b = px([x0, y1]), px([x1, y0])
            raw = shown(p["raw"])
            q.update(bbox=[a[0], a[1], round(b[0] - a[0], 2), round(b[1] - a[1], 2)], angle=p["angle"], raw=raw,
                     conf=1.0, role=p.get("role"))
            if raw != p["raw"]:
                q["raw_intended"] = p["raw"]                     # что генератор хотел напечатать
        elif t == "hatch":
            q.update(lines=[[px(a), px(b)] for a, b in p["lines"]], angle=p["angle"], layer="hatch")
        elif t == "symbol":
            x0, y0, x1, y1 = p["bbox"]
            a, b = px([x0, y1]), px([x1, y0])
            q.update(kind=p["kind"], bbox=[a[0], a[1], round(b[0] - a[0], 2), round(b[1] - a[1], 2)],
                     strokes=[[px(w) for w in st] for st in p["strokes"]])
            q.pop("layer", None)
            if "gdt" in p:
                q["gdt"] = p["gdt"]
        out.append(q)
    return {"image": {"file": "sheet.png", "width": wpx, "height": hpx, "px_per_mm": round(k, 5)}, "primitives": out}


# ------------------------------------------------------------------ стадия 2

def graph_02(sheet, views, plan, vector) -> dict:
    by_owner: dict[str, list] = {}
    for p in vector["primitives"]:
        for o in (p.get("owners") or [p.get("owner")]):
            by_owner.setdefault(o, []).append(p)
    # сущность, вобранная примитивом другого слоя (осевая под видимой кромкой), сохраняет свою роль
    absorbed: dict[str, str] = {}
    for p in sheet.prims:
        for o, lay in (p.get("absorbed") or {}).items():
            absorbed.setdefault(o, lay)
    sheet_prim = {p["id"]: p for p in sheet.prims if "id" in p}
    view_type = {q.get("eid"): q["type"] for v in views for q in v.prims if q.get("eid")}
    st = sheet.style
    g_views, entities, relations = [], [], []
    wpx, hpx = pixel_size(sheet)
    for b in sheet.blocks:
        v = b.view
        x0, y0, x1, y1 = (b.geom_bbox[0] + b.origin[0], b.geom_bbox[1] + b.origin[1], b.geom_bbox[2] + b.origin[0], b.geom_bbox[3] + b.origin[1])
        a, c = to_px(sheet, [x0, y1]), to_px(sheet, [x1, y0])
        g_views.append({"id": v.id, "kind": "section" if v.kind == "section" else v.kind, "label": (v.label * 2 if v.label else None),
                        "bbox_px": [round(a[0], 1), round(a[1], 1), round(c[0] - a[0], 1), round(c[1] - a[1], 1)], "scale": b.scale,
                        "parent": v.parent, "src": [p["id"] for p in by_owner.get(v.id, [])]})
        role = {"visible": "outline", "hidden": "hidden", "thin": "thin", "hatch": "hatch", "center": "center", "cutplane": "cutplane",
                "break": "break"}
        seen = set()
        for p in vector["primitives"]:
            for o in (p.get("owners") or [p.get("owner")]):
                if p.get("view") != v.id or not o or o in seen or "." not in str(o) or ".an" in str(o):
                    continue
                seen.add(o)
                src = by_owner[o]
                # свой примитив сущности — тот, где она нарисована своим слоем; вобранная в чужой примитив — по
                # слою, в котором была нарисована (осевая под штриховой остаётся осевой)
                own = [q for q in src if o not in (sheet_prim.get(q["id"], {}).get("absorbed") or {})]
                src = own + [q for q in src if q not in own]
                kind = "region" if src[0]["type"] == "hatch" else src[0]["type"]
                lay = src[0].get("layer")
                if not own and o in absorbed:
                    lay = absorbed[o]
                    kind = view_type.get(o, kind)
                ent = {"id": o, "view": v.id, "type": kind, "role": role.get(lay, "thin"), "src": [s["id"] for s in src]}
                if o in plan.no_dim:
                    ent["no_dim"] = plan.no_dim[o]               # размера нет по замыслу: кромка фаски, торец конуса, очерк
                entities.append(ent)
        if v.kind == "detail" and v.parent:
            region = f"{v.parent[2:].lower()}.det1"
            relations.append({"type": "detail_of", "detail": v.id, "parent": v.parent, "region": region,
                              "src": [p["id"] for p in by_owner.get(region, [])]})
        if v.meta.get("break"):
            name = v.id[2:].lower()
            relations.append({"type": "broken_view", "view": v.id, "break": [f"{name}.br1", f"{name}.br2"],
                              "removed_mm": [round(v.meta["break"][0], 4), round(v.meta["break"][1], 4)]})
        if v.kind == "section" and v.parent:
            cut = f"{v.parent[2:].lower()}.cp1"
            relations.append({"type": "section_of", "section": v.id, "parent": v.parent, "cut": cut,
                              "src": [p["id"] for p in by_owner.get(cut, [])]})
    ortho = [v for v in views if v.kind not in ("iso", "detail")]
    for i, a in enumerate(ortho):
        for c in ortho[i + 1:]:
            shared = {view_axes(a)[0][0], view_axes(a)[1][0]} & {view_axes(c)[0][0], view_axes(c)[1][0]}
            for ax in shared:
                relations.append({"type": "projects", "a": a.id, "b": c.id, "shared_axis": "xyz"[ax]})
    relations += [dict(r) for r in plan.relations]

    dims = []
    shown = printed_text(sheet)
    view_prims = {v.id: [p for p in v.prims if p.get("eid")] for v in views}
    size = max((abs(c) for v in views for c in (v.bbox or ())), default=1.0) if views else 1.0
    rebound = 0
    graph_02.angles = {}
    for d in plan.dims:
        src = [p["id"] for p in by_owner.get(d.id, [])]
        if not src:
            continue                                             # размер не поместился на листе: его нет и в графе
        pv = printed_value(d, st)
        measures, n = _rebind(d, view_prims.get(d.view, []), max(1e-3, 1e-5 * size))
        rebound += n
        angle_from = None
        if d.kind == "angular" and getattr(d, "cone", None):
            graph_02.angles["cone"] = graph_02.angles.get("cone", 0) + 1     # угол конуса: стороны — обе образующие
        elif d.kind == "angular":
            measures, how = _angle_sides(d, measures, view_prims.get(d.view, []), max(1e-3, 1e-5 * size))
            graph_02.angles[how] = graph_02.angles.get(how, 0) + 1
            if how == "horizontal":
                angle_from = "horizontal"                        # вторая сторона — горизонтальная выносная, не ребро
        types = {q["eid"]: q["type"] for q in view_prims.get(d.view, [])}
        for m in measures:
            # крайняя точка дуги или окружности вдоль размера — это касание: в контракте «arc» / «circle»
            if m.get("at") == "extreme" and types.get(m.get("ref")) in ("arc", "circle"):
                m["at"] = types[m["ref"]]
        row = {"id": d.id, "view": d.view, "kind": d.kind,
               # value — число с листа в единицах листа (дюймы у дюймового листа, градусы у углового); точное — value_true, мм
               "value": round(pv[0], 6) if pv else round(d.value, 4), "value_true": round(d.value, 4),
               "dir": d.dir, "count": d.count, "reference": bool(getattr(d, "reference", False)),
               "tol": _tol_text(d, st), "tol_spec": d.tol, "text": shown(dim_text(d, st)), "param": d.param,
               "measures": measures, "src": src, "origin": getattr(d, "origin", "")}
        if d.angle is not None:
            row["angle"] = d.angle
        if angle_from:
            row["from"] = angle_from
        dims.append(row)
        if d.count > 1 and not any(r.get("type") == "pattern" and set(r["of"]) == {m["ref"] for m in d.measures} for r in relations):
            relations.append({"type": "pattern", "kind": "unknown", "count": d.count, "of": [m["ref"] for m in d.measures]})
    graph_02.rebound = rebound
    sheet_owners = ("frame", "notes", "revisions", "general_roughness")
    ignored = [p["id"] for p in vector["primitives"] if p.get("owner") in sheet_owners or ".an" in str(p.get("owner"))]
    annotations = []                                             # расширение контракта: обозначения без места в графе тимлида
    for o, src in by_owner.items():
        if o in sheet_owners[1:] or ".an" in str(o):
            sym = next((q for q in src if q["type"] == "symbol"), None)
            annotations.append({"id": o, "kind": sym["kind"] if sym else o, "view": src[0].get("view"),
                                "text": [q["raw"] for q in src if q["type"] == "text"], "gdt": (sym or {}).get("gdt"),
                                "src": [q["id"] for q in src]})
    meta = sheet.meta
    # технические требования — строками, как напечатаны (контракт: sheet.notes); материал — если он есть в штампе
    notes = [q["raw"] for q in by_owner.get("notes", []) if q["type"] == "text"]
    head = {"title": meta.get("title"), "designation": meta.get("designation"), "scale": meta.get("scale_text"),
            "units": "in" if st.units == "inch" else st.units, "projection": f"{st.projection}-angle",
            "standard": st.standard, "notes": notes}
    mat = meta.get("material")
    if mat and any(q["type"] == "text" and mat in (q.get("raw_intended") or q.get("raw") or "") for q in vector["primitives"]):
        head["material"] = mat                                   # только если материал напечатан на листе
    return {"sheet": head,
            "views": g_views, "entities": entities, "dimensions": dims, "relations": relations, "ignored_src": ignored,
            "annotations": annotations}


def measure_refs(plan, views) -> tuple[set, set]:
    """Сущности с привязками размеров — и как их поставил планировщик, и как их запишет graph_02 (после _rebind и
    _angle_sides): (привязанные концами, все). По ним чистка листа (sheet/drawn.py) не трогает геометрию, из которой
    оценка стадии 2 берёт координату привязки."""
    view_prims = {v.id: [p for p in v.prims if p.get("eid")] for v in views}
    size = max((abs(c) for v in views for c in (v.bbox or ())), default=1.0) if views else 1.0
    eps = max(1e-3, 1e-5 * size)
    pinned, measured = set(), set()
    for d in plan.dims:
        ms = list(d.measures or [])
        try:
            r, _ = _rebind(d, view_prims.get(d.view, []), eps)
            if d.kind == "angular" and not getattr(d, "cone", None):
                r, _ = _angle_sides(d, r, view_prims.get(d.view, []), eps)
            ms += r
        except Exception:
            pass
        for m in ms:
            measured.add(m.get("ref"))
            if m.get("at") in ("p1", "p2", "extreme"):
                pinned.add(m.get("ref"))
    return pinned, measured


def _tol_text(d, style):
    """Допуск строкой, как на листе: «H7», «±0,1», «+0,52/+0,26», у предельной пары — сама пара «16,4/16,2»."""
    if not d.tol:
        return None
    from ..sheet.compose import label_parts
    core, up, lo = label_parts(d, style)
    t = d.tol.get("type")
    if t == "fit":
        return d.tol.get("code")
    if t == "sym":
        i = core.rfind("±")
        return core[i:] if i >= 0 else None
    if up is not None:
        return f"{up}/{lo}"
    return None


def _angle_sides(d, ms: list, prims: list, eps: float) -> tuple[list, str]:
    """Стороны углового размера: наклонная линия и горизонталь, от которой отложен угол (d.p1 — вершина, d.p2 — точка
    на горизонтальном луче, d.p3 — второй конец наклонной). Планировщик берёт вторую ссылку из якорей уровня
    вершины, а без якоря ставит ту же наклонную линию — угол между линией и ею же. Вторая сторона — горизонтальное
    ребро: проходящее через вершину, потом через второй конец наклонной (угол тот же — накрест лежащий, так
    обычно у фаски), потом ближайшее на уровне вершины. Если горизонтали нет вовсе (угол от горизонтальной выносной
    к стенке), остаётся одна ссылка и "from": "horizontal" — лучше явного направления, чем дубль той же линии.
    → (measures, как решено: kept | vertex | end | near | horizontal | none)."""
    ms = [dict(m) for m in ms]
    if len(ms) != 2 or d.p1 is None or d.p2 is None:
        return ms, "none"
    q1, ref, q3 = d.p1, d.p2, d.p3
    by = {p["eid"]: p for p in prims}
    horiz_at = lambda p, y: p is not None and p["type"] == "line" and abs(p["p0"][1] - p["p1"][1]) <= eps and \
        abs(0.5 * (p["p0"][1] + p["p1"][1]) - y) <= eps
    if ms[1].get("ref") != ms[0].get("ref") and (horiz_at(by.get(ms[1].get("ref")), q1[1]) or
                                                 (q3 is not None and horiz_at(by.get(ms[1].get("ref")), q3[1]))):
        return ms, "kept"
    sgn = 1.0 if ref[0] >= q1[0] else -1.0
    cands = []
    for base, b in ((0, q1), (1, q3)):
        if b is None:
            continue
        for p in prims:
            if p["eid"] == ms[0].get("ref") or not horiz_at(p, b[1]):
                continue
            lo, hi = sorted((p["p0"][0], p["p1"][0]))
            gap = max(lo - b[0], b[0] - hi, 0.0)
            if gap > eps and base == 1:
                continue                                             # у второго конца — только касающееся ребро
            on_ray = base == 0 and (0.5 * (lo + hi) - q1[0]) * sgn >= 0
            cands.append((gap > eps, base, p.get("style") == "hidden", not on_ray, gap, p["eid"]))
    if not cands:
        other = by.get(ms[1].get("ref"))
        flat = other is not None and other["type"] == "line" and abs(other["p0"][1] - other["p1"][1]) <= eps
        if ms[1].get("ref") == ms[0].get("ref") or not flat:
            # та же линия или не горизонталь (вертикаль дала бы дополнительный угол): сторона — горизонтальная выносная
            return [ms[0]], "horizontal"
        return ms, "none"                                            # горизонталь на другом уровне: направление верное
    best = min(cands)
    ms[1] = {"ref": best[-1], "at": "line"}
    return ms, ("near" if best[0] else "vertex" if best[1] == 0 else "end")


def _coords_of(p: dict, ax: int) -> list:
    t = p["type"]
    if t == "line":
        return [p["p0"][ax], p["p1"][ax]]
    if t in ("circle", "arc"):
        return [p["c"][ax] - p["r"], p["c"][ax], p["c"][ax] + p["r"]]
    return [q[ax] for q in p.get("pts", [])]


def _under(prims, x, j, pts, ax, ox, eps, ends, at_coord, cur) -> list:
    """Сущности ровно на координате выносной x: перпендикулярная прямая, конец линии, касание окружности, центр."""
    rank = {"line": 0, "p1": 1, "p2": 1, "arc": 2, "circle": 2, "extreme": 2, "center": 3}
    out = []
    for p in prims:
        if p["type"] in ("arc", "circle"):
            c, r = p["c"], p["r"]
            for sgn in (-1.0, 1.0):
                if abs(c[ax] + sgn * r - x) > eps:
                    continue
                tp = list(c)
                tp[ax] = c[ax] + sgn * r
                if p["type"] == "arc":
                    ang = math.degrees(math.atan2(tp[1] - c[1], tp[0] - c[0])) % 360.0
                    if (ang - p["a0"]) % 360.0 > (p["a1"] - p["a0"]) % 360.0 + 1e-6:
                        continue
                out.append((abs(tp[ox] - pts[j][ox]), rank[p["type"]], p["type"] != cur["type"], p.get("style") == "hidden", p["eid"], p["type"]))
            if abs(c[ax] - x) <= eps:
                out.append((abs(c[ox] - pts[j][ox]), rank["center"], True, p.get("style") == "hidden", p["eid"], "center"))
        if p["type"] == "polyline" and p.get("pts"):
            for q in (min(p["pts"], key=lambda q: q[ax]), max(p["pts"], key=lambda q: q[ax])):
                if abs(q[ax] - x) <= eps:
                    out.append((abs(q[ox] - pts[j][ox]), rank["extreme"], True, p.get("style") == "hidden", p["eid"], "extreme"))
        if ends(p) is None:
            continue
        for a in ("line", "p1", "p2"):
            c = at_coord(p, a)
            if c is None or abs(c - x) > eps:
                continue
            if a == "line":
                lo, hi = sorted((p["p0"][ox], p["p1"][ox]))
                gap = max(lo - pts[j][ox], pts[j][ox] - hi, 0.0)
            else:
                q = ends(p)[0 if a == "p1" else 1]
                gap = abs(q[ox] - pts[j][ox])
            out.append((gap, rank[a], p["type"] != cur["type"], p.get("style") == "hidden", p["eid"], a))
    lim = max(10 * eps, 0.05 * abs(pts[1][ax] - pts[0][ax]) + eps)
    return [c for c in out if c[0] <= lim]


def _rebind(d, prims: list, eps: float) -> tuple[list, int]:
    """Привязки линейного размера — к сущностям ровно под его выносными.

    Планировщик склеивает уровни ближе допуска и берёт в measures любую линию уровня, поэтому ссылка иногда
    указывает на соседнюю линию в долях мм от выносной. Выносная стоит на координате измеряемой точки (d.p1, d.p2)
    по оси размера. Переносятся только ссылки на линии и их концы: новая сущность — прямая, перпендикулярная размеру
    и стоящая на этой координате, или конец линии в этой точке. Центры и касательные к окружностям не трогаются:
    размер «до центра отверстия» остаётся размером до отверстия, даже если центр склеен с соседним уровнем.
    → (measures, сколько ссылок заменено)."""
    ms = [dict(m) for m in (d.measures or [])]
    if d.kind not in ("linear", "diameter", "thread", "square") or len(ms) != 2 or d.dir not in ("h", "v") or d.callout:
        return ms, 0
    by_eid = {p["eid"]: p for p in prims}
    pts = [d.p1, d.p2]
    ax = 0 if d.dir == "h" else 1
    ox = 1 - ax

    def ends(p):
        """Концы сущности (p1, p2) в мм вида; у окружности концов нет."""
        t = p["type"]
        if t == "line":
            return p["p0"], p["p1"]
        if t == "arc":
            at_ = lambda a: (p["c"][0] + p["r"] * math.cos(math.radians(a)), p["c"][1] + p["r"] * math.sin(math.radians(a)))
            return at_(p["a0"]), at_(p["a1"])
        if t == "polyline" and p.get("pts"):
            return p["pts"][0], p["pts"][-1]
        return None

    def at_coord(p, at: str):
        """Координата сущности по оси размера для вида привязки at; None — такого места у сущности нет."""
        t = p["type"]
        if at in ("p1", "p2"):
            e = ends(p)
            return None if e is None else e[0 if at == "p1" else 1][ax]
        if t == "line" and at == "line" and abs(p["p0"][ax] - p["p1"][ax]) <= eps:
            return 0.5 * (p["p0"][ax] + p["p1"][ax])
        if t in ("circle", "arc") and at == "center":
            return p["c"][ax]
        return None

    def coord_of(m):
        """Координата места привязки m по оси размера (для сопоставления с измеряемыми точками)."""
        p = by_eid.get(m.get("ref"))
        if p is None:
            return []
        at = m.get("at", "line")
        c = at_coord(p, at)
        if c is not None:
            return [c]
        if at in ("circle", "arc", "extreme") and p["type"] in ("circle", "arc"):
            return [p["c"][ax] - p["r"], p["c"][ax] + p["r"]]
        return _coords_of(p, ax)

    # какая привязка какой измеряемой точке соответствует: назначается сразу для пары (прямо или перестановкой),
    # иначе обе ссылки на одну сущность (или обе на мелком размере) выбирают одну точку и уезжают туда же
    orig = [dict(m) for m in ms]
    cost = lambda m, j: min((abs(c - pts[j][ax]) for c in coord_of(m)), default=0.0)
    swap = cost(ms[0], 1) + cost(ms[1], 0) < cost(ms[0], 0) + cost(ms[1], 1) - 1e-12
    assign = [1, 0] if swap else [0, 1]

    changed = 0
    for m, j in zip(ms, assign):
        cur = by_eid.get(m.get("ref"))
        at = m.get("at", "line")
        if at == "center" and cur is not None and cur["type"] in ("arc", "circle"):
            # центр на верной координате, но выносная проведена из центра другой дуги того же уровня (лист берёт
            # ближайший к размерной линии, планировщик — первый, p02900): ссылка — на центр под выносной
            x = pts[j][ax]
            lim = max(10 * eps, 0.05 * abs(pts[1][ax] - pts[0][ax]) + eps)
            if abs(cur["c"][ax] - x) <= eps and abs(cur["c"][ox] - pts[j][ox]) > lim:
                best = min(((abs(p["c"][ox] - pts[j][ox]), p["eid"]) for p in prims
                            if p["type"] in ("arc", "circle") and abs(p["c"][ax] - x) <= eps), default=None)
                if best and best[0] <= lim and best[1] != cur["eid"]:
                    m["ref"] = best[1]
                    changed += 1
            continue
        contour = at == "contour"                                      # контракт: привязка к целому контуру — ошибка графа
        if cur is None or (at not in ("line", "p1", "p2") and not contour) or \
                (not contour and (ends(cur) is None or (at == "line" and cur["type"] != "line"))):
            continue
        # которой из двух измеряемых точек соответствует ссылка
        if contour:
            x = pts[j][ax]
            cands = _under(prims, x, j, pts, ax, ox, eps, ends, at_coord, cur)
            if cands:
                gap, _, _, _, eid, a = min(cands)
                m["ref"], m["at"] = eid, a
                changed += 1
            continue
        x = pts[j][ax]
        c0 = at_coord(cur, at)
        lim = max(10 * eps, 0.05 * abs(pts[1][ax] - pts[0][ax]) + eps)
        if c0 is not None and abs(c0 - x) <= eps:
            # координата верна; но если место ссылки далеко от измеряемой точки (другой конец детали на том же
            # уровне), а прямо под выносной есть своя сущность — ссылка на неё: читатель видит выносную там
            if at == "line":
                lo, hi = sorted((cur["p0"][ox], cur["p1"][ox]))
                far = max(lo - pts[j][ox], pts[j][ox] - hi, 0.0)
            else:
                far = abs(ends(cur)[0 if at == "p1" else 1][ox] - pts[j][ox])
            if far <= lim:
                continue
        cands = []
        rank = {"line": 0, "p1": 1, "p2": 1, "arc": 2, "circle": 2, "extreme": 2, "center": 3}
        for p in prims:
            if p["type"] in ("arc", "circle"):                     # касание окружности или её центр на координате выносной
                c, r = p["c"], p["r"]
                for sgn in (-1.0, 1.0):
                    if abs(c[ax] + sgn * r - x) > eps:
                        continue
                    tp = list(c)
                    tp[ax] = c[ax] + sgn * r
                    if p["type"] == "arc":
                        ang = math.degrees(math.atan2(tp[1] - c[1], tp[0] - c[0])) % 360.0
                        if (ang - p["a0"]) % 360.0 > (p["a1"] - p["a0"]) % 360.0 + 1e-6:
                            continue
                    cands.append((abs(tp[ox] - pts[j][ox]), rank[p["type"]], p["type"] != cur["type"],
                                  p.get("style") == "hidden", p["eid"], p["type"]))
                if abs(c[ax] - x) <= eps:
                    cands.append((abs(c[ox] - pts[j][ox]), rank["center"], True, p.get("style") == "hidden", p["eid"], "center"))
            if p["type"] == "polyline" and p.get("pts"):
                # крайняя точка кривой вдоль оси размера (касание ломаной HLR)
                for q in (min(p["pts"], key=lambda q: q[ax]), max(p["pts"], key=lambda q: q[ax])):
                    if abs(q[ax] - x) <= eps:
                        cands.append((abs(q[ox] - pts[j][ox]), rank["extreme"], True, p.get("style") == "hidden", p["eid"], "extreme"))
            if ends(p) is None:
                continue
            for a in ("line", "p1", "p2"):
                c = at_coord(p, a)
                if c is None or abs(c - x) > eps:
                    continue
                if a == "line":                                       # перпендикулярная прямая: рядом с точкой по другой оси
                    lo, hi = sorted((p["p0"][ox], p["p1"][ox]))
                    gap = max(lo - pts[j][ox], pts[j][ox] - hi, 0.0)
                else:
                    q = ends(p)[0 if a == "p1" else 1]
                    gap = abs(q[ox] - pts[j][ox])
                cands.append((gap, rank[a], p["type"] != cur["type"], p.get("style") == "hidden", p["eid"], a))
        if not cands:
            continue
        gap, _, _, _, eid, a = min(cands)
        if gap > lim or (eid, a) == (m.get("ref"), at):
            continue                                                   # ничего рядом с измеряемой точкой: не выдумывать
        m["ref"], m["at"] = eid, a
        changed += 1
    if changed and (ms[0].get("ref"), ms[0].get("at")) == (ms[1].get("ref"), ms[1].get("at")) and \
            (orig[0].get("ref"), orig[0].get("at")) != (orig[1].get("ref"), orig[1].get("at")):
        return orig, 0                                                 # обе привязки в одном месте: не перепривязывать
    return ms, changed


# ------------------------------------------------------------------ стадия 3

def geometry_03(sheet, views, plan, shape=None, size: float = 0.0) -> dict:
    """Геометрия видов в мм, координаты — выражения над параметрами.

    Главное правило: координата или радиус получают выражение, только если оно вычисляется (по точным значениям
    параметров) в нарисованную величину с точностью eps. Иначе — параметр i_N («уровень без размера на листе») с
    точным значением. Планировщик склеивает уровни ближе допуска tol (0,1 % габарита) и ставит один размер на
    склеенную группу; лист от этого не страдает, а вот эталон раньше приписывал всей группе одно выражение и
    ошибался на величину до 1,5·tol. Числа, которые планировщик считает «тем же уровнем», эталон считает разными."""
    tol = plan.stats["tol"]                                      # допуск склейки уровней планировщика
    eps = 2e-3 + 2e-6 * max(size, 1.0)                           # точность эталона: рёбра совпадают с нарисованным
    drawn = {o for p in sheet.prims for o in (p.get("owners") or [p.get("owner")])}
    params = {k: dict(v) for k, v in plan.params.items() if v.get("src") in drawn}
    exact = {k: float(v["value"]) for k, v in params.items()}   # точные значения: по ним проверяются выражения
    _printed_params(params, plan, sheet)
    # имена i_N планировщика (начальные углы на окружностях центров) заняты: свои нумеруются после них
    taken = [int(k[2:]) for k in plan.params if re.fullmatch(r"i_\d+", k)]
    counter = {"i": max(taken, default=0)}
    inferred: dict[tuple, str] = {}
    sigma = round(0.5 / sheet.scale, 3)

    def new_inferred(key: tuple, value: float, how: str, near: dict | None = None) -> str:
        if key not in inferred:
            counter["i"] += 1
            name = f"i_{counter['i']}"
            inferred[key] = name
            params[name] = {"value": round(value, 4), "kind": "inferred", "how": how, "sigma": sigma}
            exact[name] = round(value, 4)
        q = params[inferred[key]]
        if near and ("near" not in q or near["err"] < q["near"]["err"]):
            # размер на листе есть, но до склеенного соседнего уровня: читатель получит координату с расхождением err
            q["near"] = near
        return inferred[key]

    def near_of(cands: list, target: float) -> dict | None:
        """Ближайшее из отклонённых выражений планировщика: какими размерами листа уровень задан приближённо."""
        best = None
        for e in cands:
            try:
                err = abs(evaluate(e, exact) - target)
            except ExprError:
                continue
            if best is None or err < best[0]:
                best = (err, e)
        if best is None:
            return None
        return {"err": round(best[0], 4), "via": sorted(n for n in names(best[1]) if not n.startswith("i_"))}

    def valid(e: str, target: float) -> bool:
        try:
            if not names(e) <= exact.keys():
                return False
            return abs(evaluate(e, exact) - target) <= eps
        except ExprError:
            return False

    total = {"coords": 0, "inferred": 0, "rejected": 0}

    def coord(axis: int, sign: float, u: float, count: bool = True) -> str:
        """Координата вида u по оси детали axis (sign — знак оси вида): выражение для u − sign·origin[axis]."""
        target = u - sign * plan.origin[axis]
        total["coords"] += count
        w = sign * u
        k0 = round(w / tol)
        rejected = []
        for q in (k0, k0 - 1, k0 + 1):
            e = plan.level_expr.get((axis, q))
            if e is None:
                continue
            e = e if sign > 0 else neg(e)
            if valid(e, target):
                return e
            total["rejected"] += count
            rejected.append(e)
        if abs(target) <= eps:
            return "0"
        total["inferred"] += count
        lev = sign * target                                      # смещение уровня вдоль оси детали: одно на все виды
        name = new_inferred(("c", axis, round(lev, 4)), abs(lev), "уровень без размера на листе", near_of(rejected, target))
        e = name if lev > 0 else f"-{name}"
        return e if sign > 0 else neg(e)

    def radius(eid, r: float) -> str:
        e = plan.radius_expr.get(eid)
        if e and valid(e, r):
            return e
        return new_inferred(("r", round(r, 4)), r, "радиус без размера на листе", near_of([e] if e else [], r))

    faces_stats.clear()                                          # счётчик граней face на этот лист (воркер делает много листов)
    out_views = {}
    loop_warn: list = []
    ray = None
    if shape is not None:
        try:
            from ..geom.loops import make_intersector
            ray = make_intersector(shape, size)
        except Exception as e:
            loop_warn.append(f"контуры не построены: {type(e).__name__}")
    fit_tol = max(5e-4, 1e-5 * max(size, 1.0))                  # ломаная HLR считается прямой или дугой с этой точностью
    for v in views:
        if v.kind in ("iso", "detail"):
            continue                                             # не ортогональная проекция / повтор части вида: в стадию 3 не идёт
        (au, su), (av, sv) = view_axes(v)
        z, x = v.z, v.x
        y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
        pt = lambda q, cnt=True: [coord(au, su, q[0], cnt), coord(av, sv, q[1], cnt)]
        # числовая точка в той же системе, что и выражения: coord() даёт выражение для u − sign·origin
        num = lambda q: [round(q[0] - su * plan.origin[au], 4), round(q[1] - sv * plan.origin[av], 4)]
        edges, regions = [], []
        for p in v.prims:
            t, eid = p["type"], p.get("eid")
            if t == "hatch_region":
                regions.append(p)
                continue
            role = "hidden" if p["style"] == "hidden" else "visible"
            if t == "polyline":
                shp = _polyline_shape(p["pts"], fit_tol)        # HLR и сечения отдают прямые и дуги ломаными
                if shp["t"] == "line":
                    edges.append({"id": eid, "role": role, "t": "line", "p1": pt(shp["p1"]), "p2": pt(shp["p2"])})
                elif shp["t"] in ("arc", "circle"):
                    e = {"id": eid, "role": role, "t": shp["t"], "c": pt(shp["c"]), "r": radius(eid, shp["r"])}
                    if shp["t"] == "arc":
                        e.update(a0=round(shp["a0"], 4), a1=round(shp["a1"], 4), ccw=True)
                    edges.append(e)
                else:
                    edges.append({"id": eid, "role": role, "t": "polyline", "numeric": True,
                                  "pts": [num(q) for q in p["pts"]]})
            elif t == "line":
                edges.append({"id": eid, "role": role, "t": "line", "p1": pt(p["p0"]), "p2": pt(p["p1"])})
            elif t in ("circle", "arc"):
                e = {"id": eid, "role": role, "t": t, "c": pt(p["c"]), "r": radius(eid, p["r"])}
                if t == "arc":
                    e.update(a0=round(p["a0"], 4), a1=round(p["a1"], 4), ccw=True)
                edges.append(e)
        # осевые вида (штрихпунктир на листе): стадии 4 нужны для вращения, метрике — для полуразреза
        name = v.id[2:].lower()
        axes = []
        for m in v.marks:
            if m.get("kind") == "axis":
                eid = f"{name}.ax{len(axes) + 1}"
                axes.append((eid, m))
                edges.append({"id": eid, "role": "center", "t": "line", "p1": pt(m["p0"], False), "p2": pt(m["p1"], False)})
        half = None
        if v.kind == "section" and v.meta.get("half"):
            # полуразрез: половина вида и половина разреза, граница — ось вращения (горизонталь v = half_v)
            v0 = v.meta.get("half_v")
            horiz = [(eid, m) for eid, m in axes if abs(m["p0"][1] - m["p1"][1]) <= 1e-6]
            if v0 is not None:
                near = [(abs(m["p0"][1] - v0), eid) for eid, m in horiz]
                if near and min(near)[0] <= max(1e-3, 1e-5 * max(size, 1.0)):
                    half = {"axis": min(near)[1]}
                else:
                    xs = [q for p in v.prims for q in _xs(p)]
                    if xs:
                        eid = f"{name}.ax{len(axes) + 1}"
                        edges.append({"id": eid, "role": "center", "t": "line", "p1": pt([min(xs), v0], False),
                                      "p2": pt([max(xs), v0], False)})
                        half = {"axis": eid}
        lp_pt = lambda q: pt(q, False)
        if v.kind == "section":
            loops = _section_loops(v, regions, lp_pt, num, radius, fit_tol, size, loop_warn, shape, ray)
        else:
            loops = _role_loops(v, shape, size, ray, lp_pt, radius, fit_tol, loop_warn)
        # контур, вычисленный из выражений по точным значениям, должен быть правильным кольцом: формулы верны до
        # допуска, и почти касающиеся участки (тонкая перемычка, касание лепестков) могут пересечься. Грань такую
        # не пишем (вспомогательная), у прочих ролей — счётчик в meta
        kept = []
        for lp in loops:
            if "segs" in lp and not lp["segs"]:
                faces_stats["loops_empty"] = faces_stats.get("loops_empty", 0) + 1     # всё выпало при сборке
                if lp["role"] == "face":
                    faces_stats["kept"] = faces_stats.get("kept", 0) - 1
                continue
            if _row_valid(lp, exact, lp["role"] == "face"):
                kept.append(lp)
            elif lp["role"] == "face":
                faces_stats["dropped"] = faces_stats.get("dropped", 0) + 1
                faces_stats["kept"] = faces_stats.get("kept", 0) - 1
            else:
                faces_stats["loops_invalid"] = faces_stats.get("loops_invalid", 0) + 1
                kept.append(lp)
        loops = kept
        # Система координат эталона — базовые уровни планировщика (frame): все координаты видов отсчитаны от них,
        # поэтому начало плоскости обычного вида — «0, 0, 0». У разреза плоскость — секущая: по нормали начало стоит
        # на ней, и это положение тоже выражение (уровень, через который проведена секущая, или i_N).
        origin = ["0", "0", "0"]
        if v.kind == "section" and getattr(v, "depth", None) is not None:
            k = max(range(3), key=lambda i: abs(v.z[i]))
            if abs(abs(v.z[k]) - 1.0) < 1e-9:
                world_k = float(v.depth) / v.z[k]                   # плоскость P·n = depth, n = ±e_k
                origin[k] = coord(k, 1.0, world_k, False)
            else:
                loop_warn.append(f"разрез {v.id}: нормаль не по оси, начало плоскости не выражено")
        out_views[v.id[2:].lower()] = {"title": v.id, "kind": "section" if v.kind == "section" else "view", "graph_view": v.id,
                                        "plane": {"origin": origin, "xdir": list(x), "ydir": list(y)},
                                        "loops": loops, "edges": edges}
        if half:
            out_views[v.id[2:].lower()]["half_section"] = half
        if v.meta.get("break"):
            # вид с разрывом: на листе интервал removed по оси xdir вырезан, правая часть придвинута до зазора gap
            # (sheet/compose.py). Геометрия 03 — настоящая, без разрыва; это поле — где лист от неё отличается.
            a_, b_, gap = v.meta["break"]
            sh = su * plan.origin[au]
            out_views[v.id[2:].lower()]["break"] = {"axis": "xdir", "removed": [round(a_ - sh, 4), round(b_ - sh, 4)],
                                                    "gap": round(gap, 4)}
    for v in ortho_views(views):                                 # окружности центров — осевые сущности вида
        for m in plan.marks.get(v.id, ()):
            if m["kind"] == "pcd":
                (au, su), (av, sv) = view_axes(v)
                r = m.get("r")
                out_views[v.id[2:].lower()]["edges"].append({"id": m["eid"], "role": "center", "t": "circle",
                    "c": [coord(au, su, m["c"][0]), coord(av, sv, m["c"][1])],
                    "r": radius(m["eid"], r) if r else plan.radius_expr.get(m["eid"], "0")})
    out_views = _harden(out_views)
    geometry_03.completeness = total                             # сколько координат видимых рёбер выражено через размеры
    geometry_03.loop_warnings = loop_warn
    return {"frame": "начало координат — базовые уровни планировщика по X, Y, Z в каноническом положении детали "
                     "(главный вид смотрит вдоль −Y, X вправо, Z вверх); frame_origin — это начало в координатах "
                     "канонического положения (pseudo_blueprint.json)",
            "frame_origin": [round(c, 4) for c in plan.origin],
            "params": params, "views": out_views}


def _xs(p: dict) -> list:
    """Абсциссы примитива вида (для оси полуразреза во всю ширину вида)."""
    t = p["type"]
    if t == "line":
        return [p["p0"][0], p["p1"][0]]
    if t in ("circle", "arc"):
        return [p["c"][0] - p["r"], p["c"][0] + p["r"]]
    if t == "polyline":
        return [q[0] for q in p["pts"]]
    return []


def _printed_params(params: dict, plan, sheet) -> None:
    """Параметр размера несёт то, что напечатано на листе (value, мм), и точное значение тела (true).
    Читатель листа знает только напечатанное; точное нужно, чтобы проверять эталон."""
    by_id = {d.id: d for d in plan.dims}
    for k, p in params.items():
        d = by_id.get(p.get("src"))
        if d is None or p.get("kind") not in ("dimension",) or d.param != k:
            continue
        pv = printed_value(d, sheet.style)
        if pv is None:
            continue
        val_units, text = pv
        mm = val_units * 25.4 if (sheet.style.units == "inch" and d.kind != "angular") else val_units
        p["true"] = p["value"]
        p["value"] = round(mm, 6)
        p["text"] = text


def printed_value(d, style):
    """(число, как оно напечатано, в единицах листа; строка размера) или None, если числа нет (резьба, текст)."""
    from ..sheet.compose import fmt_value, label_parts
    if d.kind in ("thread", "note") or (d.kind == "linear" and d.text):
        return None
    core, up, lo = label_parts(d, style)
    text = core if up is None else f"{core} {up}/{lo}"
    tonum = lambda s: float(s.replace(style.decimal, ".").replace(",", "."))
    try:
        if d.tol and d.tol.get("type") == "limit_pair":
            return 0.5 * (tonum(up) + tonum(lo)), text
        if d.kind == "angular":
            return tonum(f"{d.value:.1f}".rstrip("0").rstrip(".")), text
        return tonum(fmt_value(d.value, style)), text
    except (ValueError, TypeError):
        return None


def _polyline_shape(pts, tol: float) -> dict:
    """Что на самом деле лежит в ломаной: прямая, дуга, окружность или кривая (сплайн, эллипс)."""
    P = np.asarray(pts, dtype=float)
    if len(P) < 2:
        return {"t": "curve"}
    if len(P) == 2:                                              # две точки — отрезок, какой бы короткий он ни был
        return {"t": "line", "p1": P[0].tolist(), "p2": P[-1].tolist()}
    d = P[-1] - P[0]
    L = float(np.hypot(*d))
    span = float(np.ptp(P, axis=0).max()) if len(P) else 0.0
    if L > tol:
        u = d / L
        dev = np.abs((P[:, 0] - P[0, 0]) * u[1] - (P[:, 1] - P[0, 1]) * u[0]).max()
        along = (P[:, 0] - P[0, 0]) * u[0] + (P[:, 1] - P[0, 1]) * u[1]
        if dev <= tol and along.min() >= -tol and along.max() <= L + tol:
            return {"t": "line", "p1": P[0].tolist(), "p2": P[-1].tolist()}
    if len(P) < 4 or span < 2 * tol:
        return {"t": "curve"}
    x, y = P[:, 0], P[:, 1]
    A = np.c_[2 * x, 2 * y, np.ones(len(P))]
    sol, *_ = np.linalg.lstsq(A, x * x + y * y, rcond=None)
    cx, cy = float(sol[0]), float(sol[1])
    r = math.sqrt(max(float(sol[2]) + cx * cx + cy * cy, 0.0))
    if r <= tol or r > 1e4 * max(span, 1.0) or np.abs(np.hypot(x - cx, y - cy) - r).max() > tol:
        return {"t": "curve"}
    ang = np.unwrap(np.arctan2(y - cy, x - cx))
    steps = np.diff(ang)
    if not (np.all(steps > -1e-9) or np.all(steps < 1e-9)):
        return {"t": "curve"}                                    # точки идут не по порядку вдоль окружности
    sweep = float(ang[-1] - ang[0])
    if abs(abs(sweep) - 2 * math.pi) < 1e-3 or (abs(sweep) > math.pi and L <= tol):
        return {"t": "circle", "c": [cx, cy], "r": r}
    a_start, a_end = (float(ang[0]), float(ang[-1])) if sweep > 0 else (float(ang[-1]), float(ang[0]))
    return {"t": "arc", "c": [cx, cy], "r": r, "a0": math.degrees(a_start) % 360.0,
            "a1": math.degrees(a_end) % 360.0, "ccw_pts": sweep > 0}


def _simplify(P: np.ndarray, tol: float) -> np.ndarray:
    """Дуглас — Пекер: вершины ломаной, которые нужны, чтобы отклонение не превышало tol."""
    if len(P) <= 2:
        return P
    keep = np.zeros(len(P), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(P) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = P[i], P[j]
        ab = b - a
        L = float(np.hypot(*ab))
        seg = P[i + 1:j]
        if L < 1e-12:
            dist = np.hypot(*(seg - a).T)
        else:
            dist = np.abs((seg[:, 0] - a[0]) * ab[1] - (seg[:, 1] - a[1]) * ab[0]) / L
        k = int(np.argmax(dist))
        if dist[k] > tol:
            m = i + 1 + k
            keep[m] = True
            stack += [(i, m), (m, j)]
    return P[keep]


def _loop_segs(segs: list, pt, radius, fit_tol: float, size: float, info: dict | None = None) -> tuple[list, list]:
    """Сегменты контура в формате контракта: только line и arc, у каждого «to» (и «c» у дуги) — выражения.

    Контур сначала собирается в числах (_numeric_segs) в двух вариантах: точном (стыки на общих точках окружностей,
    концы дуг на своих окружностях, зазоры — соединительными отрезками) и исходном (как отдал build_loops). Берётся
    точный, если его кольцо правильное (без самопересечений), иначе исходный: выравнивание стыков на мелких деталях
    (радиусы в десятые доли мм, стыки на сетке) иногда даёт зубец. → (сегменты, начало); в info (если передан) —
    числовой контур (numeric), точный ли вариант (precise) и правильное ли кольцо (ring_ok)."""
    curve_tol = max(5e-3, 5e-5 * max(size, 1.0))
    # у мелкого контура допуск упрощения кривой — от его размера: иначе у грани в несколько мм² цепочка срезает
    # проценты площади (p00345: 15,33 против 15,02)
    xy = [q for sg in segs for q in ([sg["p1"], sg["p2"]] if "p1" in sg else sg["pts"])]
    if xy:
        diag = math.dist((min(q[0] for q in xy), min(q[1] for q in xy)), (max(q[0] for q in xy), max(q[1] for q in xy)))
        curve_tol = min(curve_tol, max(1e-4, 1e-3 * diag))
    gap = 2e-3 + 2e-6 * max(size, 1.0)
    exact = _numeric_segs(segs, fit_tol, curve_tol, gap, precise=True)
    choice = exact
    if not _ring_ok(exact):
        raw = _numeric_segs(segs, fit_tol, curve_tol, gap, precise=False)
        if _ring_ok(raw):
            choice = raw
    if info is not None:
        info.update(numeric=choice, precise=choice is exact, ring_ok=_ring_ok(choice))
    if not choice:
        return [], (segs[0]["p1"] if "p1" in segs[0] else segs[0]["pts"][0])
    out = []
    for q in choice:
        if q["t"] == "line":
            row = {"t": "line", "to": pt(q["p2"]), "src": q.get("src")}
            for flag in ("curve", "connector"):
                if q.get(flag):
                    row[flag] = True
            out.append(row)
        else:
            out.append({"t": "arc", "to": pt(q["p2"]), "c": pt(q["c"]), "ccw": q["ccw"], "src": q.get("src")})
    return out, choice[0]["p1"]


def _numeric_segs(segs: list, fit_tol: float, curve_tol: float, gap: float, precise: bool) -> list:
    """Контур в числах: [{"t": "line", "p1", "p2", "src", curve?, connector?} | {"t": "arc", "p1", "p2", "c", "r", "ccw", "src"}].
    Ломаная — прямая, дуга или цепочка прямых (curve); дуга нулевого радиуса — прямая или ничего; дуга с совпадающими
    концами — две; сегмент, который тут же проходится обратно («ус» грани), выбрасывается вместе с обратным."""
    pre = []
    for sg in segs:
        sg = dict(sg)
        src = sg.get("eid")
        if sg["t"] == "polyline":
            shp = _polyline_shape(sg["pts"], fit_tol)
            a, b = sg["pts"][0], sg["pts"][-1]
            if shp["t"] == "line":
                pre.append({"t": "line", "p1": a, "p2": b, "eid": src})
            elif shp["t"] == "arc":
                pre.append({"t": "arc", "p1": a, "p2": b, "c": shp["c"], "r": shp["r"], "ccw": shp["ccw_pts"], "eid": src})
            else:
                P = _simplify(np.asarray(sg["pts"], dtype=float), curve_tol).tolist()
                for u, w in zip(P, P[1:]):
                    pre.append({"t": "line", "p1": u, "p2": w, "eid": src, "curve": True})
            continue
        pre.append(sg)
    pre = _drop_spurs(pre)
    if precise:
        pre = _snap_arc_joints(pre)
    out: list = []
    cur = None
    for sg in pre:
        t, src = sg["t"], sg.get("eid")
        if t == "arc":
            c, r = sg["c"], float(sg.get("r") or math.dist(sg["p1"], sg["c"]))
            if precise and r > 1e-6:
                on = lambda q: [c[0] + r * (q[0] - c[0]) / max(math.dist(q, c), 1e-12), c[1] + r * (q[1] - c[1]) / max(math.dist(q, c), 1e-12)]
                if abs(math.dist(sg["p1"], c) - r) > gap:
                    sg = dict(sg, p1=on(sg["p1"]))
                if abs(math.dist(sg["p2"], c) - r) > gap:
                    sg = dict(sg, p2=on(sg["p2"]))
        p1, p2 = sg["p1"], sg["p2"]
        if precise and cur is not None and math.dist(cur, p1) > gap:
            out.append({"t": "line", "p1": cur, "p2": p1, "src": None, "connector": True})
        start = cur if (cur is not None and not precise) else p1   # исходный вариант: сегмент идёт от конца предыдущего
        if t == "line":
            if math.dist(start, p2) > 1e-9:
                row = {"t": "line", "p1": start, "p2": p2, "src": src}
                if sg.get("curve"):
                    row["curve"] = True
                out.append(row)
                cur = p2
            continue
        c, r = sg["c"], float(sg.get("r") or math.dist(p1, sg["c"]))
        flat = False
        if r > 1e-6 and math.dist(p1, p2) > 1e-7 * max(1.0, r):
            a0 = math.atan2(start[1] - c[1], start[0] - c[0])
            a1 = math.atan2(p2[1] - c[1], p2[0] - c[0])
            da = (a1 - a0) % (2 * math.pi) if sg["ccw"] else (a0 - a1) % (2 * math.pi)
            flat = da < 1e-4 or r * da < 1e-4 or r * (1 - math.cos(da / 2)) < 1e-6    # стрелка прогиба — микроны
            # почти полный оборот при несовпадающих концах — крошечная дуга с развёрнутыми стыками (p05213): отрезок
            flat = flat or (2 * math.pi - da) < 1e-3
        if r <= 1e-6 or flat:
            if math.dist(start, p2) > 1e-9:
                out.append({"t": "line", "p1": start, "p2": p2, "src": src})
                cur = p2
            continue
        if math.dist(p1, p2) <= 1e-7 * max(1.0, r):
            if len(pre) > 1:
                continue                                              # дуга нулевой длины среди других сегментов — вырождение
            anti = [2 * c[0] - p1[0], 2 * c[1] - p1[1]]               # противоположная точка окружности
            out.append({"t": "arc", "p1": start, "p2": anti, "c": c, "r": r, "ccw": sg["ccw"], "src": src})
            start = anti
        out.append({"t": "arc", "p1": start, "p2": p2, "c": c, "r": r, "ccw": sg["ccw"], "src": src})
        cur = p2
    if precise and out and math.dist(out[-1]["p2"], out[0]["p1"]) > gap:
        out.append({"t": "line", "p1": out[-1]["p2"], "p2": out[0]["p1"], "src": None, "connector": True})
    elif out and 0 < math.dist(out[-1]["p2"], out[0]["p1"]) <= gap:
        out[-1] = dict(out[-1], p2=list(out[0]["p1"]))             # зазор в пределах допуска — контур замкнут точно
    return out


def _drop_spurs(segs: list) -> list:
    """Сегмент, за которым идёт он же в обратную сторону (грань build_loops с «усом»), выбрасывается вместе с обратным."""
    out = list(segs)
    changed = True
    while changed and len(out) > 2:
        changed = False
        n = len(out)
        for k in range(n):
            a, b = out[k], out[(k + 1) % n]
            if a["t"] == b["t"] and a.get("eid") is not None and a.get("eid") == b.get("eid") and \
                    math.dist(a["p1"], b["p2"]) <= 1e-9 * max(1.0, math.dist(a["p1"], a["p2"])) + 1e-9 and \
                    math.dist(a["p2"], b["p1"]) <= 1e-9 * max(1.0, math.dist(a["p1"], a["p2"])) + 1e-9:
                out = [q for j, q in enumerate(out) if j not in (k, (k + 1) % n)]
                changed = True
                break
    return out


def _ring_ok(nsegs: list) -> bool:
    """Кольцо контура (дуги — по 5°) правильное и с площадью."""
    if not nsegs:
        return False
    try:
        from shapely.geometry import Polygon
        pts = []
        for q in nsegs:
            pts.append(tuple(q["p1"]))
            if q["t"] == "arc":
                c, r = q["c"], q["r"]
                a0 = math.atan2(q["p1"][1] - c[1], q["p1"][0] - c[0])
                a1 = math.atan2(q["p2"][1] - c[1], q["p2"][0] - c[0])
                da = a1 - a0
                if q["ccw"] and da <= 1e-12:
                    da += 2 * math.pi
                if not q["ccw"] and da >= -1e-12:
                    da -= 2 * math.pi
                n = max(2, int(abs(math.degrees(da)) / 5))
                pts += [(c[0] + r * math.cos(a0 + da * j / n), c[1] + r * math.sin(a0 + da * j / n)) for j in range(1, n)]
        if len(pts) < 3:
            return False
        poly = Polygon(pts)
        return poly.is_valid and poly.area > 0
    except Exception:
        return False


def _snap_arc_joints(segs: list) -> list:
    """Стык прямой и дуги в build_loops ставится на сетку и лежит в тысячных долях мм от окружности дуги. Точный стык —
    пересечение прямой с окружностью (у касательной — основание перпендикуляра из центра): прямая остаётся на своём
    уровне, конец дуги ложится на окружность. Стык двух дуг не трогается."""
    n = len(segs)
    if n < 2:
        return segs
    for i, sg in enumerate(segs):
        if sg["t"] != "arc":
            continue
        c = sg["c"]
        r = float(sg.get("r") or math.dist(sg["p1"], c))
        if r <= 1e-6:
            continue
        for key, j, nkey in (("p1", (i - 1) % n, "p2"), ("p2", (i + 1) % n, "p1")):
            nb = segs[j]
            q = sg[key]
            if nb is sg or abs(math.dist(q, c) - r) <= 1e-9 * max(1.0, r):
                continue
            if nb["t"] == "arc":                                             # стык двух дуг: общая точка окружностей
                c2 = nb["c"]
                r2 = float(nb.get("r") or math.dist(nb[nkey], c2))
                q2 = _circle_joint(c, r, c2, r2, q)
                if q2 is not None and math.dist(q2, q) <= 1e-2 * max(1.0, r, r2):
                    sg[key] = [q2[0], q2[1]]
                    nb[nkey] = [q2[0], q2[1]]
                continue
            if nb["t"] != "line":
                continue
            a, b = nb["p1"], nb["p2"]
            ab = (b[0] - a[0], b[1] - a[1])
            L2 = ab[0] ** 2 + ab[1] ** 2
            if L2 < 1e-18:
                continue
            t0 = ((c[0] - a[0]) * ab[0] + (c[1] - a[1]) * ab[1]) / L2      # основание перпендикуляра из центра
            f = (a[0] + t0 * ab[0], a[1] + t0 * ab[1])
            h2 = r * r - math.dist(f, c) ** 2
            if h2 > 0:                                                       # секущая: ближняя к стыку точка
                k = math.sqrt(h2 / L2)
                q2 = min([(f[0] + sgn * k * ab[0], f[1] + sgn * k * ab[1]) for sgn in (-1, 1)], key=lambda z: math.dist(z, q))
            else:
                q2 = f
            if math.dist(q2, q) > 1e-2 * max(1.0, r) or abs(math.dist(q2, c) - r) > 1e-3 * max(1.0, r):
                continue                                                     # не касание и не пересечение рядом: не трогать
            fixed = a if nkey == "p2" else b                                 # другой конец отрезка остаётся на месте
            old_v = (q[0] - fixed[0], q[1] - fixed[1])
            new_v = (q2[0] - fixed[0], q2[1] - fixed[1])
            if old_v[0] * new_v[0] + old_v[1] * new_v[1] <= 0:
                continue                                                     # отрезок развернулся бы: не трогать
            sg[key] = [q2[0], q2[1]]
            nb[nkey] = [q2[0], q2[1]]
    return segs


def _circle_joint(c1, r1, c2, r2, q):
    """Общая точка двух окружностей, ближайшая к q: пересечение, а у касающихся (с численным зазором) — точка на линии
    центров. Концентрические окружности общей точки не имеют — None."""
    d = math.dist(c1, c2)
    if d < 1e-12:
        return None
    ux, uy = (c2[0] - c1[0]) / d, (c2[1] - c1[1]) / d
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h2 = r1 * r1 - a * a
    base = (c1[0] + a * ux, c1[1] + a * uy)
    if h2 <= 0:                                                       # касание: точка на линии центров
        cands = [(c1[0] + s * r1 * ux, c1[1] + s * r1 * uy) for s in (-1, 1)]
    else:
        h = math.sqrt(h2)
        cands = [(base[0] - s * h * uy, base[1] + s * h * ux) for s in (-1, 1)]
    return min(cands, key=lambda z: math.dist(z, q))


def _loop_row(name: str, lp: dict, role: str, pt, radius, fit_tol: float, size: float, info: dict | None = None) -> dict:
    row = {"id": f"{name}.{lp['id']}", "role": role, "area": round(_ring_area(lp), 4)}
    if "circle" in lp:
        c = lp["circle"]
        row["circle"] = {"c": pt(c["c"]), "r": radius(c.get("eid"), float(c["r"])), "src": c.get("eid")}
        return row
    segs, start = _loop_segs(lp["segs"], pt, radius, fit_tol, size, info)
    row["start"] = pt(start)
    row["segs"] = segs
    return row


def _split_pinched(lp: dict, size: float) -> list:
    """Контур, дважды проходящий через одну точку («восьмёрка»: две касающиеся окружности одной гранью), делится в этой
    точке на отдельные контуры той же роли — иначе он самопересекается и не строится."""
    segs = lp.get("segs")
    if not segs or len(segs) < 2:
        return [lp]
    tol = 1e-7 * max(1.0, size)
    start = lambda sg: sg["p1"] if "p1" in sg else sg["pts"][0]
    end = lambda sg: sg["p2"] if "p2" in sg else sg["pts"][-1]
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            if (i, j) == (0, len(segs) - 1):
                continue
            if math.dist(end(segs[j]), start(segs[i])) <= tol:          # сегменты i..j замыкаются сами
                inner, outer = segs[i:j + 1], segs[:i] + segs[j + 1:]
                if not outer:
                    return [lp]
                out = []
                for k, part in enumerate((inner, outer)):
                    sub = dict(lp, segs=part, id=lp["id"] + ("" if k == 0 else "b"))
                    sub["area"] = abs(_shoelace(_ring_points(sub)))
                    out += _split_pinched(sub, size)
                return out
    return [lp]


def _shoelace(pts) -> float:
    return 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))


def _role_loops(v, shape, size, ray, pt, radius, fit_tol: float, warn: list) -> list:
    """Замкнутые контуры вида с ролями outline / thru / feature (geom/loops.py); у очень тяжёлых видов построение
    пропускается. Разрезы — отдельно (_section_loops)."""
    if shape is None or ray is None or len(v.prims) > 3000:
        return []
    from ..geom.loops import build_loops
    name = v.id[2:].lower()
    # заново, с лучами и для мелких граней: у планировщика (v.meta["loops"]) они решаются голосованием соседей, и
    # тонкая перемычка уходит «наружу» — силуэт одного тела рвётся на части (p00086). Лист от этого не меняется.
    try:
        loops = build_loops(v.prims, shape, v.z, v.x, size, warnings=warn, intersector=ray, small_rays=True)
    except Exception:
        loops = v.meta.get("loops") or []
        warn.extend(v.meta.get("loops_warn", ()))
    outs = [lp for lp in loops if lp["role"] == "outline"]
    use_smooth = False
    face_opts: dict = {}
    if outs and not _outline_covers(outs, v.prims, size):
        # ещё попытки: с видимыми гладкими рёбрами (ребро торца, касающегося цилиндра, гладкое — без него очерк открыт
        # на весь диаметр, p04588) и на сетке ×10 (висящий конец линии не дотянут до дуги на 0,05 мм, p03515), с притягиванием висящих концов к
        # ближайшей линии (хорда редкой HLR-ломаной в 0,02 мм от конца витка, p04145)
        for opts, tag in (({"smooth": True}, "outline_smooth"), ({"grid_mults": (10,)}, "outline_coarse"),
                          ({"snap_ends": True}, "outline_snap"), ({"smooth": True, "grid_mults": (10,)}, "outline_smooth_coarse"),
                          ({"snap_ends": True, "smooth": True}, "outline_snap_smooth")):
            try:
                alt = build_loops(v.prims, shape, v.z, v.x, size, intersector=ray, small_rays=True, **opts)
            except Exception:
                continue
            alt_outs = [lp for lp in alt if lp["role"] == "outline"]
            if alt_outs and _outline_covers(alt_outs, v.prims, size):
                loops, outs, use_smooth = alt, alt_outs, bool(opts.get("smooth"))
                face_opts.update(opts)
                faces_stats[tag] = faces_stats.get(tag, 0) + 1
                break
    if outs and not _outline_covers(outs, v.prims, size):
        # очерк не замкнулся (разрывы HLR в несколько мм), и outline достался самому большому замкнутому циклу — части
        # вида (p04276: средняя часть обода без бортов). Неверный силуэт хуже отсутствующего: цикл пишется гранью
        warn.append(f"{v.id}: очерк не накрывает видимые линии вида — outline записан гранью face")
        faces_stats["outline_incomplete"] = faces_stats.get("outline_incomplete", 0) + 1
        loops = [dict(lp, role="face") if lp["role"] == "outline" else lp for lp in loops]
    loops = _drop_thru_twins(loops, size)
    rows = [_loop_row(name, q, q["role"], pt, radius, fit_tol, size) for lp in loops for q in _split_pinched(lp, size)]
    return rows + _face_loops(v, shape, size, ray, pt, radius, fit_tol, warn, face_opts)


def _drop_thru_twins(loops: list, size: float) -> list:
    """feature, который почти совпадает со сквозным контуром (симметрическая разность ≤ 0,5 % площади и не больше
    порога щепки), — дубль окна: к пустоте прилипли зубцы-щепки и правило «дырки граней» build_loops отдало её ещё раз
    (p01053). Дубль выбрасывается (счётчик meta.gt.faces.feature_twins)."""
    try:
        from shapely.geometry import Polygon
        thru = [Polygon(_ring_points(lp)).buffer(0) for lp in loops if lp["role"] == "thru"]
    except Exception:
        return loops
    if not thru:
        return loops
    out = []
    for lp in loops:
        if lp["role"] == "feature":
            try:
                poly = Polygon(_ring_points(lp)).buffer(0)
                lim = min(0.005 * poly.area, 1e-5 * max(size, 1.0) ** 2 + 0.05)
                if any(poly.symmetric_difference(t_).area <= lim for t_ in thru):
                    faces_stats["feature_twins"] = faces_stats.get("feature_twins", 0) + 1
                    continue
            except Exception:
                pass
        out.append(lp)
    return out


def _harden(obj):
    """Формулы с sqrt / asin / acos защищаются от выхода из области: sqrt(max(0, x)), asin(max(-1, min(1, x))).
    Выражения планировщика («конец дуги на грани: центр ± sqrt(r² − d²)») по точным значениям определены, а по
    напечатанным (округлённым) подкоренное бывает отрицательным — потребитель, считающий по value, падал (p04954)."""
    import ast
    if isinstance(obj, dict):
        return {k: _harden(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_harden(v) for v in obj]
    if not isinstance(obj, str) or not any(f + "(" in obj for f in ("sqrt", "asin", "acos")):
        return obj

    class _T(ast.NodeTransformer):
        def visit_Call(self, n):
            self.generic_visit(n)
            if isinstance(n.func, ast.Name) and len(n.args) == 1:
                a = n.args[0]
                if n.func.id == "sqrt":
                    n.args = [ast.Call(ast.Name("max", ast.Load()), [ast.Constant(0), a], [])]
                elif n.func.id in ("asin", "acos"):
                    n.args = [ast.Call(ast.Name("max", ast.Load()), [ast.UnaryOp(ast.USub(), ast.Constant(1)),
                              ast.Call(ast.Name("min", ast.Load()), [ast.Constant(1), a], [])], [])]
            return n
    try:
        tree = _T().visit(ast.parse(obj, mode="eval"))
        return ast.unparse(ast.fix_missing_locations(tree))
    except Exception:
        return obj


def _row_valid(row: dict, vals: dict, check_area: bool = False) -> bool:
    """Контур 03 (выражения) по значениям vals — правильное кольцо с площадью (дуги — по 5°); check_area — ещё и
    площадь сходится с заявленной до 2 % (грань: выражения крошечных дуг могут увести контур в пределах допуска)."""
    try:
        from shapely.geometry import Polygon
        if "circle" in row:
            return evaluate(row["circle"]["r"], vals) > 0
        if "segs" not in row:
            return True                                              # числовой многоугольник разреза: не наш случай
        P = lambda q: (evaluate(q[0], vals), evaluate(q[1], vals))
        cur = P(row["start"])
        pts = [cur]
        for sg in row["segs"]:
            to = P(sg["to"])
            if sg["t"] == "arc":
                c = P(sg["c"])
                r = math.dist(cur, c)
                a0 = math.atan2(cur[1] - c[1], cur[0] - c[0])
                a1 = math.atan2(to[1] - c[1], to[0] - c[0])
                da = a1 - a0
                if sg["ccw"] and da <= 1e-12:
                    da += 2 * math.pi
                if not sg["ccw"] and da >= -1e-12:
                    da -= 2 * math.pi
                n = max(2, int(abs(math.degrees(da)) / 5))
                pts += [(c[0] + r * math.cos(a0 + da * j / n), c[1] + r * math.sin(a0 + da * j / n)) for j in range(1, n)]
            pts.append(to)
            cur = to
        if len(pts) >= 2 and math.dist(pts[0], pts[-1]) < 1e-9:
            pts = pts[:-1]
        poly = Polygon(pts)
        ok = len(pts) >= 3 and poly.is_valid and poly.area > 0
        if ok and check_area and row.get("area"):
            ok = abs(poly.area - float(row["area"])) <= 0.02 * float(row["area"]) + 0.01
        return ok
    except Exception:
        return False


def _outline_covers(outs: list, prims: list, size: float) -> bool:
    """Все видимые линии вида лежат внутри очерка или на нём (с запасом 0,15 % габарита, не меньше 0,05 мм). Сравнения рамок мало:
    выступ, не попавший в очерк, может целиком лежать внутри рамки окружности (p03515)."""
    try:
        from shapely.geometry import MultiPoint, Polygon
        from shapely.ops import unary_union
        region = unary_union([Polygon(_ring_points(lp)).buffer(0) for lp in outs])
    except Exception:
        return True
    tol = max(0.05, 0.0015 * max(size, 1.0))                     # 0,5 % пропускал полосу 1,5 мм вне очерка (p05131)
    region = region.buffer(tol)
    vp, segs_ = [], []
    for p in prims:
        if p.get("style") == "hidden" or p["type"] == "hatch_region":
            continue
        t_ = p["type"]
        if t_ == "line":
            segs_.append([tuple(p["p0"]), tuple(p["p1"])])          # линия целиком, а не концы и середина (p02395)
        elif t_ == "polyline" and len(p.get("pts", [])) >= 2:
            segs_.append([tuple(q) for q in p["pts"]])
        elif t_ in ("circle", "arc"):
            c, r = p["c"], p["r"]
            a0, a1 = (0.0, 360.0) if t_ == "circle" else (p["a0"], p["a1"])
            span = (a1 - a0) % 360.0 or 360.0
            vp += [(c[0] + r * math.cos(math.radians(a0 + span * k / 8)), c[1] + r * math.sin(math.radians(a0 + span * k / 8)))
                   for k in range(9)]
    if not vp and not segs_:
        return True
    try:
        from shapely.geometry import LineString
        if vp and not region.covers(MultiPoint([tuple(q) for q in vp])):
            return False
        return all(region.covers(LineString(s)) for s in segs_ if len(set(s)) >= 2)
    except Exception:
        return True

faces_stats: dict = {}


def _face_loops(v, shape, size, ray, pt, radius, fit_tol: float, warn: list, opts: dict | None = None) -> list:
    """Грани вида, нарезанные видимыми линиями с Т-примыканием, — ступень, уступ, выступ до края, часть кармана:
    роль face, id «<вид>.faceN». Контуры outline / thru / feature такие области не дают (feature — только замкнутые
    кривые целиком внутри очерка), и их линии лежат россыпью в edges. Роль вспомогательная, как construction: линии
    граней остаются и в edges, в материал вида и псевдочертёж грани не входят — кому они не нужны, ничего не теряет.
    build_loops(sub_faces=True) отдаёт их с пометкой sub_face; повторы outline / thru / feature он отбрасывает сам.
    Контуры планировщика (v.meta["loops"]) этим не меняются: лист от граней не зависит."""
    if shape is None or ray is None or len(v.prims) > 3000:
        return []
    from ..geom.loops import build_loops
    try:
        loops = build_loops(v.prims, shape, v.z, v.x, size, intersector=ray, sub_faces=True, small_rays=True, **(opts or {}))
    except Exception as e:
        warn.append(f"{v.id}: грани не построены: {type(e).__name__}")
        return []
    name = v.id[2:].lower()
    # грань, которая не касается очерка и не лежит внутри другого контура, — замкнутый контур целиком внутри силуэта,
    # то есть feature. Правило замкнутых цепочек build_loops берёт только целые примитивы и такой контур теряет, если
    # он использует часть более длинной дуги (Т-примыкание: глухое Ø9, видное через паз R5, p02160)
    from shapely.geometry import Polygon
    eps = 0.002 + 2e-6 * max(size, 1.0)
    polys = lambda role: [Polygon(_ring_points(lp)).buffer(0) for lp in loops if lp["role"] == role and not lp.get("sub_face")]
    try:
        outl, inner = polys("outline"), polys("feature") + polys("thru")
    except Exception:
        outl, inner = [], []
    out, k, kf = [], 0, 0
    for lp in loops:
        if not lp.get("sub_face"):
            continue
        for q in _split_pinched(lp, size):
            promote, compact = False, 0.0
            if outl:
                try:
                    poly = Polygon(_ring_points(q)).buffer(0)
                    S, P = poly.area, poly.length
                    # только компактные (4πS/P² ≥ 0,4) и не мельче 0,5 мм²: узкие серпы вдоль дна пазов, клинья и
                    # куски витков резьбы (p02300, p01061, p01230) — не элементы, а грани
                    compact = 4 * math.pi * S / P ** 2 if P > 0 else 0.0
                    promote = S >= 0.5 and compact >= 0.4 and \
                        all(poly.boundary.distance(o.boundary) > eps for o in outl) and \
                        not any(f.buffer(eps).contains(poly) for f in inner)
                except Exception:
                    promote = False
            info: dict = {}
            role, rid = ("feature", f"feat{kf + 1}") if promote else ("face", f"face{k + 1}")
            row = _loop_row(name, dict(q, id=rid), role, pt, radius, fit_tol, size, info)
            # круглый элемент: окружность или дуга от 180° в границе (глухое Ø9, видное через паз; бобышка ⌀22 с линией
            # перехода). Многоугольные грани внутри силуэта — треугольники между линиями зубьев колеса, полосы
            # накатки, клинья — элементами не считаются: правило иначе давало сотни «feature» на одной детали (p02008)
            round_ = "circle" in row or any(
                q["t"] == "arc" and _sweep(q) >= math.pi - 1e-6 for q in (info.get("numeric") or []))
            if promote and not round_:
                promote = False
                row["role"], row["id"] = "face", f"{name}.face{k + 1}"
            if "circle" not in row and not _face_ok(info, _ring_area(q), size):
                # грань вспомогательная: неверную (щепка у кривой, зубец при выравнивании стыков) лучше не писать
                faces_stats["dropped"] = faces_stats.get("dropped", 0) + 1
                continue
            if promote:
                kf += 1
                faces_stats["promoted"] = faces_stats.get("promoted", 0) + 1
            else:
                k += 1
                faces_stats["kept"] = faces_stats.get("kept", 0) + 1
            out.append(row)
    return out


def _sweep(q: dict) -> float:
    """Угол дуги числового контура (_numeric_segs), рад, по модулю."""
    c = q["c"]
    a0 = math.atan2(q["p1"][1] - c[1], q["p1"][0] - c[0])
    a1 = math.atan2(q["p2"][1] - c[1], q["p2"][0] - c[0])
    da = a1 - a0
    if q["ccw"] and da <= 1e-12:
        da += 2 * math.pi
    if not q["ccw"] and da >= -1e-12:
        da -= 2 * math.pi
    return abs(da)


def _face_ok(info: dict, ring_area: float, size: float) -> bool:
    """Грань годна: собрана точным вариантом (стыки на общих точках, концы дуг на окружностях), кольцо правильное,
    площадь числового контура сходится с кольцом build_loops, и она не щепка. Щепка — грань тоньше 100 допусков
    проверки выражений (средняя ширина 2·S/P): её вершины записаны выражениями, верными лишь до допуска, и площадь
    уезжает на десятки процентов (p02050: 53 × 0,01 мм — почти совпавшие линии HLR, на листе не различимы)."""
    ns = info.get("numeric") or []
    if not ns or not info.get("precise") or not info.get("ring_ok"):
        return False
    pts = _nsegs_points(ns)
    a = abs(_shoelace(pts))
    per = sum(math.dist(u, w) for u, w in zip(pts, pts[1:] + pts[:1]))
    eps = 0.002 + 2e-6 * max(size, 1.0)
    if per <= 0 or 2 * a / per < 100 * eps:
        return False
    return abs(a - ring_area) <= 0.01 * ring_area + 0.01


def _nsegs_points(nsegs: list, step_deg: float = 2.0) -> list:
    """Точки числового контура (_numeric_segs), дуги — через step_deg."""
    pts = []
    for q in nsegs:
        pts.append(tuple(q["p1"]))
        if q["t"] == "arc":
            c, r = q["c"], q["r"]
            a0 = math.atan2(q["p1"][1] - c[1], q["p1"][0] - c[0])
            a1 = math.atan2(q["p2"][1] - c[1], q["p2"][0] - c[0])
            da = a1 - a0
            if q["ccw"] and da <= 1e-12:
                da += 2 * math.pi
            if not q["ccw"] and da >= -1e-12:
                da -= 2 * math.pi
            n = max(2, int(abs(math.degrees(da)) / step_deg))
            pts += [(c[0] + r * math.cos(a0 + da * j / n), c[1] + r * math.sin(a0 + da * j / n)) for j in range(1, n)]
    return pts


def _section_loops(v, regions: list, pt, num, radius, fit_tol: float, size: float, warn: list, shape=None,
                   ray=None) -> list:
    """Материал разреза (cut) и пустоты в нём (cut_hole). Все грани, на которые линии разреза делят вид
    (build_loops с sub_faces: смежные области штриховки — отдельные грани), сопоставляются с областями штриховки:
    совпавшая грань даёт контур из рёбер вида с выражениями. Область без пары остаётся числовым многоугольником."""
    from shapely.geometry import Polygon
    name = v.id[2:].lower()
    cand = None
    if shape is not None and ray is not None and len(v.prims) <= 3000:
        try:
            from ..geom.loops import build_loops
            cand = build_loops(v.prims, shape, v.z, v.x, size, sub_faces=True, intersector=ray, small_rays=True)
        except Exception:
            cand = None
    faces = []
    for lp in (cand if cand else v.meta.get("plan_loops") or []):
        try:
            poly = Polygon(_ring_points(lp))
            if poly.is_valid and poly.area > 0:
                faces.append((lp, poly))
        except Exception:
            continue

    def match(ring):
        try:
            target = Polygon(ring)
            if not target.is_valid:
                target = target.buffer(0)
        except Exception:
            return None
        best, best_err = None, 0.0
        for lp, poly in faces:
            if abs(poly.area - target.area) > 0.02 * target.area + 1e-6:
                continue
            try:
                err = poly.symmetric_difference(target).area / max(target.area, 1e-9)
            except Exception:
                continue
            if err < 0.01 and (best is None or err < best_err):
                best, best_err = lp, err
        return best

    out, k = [], 0
    for p in regions:
        rings = p["loops"]
        outer = match(rings[0])
        holes = [match(r) for r in rings[1:]]
        eid = p.get("eid")
        if outer is None or any(h is None for h in holes):
            # область, склеенная из нескольких смежных граней (перемычка без линии, общая штриховка): её материал —
            # объединение граней внутри неё, каждая — свой контур cut
            parts = _faces_inside(rings, faces)
            if parts:
                for lp in parts:
                    k += 1
                    row = _loop_row(name, dict(lp, id=f"cut{k}"), "cut", pt, radius, fit_tol, size)
                    row["region"] = eid
                    out.append(row)
                continue
            warn.append(f"разрез {name}: область штриховки {eid} без граней из рёбер — числовой многоугольник")
            out.append({"id": eid, "role": "cut", "numeric": True, "polygon": [num(q) for q in rings[0]],
                        "holes": [[num(q) for q in r] for r in rings[1:]]})
            continue
        k += 1
        row = _loop_row(name, dict(outer, id=f"cut{k}"), "cut", pt, radius, fit_tol, size)
        row["region"] = eid
        out.append(row)
        for j, h in enumerate(holes, 1):
            hr = _loop_row(name, dict(h, id=f"cut{k}h{j}"), "cut_hole", pt, radius, fit_tol, size)
            hr["region"] = eid
            out.append(hr)
    return out


def _faces_inside(rings: list, faces: list) -> list:
    """Грани, лежащие внутри области штриховки (внешний контур минус дыры), если их объединение и есть эта область."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    try:
        region = Polygon(rings[0], rings[1:]).buffer(0)
    except Exception:
        return []
    if region.is_empty or region.area <= 0:
        return []
    inside = []
    for lp, poly in faces:
        try:
            if poly.intersection(region).area >= 0.98 * poly.area:
                inside.append((lp, poly))
        except Exception:
            continue
    if not inside:
        return []
    try:
        err = unary_union([q for _, q in inside]).symmetric_difference(region).area / region.area
    except Exception:
        return []
    return [lp for lp, _ in inside] if err < 0.01 else []


def _ring_area(lp: dict) -> float:
    """Площадь контура build_loops по его кольцу (дуги — по 5°). Своя «точная» площадь build_loops (хорды + сегменты
    дуг) у мелких граней со скруглениями бывает неверна на проценты (p02571: 4,078 против 3,946 по кольцу и по
    выражениям эталона), а планировщик её не использует — эталон пишет площадь по кольцу."""
    if "circle" in lp:
        return float(lp["area"])
    try:
        a = abs(_shoelace([tuple(q) for q in _ring_points(lp)]))
    except Exception:
        return float(lp["area"])
    return a if a > 0 else float(lp["area"])


def _ring_points(lp: dict) -> list:
    """Точки контура build_loops для сравнения площадей (дуги — по 5°)."""
    if "circle" in lp:
        c, r = lp["circle"]["c"], lp["circle"]["r"]
        return [(c[0] + r * math.cos(a), c[1] + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 73)[:-1]]
    out = []
    for sg in lp["segs"]:
        if sg["t"] == "line":
            out.append(tuple(sg["p1"]))
        elif sg["t"] == "arc":
            c, r = sg["c"], float(sg["r"])
            a0 = math.atan2(sg["p1"][1] - c[1], sg["p1"][0] - c[0])
            a1 = math.atan2(sg["p2"][1] - c[1], sg["p2"][0] - c[0])
            da = a1 - a0
            if sg["ccw"] and da <= 1e-12:
                da += 2 * math.pi
            if not sg["ccw"] and da >= -1e-12:
                da -= 2 * math.pi
            if abs(da) > 2 * math.pi - 1e-3 and math.dist(sg["p1"], sg["p2"]) > 1e-7 * max(1.0, r):
                out.append(tuple(sg["p1"]))                           # крошечная дуга с развёрнутыми стыками: хорда
                continue
            n = max(2, int(abs(math.degrees(da)) / 5))
            out += [(c[0] + r * math.cos(a0 + da * i / n), c[1] + r * math.sin(a0 + da * i / n)) for i in range(n)]
        else:
            out += [tuple(q) for q in sg["pts"][:-1]]
    return out


def ortho_views(views):
    return [v for v in views if v.kind not in ("iso", "detail")]


# --------------------------------------------------------------- для метрики

def pseudo_blueprint(views, source: dict) -> dict:
    out = {"format": "pseudo_blueprint/v1", "units": "mm", "source": {"kind": "sheet", **source}, "views": []}
    for v in views:
        prims = []
        for p in v.prims:
            q = {k: val for k, val in p.items() if k != "eid"}
            prims.append(q)
        for m in v.marks:
            if m["kind"] == "axis":
                prims.append({"type": "line", "p0": m["p0"], "p1": m["p1"], "style": "centerline"})
        out["views"].append({"id": v.id, "kind": v.kind, "projection": {"dir": [-c for c in v.z], "up": list(
            (v.z[1] * v.x[2] - v.z[2] * v.x[1], v.z[2] * v.x[0] - v.z[0] * v.x[2], v.z[0] * v.x[1] - v.z[1] * v.x[0]))},
            "section": ({"depth": v.depth, "normal": list(v.z)} if v.kind == "section" else None),
            "bbox": list(v.bbox), "primitives": prims})
    return out
