# -*- coding: utf-8 -*-
"""
Пакетная генерация.  python -m sheetgen.cli <каталог или список STEP/IGES> --out <каталог> [--workers 4]

Рабочие процессы живут долго (импорт OCC стоит 1–2 с), у каждой детали таймаут: точный HLR на редких деталях
идёт минутами, а прервать вызов OCC изнутри нельзя. По таймауту процесс убивается, деталь один раз
повторяется с полигональным HLR. Ничего не удаляется; готовые варианты (есть meta.json) пропускаются.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import time
from pathlib import Path

EXTS = (".step", ".stp", ".iges", ".igs")


def _worker(conn) -> None:
    from sheetgen.pipeline import generate
    while True:
        task = conn.recv()
        if task is None:
            return
        conn.send(generate(**task))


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
    files: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            files += sorted(q for q in p.rglob("*") if q.suffix.lower() in EXTS)
        elif p.suffix.lower() == ".txt":
            # В списке могут стоять и файлы, и каталоги: каталог раскрывается так же, как переданный прямо
            # в командной строке. Раньше строка-каталог уходила в загрузчик как есть и падала на расширении.
            for line in p.read_text(encoding="utf-8").splitlines():
                q = Path(line.strip())
                if not line.strip():
                    continue
                if q.is_dir():
                    files += sorted(w for w in q.rglob("*") if w.suffix.lower() in EXTS)
                elif q.suffix.lower() in EXTS:
                    files.append(q)
        elif p.suffix.lower() in EXTS:
            files.append(p)
    return files



STANDARDS = ("GOST", "ASME", "ISO")


def standard_of(variant: int, variants: int) -> str | None:
    """Стандарт для варианта детали. Каждая деталь должна получить листы по всем стандартам, а не 85 % ISO,
    как выходит при свободном броске по долям CAD-систем. Треть вариантов оставлена свободной — там стандарт
    выбирается как раньше, чтобы сохранились реальные пропорции внутри набора."""
    if variants <= 0:
        return None
    fixed = min(variants, len(STANDARDS) * max(1, round(variants * 0.75 / len(STANDARDS))))
    return STANDARDS[variant % len(STANDARDS)] if variant < fixed else None

def main() -> None:
    ap = argparse.ArgumentParser(description="STEP/IGES → листы чертежей с эталонами по стадиям")
    ap.add_argument("inputs", nargs="+", help="каталоги, файлы STEP/IGES или .txt со списком путей")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--variants", type=int, default=1, help="сколько листов разного стиля на деталь")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--profile", default=None, help="зафиксировать профиль стиля (по умолчанию случайный)")
    ap.add_argument("--timeout", type=float, default=120.0, help="секунд на деталь до отката на полигональный HLR")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--pdf", action="store_true")
    ap.add_argument("--defect-rate", type=float, default=0.0, help="доля намеренно пропущенных линейных размеров (дефектный поднабор)")
    a = ap.parse_args()

    files = collect(a.inputs)
    if a.limit:
        files = files[:a.limit]
    tasks = [dict(step_path=str(f), out_root=a.out, variant=v, seed=a.seed, profile=a.profile, pdf=a.pdf,
                  defect_rate=a.defect_rate, standard=None if a.profile else standard_of(v, a.variants))
             for f in files for v in range(a.variants)]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    log = (out / "run_log.jsonl").open("a", encoding="utf-8")
    print(f"файлов {len(files)}, заданий {len(tasks)}, процессов {a.workers}, выход {out}", flush=True)

    ctx = mp.get_context("spawn")
    slots = [_Slot(ctx) for _ in range(max(1, a.workers))]
    queue, counts, t_start = list(reversed(tasks)), {"ok": 0, "skip": 0, "error": 0, "timeout": 0}, time.time()
    done = 0

    def finish(res: dict) -> None:
        nonlocal done
        done += 1
        counts[res.get("status", "error")] = counts.get(res.get("status", "error"), 0) + 1
        log.write(json.dumps({k: res.get(k) for k in ("status", "source", "error", "total_s", "hlr", "profile", "out")}, ensure_ascii=False) + "\n")
        log.flush()
        if done % 20 == 0 or done == len(tasks):
            rate = done / max(1e-9, time.time() - t_start)
            print(f"[{done}/{len(tasks)}] {counts}  {rate * 60:.1f} листов/мин", flush=True)

    while queue or any(s.task for s in slots):
        for s in slots:
            if s.task is None and queue:
                s.task, s.t0 = queue.pop(), time.time()
                s.conn.send(s.task)
            elif s.task is not None:
                res = None
                if s.conn.poll(0.02):
                    try:
                        res = s.conn.recv()
                    except (EOFError, OSError):
                        res = None                           # процесс упал (битый файл, сегфолт OCC): канал закрыт
                if res is not None:
                    finish(res)
                    s.task = None
                elif time.time() - s.t0 > a.timeout or not s.proc.is_alive() or s.conn.closed or s.proc.exitcode is not None:
                    reason = "timeout" if s.proc.is_alive() else "crash"
                    task = s.task
                    s.task = None
                    s.kill()
                    if not task.get("poly"):
                        queue.append({**task, "poly": True})   # второй и последний заход: полигональный HLR
                        counts["timeout"] += 1
                    else:
                        finish({"status": "error", "source": task["step_path"], "error": f"{reason} и с полигональным HLR"})
    for s in slots:
        s.conn.send(None)
    log.close()
    print(f"готово за {time.time() - t_start:.0f} с: {counts}")


if __name__ == "__main__":
    main()
