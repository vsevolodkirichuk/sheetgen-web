# -*- coding: utf-8 -*-
"""
Пакетная деградация готового прогона.
    python -m sheetgen.degrade.cli <каталог прогона> [--out <каталог>] [--n 2] [--preset random] [--seed 0] [--workers 4] [--limit N] [--force]

Обходит <прогон>/*/v*/ (нужны sheet.png и 01_vector.json), рядом (или зеркально под --out) пишет scan_<k>.png|jpg,
01_vector_scan_<k>.json и scan_<k>.json. Последним пишется scan_<k>.json — по нему готовое пропускается при повторе.
Ничего не удаляет; sheet.png и 01_vector.json только читает. seed скана зависит от --seed, пути варианта и k,
а не от порядка обхода и числа процессов.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import time
import zlib
from pathlib import Path

import cv2
import numpy as np


def read_gray(path) -> np.ndarray:
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise FileNotFoundError(path)
    if im.ndim == 3 and im.shape[2] == 4:                       # прозрачное — на белое
        a = im[..., 3:4].astype(np.float32) / 255.0
        im = (im[..., :3] * a + 255.0 * (1 - a)).astype(np.uint8)
    return im if im.ndim == 2 else cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)


def write_scan(res: dict, dst: Path, k: int) -> None:
    img, path = res["image"], dst / f"scan_{k}{res['ext']}"
    assert path.name.startswith("scan_")                        # исходники не трогаем ни при каких именах
    if res["encoded"] is not None:
        path.write_bytes(res["encoded"])
    else:
        flags = [cv2.IMWRITE_PNG_BILEVEL, 1] if res["binary"] else [cv2.IMWRITE_PNG_COMPRESSION, 2]
        cv2.imwrite(str(path), img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_RGB2BGR), flags)
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    (dst / f"01_vector_scan_{k}.json").write_text(dump(res["vector"]), encoding="utf-8")
    (dst / f"scan_{k}.json").write_text(dump(res["meta"]), encoding="utf-8")


def _init(threads: int) -> None:
    cv2.setNumThreads(threads)


def _job(task: dict) -> list[dict]:
    """Один вариант: лист читается один раз, из него делаются все недостающие сканы."""
    from sheetgen.degrade import degrade
    src, dst, out = Path(task["src"]), Path(task["dst"]), []
    try:
        dst.mkdir(parents=True, exist_ok=True)
        sheet, vec = read_gray(src / "sheet.png"), json.loads((src / "01_vector.json").read_text(encoding="utf-8"))
    except Exception as e:                                      # одна плохая папка не роняет прогон
        return [{"status": "error", "src": str(src), "k": k, "error": f"{type(e).__name__}: {e}"} for k, _ in task["scans"]]
    for k, seed in task["scans"]:
        t0 = time.time()
        try:
            res = degrade(sheet, vec, seed, task["preset"], f"scan_{k}", other=lambda: read_gray(Path(task["other"]) / "sheet.png"))
            write_scan(res, dst, k)
            m = res["meta"]
            out.append({"status": "ok", "src": str(src), "k": k, "preset": m["preset"], "file": m["image"]["file"],
                        "mp": round(m["image"]["width"] * m["image"]["height"] / 1e6, 2), "unmapped": m["unmapped"], "total_s": round(time.time() - t0, 3)})
        except Exception as e:
            out.append({"status": "error", "src": str(src), "k": k, "error": f"{type(e).__name__}: {e}"})
    return out


def main() -> None:
    from sheetgen.degrade import PRESETS
    ap = argparse.ArgumentParser(description="Листы готового прогона → сканы и фото с согласованным эталоном")
    ap.add_argument("run_dir")
    ap.add_argument("--out", default=None, help="куда писать (зеркально); по умолчанию рядом с исходниками")
    ap.add_argument("--n", type=int, default=2, help="сколько сканов на вариант")
    ap.add_argument("--preset", default="random", choices=["random", *PRESETS])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="взять первые N вариантов")
    ap.add_argument("--force", action="store_true", help="переделать и готовые сканы (перезаписываются только файлы scan_* и 01_vector_scan_*)")
    a = ap.parse_args()

    run = Path(a.run_dir)
    dirs = sorted(d for d in run.glob("*/v*/") if (d / "sheet.png").exists() and (d / "01_vector.json").exists())
    if a.limit:
        dirs = dirs[:a.limit]
    out = Path(a.out) if a.out else run
    tasks, skipped = [], 0
    for i, d in enumerate(dirs):
        rel = d.relative_to(run)
        todo = [k for k in range(a.n) if a.force or not (out / rel / f"scan_{k}.json").exists()]
        skipped += a.n - len(todo)
        if todo:
            crc = zlib.crc32(rel.as_posix().encode("utf-8"))
            tasks.append({"src": str(d), "dst": str(out / rel), "preset": a.preset, "other": str(dirs[(i + 1) % len(dirs)]),
                          "scans": [(k, int(np.random.SeedSequence([a.seed, crc, k]).generate_state(1)[0])) for k in todo]})
    total = sum(len(t["scans"]) for t in tasks)
    print(f"вариантов {len(dirs)}, сканов к выпуску {total}, уже готово {skipped}, процессов {a.workers}, выход {out}", flush=True)
    if not tasks:
        return
    out.mkdir(parents=True, exist_ok=True)
    workers = max(1, min(a.workers, len(tasks)))
    counts, times, done, t_start = {"ok": 0, "error": 0}, [], 0, time.time()
    with (out / "degrade_log.jsonl").open("a", encoding="utf-8") as log, \
            mp.get_context("spawn").Pool(workers, initializer=_init, initargs=(max(1, (mp.cpu_count() or 4) // workers),)) as pool:
        for i, batch in enumerate(pool.imap_unordered(_job, tasks), 1):
            for res in batch:
                done += 1
                counts[res["status"]] += 1
                times.append(res.get("total_s", 0.0))
                log.write(json.dumps(res, ensure_ascii=False) + "\n")
                if res["status"] == "error":
                    print(f"  ошибка: {res['src']} k={res['k']}: {res['error']}", flush=True)
            log.flush()
            if i % 20 == 0 or i == len(tasks):
                print(f"[{done}/{total}] {counts}  {done / max(1e-9, time.time() - t_start) * 60:.0f} сканов/мин, "
                      f"в среднем {sum(times) / max(1, len(times)):.2f} с на скан в одном процессе", flush=True)


if __name__ == "__main__":
    main()
