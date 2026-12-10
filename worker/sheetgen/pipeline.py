# -*- coding: utf-8 -*-
"""Одна деталь → один лист с эталонами. Ничего не удаляет: готовый вариант (есть meta.json) пропускается."""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .draw.render import render
from .draw.style import PROFILES, author_style, visual_style
from .export.gt import export_all
from .geom import brep, features, occ_io
from .plan.dims import plan_dimensions
from .plan.views import build_views, canonical_pose
from .sheet.layout import build_sheet

INCH_PROFILES = ["asme_solidworks_inch", "asme_solidworks_inch", "asme_inventor_mm"]


def part_id(path: Path) -> str:
    """Имя папки + имя файла, очищенные, плюс хвост хеша пути: длинные имена не дают совпадений при обрезке."""
    raw = f"{path.parent.name}__{path.stem}"
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw)[:80].strip("_")
    return f"{clean}_{hashlib.sha1(str(path).encode('utf-8')).hexdigest()[:8]}"


def pick_profile(units: str, rng: random.Random, profile: str | None, standard: str | None = None) -> str:
    """Профиль листа. standard ограничивает выбор одним стандартом: так каждая деталь получает и ГОСТ, и ASME,
    и ISO, а не 85 % ISO, как выходит при свободном броске по долям CAD-систем."""
    if profile:
        return profile
    from .draw.style import PROFILES, PROFILE_WEIGHTS
    if not standard:
        if units == "inch":
            return rng.choice(INCH_PROFILES)
        names = [n for n in PROFILE_WEIGHTS if n != "asme_solidworks_inch"]
        return rng.choices(names, weights=[PROFILE_WEIGHTS[n] for n in names])[0]
    names = [n for n in PROFILE_WEIGHTS if PROFILES[n].standard == standard]
    # Деталь с дюймовой моделью по ГОСТ или ISO чертят в миллиметрах — так и делают при переводе проекта.
    # Дюймовый профиль остаётся только там, где он уместен: ASME на детали, смоделированной в дюймах.
    keep_inch = standard == "ASME" and units == "inch"
    names = [n for n in names if keep_inch or PROFILES[n].units != "inch"] or names
    return rng.choices(names, weights=[PROFILE_WEIGHTS[n] for n in names])[0]


def generate(step_path: str | Path, out_root: str | Path, variant: int = 0, seed: int = 0, profile: str | None = None,
             author: int | None = None, poly: bool = False, pdf: bool = False, defect_rate: float = 0.0,
             standard: str | None = None) -> dict:
    step_path, out_root = Path(step_path), Path(out_root)
    out = out_root / part_id(step_path) / f"v{variant}"
    if (out / "meta.json").exists():
        return {"status": "skip", "out": str(out)}
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    times: dict[str, float] = {}
    try:
        rng = random.Random(f"{seed}:{part_id(step_path)}:{variant}")
        units = occ_io.native_units(step_path)
        prof = pick_profile(units, rng, profile, standard)
        author = author if author is not None else rng.randrange(10_000)
        style = author_style(prof, author)
        # Оформление (шрифт, стрелка, толщины, чернила, бумага) бросается своим потоком: правка пулов не должна
        # сдвигать ни выбор схемы простановки, ни расстановку размеров — иначе метрики «до/после» несравнимы.
        style = visual_style(style, random.Random(f"{seed}:{part_id(step_path)}:{variant}:vis"))
        from .draw import text as _text_mod
        _text_mod.GLYPH_SUBS.clear()
        if style.extra.get("times_as_x"):
            _text_mod.GLYPH_SUBS["×"] = "x"

        t = time.time()
        shape = occ_io.single_solid(occ_io.load_shape(step_path))
        shape, rotational = canonical_pose(shape)
        # резьба, вычерченная в теле витками, заменяется гладкой поверхностью: на чертеже её показывают условно,
        # а витки в проекции дают сотни рёбер, которые не читаются и не образмериваются
        box0 = occ_io.bbox(shape)
        cyl0, size0 = brep.cylinders(shape), max(box0[3 + i] - box0[i] for i in range(3))
        ths = features.refine_threads(shape, features.threads(cyl0, size0), cyl0, size0) + \
            features.rifled_bores(shape, cyl0, size0)
        shape, n_thr = features.suppress_threads(shape, ths, unify=not poly)   # после таймаута без склейки граней
        times["load"] = time.time() - t

        t = time.time()
        views, info = build_views(shape, rotational, style, rng, poly=poly)
        times["views"] = time.time() - t

        t = time.time()
        cyls = brep.cylinders(shape)
        try:
            feat = features.extract(shape, cyls, info["bbox"], info["size"])
        except Exception:
            feat = {"features": [], "stats": {"n": 0, "error": True}}
        # собственный поток случайных чисел: назначение ролей не должно сдвигать выбор схемы простановки,
        # иначе любая правка оформления «чинит» или «ломает» размеры на соседних листах
        srng = random.Random(f"{seed}:{part_id(step_path)}:{variant}:sem")
        feat["features"] = features.assign_roles(feat["features"], info["size"], srng)
        feat["datums"] = features.datums(shape, rotational, cyls)
        # Грани видов (outline / thru / feature) строятся до простановки: по ним планировщик находит окна и карманы,
        # в том числе примыкающие к другим линиям. Эталон стадии 3 берёт их же, второй раз не строит.
        _view_loops(views, shape, info["size"])
        plan = plan_dimensions(views, info, cyls, style, rng, defect_rate=defect_rate, feats=feat["features"],
                               threads=[t for t in ths if t.nominal])
        plan.stats["seed"] = rng.randrange(1 << 30)
        # материал выбирается один раз: его видит и основная надпись, и примечания, иначе на листе появляются
        # взаимоисключающие требования (закалить сталь до 40-45 HRC и анодировать её же)
        from .sheet.titleblock import MATERIALS
        mat, mat_class = rng.choice(MATERIALS["ru" if style.lang == "ru" else "en"])
        if style.titleblock == "none":
            mat_class = ""                                   # материал на листе не указан: требований к нему не даём
        plan.stats["material_class"] = mat_class
        desig = f"{rng.choice('ABCDKMPR')}{rng.randrange(100, 999)}-{rng.randrange(10, 99)}"
        # дата своя у каждого листа: одна дата на весь набор — заметный признак синтетики
        date = f"{rng.randrange(2018, 2026)}-{rng.randrange(1, 13):02d}-{rng.randrange(1, 29):02d}"
        vol = occ_io.volume(shape)
        from .sheet.titleblock import mass_kg
        # Разметка набора, если она есть: вид детали в название, номер модели в обозначение. Иначе имя
        # выводится из геометрии и имени файла, как раньше.
        pmeta = part_meta(step_path)
        kind_ru = (pmeta.get("kind") or "").strip()
        model_name = (pmeta.get("model_name") or "").strip()
        if style.lang == "ru" and kind_ru:
            title = kind_ru[:1].upper() + kind_ru[1:]
        else:
            # Имя модели в библиотеках — это часто название изделия целиком («100 Watt Work Led Lantern»)
            # или один код («00002-0830-c»). Годится только то, где есть настоящее слово; иначе название
            # выводится из геометрии, как и раньше.
            cleaned = _clean_name(model_name)
            good = any(len(w) >= 3 and w.isalpha() for w in cleaned.split())
            title = cleaned if good else NAME_EN.get(_shape_kind(shape, rotational, feat), "Part")
        # Обозначение — код, а не фраза: пробелы в нём означают, что это название изделия.
        if model_name and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,23}", model_name) and re.search(r"\d", model_name):
            desig = model_name.upper()
            plan.stats["designation"] = desig
        meta = {"title": title,
                "material": mat, "material_class": mat_class, "mass_kg": mass_kg(vol, mat_class),
                "designation": desig, "date": date}
        plan.stats["designation"] = desig
        sem = features.sheet_semantics(feat["features"], feat["datums"], rotational, srng)
        sheet = build_sheet(views, plan, style, rng, meta, sem)
        times["plan_layout"] = time.time() - t

        t = time.time()
        render(sheet, png=out / "sheet.png", pdf=(out / "sheet.pdf") if pdf else None)
        times["render"] = time.time() - t

        t = time.time()
        counts = export_all(sheet, views, plan, out, {"file": step_path.name}, shape=shape, size=info["size"])
        times["export"] = time.time() - t

        stats = brep.face_stats(shape)
        result = {
            "status": "ok", "generator": __version__, "source": str(step_path), "native_units": units, "profile": prof,
            "author": author, "seed": seed, "variant": variant, "hlr": "poly" if poly else "exact", "rotational": rotational,
            "sheet": sheet.meta.get("sheet"), "sheet_mm": [sheet.w, sheet.h], "scale": sheet.meta["scale_text"],
            "fits": sheet.meta.get("fits"), "layout_ok": sheet.meta.get("layout_ok"), "view_mm": sheet.meta.get("view_mm"), "callouts_lost": sheet.meta.get("callouts_lost"), "layout_blowup": sheet.meta.get("layout_blowup"), "inner_dims": sheet.meta.get("inner_dims"), "drawn": sheet.meta.get("drawn"), "dpi": style.dpi, "views": [v.id for v in views], "faces": stats,
            "material": mat, "material_class": mat_class, "mass_kg": round(meta.get("mass_kg") or 0.0, 4),
            "part_name": meta.get("title"), "part_kind": kind_ru or None,
            "source_url": pmeta.get("source_url"), "source_author": pmeta.get("author"),
            "part_ref": pmeta.get("id") or pmeta.get("slug"), "size_mm": round(info["size"], 3), "volume_mm3": round(occ_io.volume(shape), 3), "plan": plan.stats, "defects": plan.defects, "gt": counts, "features": {**feat["stats"], "fits": [{"d": round(f.d, 3), "fit": f.fit, "ra": f.ra, "kind": f.kind}
                                                   for f in feat["features"] if f.role == "fit"],
                         "datums": [{"letter": d.letter, "kind": d.kind} for d in feat["datums"]]}, "threads": [{"text": t.text, "internal": t.internal, "d": round(2 * t.r_major, 3),
                                                     "len": round(t.v_max - t.v_min, 2)} for t in ths if t.nominal],
            "style": {k: v for k, v in asdict(style).items() if k != "extra"},
            "times": {k: round(v, 3) for k, v in times.items()}, "total_s": round(time.time() - t0, 3)}
        (out / "meta.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return result
    except Exception as e:
        err = {"status": "error", "source": str(step_path), "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:],
               "poly": poly, "total_s": round(time.time() - t0, 3)}
        (out / "error.json").write_text(json.dumps(err, ensure_ascii=False, indent=1), encoding="utf-8")
        return err


# Наименование по ГОСТ 2.109: существительное в именительном падеже. Имя файла из чужой модели («GF Opgaven 11E»,
# «Practiceproblems 1 2») в графу наименования не годится, поэтому для ГОСТ оно выводится из признаков детали.
NAME_EN = {"shaft": "Shaft", "bushing": "Bushing", "flange": "Flange", "disc": "Disc", "pulley": "Pulley",
           "gear": "Gear", "plate": "Plate", "bracket": "Bracket", "cover": "Cover", "body": "Body"}
NAME_RU = {"shaft": "Вал", "bushing": "Втулка", "flange": "Фланец", "disc": "Диск", "pulley": "Шкив",
           "plate": "Планка", "bracket": "Кронштейн", "body": "Корпус", "cover": "Крышка", "part": "Деталь"}


def _view_loops(views, shape, size: float) -> None:
    try:
        from .geom.loops import build_loops, make_intersector
        ray = make_intersector(shape, size)
    except Exception:
        return
    for v in views:
        if v.kind in ("iso", "detail") or len(v.prims) > 3000:
            continue
        warn: list = []
        # у разреза эталон берёт контуры сечения сам (role cut); грани нужны только планировщику — хранятся отдельно
        key = "plan_loops" if v.kind == "section" else "loops"
        try:
            v.meta[key] = build_loops(v.prims, shape, v.z, v.x, size, warnings=warn, intersector=ray)
            if key == "loops":
                v.meta["loops_warn"] = warn
        except Exception:
            v.meta.pop(key, None)


def _shape_kind(shape, rotational: bool, feat: dict) -> str:
    """Тип детали по пропорциям и составу элементов — для наименования в основной надписи."""
    from .geom import occ_io as _io
    box = _io.bbox(shape)
    ext = sorted(box[3 + i] - box[i] for i in range(3))
    thin = ext[0] < 0.25 * ext[2]
    holes = (feat.get("stats") or {}).get("hole", 0)
    if rotational:
        if thin:
            return "flange" if holes >= 3 else "disc"
        return "shaft" if ext[2] > 2.5 * ext[1] else "bushing"
    if thin:
        return "plate" if holes <= 2 else "bracket"
    return "body" if holes >= 4 else "cover"


def _part_name(shape, rotational: bool, feat: dict, style, fallback: str) -> str:
    if style.lang != "ru":
        return fallback
    try:
        return NAME_RU.get(_shape_kind(shape, rotational, feat), "Деталь")
    except Exception:
        return "Деталь"


def part_meta(path: Path) -> dict:
    """Разметка детали рядом с моделью, если набор её несёт.

    В наборах, собранных из библиотек, файл называется model.stp у всех деталей, и лист получил бы одно и то
    же имя на весь набор. Соседний meta.json обычно знает и настоящее имя, и вид детали, и откуда она взята."""
    for name in ("meta.json", "part.json"):
        f = path.parent / name
        if not f.exists():
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def _clean_name(raw: str) -> str:
    words = re.sub(r"[^A-Za-zА-Яа-я0-9]+", " ", raw or "").split()
    words = [w for w in words if not w.isdigit() or len(w) < 4][:3]
    return " ".join(words).title()


def _title(path: Path) -> str:
    stem = path.stem if path.stem.lower() not in ("model", "part", "body") else path.parent.name.split("__")[-1]
    words = re.sub(r"[^A-Za-zА-Яа-я0-9]+", " ", stem).split()
    words = [w for w in words if not w.isdigit() or len(w) < 4][:3]
    return " ".join(words).title() or "Part"
