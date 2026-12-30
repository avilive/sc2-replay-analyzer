"""Сопоставление двух билдов: n-е здание с n-м таким же, а не строка со строкой."""
from collections import defaultdict
from dataclasses import dataclass

from . import gamedata as gd
from .state import canonical, snapshot


@dataclass
class Row:
    name: str
    number: int                 # какой по счёту такой объект
    a: object = None            # BuildItem первого билда или None
    b: object = None
    repeated: bool = False      # не первый юнит своего типа
    worker: bool = False

    @property
    def start(self):
        return min(i.start for i in (self.a, self.b) if i)

    @property
    def comparable(self):
        """Разница имеет смысл, только если начало известно у обоих."""
        return bool(self.a and self.b) and not (self.a.approx or self.b.approx)

    @property
    def seconds_delta(self):
        """В целых секундах часов игры, чтобы разница сходилась с показанным временем."""
        if not self.comparable:
            return None
        return int(self.b.start / gd.LOOPS_PER_SECOND) - int(self.a.start / gd.LOOPS_PER_SECOND)

    @property
    def supply_delta(self):
        return int(self.b.supply) - int(self.a.supply) if self.comparable else None


def _is_unit(item):
    return item.kind == "unit" or item.name in gd.COCOONS.values()


def _numbered(build, cross_race):
    """(имя, номер) -> действие. Отменённые действия в нумерации не участвуют:
    иначе отменённый командный центр сдвинул бы все следующие."""
    counts, numbered, lost, seen_eggs = defaultdict(int), {}, [], set()
    for it in sorted(build.raw_items, key=lambda i: i.start):
        if it.kind == "other":
            continue
        name = canonical(it.name) if it.kind in ("unit", "worker") else it.name
        if cross_race:
            name = gd.SHARED_ROLES.get(name, name)
        if it.status == "lost":
            lost.append((name, it))
            continue
        if it.name == "Zergling":        # пара из одного яйца - одно действие
            egg = (it.start, it.producer)
            if egg in seen_eggs:
                continue
            seen_eggs.add(egg)
        counts[name] += 1
        numbered[name, counts[name]] = it
    return numbered, lost


def compare(a, b):
    cross_race = a.race != b.race
    left, left_lost = _numbered(a, cross_race)
    right, right_lost = _numbered(b, cross_race)
    rows = []
    for key in left.keys() | right.keys():
        x, y = left.get(key), right.get(key)
        item = x or y
        always = key[0] in gd.SUPPORT or key[0] in gd.SHARED_ROLES.values()
        rows.append(Row(key[0], key[1], x, y,
                        repeated=_is_unit(item) and key[1] > 1 and not always,
                        worker=item.kind == "worker"))
    rows += [Row(n, 0, a=it, repeated=_is_unit(it)) for n, it in left_lost]
    rows += [Row(n, 0, b=it, repeated=_is_unit(it)) for n, it in right_lost]
    rows.sort(key=lambda r: (r.start, r.name, r.number))
    return rows


def milestones(a, b, until, step):
    """Рабочие, лимит, лимит армии и базы обоих через равные промежутки."""
    result = []
    for n in range(1, int(until / step + 1e-6) + 1):
        frame = n * step
        x, y = snapshot(a, frame), snapshot(b, frame)
        result.append((frame, [
            (int(s.supply), s.workers, s.army_supply,
             sum(s.buildings.get("Базы", {}).values())) for s in (x, y)]))
    return result
