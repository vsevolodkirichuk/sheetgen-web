# -*- coding: utf-8 -*-
"""
Чистый лист → «скан» или «фото» с согласованным эталоном. Всё делается в пространстве картинки уже после рендера:
геометрия (geometry.Mapping) переносит и растр, и примитивы 01_vector.json, фотометрия (effects) координат не меняет.

    from sheetgen.degrade import degrade
    res = degrade(sheet_gray_uint8, vector_json, seed=7, preset="phone_photo", stem="scan_0")
    res["image"], res["vector"], res["meta"], res["mapping"].apply(points)
"""
from __future__ import annotations

import cv2
import numpy as np

from .effects import Ctx, apply_effects
from .geometry import Mapping, make_mapping, transform_vector
from .presets import PRESETS, draw_effect, sample_recipe

__all__ = ["degrade", "Mapping", "PRESETS", "sample_recipe", "draw_effect", "make_mapping", "transform_vector"]


def degrade(sheet: np.ndarray, vec: dict, seed: int, preset: str = "random", stem: str = "scan_0", other=None, recipe: dict | None = None) -> dict:
    """sheet — серый uint8 (белый фон); vec — 01_vector.json; other — другой лист для просвечивания оборота (массив или
    функция без аргументов, зовётся только если эффект выпал; None — свой же лист вверх ногами). recipe — повторить готовый."""
    if recipe is None:
        preset, recipe = sample_recipe(seed, preset)
    h, w = sheet.shape[:2]
    ppm_in = float(vec["image"]["px_per_mm"])
    m = make_mapping((w, h), ppm_in, recipe["geometry"])
    J = m.jacobian([[w / 2, h / 2]])[0]
    ppm_xy = (float(np.linalg.norm(J[:, 0])) * ppm_in, float(np.linalg.norm(J[:, 1])) * ppm_in)
    ext = ".jpg" if "jpeg" in recipe else ".png"
    vector = transform_vector(vec, m, stem + ext, ppm_xy)

    verso = None
    if "bleed_through" in recipe:
        o = other() if callable(other) else other
        o = cv2.rotate(sheet, cv2.ROTATE_180) if o is None else o
        verso = m.warp(cv2.resize(np.ascontiguousarray(o[:, ::-1]), (w, h), interpolation=cv2.INTER_AREA), 255)
    texts = [(p["id"], np.array(p["quad"])) for p in vector["primitives"] if p["type"] == "text" and not p.get("outside")]
    ctx = Ctx(m, (ppm_xy[0] * ppm_xy[1]) ** 0.5, ppm_in, recipe["output"]["color"], recipe["geometry"]["bg"], texts, verso)
    img = m.warp(sheet, 255).astype(np.float32)[..., None] / 255.0
    image = apply_effects(img, recipe, ctx)

    meta = {"seed": int(seed), "preset": preset, "recipe": recipe, **m.to_json(),
            "image": {"file": stem + ext, "width": m.size_out[0], "height": m.size_out[1], "px_per_mm_x": round(ppm_xy[0], 5),
                      "px_per_mm_y": round(ppm_xy[1], 5), "color": image.ndim == 3, "binary": ctx.binary},
            "source": {"file": vec["image"].get("file", "sheet.png"), "width": w, "height": h, "px_per_mm": ppm_in},
            "unmapped": sum(1 for p in vector["primitives"] if p.get("unmapped"))}      # примитивы незнакомых типов, оставленные как есть
    return {"image": image, "encoded": ctx.encoded, "ext": ext, "vector": vector, "meta": meta, "mapping": m, "binary": ctx.binary}
