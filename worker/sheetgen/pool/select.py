# -*- coding: utf-8 -*-
"""
Отбор деталей из пула.  python -m sheetgen.pool.select descriptors.jsonl --out <каталог> [--n 20000]
                        [--exclude test_descriptors.jsonl ...] [--authors slug2author.tsv] [--seed 0]

Порядок: исключение тестовых (sha1, отпечаток, slug, близость) → фильтры с воронкой → дубли → страты по числу
уровней → внутри страты жадный k-центр по нормированному вектору с потолком на автора → разбиение dev/test
по авторам. Результат зависит только от содержимого дескрипторов и --seed: строки сортируются по пути.
Работает только с JSONL: файлы моделей не открывает и не трогает. Запускать через -m (имя модуля совпадает
со стандартным select, прямой запуск файла сломает multiprocessing и subprocess).
"""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter
from pathlib import Path

import numpy as np

NEAR_TOL = 0.01             # близкий дубль: все непрерывные компоненты отличаются не больше чем на 1 %
CLIP = 3.0                  # обрезка z-оценок: иначе k-центр первым делом собирает выбросы
QUANTILES = (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0)


# ---------------------------------------------------------------- чтение

def load_rows(path: str | Path) -> list[dict]:
    """Строки дескрипторов, по одной на путь (последняя побеждает: так работает --retry-errors), по порядку путей."""
    rows: dict[str, dict] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
                rows[r["path"]] = r
            except (ValueError, KeyError, TypeError):
                continue
    return [rows[k] for k in sorted(rows)]


def load_authors(path: str | Path | None) -> dict[str, str]:
    """slug → автор из TSV (slug<TAB>author, строка заголовка допустима) или JSONL ({"slug", "author"})."""
    out: dict[str, str] = {}
    if not path:
        return out
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("{"):
            try:
                r = json.loads(line)
                slug, author = r.get("slug"), r.get("author")
            except ValueError:
                continue
        else:
            cells = line.split("\t")
            if len(cells) < 2 or cells[0].lower() == "slug":
                continue
            slug, author = cells[0].strip(), cells[1].strip()
        if slug and author:
            out[str(slug)] = str(author)
    return out


def owner_of(row: dict, authors: dict[str, str]) -> str:
    """Ключ потолка и разбиения: автор, если известен (таблица, затем поле строки), иначе публикация."""
    author = authors.get(row.get("slug", "")) or row.get("author")
    return f"a:{author}" if author else f"s:{row.get('slug', '')}"


def has_descriptor(r: dict) -> bool:
    return r.get("status") == "ok" and "levels_total" in r and (r.get("size") or 0) > 0


# ---------------------------------------------------------------- близость

def near_key(r: dict) -> tuple:
    """Целочисленная часть: у близких дублей совпадает точно. Не зависит от того, как CAD режет грани на куски."""
    return (*sorted(r["levels"], reverse=True), r["n_cyl_int"], r["n_cyl_ext"], r["n_hole_diams"], bool(r["rotational"]))


def near_vec(r: dict) -> list[float]:
    """Непрерывная часть, безразмерная: объём, габариты, площадь поверхности, доля граней по осям."""
    s = r["size"]
    return [r["volume"] / s ** 3, r["thin"][0], r["thin"][1], r["area"] / s ** 2, r["aligned_share"]]


def near_pairs(rows: list[dict]):
    """Пары индексов близких строк. Внутри корзины с одинаковым near_key строки отсортированы по первой
    компоненте, поэтому сравнивается только окно в 1 %."""
    buckets: dict[tuple, list[int]] = {}
    for i, r in enumerate(rows):
        buckets.setdefault(near_key(r), []).append(i)
    for idx in buckets.values():
        if len(idx) < 2:
            continue
        v = np.array([near_vec(rows[i]) for i in idx], dtype=float)
        order = np.argsort(v[:, 0], kind="stable")
        v, idx = v[order], [idx[i] for i in order]
        hi = np.searchsorted(v[:, 0], v[:, 0] * (1 + NEAR_TOL) + 1e-12, side="right")
        for i in range(len(idx) - 1):
            if hi[i] <= i + 1:
                continue
            c = v[i + 1:hi[i]]
            ok = np.all(np.abs(c - v[i]) <= NEAR_TOL * np.maximum(np.abs(c), np.abs(v[i])) + 1e-9, axis=1)
            for j in np.flatnonzero(ok):
                yield idx[i], idx[i + 1 + int(j)]


# ---------------------------------------------------------------- исключение тестовых

def exclude_rows(rows: list[dict], excl: list[dict], by: set[str]) -> tuple[list[dict], dict]:
    """Убрать всё, что совпало с тестовыми по sha1, отпечатку, slug или близости. Счётчики по каждому признаку
    независимые: одна строка может попасть в несколько."""
    sha = {r["sha1"] for r in excl if r.get("sha1")}
    fps = {r["fingerprint"] for r in excl if r.get("fingerprint")}
    slugs = {r["slug"] for r in excl if r.get("slug")}
    hit = {k: set() for k in ("sha1", "fingerprint", "slug", "near")}
    for i, r in enumerate(rows):
        if r.get("sha1") in sha:
            hit["sha1"].add(i)
        if r.get("fingerprint") in fps:
            hit["fingerprint"].add(i)
        if r.get("slug") in slugs:
            hit["slug"].add(i)
    pool_idx = [i for i, r in enumerate(rows) if has_descriptor(r)]
    ex = [r for r in excl if has_descriptor(r)]
    if ex and pool_idx and "near" in by:
        both = [rows[i] for i in pool_idx] + ex
        n = len(pool_idx)
        for i, j in near_pairs(both):
            if (i < n) != (j < n):                           # пара «пул — тест»
                hit["near"].add(pool_idx[min(i, j)])
    drop = set().union(*(hit[k] for k in by))
    info = {"excluded_files_rows": len(excl), "criteria": sorted(by),
            **{f"by_{k}": len(v) for k, v in hit.items()},
            "by_fingerprint_not_sha1": len(hit["fingerprint"] - hit["sha1"]),
            "by_near_only": len(hit["near"] - hit["sha1"] - hit["fingerprint"]),
            "by_slug_only": len(hit["slug"] - hit["sha1"] - hit["fingerprint"] - hit["near"]),
            "dropped": len(drop),
            "test_sha1_not_in_pool": len(sha - {r.get("sha1") for r in rows})}
    return [r for i, r in enumerate(rows) if i not in drop], info


# ---------------------------------------------------------------- фильтры

def apply_filters(rows: list[dict], a) -> tuple[list[dict], list[dict]]:
    steps = [
        ("файл прочитан (status ok)", lambda r: r.get("status") == "ok"),
        ("ровно одно тело", lambda r: r.get("n_solids") == 1),
        (f"граней {a.faces[0]:g}…{a.faces[1]:g}", lambda r: a.faces[0] <= r.get("faces", {}).get("n_faces", -1) <= a.faces[1]),
        ("не вырождена (объём > 0)", lambda r: has_descriptor(r) and r.get("volume", 0) > 0),
        (f"габарит {a.size[0]:g}…{a.size[1]:g} мм", lambda r: a.size[0] <= r["size"] <= a.size[1]),
        (f"доля сплайнов ≤ {a.max_spline:g}", lambda r: r["spline_share"] <= a.max_spline),
        (f"уровней {a.levels[0]:g}…{a.levels[1]:g}", lambda r: a.levels[0] <= r["levels_total"] <= a.levels[1]),
    ]
    funnel = []
    for name, keep in steps:
        kept = [r for r in rows if keep(r)]
        funnel.append({"step": name, "left": len(kept), "dropped": len(rows) - len(kept)})
        rows = kept
    return rows, funnel


# ---------------------------------------------------------------- дубли

class _Union:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, i: int) -> int:
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def join(self, i: int, j: int) -> bool:
        i, j = self.find(i), self.find(j)
        if i == j:
            return False
        self.p[max(i, j)] = min(i, j)
        return True


def dedup(rows: list[dict]) -> tuple[list[dict], list[dict], dict]:
    """Три прохода: одинаковый файл (sha1), одинаковый отпечаток, близкие. От группы остаётся один представитель
    (STEP раньше IGES, дальше по пути), ему пишутся dup_group и dup_size. Возвращает представителей, группы, счётчики."""
    n = len(rows)
    uf = _Union(n)
    kinds: dict[frozenset, str] = {}
    removed = {}
    for kind, field in (("sha1", "sha1"), ("fingerprint", "fingerprint")):
        first: dict[str, int] = {}
        cnt = 0
        for i, r in enumerate(rows):
            j = first.setdefault(r[field], i)
            if j != i and uf.join(i, j):
                kinds[frozenset((i, j))] = kind
                cnt += 1
        removed[kind] = cnt
    cnt = 0
    for i, j in near_pairs(rows):
        if uf.join(i, j):
            kinds[frozenset((i, j))] = "near"
            cnt += 1
    removed["near"] = cnt

    members: dict[int, list[int]] = {}
    for i in range(n):
        members.setdefault(uf.find(i), []).append(i)
    why: dict[int, set] = {}
    for pair, kind in kinds.items():
        why.setdefault(uf.find(next(iter(pair))), set()).add(kind)
    reps, groups = [], []
    for root, idx in members.items():
        rep = min(idx, key=lambda i: (Path(rows[i]["path"]).suffix.lower() in (".iges", ".igs"), rows[i]["path"]))
        row = rows[rep]
        if len(idx) > 1:
            gid = f"g{len(groups) + 1:05d}"
            row = {**row, "dup_group": gid, "dup_size": len(idx)}
            groups.append({"group": gid, "kinds": sorted(why[root]), "rep": rows[rep]["path"],
                           "members": [rows[i]["path"] for i in idx]})
        reps.append(row)
    reps.sort(key=lambda r: r["path"])
    info = {"groups": len(groups), "removed": n - len(reps), "removed_by": removed,
            "largest_group": max((len(g["members"]) for g in groups), default=0)}
    return reps, groups, info


# ---------------------------------------------------------------- вектор разнообразия

def _features(r: dict) -> list[float]:
    f, lv, tot = r["faces"], r["levels"], max(1, r["levels_total"])
    nf = max(1, f["n_faces"])
    return [
        math.log10(r["size"]), r["thin"][0], r["thin"][1], r["fill"],
        math.log1p(nf), f["plane"] / nf, f["cylinder"] / nf, (f["cone"] + f["torus"] + f["sphere"]) / nf,
        r["spline_share"], math.log1p(tot), max(lv) / tot, min(lv) / tot, r["aligned_share"],
        math.log1p(r["n_cyl_int"]), math.log1p(r["n_cyl_ext"]), math.log1p(r["n_hole_diams"]),
        math.log1p(r.get("n_cyl_oblique", 0)), float(r["rotational"]),
    ]


def feature_matrix(rows: list[dict]) -> np.ndarray:
    """z-оценки по всему пулу (общие для всех страт), обрезанные до ±CLIP."""
    x = np.array([_features(r) for r in rows], dtype=float).reshape(len(rows), -1)
    if not len(rows):
        return x
    std = x.std(axis=0)
    std[std < 1e-12] = 1.0
    return np.clip((x - x.mean(axis=0)) / std, -CLIP, CLIP)


# ---------------------------------------------------------------- страты и k-центр

def strata_edges(levels: np.ndarray, given: list[float] | None) -> list[float]:
    """Три границы четырёх страт: заданные либо квартили пула. Страта k: edges[k-1] < уровни ≤ edges[k]."""
    if given:
        return sorted(given)
    e = [float(np.quantile(levels, q, method="nearest")) for q in (0.25, 0.5, 0.75)] if len(levels) else [0.0, 1.0, 2.0]
    for i in (1, 2):
        e[i] = max(e[i], e[i - 1] + 1)                     # уровни целые: границы не должны слипаться
    return e


def allocate(n: int, weights: list[float]) -> list[int]:
    """n штук пропорционально весам, метод наибольших остатков."""
    total = sum(weights)
    if n <= 0 or total <= 0:
        return [0] * len(weights)
    raw = [n * w / total for w in weights]
    out = [int(x) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: (-(raw[i] - out[i]), i))[:n - sum(out)]:
        out[i] += 1
    return out


class KCenter:
    """Жадный k-центр (самая дальняя точка) с потолком на владельца. Состояние сохраняется между вызовами pick,
    поэтому добор в страту продолжает тот же проход. counts общий для всех страт."""

    def __init__(self, x: np.ndarray, owners: np.ndarray, counts: np.ndarray, cap: int, rng: np.random.Generator):
        self.x, self.owners, self.counts, self.cap, self.rng = x, owners, counts, cap, rng
        self.dist = np.full(len(x), np.inf)
        self.taken = np.zeros(len(x), dtype=bool)
        self.order: list[int] = []

    def _free(self) -> np.ndarray:
        free = ~self.taken
        if self.cap > 0:
            free &= self.counts[self.owners] < self.cap
        return free

    def pick(self, k: int) -> int:
        got = 0
        free = self._free() if k > 0 else None
        while got < k:
            cand = np.flatnonzero(free)
            if not len(cand):
                break
            i = int(self.rng.choice(cand)) if not self.order else int(cand[np.argmax(self.dist[cand])])
            self.order.append(i)
            self.taken[i] = True
            free[i] = False
            self.counts[self.owners[i]] += 1
            if self.cap > 0 and self.counts[self.owners[i]] >= self.cap:
                free[self.owners == self.owners[i]] = False
            self.dist = np.minimum(self.dist, np.linalg.norm(self.x - self.x[i], axis=1))
            got += 1
        return got

    def open(self) -> bool:
        return bool(self._free().any())


def select(rows: list[dict], owners: list[str], n: int, quota: list[float], edges: list[float], cap: int,
           seed: int) -> tuple[list[dict], dict]:
    """Выбор n строк. Сначала страты, где кандидатов на место меньше всего; недобор страты (мало деталей или
    упёрлись в потолок автора) раздаётся остальным пропорционально квоте."""
    x = feature_matrix(rows)
    levels = np.array([r["levels_total"] for r in rows], dtype=float)
    stratum = np.searchsorted(np.array(edges), levels, side="left")
    names = sorted(set(owners))
    code = {o: i for i, o in enumerate(names)}
    own = np.array([code[o] for o in owners], dtype=int)
    counts = np.zeros(len(names), dtype=int)
    rng = np.random.default_rng(seed)
    k = len(quota)
    idx = [np.flatnonzero(stratum == s) for s in range(k)]
    kc = [KCenter(x[i], own[i], counts, cap, rng) for i in idx]
    target = allocate(min(n, len(rows)), quota)
    for s in sorted(range(k), key=lambda s: (len(idx[s]) / max(1, target[s]), s)):
        kc[s].pick(target[s])
    while True:
        deficit = min(n, len(rows)) - sum(len(c.order) for c in kc)
        opened = [s for s in range(k) if kc[s].open()]
        if deficit <= 0 or not opened:
            break
        extra = allocate(deficit, [quota[s] if quota[s] > 0 else 1e-9 for s in opened])
        if sum(kc[s].pick(e) for s, e in zip(opened, extra)) == 0:
            break

    out = []
    for s in range(k):
        for rank, j in enumerate(kc[s].order):
            i = int(idx[s][j])
            out.append({**rows[i], "stratum": s, "rank": rank, "owner": owners[i]})
    bounds = [None, *edges, None]
    info = {"edges": edges, "quota": quota, "cap": cap, "owners_at_cap": int((counts >= cap).sum()) if cap > 0 else 0,
            "strata": [{"stratum": s, "levels": [bounds[s], bounds[s + 1]], "pool": int(len(idx[s])),
                        "target": target[s], "selected": len(kc[s].order)} for s in range(k)],
            "selected": len(out), "requested": n}
    return out, info


# ---------------------------------------------------------------- разбиение

def split_by_owner(sel: list[dict], test_share: float, seed: int, k: int, tries: int = 16) -> dict:
    """dev/test без общих владельцев (а значит, и без общих публикаций). Владельцы идут в случайном порядке,
    владелец уходит в test, если это приближает состав test по стратам к test_share от каждой страты и не
    перебирает общий размер. Из tries случайных порядков берётся самый ровный."""
    groups: dict[str, np.ndarray] = {}
    for r in sel:
        groups.setdefault(r["owner"], np.zeros(k))[r["stratum"]] += 1
    total = sum(groups.values()) if groups else np.zeros(k)
    goal = total * test_share
    limit = goal.sum() * 1.02 + 0.5
    rng = np.random.default_rng(seed)
    best, test = None, set()
    for _ in range(max(1, tries)):
        names = sorted(groups)
        rng.shuffle(names)
        picked, have = set(), np.zeros(k)
        for o in names:
            g = groups[o]
            if have.sum() + g.sum() <= limit and np.sum((have + g - goal) ** 2) < np.sum((have - goal) ** 2):
                picked.add(o)
                have = have + g
        err = float(np.sum((have - goal) ** 2))
        if best is None or err < best:
            best, test = err, picked
    part = {"dev": [r for r in sel if r["owner"] not in test], "test": [r for r in sel if r["owner"] in test]}
    return {
        "by": "author" if all(o.startswith("a:") for o in groups) else
              "slug" if all(o.startswith("s:") for o in groups) else "author, при неизвестном авторе slug",
        "test_share_target": test_share, "seed": seed,
        "counts": {p: len(v) for p, v in part.items()},
        "strata": {p: [sum(1 for r in v if r["stratum"] == s) for s in range(k)] for p, v in part.items()},
        "owners": {p: sorted({r["owner"] for r in v}) for p, v in part.items()},
        "slugs_in_both": len({r["slug"] for r in part["dev"]} & {r["slug"] for r in part["test"]}),
        "dev": [r["path"] for r in part["dev"]], "test": [r["path"] for r in part["test"]],
    }


# ---------------------------------------------------------------- отчёт

def _quant(values) -> list[float]:
    v = np.array(list(values), dtype=float)
    return [round(float(q), 3) for q in np.quantile(v, QUANTILES)] if len(v) else []


def distributions(rows: list[dict]) -> dict:
    n = max(1, len(rows))
    return {"n": len(rows),
            "faces": _quant(r["faces"]["n_faces"] for r in rows),
            "levels_total": _quant(r["levels_total"] for r in rows),
            "size_mm": _quant(r["size"] for r in rows),
            "spline_share": _quant(r["spline_share"] for r in rows),
            "aligned_share": _quant(r["aligned_share"] for r in rows),
            "rotational_share": round(sum(bool(r["rotational"]) for r in rows) / n, 4),
            "with_holes_share": round(sum(r["n_cyl_int"] > 0 for r in rows) / n, 4),
            "units": dict(Counter(r.get("units", "other") for r in rows).most_common())}


def describe_stats(rows: list[dict]) -> dict:
    """Как прошло описание: статусы, виды ошибок, время на файл."""
    t = [r["total_s"] for r in rows if isinstance(r.get("total_s"), (int, float))]
    errs = Counter((r.get("error") or "").split(":")[0][:60] for r in rows if r.get("status") != "ok")
    return {"rows": len(rows), "status": dict(Counter(r.get("status", "error") for r in rows).most_common()),
            "errors": dict(errs.most_common(10)),
            "n_solids": {str(k): v for k, v in Counter(r.get("n_solids") for r in rows if r.get("status") == "ok").most_common(6)},
            "total_s": {"mean": round(float(np.mean(t)), 3), "quantiles": _quant(t), "sum": round(float(np.sum(t)), 1)} if t else {}}


def _table(head: list[str], body: list[list]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    return out + ["| " + " | ".join(str(c) for c in row) + " |" for row in body] + [""]


def _span(lo, hi) -> str:
    return " и ".join(x for x in ("" if lo is None else f"> {lo:g}", "" if hi is None else f"≤ {hi:g}") if x)


def report_md(rep: dict) -> str:
    q = "мин / 10 % / 25 % / медиана / 75 % / 90 % / макс"
    ex, dd, st, sp = rep["exclusion"], rep["dedup"], rep["selection"], rep["split"]
    md = ["# Отбор пула деталей", "",
          f"Дескрипторы: `{rep['inputs']['descriptors']}`, строк {rep['describe']['rows']}. "
          f"Запрошено {st['requested']}, выбрано **{st['selected']}**. seed {rep['args']['seed']}.", "",
          "## Описание файлов", "",
          f"Статусы: {rep['describe']['status']}. Тел в файле (у прочитанных): {rep['describe']['n_solids']}.", ""]
    if rep["describe"]["errors"]:
        md += ["Сбои по видам: " + ", ".join(f"{k or 'без текста'} — {v}" for k, v in rep["describe"]["errors"].items()), ""]
    if rep["describe"]["total_s"]:
        t = rep["describe"]["total_s"]
        md += [f"Время на файл, с: среднее {t['mean']}, {q}: {' / '.join(str(x) for x in t['quantiles'])}; всего {t['sum']} с процессорного времени.", ""]
    md += ["## Исключение тестовых", ""]
    if ex["excluded_files_rows"]:
        md += _table(["признак", "строк пула"], [
            ["тот же файл (sha1)", ex["by_sha1"]], ["тот же отпечаток", ex["by_fingerprint"]],
            ["отпечаток совпал, sha1 нет", ex["by_fingerprint_not_sha1"]],
            ["близкий дубль (1 %)", ex["by_near"]], ["только близость (ни sha1, ни отпечаток)", ex["by_near_only"]],
            ["та же публикация (slug)", ex["by_slug"]], ["только slug", ex["by_slug_only"]],
            ["**убрано всего**", ex["dropped"]]])
        md += [f"Строк в списках исключения: {ex['excluded_files_rows']}, действуют признаки: {', '.join(ex['criteria'])}. "
               f"Тестовых sha1, которых в пуле нет: {ex['test_sha1_not_in_pool']}.", ""]
    else:
        md += ["Списки исключения не заданы.", ""]
    md += ["## Воронка", ""] + _table(["шаг", "осталось", "отброшено"],
                                      [["после исключения тестовых", rep["after_exclusion"], ex["dropped"]]] +
                                      [[f["step"], f["left"], f["dropped"]] for f in rep["funnel"]] +
                                      [["дубли", rep["after_dedup"], dd["removed"]]])
    md += ["## Дубли", "",
           f"Групп {dd['groups']}, убрано строк {dd['removed']}: одинаковый файл {dd['removed_by']['sha1']}, "
           f"одинаковый отпечаток {dd['removed_by']['fingerprint']}, близкие {dd['removed_by']['near']}. "
           f"Самая большая группа: {dd['largest_group']}. Состав групп — `dedup_groups.jsonl`.", "",
           "## Страты по числу уровней", ""]
    md += _table(["страта", "уровней", "в пуле", "цель", "выбрано"],
                 [[s["stratum"], _span(*s["levels"]), s["pool"], s["target"], s["selected"]] for s in st["strata"]])
    md += [f"Квота {st['quota']}, потолок на владельца {st['cap']}, владельцев на потолке: {st['owners_at_cap']}. "
           "«Выбрано» больше «цели» там, куда ушёл недобор других страт.", "",
           "## Распределения: пул после фильтров и дублей → выбранное", "", f"Квантили: {q}.", ""]
    a, b = rep["distributions"]["pool"], rep["distributions"]["selected"]
    names = {"faces": "граней", "levels_total": "уровней", "size_mm": "габарит, мм", "spline_share": "доля сплайнов",
             "aligned_share": "доля плоских граней по осям"}
    md += _table(["величина", "пул", "выбрано"],
                 [[names[k], " / ".join(f"{x:g}" for x in a[k]), " / ".join(f"{x:g}" for x in b[k])] for k in names] +
                 [["доля тел вращения", a["rotational_share"], b["rotational_share"]],
                  ["доля деталей с отверстиями", a["with_holes_share"], b["with_holes_share"]],
                  ["единицы файла", *(", ".join(f"{k} {v}" for k, v in d["units"].items()) for d in (a, b))]])
    md += ["## Владельцы и публикации", "",
           f"Владельцев в выбранном: {rep['owners']['n_owners']}, публикаций: {rep['owners']['n_slugs']}, "
           f"автор известен у {rep['owners']['author_known']} из {st['selected']} деталей.", ""]
    md += _table(["публикация", "деталей"], [[k, v] for k, v in rep["owners"]["top_slugs"]])
    md += _table(["владелец", "деталей"], [[k, v] for k, v in rep["owners"]["top_owners"]])
    md += ["## Разбиение dev / test", "",
           f"По признаку: {sp['by']}. dev {sp['counts']['dev']}, test {sp['counts']['test']} "
           f"(цель {sp['test_share_target']:.0%}, вышло {sp['counts']['test'] / max(1, st['selected']):.1%}); "
           f"владельцев {len(sp['owners']['dev'])} / {len(sp['owners']['test'])}; публикаций в обеих частях: {sp['slugs_in_both']}.", ""]
    md += _table(["страта", "dev", "test", "доля test"],
                 [[s, sp["strata"]["dev"][s], sp["strata"]["test"][s],
                   f"{sp['strata']['test'][s] / max(1, sp['strata']['dev'][s] + sp['strata']['test'][s]):.1%}"]
                  for s in range(len(st["strata"]))])
    return "\n".join(md)


# ---------------------------------------------------------------- запуск

def _pair(text: str) -> tuple[float, float]:
    lo, hi = (float(x) for x in text.split(","))
    return lo, hi


def main() -> None:
    ap = argparse.ArgumentParser(description="дескрипторы → разнообразная выборка деталей с отчётом")
    ap.add_argument("descriptors", help="JSONL от sheetgen.pool.describe")
    ap.add_argument("--out", required=True, help="каталог результатов")
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--exclude", nargs="*", default=[], help="дескрипторы тестовых наборов: их детали в выборку не попадут")
    ap.add_argument("--exclude-by", default="sha1,fingerprint,slug,near", help="по каким признакам исключать")
    ap.add_argument("--authors", default=None, help="TSV slug<TAB>author или JSONL {slug, author}")
    ap.add_argument("--max-per-author", type=int, default=30, help="потолок на автора (без автора — на публикацию), 0 = нет")
    ap.add_argument("--quota", default="0.2,0.4,0.3,0.1", help="доли страт от простых к сложным")
    ap.add_argument("--edges", default=None, help="границы страт по числу уровней, напр. 10,16,24; по умолчанию квартили пула")
    ap.add_argument("--test-share", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--size", type=_pair, default=(5.0, 2000.0), help="габарит, мм: мин,макс")
    ap.add_argument("--faces", type=_pair, default=(6, 1500), help="число граней: мин,макс")
    ap.add_argument("--levels", type=_pair, default=(6, 120), help="число уровней: мин,макс")
    ap.add_argument("--max-spline", type=float, default=0.3)
    ap.add_argument("--force", action="store_true", help="переписать результаты прошлого отбора в том же каталоге")
    a = ap.parse_args()

    out = Path(a.out)
    if (out / "selected.txt").exists() and not a.force:
        raise SystemExit(f"в {out} уже лежит отбор: укажите другой каталог или --force")
    quota = [float(x) for x in a.quota.split(",")]
    edges = [float(x) for x in a.edges.split(",")] if a.edges else None
    if edges and len(edges) != len(quota) - 1:
        raise SystemExit("границ страт должно быть на одну меньше, чем долей в квоте")
    if len(quota) != 4 and not edges:
        raise SystemExit("без --edges страт ровно четыре (квартили)")
    t0 = time.time()

    rows = load_rows(a.descriptors)
    authors = load_authors(a.authors)
    excl = [r for f in a.exclude for r in load_rows(f)]
    by = {s.strip() for s in a.exclude_by.split(",") if s.strip()} & {"sha1", "fingerprint", "slug", "near"}
    left, ex_info = exclude_rows(rows, excl, by)
    ex_info["files"] = list(a.exclude)
    kept, funnel = apply_filters(left, a)
    pool, groups, dd_info = dedup(kept)
    owners = [owner_of(r, authors) for r in pool]
    edges = strata_edges(np.array([r["levels_total"] for r in pool], dtype=float), edges)
    sel, sel_info = select(pool, owners, a.n, quota, edges, a.max_per_author, a.seed)
    split = split_by_owner(sel, a.test_share, a.seed, len(quota))
    side = {p: "test" for p in split["test"]}
    for r in sel:
        r["split"] = side.get(r["path"], "dev")

    slugs, own = Counter(r["slug"] for r in sel), Counter(r["owner"] for r in sel)
    rep = {
        "inputs": {"descriptors": str(a.descriptors), "exclude": list(a.exclude), "authors": a.authors},
        "args": {k: v for k, v in vars(a).items() if k not in ("descriptors", "exclude", "authors")},
        "describe": describe_stats(rows), "exclusion": ex_info, "after_exclusion": len(left), "funnel": funnel,
        "dedup": dd_info, "after_dedup": len(pool), "selection": sel_info,
        "distributions": {"pool": distributions(pool), "selected": distributions(sel)},
        "owners": {"n_owners": len(own), "n_slugs": len(slugs),
                   "author_known": sum(r["owner"].startswith("a:") for r in sel),
                   "top_slugs": slugs.most_common(15), "top_owners": own.most_common(15)},
        "split": {k: v for k, v in split.items() if k not in ("dev", "test")},
        "seconds": round(time.time() - t0, 2),
    }

    out.mkdir(parents=True, exist_ok=True)
    (out / "selected.txt").write_text("".join(r["path"] + "\n" for r in sel), encoding="utf-8")
    with (out / "selected.jsonl").open("w", encoding="utf-8") as f:
        for r in sel:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (out / "dedup_groups.jsonl").open("w", encoding="utf-8") as f:
        for g in groups:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")
    (out / "split.json").write_text(json.dumps(split, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "selection_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "selection_report.md").write_text(report_md(rep), encoding="utf-8")
    print(f"строк {len(rows)} → после исключения {len(left)} → после фильтров {len(kept)} → без дублей {len(pool)} "
          f"→ выбрано {len(sel)} (dev {split['counts']['dev']}, test {split['counts']['test']}); "
          f"отчёт {out / 'selection_report.md'}")


if __name__ == "__main__":
    main()
