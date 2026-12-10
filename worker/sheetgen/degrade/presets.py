# -*- coding: utf-8 -*-
"""
Пресеты и розыгрыш рецепта. Рецепт — словарь «эффект → разыгранные параметры» плюс geometry и output; он целиком
определяется целым seed и целиком пишется в scan_<k>.json: по нему скан воспроизводится без пресета.

Запись диапазона: (lo, hi) — равномерно (оба целые → целое), [a, b, c] — выбор (повтор = больший вес), иначе константа.
В пресете эффект задан вероятностью или парой (вероятность, {поправки к диапазонам из DEFAULTS}).
"""
from __future__ import annotations

import numpy as np

DPI = {150: 5.906, 200: 7.874, 300: 11.811, 400: 15.748}

DEFAULTS = {
    "fade": {"density": (0.5, 0.95), "uneven": (0.0, 0.4), "cell_mm": (30, 90)},
    "paper": {"style": "plain", "yellow": (0.0, 0.12), "bright": (0.94, 1.0), "texture": (0.008, 0.03), "cell_mm": (2.0, 8.0),
              "edge": (0.0, 0.04), "edge_mm": (8, 30), "ink": (0.04, 0.2), "foxing": 0},
    "bleed_through": {"alpha": (0.04, 0.12), "blur_mm": (0.2, 0.5)},
    "stain": {"r_mm": (10, 35), "strength": (0.2, 0.5), "ring": [True, False], "fx": (0.1, 0.9), "fy": (0.1, 0.9)},
    "fold": {"n": (1, 3), "depth": (0.08, 0.3), "soft_mm": (0.8, 2.5), "wear": (0.0, 0.6)},
    "holes": {"n": [2, 2, 4], "d_mm": (5.0, 6.5), "edge_mm": (9.0, 14.0), "shift_mm": (-15, 15), "side": ["left", "left", "top"]},
    "staple": {"removed": [False, True], "len_mm": (10, 13), "angle": (-65, -20), "x_mm": (10, 22), "y_mm": (10, 20)},
    "stamp": {"shape": ["circle", "rect"], "size_mm": (22, 45), "alpha": (0.45, 0.9), "angle": (-25, 25), "fx": (0.12, 0.88), "fy": (0.12, 0.88),
              "color": [[0.15, 0.2, 0.6], [0.15, 0.2, 0.6], [0.35, 0.15, 0.55], [0.7, 0.12, 0.15], [0.15, 0.15, 0.2]]},
    "handwriting": {"n": (1, 3), "width_mm": (0.3, 0.6), "alpha": (0.6, 0.95)},
    "illumination": {"grad": (0.03, 0.15), "angle": (0, 360), "vignette": (0.0, 0.1), "cast": (-0.02, 0.02),
                     "shadow": 0.0, "shadow_angle": (0, 360), "shadow_off": (0.1, 0.8), "shadow_soft": (0.05, 0.4)},
    "gauss_blur": {"sigma_mm": (0.03, 0.1)},
    "defocus": {"r_mm": (0.1, 0.35)},
    "motion_blur": {"len_mm": (0.2, 0.9), "angle": (0, 180)},
    "photocopy": {"gens": (1, 4), "sigma_mm": (0.02, 0.06), "thr": (0.6, 0.8), "gain": (5.0, 14.0), "noise": (0.03, 0.09), "specks": (0.0, 0.0003)},
    "toner_streaks": {"n": (1, 6), "width_mm": (0.2, 2.5), "strength": (0.05, 0.4), "axis": ["v", "v", "h"], "light": (0.0, 0.6)},
    "noise": {"sigma": (0.006, 0.03), "chroma": (0.0, 0.008)},
    "binarize": {"method": ["otsu", "adaptive", "fixed"], "thr": (0.5, 0.72), "bias": (-0.06, 0.1), "wobble": (0.0, 0.1),
                 "morph": [-1, 0, 0, 1], "frac": (0.3, 1.0), "block_mm": (6, 16), "C": (8, 18)},
    "salt_pepper": {"density": (0.0002, 0.002), "salt": (0.2, 0.6), "blob": (0.0, 0.4)},
    "jpeg": {"quality": (25, 90)},
}

BG = {"white": ([0.93, 0.93, 0.92], 0.25, 0.8), "black": ([0.05, 0.05, 0.06], 0.0, 0.5),
      "desk": ([0.42, 0.31, 0.22], 0.45, 3.0), "gray": ([0.35, 0.36, 0.38], 0.4, 2.5)}        # цвет, сила тени у края листа, её ширина в мм

# geometry: ppm — целевое разрешение, px/мм; rot_deg; aniso — разница масштабов осей; tilt_deg — наклон камеры; border_mm —
# поле (+) или обрезка (−) по каждой стороне; nonrigid — (вероятность, виды, амплитуда в мм); bg — что вокруг листа.
PRESETS = {
    "clean_scan": {"weight": 1.0, "color": 0.2,
                   "geometry": {"ppm": [DPI[200], DPI[300], DPI[300], DPI[400]], "rot_deg": (-0.4, 0.4), "aniso": (0.0, 0.003), "border_mm": (-1.5, 0.0)},
                   "fx": {"paper": (1, {"texture": (0.004, 0.012), "yellow": (0.0, 0.04), "ink": (0.03, 0.1)}), "gauss_blur": (0.9, {"sigma_mm": (0.02, 0.05)}),
                          "noise": (0.8, {"sigma": (0.003, 0.012)}), "jpeg": (0.5, {"quality": (75, 92)})}},
    "office_scan": {"weight": 3.0, "color": 0.35,
                    "geometry": {"ppm": [DPI[150], DPI[200], DPI[200], DPI[300]], "rot_deg": (-1.5, 1.5), "aniso": (0.0, 0.015), "border_mm": (-2.0, 7.0),
                                 "bg": ["white", "white", "black"], "nonrigid": (0.2, ["feed"], (0.2, 0.6))},
                    "fx": {"paper": 1, "fade": 0.3, "bleed_through": 0.15, "stain": 0.06, "fold": 0.3, "holes": 0.35, "staple": 0.2, "stamp": 0.3,
                           "handwriting": 0.35, "illumination": 0.3, "gauss_blur": 0.9, "noise": 0.9, "binarize": 0.2, "salt_pepper": 0.1,
                           "jpeg": (0.6, {"quality": (40, 90)})}},
    "photocopy": {"weight": 2.0, "color": 0.0,
                  "geometry": {"ppm": [DPI[150], DPI[200], DPI[200], DPI[300]], "rot_deg": (-2.5, 2.5), "aniso": (0.01, 0.04), "border_mm": (-3.0, 6.0),
                               "bg": ["black", "black", "white"], "nonrigid": (0.2, ["feed", "curl"], (0.3, 1.2))},
                  "fx": {"paper": (1, {"ink": (0.02, 0.1)}), "fold": 0.35, "holes": 0.35, "staple": 0.25, "stamp": 0.25, "handwriting": 0.25,
                         "illumination": (0.5, {"grad": (0.03, 0.14), "vignette": (0.0, 0.14)}), "gauss_blur": 0.7, "photocopy": 1, "toner_streaks": 0.6,
                         "noise": 0.8, "binarize": (0.2, {"method": ["otsu", "fixed"]}), "salt_pepper": 0.3, "jpeg": (0.5, {"quality": (35, 85)})}},
    "phone_photo": {"weight": 3.0, "color": 0.9,
                    "geometry": {"ppm": (3.0, 9.0), "rot_deg": (-3.0, 3.0), "aniso": (0.0, 0.01), "tilt_deg": 12.0, "border_mm": (4.0, 35.0),
                                 "bg": ["desk", "desk", "gray", "white"], "nonrigid": (0.6, ["wave", "wave", "curl"], (0.6, 2.5))},
                    "fx": {"paper": (1, {"yellow": (0.0, 0.3), "texture": (0.01, 0.04)}), "fade": 0.3, "stain": 0.1, "fold": 0.5, "holes": 0.2, "stamp": 0.3,
                           "handwriting": 0.4, "illumination": (1, {"grad": (0.08, 0.35), "vignette": (0.05, 0.3), "cast": (-0.07, 0.07), "shadow": (0.0, 0.45)}),
                           "gauss_blur": 0.5, "defocus": 0.35, "motion_blur": 0.25, "noise": (0.95, {"sigma": (0.01, 0.04), "chroma": (0.003, 0.015)}),
                           "jpeg": (0.95, {"quality": (45, 90)})}},
    "fax_lowres": {"weight": 1.5, "color": 0.0,
                   "geometry": {"ppm": (1.5, 5.0), "rot_deg": (-2.0, 2.0), "aniso": (0.01, 0.04), "border_mm": (-3.0, 2.0), "bg": ["white", "black"],
                                "nonrigid": (0.3, ["feed"], (0.3, 1.0))},
                   "fx": {"paper": 1, "fade": (0.3, {"density": (0.75, 1.0)}), "holes": 0.2, "stamp": 0.15, "handwriting": 0.2, "gauss_blur": 0.8, "toner_streaks": (0.3, {"n": (1, 3)}),
                          "noise": (1, {"sigma": (0.01, 0.04)}), "binarize": (0.85, {"morph": [-1, -1, 0, 1, 1]}), "salt_pepper": 0.8,
                          "jpeg": (0.3, {"quality": (25, 60)})}},
    "old_paper": {"weight": 2.0, "color": 0.75,
                  "geometry": {"ppm": [DPI[150], DPI[200], DPI[200], DPI[300]], "rot_deg": (-2.0, 2.0), "aniso": (0.0, 0.02), "border_mm": (-2.0, 8.0),
                               "bg": ["white", "black", "gray"], "nonrigid": (0.35, ["wave", "curl"], (0.4, 1.8))},
                  "fx": {"paper": (1, {"yellow": (0.35, 1.0), "bright": (0.85, 0.97), "texture": (0.02, 0.06), "edge": (0.05, 0.3), "ink": (0.1, 0.3), "foxing": (0, 60)}),
                         "fade": (0.8, {"density": (0.4, 0.85)}), "bleed_through": 0.3, "stain": 0.35, "fold": (0.7, {"n": (1, 4), "wear": (0.2, 0.9)}),
                         "holes": 0.3, "staple": 0.2, "stamp": 0.5, "handwriting": 0.5, "illumination": 0.4, "gauss_blur": 0.9, "noise": 0.9,
                         "jpeg": (0.6, {"quality": (40, 90)})}},
    "blueprint_cyan": {"weight": 1.0, "color": 1.0,
                       "geometry": {"ppm": [DPI[150], DPI[200], DPI[200], DPI[300]], "rot_deg": (-2.0, 2.0), "aniso": (0.0, 0.02), "tilt_deg": [0.0, 0.0, 6.0],
                                    "border_mm": (-2.0, 10.0), "bg": ["white", "gray", "desk"], "nonrigid": (0.35, ["wave", "curl"], (0.4, 1.8))},
                       "fx": {"paper": (1, {"style": ["cyanotype", "cyanotype", "diazo"], "yellow": (0.0, 1.0), "texture": (0.03, 0.08), "cell_mm": (4.0, 20.0),
                                            "edge": (0.0, 0.25)}),
                              "fade": (0.7, {"density": (0.55, 0.95), "uneven": (0.1, 0.5)}), "stain": 0.2, "fold": (0.7, {"n": (1, 4), "wear": (0.2, 0.9)}),
                              "holes": 0.2, "handwriting": 0.3, "illumination": 0.5, "gauss_blur": (1, {"sigma_mm": (0.06, 0.18)}), "noise": 0.9,
                              "jpeg": (0.6, {"quality": (45, 90)})}},
}


def _draw(rng, spec):
    if isinstance(spec, tuple):
        lo, hi = spec
        return int(rng.integers(lo, hi + 1)) if isinstance(lo, int) and isinstance(hi, int) else round(float(rng.uniform(lo, hi)), 5)
    if isinstance(spec, list):
        return spec[int(rng.integers(len(spec)))]
    return spec


def draw_effect(rng, name: str, over: dict | None = None) -> dict:
    """Параметры одного эффекта: диапазоны DEFAULTS с поправками over. Годится и для рецепта, собранного руками."""
    return {**{k: _draw(rng, v) for k, v in {**DEFAULTS[name], **(over or {})}.items()}, "seed": int(rng.integers(2 ** 31))}


def _geometry(rng, g: dict) -> dict:
    tilt = _draw(rng, g.get("tilt_deg", 0.0))
    kind = _draw(rng, g.get("bg", ["white"]))
    (rgb, shadow, shadow_mm), k = BG[kind], float(rng.uniform(0.85, 1.07))
    out = {"ppm": _draw(rng, g["ppm"]), "rot_deg": _draw(rng, g["rot_deg"]), "aniso": _draw(rng, g["aniso"]) * (1 if rng.random() < 0.5 else -1),
           "tilt_deg": [round(float(rng.uniform(-tilt, tilt)), 3), round(float(rng.uniform(-tilt, tilt)), 3)], "focal": round(float(rng.uniform(0.9, 1.6)), 3),
           "border_mm": [_draw(rng, g["border_mm"]) for _ in range(4)], "nonrigid": None,
           "bg": {"kind": kind, "rgb": [round(v * k, 3) for v in rgb], "shadow": shadow, "shadow_mm": shadow_mm}}
    p, kinds, amp = g.get("nonrigid", (0.0, [], (0, 0)))
    if rng.random() < p:
        out["nonrigid"] = {"kind": _draw(rng, kinds), "amp_mm": _draw(rng, amp), "seed": int(rng.integers(2 ** 31))}
    return out


def sample_recipe(seed: int, preset: str = "random") -> tuple[str, dict]:
    """seed (+ имя пресета или random) → (пресет, рецепт). Каждый эффект получает свой seed — порядок розыгрыша внутри не важен."""
    from .effects import ORDER
    rng = np.random.default_rng(seed)
    if preset == "random":
        names = sorted(PRESETS)
        w = np.array([PRESETS[n]["weight"] for n in names])
        preset = names[int(rng.choice(len(names), p=w / w.sum()))]
    spec = PRESETS[preset]
    recipe = {"geometry": _geometry(rng, spec["geometry"]), "output": {"color": bool(rng.random() < spec["color"])}}
    for name in ORDER:
        prob, over = spec["fx"].get(name, 0), {}
        if isinstance(prob, tuple):
            prob, over = prob
        if rng.random() < prob:
            recipe[name] = draw_effect(rng, name, over)
    if recipe["paper"]["style"] != "plain":
        recipe["output"]["color"] = True                        # синька без цвета теряет смысл
    if recipe["geometry"]["ppm"] < 3.0:
        recipe.pop("binarize", None)                            # грубее 3 px/мм порог не оставляет от тонких линий ничего
    if not {"binarize", "photocopy"} & set(recipe):
        recipe.pop("salt_pepper", None)                         # точки «соль-перец» — примета чёрно-белого тракта
    return preset, recipe
