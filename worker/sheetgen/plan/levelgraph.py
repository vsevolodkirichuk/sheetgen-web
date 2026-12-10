# -*- coding: utf-8 -*-
"""
Граф уровней: проверяемый критерий полноты простановки вместо доли выраженных координат.

По каждой оси детали строится граф G = (V, E). Вершины — координатные уровни (`_Ctx.levels[axis]`), рёбра двух
видов:
  * E_dim — на листе нарисован линейный размер между парой уровней (`Dim.levels`);
  * E_der — связь выводится из геометрии и размера не требует (`_Ctx.dep_src`): образующая = центр ± ⌀/2,
    точка касания = грань ± R, вершина фаски = грань ± c, отверстие на окружности центров = центр ± D/2·cos.

Тогда по каждой оси:
  * ПОЛНО      ⟺ E_dim ∪ E_der — остовное дерево: граф связен и рёбер ровно |V| − 1;
  * НЕ ХВАТАЕТ ⟺ компонент связности больше одной; недостающих размеров ровно (компонент − 1);
  * ЛИШНЕЕ     ⟺ есть цикл: уровень определён дважды. Замкнутая размерная цепь запрещена и ЕСКД, и ASME Y14.5,
    поэтому цикл — не придирка, а нарушение стандарта. Размер, помеченный справочным (`(85*)`), замыкает цепь
    законно и в счёт циклов не идёт.

Союз-поиск (union-find), O(|E| α(|E|)). Компоненты считаются по объединению E_dim ∪ E_der, а циклы — отдельно по
каждому виду рёбер: цикл внутри E_der означает не ошибку листа, а избыточность вывода, и в отчёт идёт отдельно.

Уровни, снятые фильтрами планировщика («мелкий», «перегруженная ось», `_Ctx.dropped`), учитываются, но выносятся в
отдельный счётчик `minor`: они не нарисованы сознательно. Строгая оценка `missing` считает их наравне с прочими —
именно она отвечает на вопрос «можно ли по листу изготовить деталь».
"""
from __future__ import annotations

AXIS = "XYZ"


class _DSU:
    def __init__(self):
        self.p: dict = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b) -> bool:
        """True — ребро соединило две компоненты; False — оба конца уже связаны, то есть ребро замкнуло цикл."""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.p[ra] = rb
        return True


def analyse(cx, plan) -> dict:
    """Сводка по графу уровней всех трёх осей. Вызывается в конце plan_dimensions, кладётся в plan.stats['graph']."""
    out = {"axes": {}, "missing": 0, "missing_major": 0, "cycles": 0, "levels": 0, "minor": 0}
    dims_by_axis: dict[int, list] = {0: [], 1: [], 2: []}
    for d in plan.dims:
        if d.levels is None:
            continue
        (a1, _), (a2, _) = d.levels
        if a1 == a2:
            dims_by_axis[a1].append(d)
    for axis in range(3):
        nodes = {(axis, k) for k in cx.levels[axis]}
        if not nodes:
            continue
        dsu = _DSU()
        for n in nodes:
            dsu.find(n)
        cyc_dim = cyc_der = 0
        for d in dims_by_axis[axis]:
            a, b = d.levels
            if a in nodes and b in nodes and not dsu.union(a, b) and not d.reference:
                cyc_dim += 1                                     # справочный размер замыкает цепь законно
        for k, srcs in cx.dep_src.items():
            if k[0] != axis or k not in nodes:
                continue
            for s in srcs:
                if s in nodes and not dsu.union(k, s):
                    cyc_der += 1
        comps = len({dsu.find(n) for n in nodes})
        minor = sum(1 for n in nodes if n in cx.dropped)
        # компонента, целиком состоящая из снятых фильтром уровней, — сознательный пропуск, а не забытый размер
        by_root: dict = {}
        for n in nodes:
            by_root.setdefault(dsu.find(n), []).append(n)
        comps_major = sum(1 for g in by_root.values() if any(n not in cx.dropped for n in g))
        out["axes"][AXIS[axis]] = {
            "levels": len(nodes), "minor": minor, "components": comps, "missing": max(0, comps - 1),
            "missing_major": max(0, comps_major - 1), "cycles_dim": cyc_dim, "cycles_der": cyc_der,
            "complete": comps == 1 and cyc_dim == 0}
        out["levels"] += len(nodes)
        out["minor"] += minor
        out["missing"] += max(0, comps - 1)
        out["missing_major"] += max(0, comps_major - 1)
        out["cycles"] += cyc_dim
    out["complete"] = out["missing"] == 0 and out["cycles"] == 0
    out["complete_major"] = out["missing_major"] == 0 and out["cycles"] == 0
    return out
