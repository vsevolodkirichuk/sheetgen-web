# -*- coding: utf-8 -*-
"""
Текст как контуры букв. Растеризатору шрифты не нужны (одинаковый результат на Windows, mac и Linux),
а рамка надписи для эталона известна точно. Высота текста = высота прописной буквы, мм.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from matplotlib import font_manager as fm
from matplotlib.font_manager import FontProperties
from matplotlib.path import Path as MplPath
from matplotlib.textpath import TextPath

ASSET_FONTS = Path(__file__).resolve().parent.parent.parent / "assets" / "fonts"
_BUNDLED = {"osifont": "osifont-lgpl3fe.ttf", "osifont-italic": "osifont-italic.ttf"}


@lru_cache(maxsize=64)
def resolve_font(candidates: tuple, weight: str = "normal") -> FontProperties:
    """Первый доступный шрифт из списка: вложенный в assets, затем системный, затем DejaVu из matplotlib.

    weight — начертание. У вложенных шрифтов оно одно, у системных берётся соответствующий файл семейства;
    если светлого или полужирного начертания нет, остаётся обычное."""
    for name in candidates:
        if name in _BUNDLED and (ASSET_FONTS / _BUNDLED[name]).exists():
            return FontProperties(fname=str(ASSET_FONTS / _BUNDLED[name]))
        for w in ((weight, "normal") if weight != "normal" else ("normal",)):
            try:
                path = fm.findfont(FontProperties(family=name, weight=w), fallback_to_default=False)
                return FontProperties(fname=path)
            except Exception:
                continue
    return FontProperties(family="DejaVu Sans")


@lru_cache(maxsize=512)
def font_available(name: str) -> bool:
    """Есть ли шрифт на самом деле — во вложенных assets или в системе.

    Без проверки профиль объявляет Century Gothic, matplotlib молча подставляет Arial, и лист рисуется не тем,
    что записано в эталоне. Пулы шрифтов собираются только из того, что действительно резолвится."""
    if name in _BUNDLED:
        return (ASSET_FONTS / _BUNDLED[name]).exists()
    try:
        fm.findfont(FontProperties(family=name), fallback_to_default=False)
        return True
    except Exception:
        return False


@lru_cache(maxsize=64)
def _cap_ratio(fp: FontProperties) -> float:
    ext = TextPath((0, 0), "H", size=100, prop=fp).get_extents()
    return max(ext.height, 1e-6) / 100.0


@lru_cache(maxsize=256)
def _has_glyph(fp: FontProperties, ch: str) -> bool:
    try:
        from matplotlib.ft2font import FT2Font
        return FT2Font(fm.findfont(fp)).get_char_index(ord(ch)) != 0
    except Exception:
        return True


GLYPH_SUBS: dict[str, str] = {}             # подстановки стиля на время листа (например «×» → «x»)


# Знаки, которые в шрифте формально есть, но нарисованы залитым прямоугольником: в osifont-italic это «ё», «Ё»,
# «Э» — на листах выходило «Разв■ртка», «■кструзионный».
BROKEN = {"osifont-italic.ttf": set("ёЁЭ")}


def _font_file(fp: FontProperties) -> str:
    f = fp.get_file() if hasattr(fp, "get_file") else None
    return Path(f).name if f else ""


def printable(text: str, fp: FontProperties) -> str:
    """Знаки, которых нет в шрифте, заменить ближайшими: в эталон при этом идёт исходная строка."""
    subs = {"⌀": "Ø", "×": "x", "–": "-", "°": "°", "□": "#", "…": "...", "ё": "е", "Ё": "Е"}
    text = "".join(GLYPH_SUBS.get(ch, ch) for ch in text)
    broken = BROKEN.get(_font_file(fp), set())
    out = []
    for ch in text:
        if ch in broken and ch in subs:
            out.append(subs[ch])
        elif _has_glyph(fp, ch):
            out.append(ch)
        else:
            out.append(subs.get(ch, "?"))
    return "".join(out)


def _fallback(fp: FontProperties, text: str) -> FontProperties:
    """Строка со знаком, который в этом шрифте испорчен и заменить нечем («Э» в osifont-italic), рисуется прямым
    начертанием того же шрифта: другой наклон лучше залитого прямоугольника вместо буквы."""
    if _font_file(fp) == "osifont-italic.ttf" and "Э" in text and (ASSET_FONTS / _BUNDLED["osifont"]).exists():
        return FontProperties(fname=str(ASSET_FONTS / _BUNDLED["osifont"]))
    return fp


def text_path(text: str, fp: FontProperties, height: float) -> tuple[MplPath, float, float]:
    """Контур строки: левый низ базовой линии в (0, 0); возвращает (путь, ширина, высота прописной), мм."""
    fp = _fallback(fp, text)
    size = height / _cap_ratio(fp)
    shown = printable(text, fp)
    if not shown.strip():                                        # строка без видимых знаков: matplotlib на ней падает
        return MplPath(np.zeros((0, 2))), 0.0, height
    tp = TextPath((0, 0), shown, size=size, prop=fp)
    if len(tp.vertices) == 0:
        return MplPath(np.zeros((0, 2))), 0.0, height
    ext = tp.get_extents()
    verts = tp.vertices.copy()
    verts[:, 0] -= ext.x0
    return MplPath(verts, tp.codes), float(ext.width), height


def text_width(text: str, fp: FontProperties, height: float) -> float:
    return text_path(text, fp, height)[1]
