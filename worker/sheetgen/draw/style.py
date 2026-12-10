# -*- coding: utf-8 -*-
"""
Профили стиля. Профиль = связка «CAD-система × стандарт × привычки автора»: параметры на реальных листах
связаны между собой, поэтому независимо не перебираются. author_style(profile, seed) даёт «автора»:
тот же профиль с небольшим личным разбросом, одинаковым на всех его листах.
"""
from __future__ import annotations

import colorsys
import random
from dataclasses import dataclass, field, replace

SHEETS = {  # мм, альбомная ориентация
    "A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0),
    "ANSI_A": (279.4, 215.9), "ANSI_B": (431.8, 279.4), "ANSI_C": (558.8, 431.8), "ANSI_D": (863.6, 558.8),
}
SCALES_ISO = [20, 10, 5, 4, 2.5, 2, 1, 1 / 2, 1 / 2.5, 1 / 4, 1 / 5, 1 / 10, 1 / 20]
SCALES_ASME = [8, 4, 2, 1, 1 / 2, 1 / 4, 1 / 8, 1 / 16]


@dataclass(frozen=True)
class Style:
    name: str
    standard: str = "ISO"                  # ISO | ASME | GOST
    projection: str = "first"              # first | third
    units: str = "mm"                      # mm | inch — в чём печатаются значения размеров
    decimal: str = ","
    decimals: int = 1                      # знаков после запятой (лишние нули не печатаются, кроме ASME inch)
    sheets: tuple = ("A3", "A4")
    portrait_prob: float = 0.0
    titleblock: str = "iso"                # iso | gost | ansi | simple
    lang: str = "en"
    # линии, мм на бумаге
    w_thick: float = 0.5
    w_thin: float = 0.25
    hidden_dash: tuple = (3.0, 1.2)
    center_dash: tuple = (9.0, 1.2, 1.2, 1.2)
    cap: str = "round"
    show_hidden: bool = True
    show_smooth: bool = False              # касательные рёбра (SolidWorks показывает, ГОСТ нет)
    center_over: float = 3.0
    # текст и размеры
    fonts: tuple = ("osifont",)
    text_h: float = 3.5
    font_weight: str = "normal"            # light | normal | bold — начертание, если у семейства оно есть
    text_gap: float = 0.8                  # зазор размерного числа над размерной линией
    text_orient: str = "aligned"           # aligned (ISO/ГОСТ: вдоль размерной) | horizontal (ASME)
    text_inline: bool = False              # текст в разрыве размерной линии (ASME) или над ней
    arrow: str = "filled"                  # filled | hollow | open | tick | dot
    arrow_len: float = 3.0
    arrow_w: float = 1.0                   # раскрытие: полуширина = длина·w/6, то есть угол при вершине 2·arctg(w/6)
    arrow_notch: float = 0.0               # подрез задней кромки, доля длины: наконечник «дротиком»
    arrow_skew: float = 0.0                # несимметрия наконечника, доля полуширины
    tick_angle: float = 45.0               # наклон засечки
    tick_len: float = 0.6                  # длина засечки, доля длины стрелки
    dot_r: float = 0.22                    # радиус точки, доля длины стрелки
    arrow_concave: float = 0.0             # прогиб боков наконечника внутрь, доля полуширины
    ext_gap: float = 1.0
    ext_over: float = 2.0
    dim_first: float = 10.0
    dim_step: float = 7.5
    dia_sign: str = "⌀"
    count_fmt: str = "{n}×"                # «4×⌀9» | «4 отв. ⌀9» | «4X ⌀9»
    count_after: bool = False              # ГОСТ: «⌀9 4 отв.» — количество после размера
    leader_shelf: bool = True              # полка у выноски (ISO/ГОСТ) или текст в конце линии (ASME)
    # разрезы
    hatch_angle: float = 45.0
    hatch_step: float = 3.0
    hatch_w: float = 0.8                   # толщина линии штриховки, доля тонкой
    section_label: str = "{L}-{L}"         # «A-A» | «SECTION A-A» | «А–А»
    letters: str = "ABCDEFGH"
    scheme_probs: tuple = (0.55, 0.25, 0.20)   # от базы / цепью / симметрично, где возможно
    max_dims_per_side: int = 7
    dpi: int = 200
    paper: str = "#ffffff"                 # цвет листа: белый, тёплый белый, кремовый, серый — что бывает на печати
    ink: str = "#000000"
    dim_ink: str = "#000000"               # цвет размеров и размерных чисел (у SolidWorks часто серый)
    trailing_zeros: bool = False           # печатать хвостовые нули до decimals знаков
    drop_lead_zero: bool = True            # дюймы: «.500» вместо «0.500»
    label_scale: float = 1.4               # высота обозначения вида относительно размерного текста
    view_gap: float = 14.0                 # зазор между видами с их размерами, мм
    margin_extra: float = 10.0             # поле между видами и рамкой листа
    layer_ink: dict = field(default_factory=dict)   # своё перо у слоя: {"center": "#5a2b2b", "hatch": "#555"}
    extra: dict = field(default_factory=dict)


# Вероятности содержимого листа (доли листов / размеров). Значения по умолчанию; профиль может переопределить в extra.
CONTENT_DEFAULTS = {
    "p_iso": 0.05,        # изометрия в углу листа
    "p_break": 0.6,       # вид с разрывом, если деталь длинная и середина однообразна
    "p_detail": 0.25,     # выносной элемент, если есть мелкий элемент
    "p_tol": 0.2,         # доля линейных размеров с допуском
    "p_fit": 0.3,         # доля диаметров с посадкой (только мм)
    "p_rough": 0.35,      # шероховатость на виде
    "p_gdt": 0.15,        # база + рамка допуска формы на виде
    "p_notes": 0.6,       # блок примечаний
    "p_rev": 0.12,        # таблица изменений
    "p_gen_rough": 0.2,   # общая шероховатость в углу
    "chamfer_c": False,   # запись фаски «C2» вместо «2×45°»
}


def content(style: "Style", key: str):
    return style.extra.get(key, CONTENT_DEFAULTS[key])


# Значения профилей и разброса автора — по замерам 508 реальных PDF (150 авторов), docs/style_priors.md.
ISO_SHEETS = ("A4",) * 11 + ("A3",) * 7 + ("A2", "A1")
ASME_SHEETS = ("ANSI_A",) * 6 + ("ANSI_B",) * 3 + ("ANSI_C",)
PORTRAIT = {"A4": 0.45, "A3": 0.15, "ANSI_A": 0.25}

PROFILES: dict[str, Style] = {
    "iso_solidworks": Style(
        name="iso_solidworks", standard="ISO", fonts=("Century Gothic", "Arial", "DejaVu Sans"), w_thick=0.25, w_thin=0.18,
        show_smooth=True, arrow_len=3.3, arrow_w=1.0, decimal=".", decimals=2, titleblock="iso", dia_sign="Ø",
        section_label="SECTION {L}-{L}", hatch_step=3.2, hidden_dash=(1.3, 0.65), center_dash=(15.0, 1.3, 1.3, 1.3), sheets=ISO_SHEETS,
        extra={"p_comma": 0.25, "p_hidden": 0.40, "p_grey": 0.45, "p_zeros": 0.43, "p_single": 0.10}),
    "asme_solidworks_inch": Style(
        name="asme_solidworks_inch", standard="ASME", projection="third", units="inch", decimal=".", decimals=3,
        fonts=("Century Gothic", "Arial", "DejaVu Sans"), text_orient="horizontal", text_inline=True, show_smooth=True,
        titleblock="ansi", sheets=ASME_SHEETS, count_fmt="{n}X ", leader_shelf=False, dia_sign="Ø", section_label="SECTION {L}-{L}",
        w_thick=0.25, w_thin=0.18, text_h=3.0, arrow_len=3.3, dim_first=9.5, dim_step=6.5, hatch_step=3.2,
        hidden_dash=(1.3, 0.65), center_dash=(15.0, 1.3, 1.3, 1.3),
        extra={"p_comma": 0.0, "p_hidden": 0.40, "p_grey": 0.45, "p_zeros": 0.25, "p_single": 0.10, "p_horizontal": 0.55}),
    "asme_inventor_mm": Style(
        name="asme_inventor_mm", standard="ASME", projection="third", units="mm", decimal=".", decimals=2,
        fonts=("Tahoma", "Arial", "DejaVu Sans"), text_orient="horizontal", text_inline=True, titleblock="ansi", sheets=ASME_SHEETS,
        count_fmt="{n}X ", leader_shelf=False, dia_sign="Ø", section_label="{L}-{L}", w_thick=0.5, w_thin=0.25, text_h=3.0,
        arrow_len=2.5, arrow_w=1.0, hatch_step=3.2, hidden_dash=(4.2, 1.1), center_dash=(5.0, 1.5, 1.5, 1.5),
        extra={"p_comma": 0.0, "p_hidden": 0.70, "p_grey": 0.10, "p_horizontal": 0.55}),
    "iso_inventor": Style(
        name="iso_inventor", standard="ISO", fonts=("Tahoma", "Verdana", "DejaVu Sans"), w_thick=0.5, w_thin=0.25, arrow_len=2.5,
        arrow_w=1.0, titleblock="iso", dia_sign="Ø", text_h=3.5, hatch_step=3.2, section_label="{L}-{L}", sheets=ISO_SHEETS,
        hidden_dash=(4.2, 1.1), center_dash=(5.0, 1.5, 1.5, 1.5), extra={"p_comma": 0.5, "p_hidden": 0.70, "p_grey": 0.10, "p_label_scale": 0.3}),
    "din_fusion": Style(
        name="din_fusion", standard="ISO", fonts=("Arial", "Helvetica", "DejaVu Sans"), w_thick=0.5, w_thin=0.25, arrow_len=3.5,
        arrow_w=1.15, titleblock="simple", dia_sign="Ø", text_h=3.5, decimals=2, decimal=".", dim_first=8.0, dim_step=6.5,
        hatch_step=3.2, section_label="{L}-{L} ({S})", sheets=ISO_SHEETS, hidden_dash=(2.4, 1.2), center_dash=(8.0, 1.8, 1.8, 1.8),
        extra={"p_comma": 0.0, "p_hidden": 0.70, "p_grey": 0.05}),
    "generic_arial": Style(
        name="generic_arial", standard="ISO", fonts=("Arial", "Helvetica", "DejaVu Sans"), w_thick=0.25, w_thin=0.13, arrow_len=3.0,
        titleblock="simple", dia_sign="Ø", text_h=3.0, decimals=2, decimal=".", hatch_step=3.0, hidden_dash=(2.4, 1.1), sheets=ISO_SHEETS,
        extra={"p_comma": 0.3, "p_hidden": 0.55, "p_grey": 0.10, "p_single": 0.29, "p_no_title": 0.4}),
    "gost_kompas": Style(
        name="gost_kompas", standard="GOST", fonts=("osifont-italic", "osifont"), w_thick=0.7, w_thin=0.35, lang="ru", arrow_len=4.0,
        arrow_w=0.9, titleblock="gost", text_h=3.5, count_fmt="{n} отв. ", section_label="{L}–{L}", letters="АБВГДЕЖИ",
        ext_gap=0.0,   # ГОСТ 2.307: выносную линию проводят от линии контура; зазор — манера ASME/SolidWorks
        hidden_dash=(4.0, 1.5), center_dash=(15.0, 2.0, 1.5, 2.0), center_over=4.0, sheets=("A3", "A4", "A3", "A2"), portrait_prob=0.25,
        extra={"p_comma": 1.0, "p_hidden": 0.6, "p_grey": 0.0, "p_single": 0.0, "p_no_title": 0.0, "gost": True,
               "p_zeros": 0.05}),   # КОМПАС по умолчанию пишет «200», а не «200,0»; хвостовые нули — редкость
    "iso_autocad_mono": Style(
        name="iso_autocad_mono", standard="ISO", fonts=("Courier New", "DejaVu Sans Mono"), w_thick=0.25, w_thin=0.25, arrow="tick",
        arrow_len=2.4, titleblock="simple", dia_sign="Ø", text_h=3.0, decimals=2, decimal=".", hatch_step=3.5, hidden_dash=(2.5, 1.5),
        sheets=ISO_SHEETS, cap="butt", extra={"p_comma": 0.45, "p_hidden": 0.30, "p_grey": 0.05, "p_single": 1.0}),
    "iso_open_arrows": Style(
        name="iso_open_arrows", standard="ISO", fonts=("osifont", "Arial", "DejaVu Sans"), w_thick=0.35, w_thin=0.15, arrow="open",
        arrow_len=3.5, arrow_w=1.2, titleblock="iso", text_h=3.5, dim_first=11.0, dim_step=8.0, hatch_step=4.0, sheets=ISO_SHEETS,
        extra={"p_comma": 0.5, "p_hidden": 0.30, "p_grey": 0.0}),
}

# доли CAD-систем среди авторов; ГОСТ в замере почти нет (3 листа), вес задан потребностью проекта
PROFILE_WEIGHTS = {"iso_solidworks": 0.26, "iso_inventor": 0.15, "din_fusion": 0.12, "generic_arial": 0.15, "iso_autocad_mono": 0.08,
                   "gost_kompas": 0.08, "iso_open_arrows": 0.05, "asme_inventor_mm": 0.04, "asme_solidworks_inch": 0.07}


def _pick(rng: random.Random, pairs):
    return rng.choices([v for v, _ in pairs], weights=[w for _, w in pairs])[0]


def author_style(profile: str, seed: int) -> Style:
    """Профиль + привычки «автора» (один seed — один автор, одинаков на всех его листах). Допуски, шероховатость,
    допуски формы — привычки автора, а не случайность на каждом размере: сначала «пользуется ли», потом доля."""
    base = PROFILES[profile]
    rng = random.Random(seed)
    ex = dict(base.extra)
    j = lambda v, rel: round(v * rng.uniform(1 - rel, 1 + rel), 3)
    if rng.random() < ex.get("p_single", 0.13):                   # все линии одной толщины
        thick = thin = _pick(rng, [(0.13, 0.6), (0.18, 0.25), (0.25, 0.15)]) if base.w_thick != base.w_thin else base.w_thick
    else:
        thick, thin = j(base.w_thick, 0.08), j(base.w_thin, 0.08)
    gost = ex.get("gost", False)
    text_h = j(_pick(rng, [(3.5, 0.6), (5.0, 0.4)]) if gost else _pick(rng, [(2.5, 0.15), (3.0, 0.30), (3.5, 0.50), (4.5, 0.05)]), 0.05)
    if base.units == "inch":
        decimals = _pick(rng, [(3, 0.65), (2, 0.15), (4, 0.20)])
    else:
        decimals = 1 if gost else _pick(rng, [(1, 0.30), (2, 0.52), (3, 0.18)])
    horizontal = rng.random() < ex.get("p_horizontal", 0.10)
    uses_tol = rng.random() < (0.5 if gost else 0.27)
    ex.update(
        p_iso=0.05,                                               # замер: наглядное изображение у 52 % авторов; 5 % — решение проекта
        p_break=0.5, p_detail=0.30,
        p_tol=rng.uniform(0.08, 0.30) if uses_tol else 0.0,
        p_fit=0.30 if uses_tol and base.units == "mm" and rng.random() < 0.33 else 0.0,
        p_rough=0.5 if rng.random() < (0.5 if gost else 0.10) else 0.0,
        p_gdt=0.5 if rng.random() < (0.15 if uses_tol else 0.02) else 0.0,
        p_notes=0.5 if gost else 0.15,
        p_rev=0.10 if base.standard == "ASME" else 0.02,
        p_gen_rough=0.4 if gost else 0.02,
        chamfer_c=base.standard == "ISO" and rng.random() < 0.08,
        times_as_x=(not gost) and rng.random() < 0.8,
    )
    count_fmt = base.count_fmt if gost else _pick(rng, [("{n} × ", 0.5), ("{n}×", 0.3), ("{n}X ", 0.15), ("{n} PLACES ", 0.05)])
    grey = rng.random() < ex.get("p_grey", 0.1)
    dim_ink = "#808080" if grey else (_pick(rng, [("#000000", 0.92), ("#1f3fbf", 0.03), ("#c02020", 0.025), ("#008080", 0.025)]))
    no_title = rng.random() < ex.get("p_no_title", 0.22)
    return replace(
        base, w_thick=thick, w_thin=min(thin, thick), text_h=text_h, arrow_len=round(text_h * rng.uniform(0.85, 1.1), 2) if base.arrow == "filled" else j(base.arrow_len, 0.1),
        decimal="," if rng.random() < ex.get("p_comma", 0.28) else ".", decimals=decimals,
        trailing_zeros=rng.random() < ex.get("p_zeros", 0.15), drop_lead_zero=rng.random() < 0.75,
        text_orient="horizontal" if horizontal else "aligned", text_inline=horizontal,
        dim_first=j(base.dim_first, 0.2), dim_step=j(max(base.dim_step, text_h * 1.9), 0.1), hatch_step=j(base.hatch_step, 0.15),
        hatch_angle=_pick(rng, [(45.0, 0.70), (135.0, 0.15), (30.0, 0.08), (60.0, 0.07)]),
        ext_gap=max(0.0, j(base.ext_gap, 0.4)) * (1.0 if base.ext_gap else 0.0),   # дрожание берём всегда: иначе сбивается поток ГСЧ
        ext_over=j(base.ext_over, 0.3), show_hidden=rng.random() < ex.get("p_hidden", 0.55),
        hidden_dash=tuple(j(v, 0.1) for v in base.hidden_dash), center_dash=tuple(j(v, 0.1) for v in base.center_dash),
        count_fmt=count_fmt, dim_ink=dim_ink, label_scale=_pick(rng, [(1.0, 0.3), (1.45, 0.4), (2.0, 0.3)]),
        titleblock="none" if no_title else base.titleblock,
        max_dims_per_side=rng.choice((5, 6, 7, 8)), dpi=rng.choice((150, 200, 200, 300)), extra=ex)


# ====================================================== пулы оформления листа
# Профиль задаёт стандарт и повадки CAD-системы, но если шрифт, стрелка, толщины и цвета намертво привязаны к
# профилю, девять профилей дают девять шаблонов, и листы отличаются только дрожанием чисел. Поэтому оформление
# бросается отдельно на каждый лист — из пулов, которые ограничены стандартом, а не общим списком.

# Ряд толщин по ISO 128-20; отношение толстая:тонкая = 2:1, отсюда парами, а не по отдельности.
LINE_GROUPS = [((0.25, 0.13), 0.14), ((0.35, 0.18), 0.26), ((0.5, 0.25), 0.34), ((0.7, 0.35), 0.20), ((1.0, 0.5), 0.06)]

# Цвет чернил и бумаги задаётся не списком, а диапазоном: список из семи оттенков виден глазом как семь
# вариантов. Берётся светлота и очень слабый оттенок — так получается бесконечное множество, но всё оно
# остаётся чернилами на бумаге, а не цветом. Насыщенность ограничена сверху, контраст проверяется отдельно.
INK_L = (0.02, 0.34)            # светлота чернил: до блёклой печати изношенным картриджем
INK_S = (0.0, 0.12)             # насыщенность чернил
PAPER_L = (0.90, 1.0)           # от идеально белого до заметно приглушённого
PAPER_S = (0.0, 0.06)
MIN_CONTRAST = 0.45             # ниже этого лист перестаёт читаться, каким бы «тусклым» он ни задумывался
HUES = [(0.58, 0.30), (0.08, 0.22), (0.11, 0.16), (0.33, 0.06), (0.0, 0.26)]   # холодный, тёплый, охра, зелёный, нейтральный

# Слои, которым CAD на выводе иногда назначает своё перо. Стандарты цвет не регламентируют — они писаны под
# чёрную тушь, — поэтому ограничение здесь своё: перо остаётся тёмным и читаемым на своей бумаге.
PEN_LAYERS = [("center", 0.30), ("hatch", 0.28), ("hidden", 0.22), ("thin", 0.12), ("frame", 0.08)]

# Шрифты по стандартам. ГОСТ 2.304 требует чертёжный шрифт — расширять этот пул нельзя.
FONTS = {
    "GOST": [("osifont-italic", 0.62), ("osifont", 0.38)],
    "ISO": [("Arial", 0.20), ("Tahoma", 0.14), ("Verdana", 0.10), ("Segoe UI", 0.12), ("Bahnschrift", 0.10),
            ("Candara", 0.07), ("Corbel", 0.07), ("Calibri", 0.08), ("Trebuchet MS", 0.05),
            ("Microsoft Sans Serif", 0.05), ("Century Gothic", 0.02)],
    "ASME": [("Arial", 0.22), ("Tahoma", 0.12), ("Segoe UI", 0.12), ("Verdana", 0.08), ("Calibri", 0.10),
             ("Bahnschrift", 0.08), ("Corbel", 0.06), ("Microsoft Sans Serif", 0.06), ("Times New Roman", 0.04),
             ("Consolas", 0.06), ("Courier New", 0.06)],
}
# Наконечник собирается из параметров, а не выбирается из готовых картинок: вид заливки, длина, раскрытие,
# подрез задней кромки, несимметрия. ГОСТ 2.307 и ISO 129 требуют закрашенный треугольник с углом около 20°
# (отношение длины к ширине примерно 3:1) — отсюда узкий диапазон раскрытия у ГОСТ и только сплошная заливка.
ARROW_KINDS = {
    # ГОСТ 2.307 допускает только закрашенную стрелку; barbed — та же закрашенная, но с вогнутыми боками.
    "GOST": [("filled", 0.74), ("barbed", 0.26)],
    "ISO": [("filled", 0.38), ("barbed", 0.15), ("hollow", 0.11), ("open", 0.14), ("half", 0.06),
            ("tick", 0.09), ("dot", 0.04), ("dot_hollow", 0.02), ("box", 0.01)],
    "ASME": [("filled", 0.48), ("barbed", 0.13), ("hollow", 0.09), ("open", 0.13), ("half", 0.04),
             ("tick", 0.06), ("dot", 0.04), ("box", 0.03)],
}
# w — раскрытие: полуширина = длина·w/6, угол при вершине 2·arctg(w/6). Нижняя граница поднята до 0,85
# (угол 16°): более узкий наконечник на листе читается как продолжение линии, а не как стрелка.
ARROW_OPEN = {"GOST": (0.90, 1.30), "ISO": (0.85, 1.75), "ASME": (0.85, 1.60)}
ARROW_MIN_HW = 0.38          # мм: полуширина основания не меньше этого и не меньше полутора толщин линии


def _lum(hex_color: str) -> float:
    """Яркость цвета 0..1, по относительной светлоте sRGB."""
    r, g, b = (int(hex_color[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _hex(h: float, l: float, sat: float) -> str:
    r, g, b = colorsys.hls_to_rgb(h, l, sat)
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v * 255))) for v in (r, g, b))


def _tone(rng: random.Random, lo: float, hi: float, s_lo: float, s_hi: float) -> str:
    """Оттенок заданной светлоты со слабой подцветкой: чернила или бумага, но не цвет."""
    return _hex(_pick(rng, HUES), rng.uniform(lo, hi), rng.uniform(s_lo, s_hi))


def _fonts_for(standard: str, own: tuple) -> list:
    """Пул шрифтов стандарта, только из реально установленных; собственный шрифт профиля получает вес побольше,
    чтобы у CAD-систем сохранился характер."""
    from .text import font_available
    pool = [(n, w) for n, w in FONTS.get(standard, FONTS["ISO"]) if font_available(n)]
    mine = next((n for n in own if font_available(n)), None)
    if mine is not None:
        pool = [(n, w * (3.0 if n == mine else 1.0)) for n, w in pool]
        if mine not in [n for n, _ in pool]:
            pool.append((mine, 0.25 * sum(w for _, w in pool) or 1.0))   # пул пуст (нет шрифтов в системе) — вес не нулевой
    return pool or [("DejaVu Sans", 1.0)]


def _pens(rng: random.Random, ink: str, paper: str) -> dict:
    """Своё перо у отдельных слоёв — так выводит часть CAD на цветной плоттер и так выглядит снимок экрана.
    Перо остаётся тёмным: светлая осевая на светлой бумаге нечитаема ни по какому стандарту."""
    if rng.random() >= 0.32:
        return {}
    base = _lum(ink)
    out = {}
    for layer, w in PEN_LAYERS:
        if rng.random() >= w:
            continue
        if rng.random() < 0.45:                          # то же перо, но светлее: штриховку часто печатают слабее
            col = _hex(_pick(rng, HUES), min(0.62, base + rng.uniform(0.12, 0.34)), rng.uniform(0.0, 0.10))
        else:                                            # приглушённый цвет: тёмно-красная осевая, синяя штриховая
            col = _hex(_pick(rng, [(0.0, 0.34), (0.58, 0.34), (0.08, 0.18), (0.33, 0.14)]),
                       rng.uniform(0.20, 0.44), rng.uniform(0.18, 0.45))
        if _lum(paper) - _lum(col) >= 0.32:
            out[layer] = col
    return out


def visual_style(style: Style, rng: random.Random) -> Style:
    """Оформление листа: шрифт и начертание, наконечник, толщины, перья, бумага, шаги и зазоры простановки,
    раскладка. Бросается на каждый лист своим потоком случайных чисел, отдельно от простановки размеров, —
    иначе правка оформления сдвигает выбор размеров и сравнение метрик «до/после» перестаёт что-либо значить.

    Всё, что можно, взято непрерывными диапазонами: список из восьми значений глаз читает как восемь
    шаблонов, а непрерывный диапазон — как непохожие листы."""
    std = style.standard if style.standard in FONTS else "ISO"
    gost = std == "GOST"

    font = _pick(rng, _fonts_for(std, style.fonts))
    weight = _pick(rng, [("normal", 0.70), ("bold", 0.16), ("light", 0.14)])
    text_h = round(rng.uniform(3.2, 5.0) if gost else rng.uniform(2.4, 4.2), 2)

    if rng.random() < 0.10:                                   # лист одной толщины: экспорт «в один слой»
        thick = thin = round(rng.uniform(0.15, 0.38), 3)
    else:
        thick, thin = _pick(rng, LINE_GROUPS)
        thick = round(thick * rng.uniform(0.92, 1.08), 3)
        thin = round(thin * rng.uniform(0.92, 1.08), 3)

    kind = _pick(rng, ARROW_KINDS.get(std, ARROW_KINDS["ISO"]))
    lo, hi = ARROW_OPEN.get(std, ARROW_OPEN["ISO"])
    arrow_w = round(rng.uniform(lo, hi), 3)
    if kind in ("filled", "hollow", "barbed", "half"):
        arrow_len = round(text_h * rng.uniform(0.80, 1.25), 2)
    elif kind == "open":
        arrow_len = round(text_h * rng.uniform(0.95, 1.35), 2)
    elif kind == "tick":
        arrow_len = round(rng.uniform(1.8, 3.0), 2)
    elif kind == "box":
        arrow_len = round(rng.uniform(1.2, 2.2), 2)
    else:
        arrow_len = round(rng.uniform(1.4, 2.4), 2)
    # Наконечник не должен превращаться в иглу. По ISO 129 его длина — около шести толщин линии, поэтому на
    # листе с толстым пером стрелка растёт вместе с линией, а не остаётся привязанной к высоте шрифта.
    if kind in ("filled", "hollow", "barbed", "half", "open"):
        arrow_len = round(max(arrow_len, thick * rng.uniform(4.5, 6.5)), 2)
    need_hw = max(ARROW_MIN_HW, 1.4 * thick)
    if arrow_len * arrow_w / 6.0 < need_hw:
        arrow_w = round(min(1.95, 6.0 * need_hw / max(arrow_len, 0.5)), 3)
    notch = round(rng.uniform(0.0, 0.12 if gost else 0.30) if rng.random() < 0.35 else 0.0, 3)
    skew = 0.0 if gost else round(rng.uniform(0.0, 0.15) if rng.random() < 0.20 else 0.0, 3)
    concave = round(rng.uniform(0.12, 0.35), 3) if kind == "barbed" else \
        (round(rng.uniform(0.0, 0.14), 3) if rng.random() < 0.25 else 0.0)
    hidden_dash = (round(rng.uniform(1.5, 5.0), 2), round(rng.uniform(0.6, 2.0), 2))
    center_dash = (round(rng.uniform(6.0, 20.0), 2), round(rng.uniform(1.0, 2.6), 2),
                   round(rng.uniform(0.5, 2.0), 2), round(rng.uniform(1.0, 2.6), 2))

    # Чисто белый лист — самый частый случай на печати, поэтому он берётся отдельной ветвью, а не как
    # край диапазона: иначе белых листов почти не остаётся и весь набор выглядит подкрашенным.
    # Тон листа: чисто белый — частый случай, но не единственный. Приглушённость набирается с двух сторон,
    # бумагой и чернилами: у блёклой печати и бумага темнее, и линии слабее. Степень берётся один раз на лист,
    # иначе тёмные чернила на серой бумаге дают не тусклый чертёж, а просто серый фон.
    dull = 0.0 if rng.random() < 0.22 else rng.random() ** 1.6
    paper = "#ffffff" if dull <= 0.0 else _tone(rng, PAPER_L[1] - dull * (PAPER_L[1] - PAPER_L[0]),
                                                PAPER_L[1] - dull * (PAPER_L[1] - PAPER_L[0]) + 0.02,
                                                PAPER_S[0], PAPER_S[1])
    ink_hi = INK_L[0] + dull * (INK_L[1] - INK_L[0])
    ink = _tone(rng, INK_L[0], max(INK_L[0] + 0.06, ink_hi), INK_S[0], INK_S[1])
    if _lum(paper) - _lum(ink) < MIN_CONTRAST:                # светлое на светлом не выпустим ни при каком броске
        ink, paper = "#000000", "#ffffff"
    if rng.random() < 0.58:
        dim_ink = ink
    elif rng.random() < 0.82:
        dim_ink = _tone(rng, 0.18, 0.52, 0.0, 0.10)
    else:
        dim_ink = _hex(_pick(rng, [(0.62, 0.5), (0.0, 0.3), (0.5, 0.2)]), rng.uniform(0.28, 0.42), rng.uniform(0.35, 0.65))
    if _lum(paper) - _lum(dim_ink) < MIN_CONTRAST - 0.10:
        dim_ink = ink

    return replace(
        style, fonts=(font, "Arial", "DejaVu Sans"), font_weight=weight, text_h=text_h,
        arrow=kind, arrow_len=arrow_len, arrow_w=arrow_w, arrow_notch=notch, arrow_skew=skew,
        tick_angle=round(rng.uniform(40.0, 50.0), 1), tick_len=round(rng.uniform(0.45, 0.85), 2),
        dot_r=round(rng.uniform(0.15, 0.30), 3), arrow_concave=concave,
        w_thick=thick, w_thin=min(thin, thick), cap=_pick(rng, [("round", 0.7), ("butt", 0.3)]),
        hidden_dash=hidden_dash, center_dash=center_dash, center_over=round(rng.uniform(2.0, 6.0), 2),
        ink=ink, dim_ink=dim_ink, paper=paper, layer_ink=_pens(rng, ink, paper),
        text_gap=round(rng.uniform(0.4, 1.3), 2), label_scale=round(rng.uniform(1.0, 2.2), 2),
        hatch_step=round(rng.uniform(1.6, 6.0), 2),
        hatch_angle=round(_pick(rng, [(45.0, 0.70), (135.0, 0.15), (30.0, 0.08), (60.0, 0.07)]) + rng.uniform(-2.0, 2.0), 2),
        hatch_w=round(rng.uniform(0.5, 1.0), 2),
        dim_first=round(rng.uniform(7.0, 12.0), 2),
        # ISO 129-1: расстояние между параллельными размерными линиями не меньше двух высот шрифта.
        dim_step=round(max(rng.uniform(6.0, 12.0), text_h * 2.2), 2),
        ext_gap=0.0 if not style.ext_gap else round(rng.uniform(0.0, 2.0), 2),
        ext_over=round(rng.uniform(1.0, 4.0), 2), max_dims_per_side=rng.randint(5, 8),
        view_gap=round(rng.uniform(8.0, 20.0), 1), margin_extra=round(rng.uniform(7.0, 18.0), 1),
        portrait_prob=round(rng.uniform(0.05, 0.45), 2), dpi=rng.randrange(150, 401, 10),
        extra={**style.extra, "p_iso": round(rng.uniform(0.05, 0.28), 2)})
