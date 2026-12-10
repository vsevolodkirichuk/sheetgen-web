# -*- coding: utf-8 -*-
"""
Геометрия скана. Одно отображение «пиксели чистого листа → пиксели скана» на всю цепочку: нежёсткое поле
(волна, загиб края, рывки протяжки), затем гомография (поворот, разный масштаб по осям, перспектива, поля или
обрезка, пересчёт разрешения). Растр и эталон проходят через один и тот же Mapping, поэтому разойтись не могут.

Координаты непрерывные, как в 01_vector.json: пиксель i занимает [i, i+1), его центр в i+0.5.
Поле задано в обратную сторону (скан → чистый лист): растр считается напрямую, а точки эталона — их тысячи,
а не миллионы — обращением методом неподвижной точки (градиент поля ≪ 1, сходится за несколько шагов).
"""
from __future__ import annotations

import math
import warnings

import cv2
import numpy as np


def _homog(H: np.ndarray, p: np.ndarray) -> np.ndarray:
    q = np.c_[p, np.ones(len(p))] @ H.T
    return q[:, :2] / q[:, 2:3]


def _bicubic(F: np.ndarray, gx: np.ndarray, gy: np.ndarray) -> np.ndarray:
    """Catmull–Rom по грубой сетке F[ny, nx, 2]; gx, gy — дробные номера узлов. За сеткой поле постоянно."""
    ny, nx = F.shape[:2]
    gx, gy = np.clip(gx, 0, nx - 1), np.clip(gy, 0, ny - 1)
    ix, iy = np.clip(np.floor(gx).astype(int), 0, nx - 2), np.clip(np.floor(gy).astype(int), 0, ny - 2)
    w = lambda t: (((-t + 2) * t - 1) * t / 2, ((3 * t - 5) * t * t + 2) / 2, ((-3 * t + 4) * t + 1) * t / 2, (t - 1) * t * t / 2)
    wx, wy = w(gx - ix), w(gy - iy)
    out = np.zeros((len(gx), 2))
    for j in range(4):
        yy = np.clip(iy + j - 1, 0, ny - 1)
        for i in range(4):
            out += (wy[j] * wx[i])[:, None] * F[yy, np.clip(ix + i - 1, 0, nx - 1)]
    return out


class Mapping:
    """Чистый лист → скан. H — гомография 3×3; field — смещения (px чистого листа) в узлах сетки с шагом step от (x0, y0)."""

    def __init__(self, H, size_in, size_out, field=None, x0=0.0, y0=0.0, step=1.0):
        self.H, self.Hinv = np.asarray(H, float), np.linalg.inv(np.asarray(H, float))
        self.size_in, self.size_out = tuple(size_in), tuple(size_out)
        self.field = None if field is None else np.asarray(field, float)
        self.x0, self.y0, self.step = x0, y0, step

    def _disp(self, y: np.ndarray) -> np.ndarray:
        return _bicubic(self.field, (y[:, 0] - self.x0) / self.step, (y[:, 1] - self.y0) / self.step)

    def apply(self, points) -> np.ndarray:
        p = np.asarray(points, float).reshape(-1, 2)
        y = p
        if self.field is not None and len(p):                   # решаем y + B(y) = p
            for _ in range(60):
                y, prev = p - self._disp(y), y
                if np.abs(y - prev).max() < 1e-6:
                    break
        return _homog(self.H, y)

    def inverse(self, points) -> np.ndarray:
        y = _homog(self.Hinv, np.asarray(points, float).reshape(-1, 2))
        return y if self.field is None else y + self._disp(y)

    def jacobian(self, points, h: float = 0.5) -> np.ndarray:
        p = np.asarray(points, float).reshape(-1, 2)
        dx = (self.apply(p + [h, 0]) - self.apply(p - [h, 0])) / (2 * h)
        dy = (self.apply(p + [0, h]) - self.apply(p - [0, h])) / (2 * h)
        return np.stack([dx, dy], axis=2)                       # J[n] = [[∂u/∂x, ∂u/∂y], [∂v/∂x, ∂v/∂y]]

    def local_scale(self, point) -> float:
        """Во сколько раз растёт длина возле точки (среднее геометрическое по двум главным направлениям)."""
        return float(np.sqrt(np.abs(np.linalg.det(self.jacobian(point)[0]))))

    def outline(self, n: int = 16) -> np.ndarray:
        """Край бумаги на скане — ломаная (при нежёстком поле стороны уже не прямые)."""
        W, Hh = self.size_in
        t = np.linspace(0, 1, n, endpoint=False)[:, None]
        c = np.array([[0, 0], [W, 0], [W, Hh], [0, Hh], [0, 0]], float)
        return self.apply(np.vstack([c[i] + t * (c[i + 1] - c[i]) for i in range(4)]))

    def warp(self, img: np.ndarray, border=255, grid: int = 8) -> np.ndarray:
        """Перенос растра. Обратная карта считается в узлах через grid пикселей и доводится линейно: гомография и поле
        гладкие, ошибка ~0.003 px. При сильном уменьшении лист сначала сжимается усреднением, иначе тонкие линии рвутся."""
        Wo, Ho = self.size_out
        nx, ny = -(-Wo // grid), -(-Ho // grid)
        U, V = np.meshgrid((np.arange(-1, nx + 1) + 0.5) * grid, (np.arange(-1, ny + 1) + 0.5) * grid)
        src = self.inverse(np.c_[U.ravel(), V.ravel()]).reshape(ny + 2, nx + 2, 2)
        s = self.local_scale([self.size_in[0] / 2, self.size_in[1] / 2])
        fx = fy = 1.0
        if s < 0.8:
            h, w = img.shape[:2]
            img = cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
            fx, fy = img.shape[1] / w, img.shape[0] / h
        idx = (src * [fx, fy] - 0.5).astype(np.float32)          # непрерывные координаты → номера пикселей cv2
        m = cv2.resize(idx, ((nx + 2) * grid, (ny + 2) * grid), interpolation=cv2.INTER_LINEAR)[grid:grid + Ho, grid:grid + Wo]
        interp = cv2.INTER_LINEAR if s < 0.8 else cv2.INTER_CUBIC
        return cv2.remap(img, m[..., 0], m[..., 1], interp, borderMode=cv2.BORDER_CONSTANT, borderValue=border)

    def to_json(self) -> dict:
        d = {"homography": self.H.tolist(), "nonrigid": self.field is not None, "size_in": list(self.size_in), "size_out": list(self.size_out)}
        if self.field is not None:
            d["field"] = {"x0": self.x0, "y0": self.y0, "step": self.step, "d": self.field.tolist()}
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Mapping":
        f = d.get("field") or {}
        return cls(d["homography"], d["size_in"], d["size_out"], f.get("d"), f.get("x0", 0.0), f.get("y0", 0.0), f.get("step", 1.0))


def make_field(size, ppm: float, nr: dict):
    """Нежёсткое поле на грубой сетке (шаг — 1/12 длинной стороны, один ряд узлов с запасом за краем листа).
    wave — волны мятой бумаги, curl — отошедший от стекла край, feed — неравномерная протяжка через автоподатчик."""
    W, Hh = size
    rng = np.random.default_rng(nr["seed"])
    step = max(W, Hh) / 12.0
    X, Y = np.meshgrid(-step + step * np.arange(math.ceil(W / step) + 3), -step + step * np.arange(math.ceil(Hh / step) + 3))
    amp, F = nr["amp_mm"] * ppm, np.zeros(X.shape + (2,))
    if nr["kind"] == "wave":
        for _ in range(3):
            a, lam = rng.uniform(0, math.pi), rng.uniform(110, 300) * ppm
            ph = 2 * math.pi * ((X * math.cos(a) + Y * math.sin(a)) / lam + rng.random())
            b = a + rng.normal(0, 0.5)                          # сдвиг почти вдоль волны: так выглядит волна под углом
            F += (amp / 3 * np.sin(ph))[..., None] * [math.cos(b), math.sin(b)]
    elif nr["kind"] == "curl":
        side, reach = int(rng.integers(4)), rng.uniform(50, 140) * ppm
        d = [X, W - X, Y, Hh - Y][side]
        k = amp * np.clip(1 - d / reach, 0, None) ** 2          # к краю лист уходит от стекла и сжимается
        bow = 1 + 0.4 * np.sin(math.pi * (Y / Hh if side < 2 else X / W) + rng.uniform(-1, 1))
        F[..., 0 if side < 2 else 1] = k * bow * (1 if side in (0, 2) else -1)
    else:                                                       # feed
        prof = sum(np.sin(2 * math.pi * (Y / (rng.uniform(90, 260) * ppm) + rng.random())) for _ in range(3)) / 3
        F[..., 1] = amp * prof
    return np.round(F, 3), -step, -step, step


def make_mapping(size, ppm: float, g: dict, max_mp: float = 32.0) -> Mapping:
    """Параметры геометрии рецепта → Mapping. Порядок как в жизни: лист помят, лежит криво, снят с наклоном,
    датчик тянет оси по-разному, результат приведён к целевому разрешению и обрезан или окружён полем."""
    W, Hh = size
    s = min(g["ppm"] / ppm, math.sqrt(max_mp * 1e6 / (W * Hh)))  # очень большие листы не раздуваем
    a, th = g.get("aniso", 0.0), math.radians(g.get("rot_deg", 0.0))
    c, sn = math.cos(th), math.sin(th)
    T0 = np.array([[1, 0, -W / 2], [0, 1, -Hh / 2], [0, 0, 1.0]])
    R = np.array([[c, -sn, 0], [sn, c, 0], [0, 0, 1.0]])
    tx, ty = (math.radians(v) for v in g.get("tilt_deg", (0.0, 0.0)))
    Rx = np.array([[1, 0, 0], [0, math.cos(tx), -math.sin(tx)], [0, math.sin(tx), math.cos(tx)]])
    Ry = np.array([[math.cos(ty), 0, math.sin(ty)], [0, 1, 0], [-math.sin(ty), 0, math.cos(ty)]])
    R3, f = Rx @ Ry, g.get("focal", 1.2) * math.hypot(W, Hh)    # камера на расстоянии f от центра листа
    P = np.array([[f * R3[0, 0], f * R3[0, 1], 0], [f * R3[1, 0], f * R3[1, 1], 0], [R3[2, 0], R3[2, 1], f]])
    S = np.diag([s * (1 + a / 2), s * (1 - a / 2), 1.0])
    M = S @ P @ R @ T0
    field = make_field(size, ppm, g["nonrigid"]) if g.get("nonrigid") else (None, 0.0, 0.0, 1.0)
    out = Mapping(M, size, (1, 1), *field).outline()
    l, t, r, b = (v * s * ppm for v in g.get("border_mm", (0, 0, 0, 0)))    # >0 — поле вокруг листа, <0 — обрезка
    x0, y0 = out[:, 0].min() - l, out[:, 1].min() - t
    Wo, Ho = math.ceil(out[:, 0].max() + r - x0), math.ceil(out[:, 1].max() + b - y0)
    T1 = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.0]])
    H = T1 @ M
    return Mapping(H / H[2, 2], size, (Wo, Ho), *field)


# ------------------------------------------------------------------ эталон

def _keypoints(p: dict, nonrigid: bool):
    """Точки примитива, которые надо перенести, и точка, где нужен якобиан (или None)."""
    t = p["type"]
    if t == "line":
        a, b = p["p1"], p["p2"]
        return [a, b] + ([[(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]] if nonrigid else []), None
    if t == "circle":
        (x, y), r = p["c"], p["r"]
        return [[x, y], [x + r, y], [x, y + r], [x - r, y], [x, y - r]], [x, y]
    if t == "arc":
        return [p["c"], p["p1"], p["p2"]], [(p["p1"][0] + p["p2"][0]) / 2, (p["p1"][1] + p["p2"][1]) / 2]
    if t == "polyline":
        return list(p["pts"]), None
    if t == "arrow":
        return [p["tip"]], p["tip"]
    if t == "text":
        x, y, w, h = p["bbox"]
        return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]], [x + w / 2, y + h / 2]
    if t == "hatch":
        return [q for ln in p["lines"] for q in ln], None
    if t == "symbol":                                           # сначала углы рамки (она бывает шире штрихов), потом штрихи
        x, y, w, h = p["bbox"]
        return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]] + [q for st in p["strokes"] for q in st], None
    raise KeyError(t)


def transform_vector(vec: dict, m: Mapping, file: str, ppm_xy: tuple) -> dict:
    """01_vector.json → то же на скане. Окружности и дуги: центр переносится, радиус умножается на местный масштаб;
    если отображение возле них заметно не подобие (анизотропия > 3 % или уход от окружности > 1 px) — approx: true
    и ellipse: [большая полуось, малая, наклон большой оси в градусах по часовой на экране].
    Прямые под нежёстким полем перестают быть прямыми: при прогибе > 1 px тоже approx и mid — куда ушла середина.
    Знаки (symbol): штрихи по точкам, рамка — quad и новый bbox. Незнакомый тип проходит как есть с unmapped: true."""
    prims, nonrigid = vec["primitives"], m.field is not None
    keys, spans, jpts, jidx = [], [], [], []
    for p in prims:
        try:
            k, jp = _keypoints(p, nonrigid)
            np.array(k, float).reshape(-1, 2)
        except (KeyError, TypeError, ValueError):               # незнакомый тип или битая запись: не падаем, но и не молчим
            warnings.warn(f"примитив {p.get('id')} типа {p.get('type')!r} не перенесён на скан: оставлен как есть с unmapped: true")
            k, jp = None, None
        if k is None:
            spans.append(None)
            jidx.append(-1)
            continue
        spans.append((len(keys), len(keys) + len(k)))
        keys += k
        jidx.append(len(jpts) if jp is not None else -1)
        if jp is not None:
            jpts.append(jp)
    dst = m.apply(np.array(keys, float).reshape(-1, 2))
    Js = m.jacobian(np.array(jpts, float).reshape(-1, 2)) if jpts else np.zeros((0, 2, 2))
    R = lambda q: [round(float(v), 2) for v in q]
    Wo, Ho = m.size_out
    out = []
    for p, span, ji in zip(prims, spans, jidx):
        if span is None:
            out.append({**p, "unmapped": True})                 # координаты остались от чистого листа
            continue
        q, d, t = dict(p), dst[span[0]:span[1]], p["type"]
        if ji >= 0:
            J = Js[ji]
            U, sv, _ = np.linalg.svd(J)
            scale, aniso = math.sqrt(sv[0] * sv[1]), sv[0] / sv[1] - 1.0
        if t == "line":
            q.update(p1=R(d[0]), p2=R(d[1]))
            if nonrigid and np.linalg.norm(d[2] - (d[0] + d[1]) / 2) > 1.0:
                q.update(approx=True, mid=R(d[2]))
        elif t in ("circle", "arc"):
            r = p["r"] * scale
            q.update(c=R(d[0]), r=round(r, 2))
            if t == "arc":
                q.update(p1=R(d[1]), p2=R(d[2]))
            if aniso > 0.03 or np.abs(np.linalg.norm(d[1:] - d[0], axis=1) - r).max() > 1.0:
                ang = math.degrees(math.atan2(U[1, 0], U[0, 0])) % 180.0    # на деле это эллипс: полуоси и наклон большой оси
                q.update(approx=True, ellipse=[round(float(p["r"] * sv[0]), 2), round(float(p["r"] * sv[1]), 2), round(ang, 2)])
        elif t == "polyline":
            q["pts"] = [R(v) for v in d]
        elif t == "arrow":
            u = J @ np.array(p["dir"], float)
            n = J @ np.array([-p["dir"][1], p["dir"][0]], float)
            ln = float(np.linalg.norm(u)) or 1.0
            q.update(tip=R(d[0]), dir=[round(float(v) / ln, 4) for v in u], len=round(p["len"] * ln, 2), w=round(p["w"] * float(np.linalg.norm(n)), 2))
        elif t == "text":
            a = math.radians(p.get("angle", 0.0))
            u = J @ np.array([math.cos(a), -math.sin(a)])       # угол в json — против часовой при y вверх
            lo, hi = d.min(0), d.max(0)
            q.update(quad=[R(v) for v in d], bbox=R([lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1]]), angle=round(math.degrees(math.atan2(-u[1], u[0])), 2))
        elif t == "symbol":
            lo, hi, i = d.min(0), d.max(0), 4
            q.update(quad=[R(v) for v in d[:4]], bbox=R([lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1]]), strokes=[])
            for st in p["strokes"]:
                q["strokes"].append([R(v) for v in d[i:i + len(st)]])
                i += len(st)
        elif t == "hatch":
            q["lines"] = [[R(d[j]), R(d[j + 1])] for j in range(0, len(d), 2)]
            if len(d) >= 2:
                q["angle"] = round(math.degrees(math.atan2(-(d[1][1] - d[0][1]), d[1][0] - d[0][0])) % 180.0, 2)
        if len(d) and (d[:, 0].max() < 0 or d[:, 1].max() < 0 or d[:, 0].min() > Wo or d[:, 1].min() > Ho):
            q["outside"] = True                                 # целиком ушёл за обрез
        out.append(q)
    image = {"file": file, "width": Wo, "height": Ho, "px_per_mm": round(math.sqrt(ppm_xy[0] * ppm_xy[1]), 5),
             "px_per_mm_x": round(ppm_xy[0], 5), "px_per_mm_y": round(ppm_xy[1], 5)}
    return {**{k: v for k, v in vec.items() if k not in ("image", "primitives")}, "image": image, "primitives": out}
