# -*- coding: utf-8 -*-
"""
Дескрипторы пула.  python -m sheetgen.pool.describe <каталоги, файлы или list.txt> --out descriptors.jsonl [--workers 4]

Одна строка JSONL на файл. Файл вывода только дописывается: пути, которые в нём уже есть, пропускаются, поэтому
прогон можно прерывать и продолжать. Рабочие процессы живут долго (импорт OCC стоит 1–2 с), у каждого файла
таймаут: вызов OCC изнутри не прервать, по таймауту процесс убивается, в строку пишется status=timeout.
Исходные файлы только читаются, ничего не удаляется.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import time
import traceback
from pathlib import Path

EXTS = (".step", ".stp", ".iges", ".igs")
FACE_TYPES = ("plane", "cylinder", "cone", "torus", "sphere", "bspline", "other")
LEVEL_TOL = 1e-3            # доля габарита: ближе этого два положения считаются одним уровнем
PERP = 0.035                # |cos| < PERP: ось цилиндра перпендикулярна оси координат (~2°)
ALONG = 0.9994              # |cos| ≥ ALONG: нормаль идёт вдоль оси координат (~2°), как в geom/brep.py
MIN_ARC = 3.0               # рад: у дуги короче полуокружности (скругление) положение оси на чертеже не задают


# ---------------------------------------------------------------- имя, хеш

def parse_name(path: Path) -> tuple[str, str]:
    """Папка «<slug публикации>__<имя детали>» → (slug, имя). Без «__» slug = имя папки, имя = имя файла."""
    folder = path.parent.name
    if "__" in folder:
        slug, part = folder.split("__", 1)
        return slug, part
    return folder, path.stem


def file_sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sibling_author(path: Path) -> str | None:
    """Автор из meta.json рядом с моделью, если парсер его туда положил."""
    meta = path.parent / "meta.json"
    try:
        author = json.loads(meta.read_text(encoding="utf-8")).get("author") if meta.is_file() else None
    except (OSError, ValueError, AttributeError):
        return None
    return author.strip() if isinstance(author, str) and author.strip() else None


def base_row(path: Path) -> dict:
    """Часть строки, которая не требует OCC: пишется и при таймауте."""
    slug, part = parse_name(path)
    row = {"path": str(path), "slug": slug, "part": part, "author": _sibling_author(path),
           "sha1": None, "bytes": None, "status": "ok", "error": None}
    try:
        row["bytes"] = path.stat().st_size
        row["sha1"] = file_sha1(path)
    except OSError as e:
        row["status"], row["error"] = "error", f"OSError: {e}"
    return row


# ---------------------------------------------------------------- геометрия

def count_levels(values: list[float], tol: float) -> int:
    """Число различных положений: отсортировать и склеить соседние ближе tol."""
    n, last = 0, None
    for v in sorted(values):
        if last is None or v - last > tol:
            n += 1
        last = v
    return n


def _face_area(face) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return abs(props.Mass())


def level_positions(shape, cyls) -> tuple[list[list[float]], float]:
    """Положения уровней по осям X, Y, Z для тела в каноническом положении и площадь всех плоских граней.
    Уровень по оси k дают плоские грани с нормалью вдоль k и оси цилиндров/конусов, перпендикулярные k
    (полные и от полуокружности: центры отверстий и пазов)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from ..geom import brep

    pos: list[list[float]] = [[], [], []]
    planar = 0.0
    for f in brep.faces(shape):
        try:
            ad = BRepAdaptor_Surface(f)
            if ad.GetType() != GeomAbs_Plane:
                continue
            pl = ad.Plane()
            n, p = pl.Axis().Direction(), pl.Location()
            planar += _face_area(f)
        except Exception:
            continue
        nv = (abs(n.X()), abs(n.Y()), abs(n.Z()))
        k = max(range(3), key=lambda i: nv[i])
        if nv[k] >= ALONG:
            pos[k].append((p.X(), p.Y(), p.Z())[k])
    for c in cyls:
        if c.angle_span < MIN_ARC:
            continue
        for k in range(3):
            if abs(c.axis[k]) < PERP:
                pos[k].append(c.point[k])
    return pos, planar


def describe_shape(solid) -> dict:
    """Геометрическая часть дескриптора одного тела. Всё считается после canonical_pose, поэтому от положения
    и поворота исходной модели результат не зависит (насколько устойчив выбор главных осей)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from ..geom import brep, occ_io
    from ..plan.views import canonical_pose

    shape, rotational = canonical_pose(solid)
    box = occ_io.bbox(shape)
    ext = [box[3 + i] - box[i] for i in range(3)]
    size = max(ext)
    if not size > 0:
        raise ValueError("нулевой габарит")
    srt = sorted(ext, reverse=True)
    vol = occ_io.volume(shape)
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    area = abs(props.Mass())

    stats = brep.face_stats(shape)
    n_faces = max(1, stats["n_faces"])
    cyls = brep.cylinders(shape)
    full = [c for c in cyls if c.full and not c.conical]
    tol = LEVEL_TOL * size
    holes = sorted(2.0 * c.radius for c in full if c.internal)
    diams = [d for i, d in enumerate(holes) if i == 0 or d - holes[i - 1] > tol]

    pos, planar = level_positions(shape, cyls)
    levels = [count_levels(p, tol) for p in pos]
    aligned = sum(brep.planar_area_by_axis(shape).values())
    oblique = sum(1 for c in cyls if c.angle_span >= MIN_ARC and max(abs(a) for a in c.axis) < ALONG)

    d = {
        "volume": _sig(vol, 7), "area": _sig(area, 7), "size": _sig(size, 7),
        "extents": [round(e, 4) for e in srt],                       # по убыванию, мм
        "thin": [round(srt[1] / size, 4), round(srt[2] / size, 4)],  # средний и малый габарит к большому
        "fill": round(vol / max(1e-12, srt[0] * srt[1] * srt[2]), 4),   # доля объёма габаритного бруска
        "faces": {k: stats[k] for k in ("n_faces",) + FACE_TYPES},
        # грани свободной формы: сплайны и всё, что не плоскость/цилиндр/конус/тор/сфера (вращения, вытягивания)
        "spline_share": round((stats["bspline"] + stats["other"]) / n_faces, 4),
        "n_cyl_int": sum(1 for c in full if c.internal),
        "n_cyl_ext": sum(1 for c in full if not c.internal),
        "n_cyl_oblique": oblique,
        "n_hole_diams": len(diams), "hole_diams": [round(x, 3) for x in diams[:24]],
        "rotational": bool(rotational),
        "levels": levels, "levels_total": sum(levels),               # порядок осей: X, Y, Z канонического положения
        "aligned_share": round(min(1.0, aligned / planar), 4) if planar > 0 else 0.0,
    }
    d["fingerprint"] = fingerprint(d)
    return d


def _sig(v: float, digits: int = 3) -> float:
    return float(f"{v:.{digits}g}")


def fingerprint(d: dict) -> str:
    """Ключ геометрического дубля: округлённые безразмерные величины. Не зависит от единиц (всё делится
    на габарит), от положения и от перестановки осей (габариты и уровни отсортированы)."""
    size = d["size"]
    ext = sorted(d["extents"], reverse=True)
    faces = d["faces"]
    parts = [
        f"v{_sig(d['volume'] / size ** 3):g}",
        "e" + ",".join(f"{e / size:.3f}" for e in ext[1:]),
        "f" + ",".join(str(faces[k]) for k in FACE_TYPES),
        "l" + ",".join(str(n) for n in sorted(d["levels"], reverse=True)),
    ]
    return "|".join(parts)


def describe_file(path: str, max_faces: int = 5000) -> dict:
    """Полная строка дескриптора. Исключений наружу не бросает: ошибка уходит в status/error."""
    p = Path(path)
    row = base_row(p)
    if row["status"] != "ok":
        return row
    t0 = time.time()
    try:
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer
        from ..geom import occ_io

        row["units"] = occ_io.native_units(p)
        shape = occ_io.load_shape(p)
        row["load_s"] = round(time.time() - t0, 3)
        raw = occ_io.solids(shape)
        good = [s for s in raw if occ_io.volume(s) > 1e-9] if len(raw) <= 50 else raw
        row["n_solids"], row["n_solids_raw"] = len(good), len(raw)
        if len(good) != 1:
            row["note"] = "не одно тело: дескриптор не считался"
            return row
        n, exp = 0, TopExp_Explorer(good[0], TopAbs_FACE)
        while exp.More():
            n += 1
            exp.Next()
        if n > max_faces:                                   # такие детали отбор всё равно отбросит
            row["faces"] = {"n_faces": n}
            row["note"] = f"граней больше {max_faces}: дескриптор не считался"
            return row
        row.update(describe_shape(good[0]))
    except Exception as e:
        row["status"] = "error"
        row["error"] = f"{type(e).__name__}: {e}"[:300]
        row["trace"] = traceback.format_exc(limit=3)[-600:]
    finally:
        row["total_s"] = round(time.time() - t0, 3)
    return row


# ---------------------------------------------------------------- пакетный прогон

def _worker(conn) -> None:
    while True:
        task = conn.recv()
        if task is None:
            return
        conn.send(describe_file(**task))


class _Slot:
    def __init__(self, ctx):
        self.ctx = ctx
        self.task, self.t0 = None, 0.0
        self.spawn()

    def spawn(self):
        self.conn, child = self.ctx.Pipe()
        self.proc = self.ctx.Process(target=_worker, args=(child,), daemon=True)
        self.proc.start()

    def kill(self):
        self.proc.terminate()
        self.proc.join(5)
        self.spawn()


def collect(inputs: list[str]) -> list[Path]:
    """Каталоги (рекурсивно), файлы моделей и .txt со списком путей → абсолютные пути без повторов."""
    files: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            files += sorted(q for q in p.rglob("*") if q.suffix.lower() in EXTS and q.is_file())
        elif p.suffix.lower() == ".txt":
            files += [Path(s.strip()) for s in p.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        elif p.suffix.lower() in EXTS:
            files.append(p)
    seen, out = set(), []
    for f in files:
        f = Path(os.path.abspath(f))
        if str(f) not in seen:
            seen.add(str(f))
            out.append(f)
    return out


def read_status(out: Path) -> dict[str, str]:
    """Путь → статус последней строки о нём. Оборванная последняя строка (прогон убили) пропускается."""
    done: dict[str, str] = {}
    if out.is_file():
        with out.open(encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    done[r["path"]] = r.get("status", "error")
                except (ValueError, KeyError, TypeError):
                    continue
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description="STEP/IGES → дескрипторы сложности и дублей, JSONL")
    ap.add_argument("inputs", nargs="+", help="каталоги, файлы STEP/IGES или .txt со списком путей")
    ap.add_argument("--out", required=True, help="descriptors.jsonl, только дописывается")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=60.0, help="секунд на файл")
    ap.add_argument("--max-mb", type=float, default=0.0, help="файлы крупнее не открывать (0 = без предела)")
    ap.add_argument("--max-faces", type=int, default=5000, help="при большем числе граней дескриптор не считать")
    ap.add_argument("--retry-errors", action="store_true", help="повторить файлы, у которых статус не ok")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    files = collect(a.inputs)
    done = read_status(out)
    todo = [f for f in files if str(f) not in done or (a.retry_errors and done[str(f)] != "ok")]
    if a.limit:
        todo = todo[:a.limit]
    print(f"файлов {len(files)}, уже описано {len(files) - len(todo)}, к обработке {len(todo)}, "
          f"процессов {a.workers}, выход {out}", flush=True)
    if not todo:
        return

    if out.is_file() and out.stat().st_size:                  # оборванную строку закрыть переводом строки
        with out.open("rb") as f:
            f.seek(-1, os.SEEK_END)
            broken = f.read(1) != b"\n"
    else:
        broken = False
    log = out.open("a", encoding="utf-8")
    if broken:
        log.write("\n")

    counts: dict[str, int] = {}
    t_start, n_done = time.time(), 0

    def finish(row: dict) -> None:
        nonlocal n_done
        n_done += 1
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        log.write(json.dumps(row, ensure_ascii=False) + "\n")
        log.flush()
        if n_done % 50 == 0 or n_done == len(todo):
            rate = n_done / max(1e-9, time.time() - t_start)
            left = (len(todo) - n_done) / max(1e-9, rate)
            print(f"[{n_done}/{len(todo)}] {counts}  {rate:.1f} файлов/с, осталось ~{left / 60:.0f} мин", flush=True)

    queue: list[dict] = []
    for f in reversed(todo):
        if a.max_mb and f.is_file() and f.stat().st_size > a.max_mb * 1e6:
            row = base_row(f)
            if row["status"] == "ok":
                row["status"], row["error"] = "too_big", f"файл больше {a.max_mb:g} МБ"
            finish(row)
        else:
            queue.append({"path": str(f), "max_faces": a.max_faces})

    def fail(s: _Slot, reason: str) -> None:
        task, s.task = s.task, None
        spent = round(time.time() - s.t0, 3)
        s.kill()
        row = base_row(Path(task["path"]))
        if row["status"] == "ok":
            row["status"] = reason
            row["error"] = f"дольше {a.timeout:g} с" if reason == "timeout" else "процесс упал"
        row["total_s"] = spent
        finish(row)

    ctx = mp.get_context("spawn")
    slots = [_Slot(ctx) for _ in range(max(1, min(a.workers, len(queue))))] if queue else []
    while queue or any(s.task for s in slots):
        for s in slots:
            if s.task is None and queue:
                s.task, s.t0 = queue.pop(), time.time()
                s.conn.send(s.task)
            elif s.task is not None:
                if s.conn.poll(0.02):
                    try:
                        row = s.conn.recv()
                    except (EOFError, OSError):               # процесс умер: его конец канала закрыт
                        fail(s, "crash")
                        continue
                    finish(row)
                    s.task = None
                elif time.time() - s.t0 > a.timeout:
                    fail(s, "timeout")
                elif not s.proc.is_alive():
                    fail(s, "crash")
    for s in slots:
        s.conn.send(None)
    log.close()
    print(f"готово за {time.time() - t_start:.0f} с: {counts}")


if __name__ == "__main__":
    main()
