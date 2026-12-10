#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Изолированный CLI-воркер генерации чертежа из STEP/IGES для Sheetgen Web (этап 4).
Читает JSON-параметры (--params-json), запускает копию пакета sheetgen в «чистом»
детерминированном веб-режиме (белая бумага, чёрные линии, основная надпись из формы),
пишет прогресс построчно в stdout (JSON Lines) и сохраняет sheet.png, preview.png,
sheet.pdf, sheet.svg и layers.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import random
import sys
import time
import traceback
from dataclasses import replace
from pathlib import Path

from PIL import Image

WORKER_DIR = Path(__file__).resolve().parent
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from sheetgen.draw import text as text_mod  # noqa: E402
from sheetgen.draw.render import render  # noqa: E402
from sheetgen.draw.style import PROFILES  # noqa: E402
from sheetgen.geom import brep, features, occ_io  # noqa: E402
from sheetgen.pipeline import _view_loops  # noqa: E402
from sheetgen.plan.dims import plan_dimensions  # noqa: E402
from sheetgen.plan.views import build_views, canonical_pose  # noqa: E402
from sheetgen.sheet.layout import build_sheet  # noqa: E402

MATERIAL_MAP: dict[str, tuple[str, str, float]] = {
    "steel45": ("Сталь 45 ГОСТ 1050-2013", "steel_hard", 7.85),
    "steel20": ("Сталь 20 ГОСТ 1050-2013", "steel_mild", 7.85),
    "stainless": ("Сталь 12Х18Н10Т ГОСТ 5632-2014", "steel_stainless", 7.90),
    "amg6": ("АМг6 ГОСТ 4784-2019", "alu", 2.64),
    "d16t": ("Д16Т ГОСТ 4784-2019", "alu", 2.78),
    "brass": ("Латунь ЛС59-1 ГОСТ 15527-2004", "bronze", 8.50),
    "bronze": ("БрАЖ9-4 ГОСТ 18175-78", "bronze", 7.60),
    "caprolon": ("Капролон ТУ 2224-036-00203803", "plastic", 1.15),
}

SHEET_ORDER = ["A4", "A3", "A2", "A1"]
ORIENTATION_RU = {"landscape": "альбомная", "portrait": "книжная"}

LAYER_BUCKET = {
    "visible": "visible",
    "cutplane": "visible",
    "hidden": "hidden",
    "center": "center",
    "dim": "dims",
    "ext": "dims",
    "leader": "dims",
    "arrow": "dims",
    "thin": "dims",
    "hatch": "hatch",
    "frame": "frame",
}


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def file_sha1(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def select_profile(standard: str, native_units: str) -> str:
    if standard == "GOST":
        return "gost_kompas"
    if standard == "ISO":
        return "iso_inventor"
    return "asme_solidworks_inch" if native_units == "inch" else "asme_inventor_mm"


def make_clean_style(standard: str, native_units: str, wanted_sheet: str, wanted_orientation: str):
    prof_name = select_profile(standard, native_units)
    base = PROFILES[prof_name]
    sheets = (wanted_sheet,) if wanted_sheet in SHEET_ORDER else ("A4", "A3", "A2", "A1")
    if wanted_orientation == "portrait":
        portrait_prob = 1.0
    elif wanted_orientation == "landscape":
        portrait_prob = 0.0
    else:
        portrait_prob = base.portrait_prob
    extra = {
        **(base.extra or {}),
        "p_tol": 0.0,
        "p_fit": 0.0,
        "p_rough": 0.0,
        "p_gdt": 0.0,
        "p_notes": 0.0,
        "p_rev": 0.0,
        "p_gen_rough": 0.0,
        "p_iso": 0.0,
    }
    return prof_name, replace(
        base,
        dpi=200,
        paper="#ffffff",
        ink="#1b1d20",
        dim_ink="#1b1d20",
        layer_ink={},
        sheets=sheets,
        portrait_prob=portrait_prob,
        extra=extra,
    )


def map_error(exc: Exception) -> dict:
    cls = type(exc).__name__
    raw = str(exc)
    detail = f"{cls}: {raw}"
    if cls == "LoadError" or "тел в файле" in raw or "нет геометрии" in raw or "не читается" in raw:
        if "тел в файле" in raw and "тел в файле: 0" not in raw:
            msg = "Загрузите одну деталь, а не сборку: в файле обнаружено несколько твёрдых тел."
        else:
            msg = "Файл повреждён, не содержит твёрдого тела или формат не поддерживается."
        return {"code": "load", "message": msg, "detail": detail}
    return {
        "code": "geometry",
        "message": "Не удалось построить чертёж для этой геометрии. Попробуйте другую деталь.",
        "detail": detail,
    }


def make_preview(png_path: Path, preview_path: Path, max_side: int = 2000) -> None:
    with Image.open(png_path) as img:
        w, h = img.size
        longest = max(w, h)
        if longest > max_side:
            scale = max_side / longest
            resized = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
            resized.save(preview_path, format="PNG", optimize=True)
        else:
            img.save(preview_path, format="PNG", optimize=True)


def export_layers_summary(sheet, out_path: Path) -> None:
    counts = {"visible": 0, "hidden": 0, "center": 0, "dims": 0, "hatch": 0, "frame": 0}
    for p in sheet.prims:
        if p.get("type") == "text":
            bucket = "dims" if p.get("role") in ("dim", "tol_upper", "tol_lower") else "frame"
        else:
            bucket = LAYER_BUCKET.get(p.get("layer", ""), "visible")
        counts[bucket] += 1
    payload = {
        "widthMm": round(float(sheet.w), 2),
        "heightMm": round(float(sheet.h), 2),
        "totalPrimitives": len(sheet.prims),
        "layers": counts,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--params-json", required=True)
    parser.add_argument("--poly", action="store_true")
    args = parser.parse_args()

    step_path = Path(args.step)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    params = json.loads(args.params_json)
    t0 = time.time()

    try:
        standard = params.get("standard", "GOST")
        wanted_sheet = params.get("sheet", "auto")
        wanted_orientation = params.get("orientation", "auto")
        outputs = set(params.get("outputs") or ["png"])
        tb = params.get("titleBlock") or {}
        mat_id = tb.get("material", "steel45")
        mat_label, mat_class, density = MATERIAL_MAP.get(mat_id, MATERIAL_MAP["steel45"])

        digest = file_sha1(step_path)[:16]
        rng = random.Random(f"web:{digest}:{standard}")
        units = occ_io.native_units(step_path)
        prof_name, style = make_clean_style(standard, units, wanted_sheet, wanted_orientation)

        text_mod.GLYPH_SUBS.clear()
        if (style.extra or {}).get("times_as_x"):
            text_mod.GLYPH_SUBS["×"] = "x"

        emit({"event": "stage", "stage": "views"})
        shape = occ_io.single_solid(occ_io.load_shape(step_path))
        shape, rotational = canonical_pose(shape)
        box0 = occ_io.bbox(shape)
        cyl0 = brep.cylinders(shape)
        size0 = max(box0[3 + i] - box0[i] for i in range(3))
        ths = (
            features.refine_threads(shape, features.threads(cyl0, size0), cyl0, size0)
            + features.rifled_bores(shape, cyl0, size0)
        )
        shape, _ = features.suppress_threads(shape, ths, unify=not args.poly)
        views, info = build_views(shape, rotational, style, rng, poly=args.poly)

        emit({"event": "stage", "stage": "dimensions"})
        cyls = brep.cylinders(shape)
        try:
            feat = features.extract(shape, cyls, info["bbox"], info["size"])
        except Exception:
            feat = {"features": [], "stats": {"n": 0, "error": True}}
        srng = random.Random(f"web:{digest}:{standard}:sem")
        feat["features"] = features.assign_roles(feat["features"], info["size"], srng)
        feat["datums"] = features.datums(shape, rotational, cyls)
        _view_loops(views, shape, info["size"])
        plan = plan_dimensions(
            views,
            info,
            cyls,
            style,
            rng,
            defect_rate=0.0,
            feats=feat["features"],
            threads=[t for t in ths if t.nominal],
        )

        emit({"event": "stage", "stage": "layout"})
        vol_mm3 = max(0.0, float(occ_io.volume(shape)))
        mass = round(vol_mm3 * 1e-6 * density, 3)
        today_iso = dt.date.today().isoformat()
        desig = (tb.get("designation") or "").strip() or f"SGW-{digest[:6].upper()}"
        plan.stats["material_class"] = mat_class
        plan.stats["designation"] = desig
        meta = {
            "title": (tb.get("name") or "Деталь").strip(),
            "designation": desig,
            "material": mat_label,
            "material_class": mat_class,
            "mass_kg": mass,
            "developer": (tb.get("developer") or "").strip(),
            "organization": (tb.get("organization") or "").strip(),
            "date": today_iso,
        }
        sem = features.sheet_semantics(feat["features"], feat["datums"], rotational, srng)
        sheet = build_sheet(views, plan, style, rng, meta, sem)

        emit({"event": "stage", "stage": "render"})
        png_path = out_dir / "sheet.png"
        preview_path = out_dir / "preview.png"
        pdf_path = (out_dir / "sheet.pdf") if "pdf" in outputs else None
        svg_path = (out_dir / "sheet.svg") if "svg" in outputs else None
        render(sheet, png=png_path, pdf=pdf_path, svg=svg_path)
        make_preview(png_path, preview_path, max_side=2000)
        export_layers_summary(sheet, out_dir / "layers.json")

        actual_sheet = str(sheet.meta.get("sheet") or "A3")
        if actual_sheet not in SHEET_ORDER:
            actual_sheet = "A3"
        actual_orientation = "portrait" if sheet.h > sheet.w else "landscape"
        notes: list[str] = []
        if wanted_sheet != "auto" and wanted_sheet != actual_sheet:
            if SHEET_ORDER.index(actual_sheet) > SHEET_ORDER.index(wanted_sheet):
                notes.append(f"На {wanted_sheet} виды с размерами не помещаются — лист построен на {actual_sheet}.")
            else:
                notes.append(f"Деталь поместилась на меньший формат — лист построен на {actual_sheet}.")
        if wanted_orientation != "auto" and wanted_orientation != actual_orientation:
            notes.append(f"Ориентация выбрана по раскладке видов: {ORIENTATION_RU[actual_orientation]}.")
        if args.poly:
            notes.append("Точный HLR не уложился в лимит — лист построен в упрощённом полигональном режиме.")
        if sheet.meta.get("fits") is False or sheet.meta.get("layout_ok") is False:
            notes.append("Компоновка плотная: рекомендуется проверить отступы или выбрать больший формат.")

        dim_count = sum(1 for p in sheet.prims if p.get("type") == "text" and p.get("role") == "dim")
        available = ["png"]
        if pdf_path and pdf_path.exists():
            available.append("pdf")
        if svg_path and svg_path.exists():
            available.append("svg")

        result = {
            "kind": "generated",
            "profile": prof_name,
            "sheet": actual_sheet,
            "orientation": actual_orientation,
            "scale": str(sheet.meta.get("scale_text") or "1:1"),
            "views": len(views),
            "dimensions": dim_count,
            "massKg": mass,
            "totalSeconds": round(time.time() - t0, 2),
            "availableFormats": available,
            "poly": bool(args.poly),
            "hasLayers": True,
            "notes": notes,
        }
        (out_dir / "meta.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        emit({"event": "done", "ok": True, "result": result})
        return 0
    except Exception as exc:
        err = map_error(exc)
        err["trace"] = traceback.format_exc()[-1000:]
        (out_dir / "error.json").write_text(json.dumps(err, ensure_ascii=False, indent=2), encoding="utf-8")
        emit({"event": "done", "ok": False, "error": {"code": err["code"], "message": err["message"], "detail": err["detail"]}})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
