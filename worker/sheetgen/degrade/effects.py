# -*- coding: utf-8 -*-
"""
Фотометрия и содержимое скана. Эффект — функция fx(img, p, ctx): img — float32 0..1 формы (H, W, C), C = 1 или 3 (RGB),
1 — белая бумага; p — параметры из рецепта (всё случайное внутри — от p["seed"], выбранное по ходу дописывается
обратно в p); ctx — контекст прогона. Размеры заданы в мм бумаги (ctx.px), поэтому рецепт не зависит от разрешения.

Порядок ORDER — как в жизни: оттиск выцвел → бумага и всё, что на неё попало → съёмка (свет, резкость) → копир →
шум, бинаризация → JPEG. Геометрия к этому моменту уже применена, эффекты координат не меняют.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

LUM = np.array([0.299, 0.587, 0.114], np.float32)
FONT = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "osifont-lgpl3fe.ttf"
ORDER = ["fade", "paper", "bleed_through", "stain", "fold", "holes", "staple", "stamp", "handwriting", "illumination",
         "gauss_blur", "defocus", "motion_blur", "photocopy", "toner_streaks", "noise", "binarize", "salt_pepper", "jpeg"]
EFFECTS: dict = {}


def effect(fn):
    EFFECTS[fn.__name__] = fn
    return fn


class Ctx:
    def __init__(self, mapping, ppm: float, ppm_in: float, color: bool, bg: dict, texts=(), other=None):
        self.m, self.ppm, self.ppm_in, self.color, self.bg = mapping, ppm, ppm_in, color, bg
        self.texts, self.other = list(texts), other             # подписи на скане [(id, quad)]; оборот листа (серый, на скане)
        self.dark, self.binary, self.encoded = False, False, None
        W, H = mapping.size_out
        m = np.zeros((H, W), np.uint8)
        cv2.fillPoly(m, [np.round((mapping.outline() - 0.5) * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
        self.mask = None if m.min() == 255 else m.astype(np.float32) / 255.0    # None — бумага закрывает весь кадр

    def px(self, mm: float) -> float:
        return mm * self.ppm

    def col(self, rgb) -> np.ndarray:
        a = np.asarray(rgb, np.float32)
        return a if self.color else np.array([a @ LUM], np.float32)

    def at(self, fx: float, fy: float) -> np.ndarray:
        """Точка листа в долях его сторон → пиксель скана."""
        return self.m.apply([[fx * self.m.size_in[0], fy * self.m.size_in[1]]])[0]


def _rng(p: dict):
    return np.random.default_rng(p["seed"])


def _cv(fn, img):
    return fn(img).reshape(img.shape)                           # cv2 теряет ось канала у (H, W, 1)


def _smooth(rng, shape, cell_px: float) -> np.ndarray:
    """Гладкий шум ~N(0,1): случайная редкая сетка, растянутая бикубически."""
    h, w = shape
    g = rng.standard_normal((int(h / max(cell_px, 1.0)) + 3, int(w / max(cell_px, 1.0)) + 3), dtype=np.float32)
    return cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)


def _mark(img, cov, x0: int, y0: int, col, ctx, mix: bool = False) -> None:
    """Нанести пятно краски cov (0..1) с углом в (x0, y0). Обычно умножением — как чернила на бумаге; mix — заменой
    цвета (дырка, скоба). На синьке пометки светлые: там чертили белым и жёлтым карандашом."""
    H, W = img.shape[:2]
    h, w = cov.shape
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xa >= xb or ya >= yb:
        return
    c, roi = cov[ya - y0:yb - y0, xa - x0:xb - x0, None], img[ya:yb, xa:xb]
    if mix or ctx.dark:
        roi += c * ((col if mix else 0.75 + 0.25 * col) - roi)
    else:
        roi *= 1.0 - c * (1.0 - col)


def _strokes(img, lines, width_px: float, col, alpha: float, ctx, rng) -> None:
    """Ломаные → сглаженные штрихи ручкой с неровным нажимом."""
    pts = np.vstack(lines)
    pad = int(width_px) + 3
    x0, y0 = (np.floor(pts.min(0)) - pad).astype(int)
    x1, y1 = (np.ceil(pts.max(0)) + pad).astype(int)
    lay = np.zeros((min(y1 - y0, 8000), min(x1 - x0, 8000)), np.uint8)
    cv2.polylines(lay, [np.round((ln - [x0, y0] - 0.5) * 16).astype(np.int32) for ln in lines], False, 255,
                  max(1, round(width_px)), cv2.LINE_AA, 4)
    cov = lay.astype(np.float32) / 255.0 * np.clip(alpha * (1 + 0.25 * _smooth(rng, lay.shape, 6 * width_px + 4)), 0, 1)
    _mark(img, cov, x0, y0, col, ctx)


# ------------------------------------------------------------------ оттиск и бумага

@effect
def fade(img, p, ctx):
    """Бледный неровный оттиск: плотность краски падает пятнами."""
    k = p["density"] * (1 + p["uneven"] * _smooth(_rng(p), img.shape[:2], ctx.px(p["cell_mm"])))
    return 1.0 - (1.0 - img) * np.clip(k, 0.15, 1.0)[..., None]


@effect
def paper(img, p, ctx):
    """Цвет и фактура бумаги, цвет линий, фон за краем листа. style: plain | cyanotype (белое по синему) | diazo."""
    rng, (h, w) = _rng(p), img.shape[:2]
    y = p["yellow"]
    base, ink = {"plain": ([0.985 - 0.09 * y, 0.98 - 0.17 * y, 0.97 - 0.36 * y], [p["ink"]] * 3),
                 "cyanotype": ([0.10 + 0.1 * y, 0.26 + 0.12 * y, 0.58 + 0.08 * y], [0.88, 0.92, 0.95]),
                 "diazo": ([0.93 - 0.05 * y, 0.90 - 0.08 * y, 0.86 - 0.04 * y], [0.36, 0.24, 0.52])}[p["style"]]
    ctx.dark = p["style"] == "cyanotype"
    tex = 1 + p["texture"] * sum(k * _smooth(rng, (h, w), max(2.0, ctx.px(c))) for k, c in ((0.55, 25 * p["cell_mm"]), (0.15, p["cell_mm"]), (0.3, 0.3)))
    if p["edge"] > 0:                                           # края стареют сильнее середины
        m = ctx.mask if ctx.mask is not None else np.ones((h, w), np.float32)
        s = cv2.copyMakeBorder(cv2.resize(m, (w // 16 + 1, h // 16 + 1), interpolation=cv2.INTER_AREA), 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=0)
        s = cv2.GaussianBlur(s, (0, 0), max(1.0, ctx.px(p["edge_mm"]) / 16))[8:-8, 8:-8]
        tex *= 1 - p["edge"] * cv2.resize(np.clip(2 - 2 * s, 0, 1) ** 2, (w, h), interpolation=cv2.INTER_LINEAR)
    a = 1.0 - img[..., 0]                                       # покрытие краской; бумага с фактурой видна там, где его нет
    tex *= img[..., 0]
    out = cv2.merge([cv2.addWeighted(tex, float(pc), a, float(ic), 0.0) for pc, ic in zip(ctx.col(base) * p["bright"], ctx.col(ink))]).reshape(h, w, -1)
    for _ in range(int(p.get("foxing", 0))):                    # рыжие точки на старой бумаге
        r = ctx.px(rng.uniform(0.3, 1.8))
        k = int(3 * r) + 2
        yy, xx = np.mgrid[-k:k + 1, -k:k + 1]
        cov = np.exp(-(xx ** 2 + yy ** 2) / (2 * r * r)).astype(np.float32) * rng.uniform(0.15, 0.5)
        _mark(out, cov, int(rng.uniform(0, w)) - k, int(rng.uniform(0, h)) - k, ctx.col([0.62, 0.42, 0.2]), ctx)
    if ctx.mask is not None:                                    # стекло сканера или стол вокруг листа, тень от края бумаги
        sh = cv2.resize(cv2.GaussianBlur(cv2.resize(ctx.mask, (w // 4 + 1, h // 4 + 1), interpolation=cv2.INTER_AREA), (0, 0),
                                         ctx.px(ctx.bg["shadow_mm"]) / 4 + 0.5), (w, h), interpolation=cv2.INTER_LINEAR)
        bg = (1 - ctx.mask) * (1 + 0.04 * _smooth(rng, (h, w), ctx.px(25))) * (1 - ctx.bg["shadow"] * sh)
        out *= ctx.mask[..., None]
        out += bg[..., None] * ctx.col(ctx.bg["rgb"])
    return out


@effect
def bleed_through(img, p, ctx):
    """Просвечивает оборот: другой лист, зеркально, бледно и размыто."""
    if ctx.other is None or ctx.dark:
        return img
    b = cv2.GaussianBlur(1.0 - ctx.other.astype(np.float32) / 255.0, (0, 0), ctx.px(p["blur_mm"]) + 0.3)
    return img * (1.0 - p["alpha"] * b)[..., None]


@effect
def stain(img, p, ctx):
    """Пятно от кофе: неровный контур, тёмный ободок, бледная середина (или только кольцо от кружки)."""
    rng, R = _rng(p), ctx.px(p["r_mm"])
    t = np.linspace(0, 2 * math.pi, 90, endpoint=False)
    rad = R * (1 + sum(rng.uniform(0.02, 0.09) * np.sin(k * t + rng.uniform(0, 6.28)) for k in (2, 3, 5, 7)))
    k = int(R * 1.4) + 4
    lay = np.zeros((2 * k, 2 * k), np.uint8)
    cv2.fillPoly(lay, [np.round((np.c_[np.cos(t), np.sin(t)] * rad[:, None] + k) * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    body = cv2.GaussianBlur(lay, (0, 0), R * 0.04 + 0.6).astype(np.float32) / 255.0
    rim = np.clip(body - cv2.GaussianBlur(body, (0, 0), R * 0.06 + 1.0), 0, 1) * 2.5
    cov = np.clip((0.12 if p["ring"] else 0.45) * body + rim, 0, 1) * p["strength"] * (1 + 0.3 * _smooth(rng, lay.shape, R / 3))
    c = ctx.at(p["fx"], p["fy"])
    _mark(img, np.clip(cov, 0, 1), int(c[0]) - k, int(c[1]) - k, ctx.col([0.45, 0.28, 0.12]), ctx)
    return img


@effect
def fold(img, p, ctx):
    """Сгибы: лист складывали до А4. Тёмная складка, свет с одной стороны, краска на сгибе осыпалась."""
    rng, (H, W) = _rng(p), img.shape[:2]
    W0, H0 = ctx.m.size_in
    p["lines"] = [[str(rng.choice(["v", "h"])), round(float(rng.choice([1 / 2, 1 / 3, 2 / 3, 1 / 4, 3 / 4]) + rng.normal(0, 0.01)), 4)] for _ in range(p["n"])]
    for axis, pos in p["lines"]:
        a, b = ((pos * W0, 0), (pos * W0, H0)) if axis == "v" else ((0, pos * H0), (W0, pos * H0))
        pts = ctx.m.apply(np.linspace(a, b, 24))
        sig = ctx.px(p["soft_mm"]) + 0.5
        pad = int(4 * sig) + 3
        x0, y0 = np.maximum((np.floor(pts.min(0)) - pad).astype(int), 0)
        x1, y1 = np.minimum((np.ceil(pts.max(0)) + pad).astype(int), [W, H])
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        lay = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.polylines(lay, [np.round((pts - [x0, y0] - 0.5) * 16).astype(np.int32)], False, 255, max(1, round(ctx.px(0.2))), cv2.LINE_AA, 4)
        sharp = lay.astype(np.float32) / 255.0
        soft = cv2.GaussianBlur(sharp, (0, 0), sig)
        soft /= max(float(soft.max()), 1e-6)
        lit = np.roll(soft, int(round(1.3 * sig)) * int(rng.choice([-1, 1])), axis=1 if axis == "v" else 0)
        roi = img[y0:y1, x0:x1]
        roi *= (1 - p["depth"] * (0.6 * sharp + 0.5 * soft) + 0.4 * p["depth"] * lit)[..., None]
        worn = sharp * p["wear"] * (rng.random(lay.shape, dtype=np.float32) < 0.7)
        light = 0.9 if ctx.dark else _cv(lambda v: cv2.dilate(v, np.ones((5, 5), np.uint8)), roi)
        roi += worn[..., None] * (light - roi)
    return img


def _disc(r: float, cx: float, cy: float, size: int) -> np.ndarray:
    lay = np.zeros((size, size), np.uint8)
    cv2.circle(lay, (round(cx * 16), round(cy * 16)), round(r * 16), 255, -1, cv2.LINE_AA, 4)
    return lay.astype(np.float32) / 255.0


@effect
def holes(img, p, ctx):
    """Отверстия дырокола (ISO 838: шаг 80 мм, ⌀6, 12 мм от края): сквозь них видно то, что под листом."""
    W0, H0 = ctx.m.size_in
    k = ctx.ppm_in
    for o in ([-40, 40] if p["n"] == 2 else [-120, -40, 40, 120]):
        c = [p["edge_mm"] * k, H0 / 2 + (o + p["shift_mm"]) * k] if p["side"] == "left" else [W0 / 2 + (o + p["shift_mm"]) * k, p["edge_mm"] * k]
        q, r = ctx.m.apply([c])[0], p["d_mm"] / 2 * k * ctx.m.local_scale(c)
        n = int(r) + 4
        f = q - np.floor(q)
        d = ctx.px(0.25)
        _mark(img, np.clip(_disc(r, n + f[0] + d, n + f[1] + d, 2 * n) - _disc(r, n + f[0], n + f[1], 2 * n), 0, 1) * 0.5,
              int(q[0]) - n, int(q[1]) - n, ctx.col([0.1, 0.1, 0.1]), ctx, mix=True)       # тень от кромки
        _mark(img, _disc(r, n + f[0], n + f[1], 2 * n), int(q[0]) - n, int(q[1]) - n, ctx.col(ctx.bg["rgb"]) * 0.92, ctx, mix=True)
    return img


@effect
def staple(img, p, ctx):
    """Скоба в углу листа или след от вынутой: две дырочки и ржавая полоска."""
    rng, k = _rng(p), ctx.ppm_in
    c = np.array([p["x_mm"] * k, p["y_mm"] * k])
    a = math.radians(p["angle"])
    e = ctx.m.apply([c - 0.5 * p["len_mm"] * k * np.array([math.cos(a), math.sin(a)]), c + 0.5 * p["len_mm"] * k * np.array([math.cos(a), math.sin(a)])])
    if p["removed"]:
        _strokes(img, [e], ctx.px(0.6), ctx.col([0.6, 0.4, 0.25]), 0.35, ctx, rng)
        for q in e:
            _strokes(img, [np.array([q, q + 0.01])], ctx.px(0.7), ctx.col([0.15, 0.12, 0.1]), 0.9, ctx, rng)
    else:
        _strokes(img, [e + ctx.px(0.2)], ctx.px(0.9), ctx.col([0.3, 0.3, 0.3]), 0.35, ctx, rng)     # тень
        _strokes(img, [e], ctx.px(0.55), ctx.col([0.32, 0.32, 0.35]), 0.95, ctx, rng)
    return img


STAMP_TEXTS = [("APPROVED", "{d}"), ("CHECKED", "QC {n}"), ("RECEIVED", "{d}"), ("COPY", ""), ("FOR REFERENCE", "ONLY"), ("ARCHIVE", "No {n}"),
               ("КОПИЯ", "ВЕРНА"), ("ОТК", "{n}"), ("УТВЕРЖДАЮ", "{d}"), ("В ПРОИЗВОДСТВО", "{d}"), ("АРХИВ", "инв. № {n}"), ("ИЗМ. ВНЕСЕНЫ", "{d}")]


@effect
def stamp(img, p, ctx):
    """Штамп: круг или рамка с коротким текстом, краска легла неровно."""
    rng, S = _rng(p), max(24, int(ctx.px(p["size_mm"])))
    top, bot = STAMP_TEXTS[int(rng.integers(len(STAMP_TEXTS)))]
    fill = dict(d=f"{rng.integers(1, 29):02d}.{rng.integers(1, 13):02d}.{rng.integers(1962, 2024)}", n=int(rng.integers(1, 99)))
    p["text"] = [top.format(**fill), bot.format(**fill)]
    Wp, Hp = (S, S) if p["shape"] == "circle" else (S, int(S * 0.5))
    im = Image.new("L", (Wp + 8, Hp + 8), 0)
    d, lw = ImageDraw.Draw(im), max(1, round(S * 0.03))
    box = [4, 4, Wp + 3, Hp + 3]
    if p["shape"] == "circle":
        d.ellipse(box, outline=255, width=lw * 2)
        d.ellipse([4 + S * 0.12, 4 + S * 0.12, Wp + 3 - S * 0.12, Hp + 3 - S * 0.12], outline=255, width=lw)
    else:
        d.rectangle(box, outline=255, width=lw * 2)
        d.rectangle([box[0] + 3 * lw, box[1] + 3 * lw, box[2] - 3 * lw, box[3] - 3 * lw], outline=255, width=max(1, lw // 2))
    inner = Wp * (0.62 if p["shape"] == "circle" else 0.84)
    for line, fy in zip(p["text"], (0.4, 0.64) if p["text"][1] else (0.5,)):
        size = max(6, int(Hp * 0.24))
        try:
            font = ImageFont.truetype(str(FONT), size)
            if d.textlength(line, font=font) > inner:
                font = ImageFont.truetype(str(FONT), max(5, int(size * inner / d.textlength(line, font=font))))
        except OSError:
            font = ImageFont.load_default()
        d.text((4 + Wp / 2, 4 + Hp * fy), line, fill=255, font=font, anchor="mm")
    cov = np.asarray(im.rotate(p["angle"], expand=True, resample=Image.BICUBIC), np.float32) / 255.0
    cov = cv2.GaussianBlur(cov, (0, 0), 0.6) * np.clip(p["alpha"] * (1 + 0.5 * _smooth(rng, cov.shape, S / 5)), 0, 1)
    cov *= rng.random(cov.shape, dtype=np.float32) < 0.93       # непропечатанные точки
    c = ctx.at(p["fx"], p["fy"])
    _mark(img, cov, int(c[0]) - cov.shape[1] // 2, int(c[1]) - cov.shape[0] // 2, ctx.col(p["color"]), ctx)
    return img


def _scrawl(rng, L: float, A: float) -> np.ndarray:
    """Слово скорописью: петли от строки вверх, часть букв высокие или с хвостом вниз, строка слегка гуляет."""
    n = max(2, int(L / (0.5 * A)))
    u, k = np.linspace(0, n, 20 * n), np.arange(n + 1)          # u — номер буквы с дробью
    t = np.interp(u, k, np.r_[0, np.cumsum(rng.uniform(0.5, 1.5, n))])
    env = np.interp(u, k, rng.choice([0.45, 0.5, 0.55, 1.0, 1.15, -0.7], n + 1, p=[0.25, 0.25, 0.2, 0.15, 0.08, 0.07]))
    loop = np.interp(u, k, rng.choice([0.0, 0.12, 0.4], n + 1))  # буква горбом, с острым верхом или петлёй
    y = -A * env * (1 - np.cos(2 * math.pi * u)) / 2 + 0.1 * A * np.sin(2 * math.pi * rng.uniform(0.3, 1.0) * u / n + rng.uniform(0, 6.28))
    return np.c_[L * t / t[-1] + A * loop * np.sin(2 * math.pi * u) * np.abs(env) - 0.35 * y, y]


@effect
def handwriting(img, p, ctx):
    """Пометки от руки: подпись в углу основной надписи, заметка на поле, обводка размера красной ручкой."""
    rng, mm = _rng(p), ctx.ppm
    p["marks"] = []
    for _ in range(p["n"]):
        kind = str(rng.choice(["signature", "note", "redpen", "redpen"])) if ctx.texts else str(rng.choice(["signature", "note"]))
        lines, col = [], [[0.1, 0.15, 0.55], [0.12, 0.12, 0.15], [0.3, 0.3, 0.33]][int(rng.integers(3))]
        if kind == "signature":
            o, A = ctx.at(rng.uniform(0.62, 0.9), rng.uniform(0.86, 0.95)), rng.uniform(5, 10) * mm
            s = _scrawl(rng, rng.uniform(18, 40) * mm, A)
            lines = [s, np.c_[np.linspace(s[-1, 0], s[0, 0], 12), A * (0.45 + 0.12 * np.sin(np.linspace(0, 3, 12)))]]
        elif kind == "note":
            o, A, x = ctx.at(rng.uniform(0.08, 0.7), rng.uniform(0.08, 0.9)), rng.uniform(2.5, 4.5) * mm, 0.0
            for _w in range(int(rng.integers(2, 6))):
                L = rng.uniform(6, 18) * mm
                lines.append(_scrawl(rng, L, A) + [x, 0])
                x += L + A * 1.2
        else:
            tid, quad = ctx.texts[int(rng.integers(len(ctx.texts)))]
            o, (w, h) = quad.mean(0), np.ptp(quad, axis=0)
            t = np.linspace(0, 2 * math.pi * rng.uniform(1.05, 1.2), 70) + rng.uniform(0, 6.28)
            rr = 1 + 0.06 * np.sin(3 * t + rng.uniform(0, 6.28)) + 0.03 * t
            lines, col = [np.c_[(0.62 * w + 1.5 * mm) * rr * np.cos(t), (0.62 * h + 1.5 * mm) * rr * np.sin(t)]], [0.8, 0.1, 0.12]
            if rng.random() < 0.4:                              # галочка рядом
                lines.append(np.array([[0, 0], [1.5, 2.5], [5, -3.5]]) * mm + [0.62 * w + 3 * mm, 0])
            kind = f"redpen:{tid}"
        a = math.radians(rng.normal(0, 4)) - (0 if kind.startswith("redpen") else math.radians(8))
        rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        _strokes(img, [ln @ rot.T + o for ln in lines], p["width_mm"] * mm, ctx.col(col), p["alpha"], ctx, rng)
        p["marks"].append(kind)
    return img


# ------------------------------------------------------------------ съёмка

@effect
def illumination(img, p, ctx):
    """Неровный свет: наклонный градиент, затемнение к углам, мягкая тень от руки или телефона, цветовой сдвиг."""
    h, w = img.shape[:2]
    Y, X = np.mgrid[-1:1:complex(0, h // 16 + 2), -1:1:complex(0, w // 16 + 2)].astype(np.float32)
    a, b = math.radians(p["angle"]), math.radians(p["shadow_angle"])
    L = 1 + p["grad"] * (X * math.cos(a) + Y * math.sin(a)) - p["vignette"] * (X * X + Y * Y) / 2
    if p["shadow"] > 0.08:
        L *= 1 - p["shadow"] / (1 + np.exp(-(X * math.cos(b) + Y * math.sin(b) - p["shadow_off"]) / p["shadow_soft"]))
    L = cv2.resize(L / L.max(), (w, h), interpolation=cv2.INTER_CUBIC)[..., None]
    return img * (L * (1 + p["cast"] * np.array([1, 0, -1], np.float32)) if img.shape[2] == 3 else L)


@effect
def gauss_blur(img, p, ctx):
    return _cv(lambda v: cv2.GaussianBlur(v, (0, 0), ctx.px(p["sigma_mm"]) + 0.2), img)


@effect
def defocus(img, p, ctx):
    r = ctx.px(p["r_mm"]) + 0.5
    n = int(r) + 1
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    k = np.clip(r + 0.5 - np.hypot(xx, yy), 0, 1).astype(np.float32)
    return _cv(lambda v: cv2.filter2D(v, -1, k / k.sum(), borderType=cv2.BORDER_REPLICATE), img)


@effect
def motion_blur(img, p, ctx):
    L = max(2.0, ctx.px(p["len_mm"]))
    n = int(L / 2) + 2
    k = np.zeros((2 * n + 1, 2 * n + 1), np.uint8)
    d = np.array([math.cos(math.radians(p["angle"])), math.sin(math.radians(p["angle"]))]) * L / 2
    cv2.line(k, tuple(np.round((n - d) * 16).astype(int)), tuple(np.round((n + d) * 16).astype(int)), 255, 1, cv2.LINE_AA, 4)
    k = k.astype(np.float32)
    return _cv(lambda v: cv2.filter2D(v, -1, k / k.sum(), borderType=cv2.BORDER_REPLICATE), img)


def _gray(img, ctx):
    ctx.color = False
    return img if img.shape[2] == 1 else (img @ LUM)[..., None]


@effect
def photocopy(img, p, ctx):
    """Копия с копии: каждое поколение размывает, поднимает контраст почти до порога и добавляет грязь."""
    rng, g = _rng(p), _gray(img, ctx)[..., 0]
    g = g / max(0.3, float(np.median(g[::4, ::4])))             # копир сам подстраивается под белизну бумаги
    for _ in range(p["gens"]):
        g = cv2.GaussianBlur(g, (0, 0), ctx.px(p["sigma_mm"]) + 0.3)
        g = g + p["noise"] * (0.7 * _smooth(rng, g.shape, ctx.px(1.5)) + rng.standard_normal(g.shape, dtype=np.float32))
        g = np.clip((g - p["thr"]) * p["gain"] + 0.5, 0, 1)
    if p["specks"] > 0:                                         # крупинки тонера
        s = (rng.random(g.shape, dtype=np.float32) < p["specks"]).astype(np.float32)
        g = g * (1 - np.clip(cv2.GaussianBlur(s, (0, 0), max(0.6, ctx.px(0.12))) * 6, 0, 1))
    return (0.04 + 0.93 * g)[..., None]                         # тонер не абсолютно чёрный, бумага не абсолютно белая


@effect
def toner_streaks(img, p, ctx):
    """Полосы вдоль протяжки: тёмные — грязный барабан, светлые — тонер кончается."""
    rng, (h, w) = _rng(p), img.shape[:2]
    n = w if p["axis"] == "v" else h
    x, dark, light = np.arange(n, dtype=np.float32), np.zeros(n, np.float32), np.zeros(n, np.float32)
    for _ in range(p["n"]):
        prof = p["strength"] * rng.uniform(0.4, 1) * np.exp(-((x - rng.uniform(0, n)) / (ctx.px(p["width_mm"]) * rng.uniform(0.3, 1) + 0.5)) ** 2)
        if rng.random() < p["light"]:
            light += prof * 1.5
        else:
            dark += prof
    along = np.clip(0.6 + 0.5 * _smooth(rng, (1, h if p["axis"] == "v" else w), ctx.px(60))[0], 0, 1)
    D, Lt = (np.outer(along, dark), np.outer(along, light)) if p["axis"] == "v" else (np.outer(dark, along), np.outer(light, along))
    img = img * (1 - np.clip(D, 0, 0.9))[..., None]
    return img + np.clip(Lt, 0, 0.95)[..., None] * (1 - img)


@effect
def noise(img, p, ctx):
    rng, (h, w, c) = _rng(p), img.shape
    img += p["sigma"] * rng.standard_normal((h, w, 1), dtype=np.float32)
    if c == 3 and p["chroma"] > 0:                              # цветной шум матрицы — крупнее яркостного
        img += cv2.resize(p["chroma"] * rng.standard_normal((h // 2 + 1, w // 2 + 1, 3), dtype=np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    return img


@effect
def binarize(img, p, ctx):
    """Чёрно-белый режим сканера или факс. Порог плавает пятнами; morph < 0 — тонкие линии рвутся, > 0 — заплывают."""
    rng = _rng(p)
    u8 = (np.clip(_gray(img, ctx)[..., 0], 0, 1) * 255).astype(np.uint8)
    sub = u8[::4, ::4].astype(np.float32)
    sig = 1.4826 * float(np.median(np.abs(sub - cv2.GaussianBlur(sub, (0, 0), 2))))   # шум на бумаге: порог держим от него подальше
    if p["method"] == "adaptive":
        b = cv2.adaptiveThreshold(u8, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, int(ctx.px(p["block_mm"])) // 2 * 2 + 3, p["C"] + 3 * sig)
    else:
        t = cv2.threshold(u8, 0, 255, cv2.THRESH_OTSU)[0] if p["method"] == "otsu" else p["thr"] * 255
        t += 255 * (p["bias"] + 0.03 * max(0.0, 5.0 - ctx.ppm))                 # на грубой сетке тонкая линия серая: порог выше
        t = np.minimum(t + p["wobble"] * 255 * _smooth(rng, u8.shape, ctx.px(12)), float(np.median(sub)) - 3.5 * sig - 12)
        b = (u8 > t).astype(np.uint8) * 255
    if p["morph"]:
        k = np.ones((2, 2) if ctx.ppm < 7 else (3, 3), np.uint8)
        m = cv2.dilate(b, k) if p["morph"] < 0 else cv2.erode(b, k)             # белое растёт → чёрное рвётся
        frac = p["frac"] * (0.5 if ctx.ppm < 5 and p["morph"] < 0 else 1.0)
        b = np.where(_smooth(rng, u8.shape, ctx.px(8)) < frac * 2 - 1, m, b)    # не везде, а пятнами
    ctx.binary = True
    return (b.astype(np.float32) / 255.0)[..., None]


@effect
def salt_pepper(img, p, ctx):
    rng, (h, w) = _rng(p), img.shape[:2]
    r = rng.random((h, w), dtype=np.float32)
    pep, salt = (r < p["density"] * (1 - p["salt"])).astype(np.uint8), r > 1 - p["density"] * p["salt"]
    big = cv2.dilate(pep, np.ones((2, 2), np.uint8)) & (rng.random((h, w), dtype=np.float32) < p["blob"] + 0.25).astype(np.uint8)
    img[(pep | big).astype(bool)] = 0.0
    img[salt] = 1.0
    return img


def to_uint8(img) -> np.ndarray:
    u = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
    return u[..., 0] if u.shape[2] == 1 else u


@effect
def jpeg(img, p, ctx):
    """Последний шаг: сжатие. Закодированные байты остаются в ctx.encoded — в файл пишутся именно они."""
    u = to_uint8(img)
    ok, buf = cv2.imencode(".jpg", u if u.ndim == 2 else cv2.cvtColor(u, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, int(p["quality"])])
    ctx.encoded = buf.tobytes()
    d = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
    d = d[..., None] if d.ndim == 2 else cv2.cvtColor(d, cv2.COLOR_BGR2RGB)
    return d.astype(np.float32) / 255.0


def apply_effects(img, recipe: dict, ctx: Ctx) -> np.ndarray:
    for name in ORDER:
        if name in recipe:
            img = EFFECTS[name](np.ascontiguousarray(img, np.float32), recipe[name], ctx)
    return to_uint8(img)
