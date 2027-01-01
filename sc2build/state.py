"""Состояние игрока на заданный момент: рабочие, армия, здания, улучшения."""
import re
from collections import Counter
from dataclasses import dataclass, field

from . import gamedata as gd

_MODE_SUFFIX = re.compile(
    r"(Flying|Lowered|Burrowed|Uprooted|Sieged|SiegeMode|Phasing|Phased|Rich|AP|AG|MP)$")


def canonical(name):
    """Одно имя для всех режимов: осадный танк, закопанный юнит, взлетевшее здание."""
    if name in gd.SAME_UNIT:
        return gd.SAME_UNIT[name]
    while True:
        short = _MODE_SUFFIX.sub("", name)
        if short == name or not short:
            return gd.SAME_UNIT.get(name, name)
        name = short


@dataclass
class State:
    frame: int
    supply: float = 0
    supply_cap: int = 0
    workers: int = 0
    workers_wip: int = 0
    mules: int = 0
    larvae: int = 0
    army: Counter = field(default_factory=Counter)
    army_supply: float = 0
    army_wip: Counter = field(default_factory=Counter)
    support: Counter = field(default_factory=Counter)       # оверлорды и оверсиры
    support_wip: Counter = field(default_factory=Counter)
    buildings: dict = field(default_factory=dict)           # раздел -> Counter
    buildings_wip: list = field(default_factory=list)       # (имя, цикл готовности | None)
    upgrades: list = field(default_factory=list)            # (имя, цикл завершения)
    upgrades_wip: list = field(default_factory=list)        # (имя, начало, завершение | None)


def snapshot(build, frame):
    s = State(frame, supply=build.supply_at(frame))
    for life in build.lives:
        if life.start > frame or (life.died is not None and life.died <= frame):
            # рабочий зерга, уже ставший зданием, снимается ниже по зданию
            continue
        raw, supply = life.type_at(frame)
        name = canonical(raw)
        ready = life.done is not None and life.done <= frame

        if life.role == "mule":
            s.mules += 1
        elif life.role == "building":
            if life.drone_until is not None and frame < life.drone_until:
                s.workers -= 1
            if ready:
                s.buildings.setdefault(gd.building_group(name), Counter())[name] += 1
                s.supply_cap += gd.SUPPLY_PROVIDED.get(name, 0)
                if name in gd.BASES:
                    s.supply_cap += build.base_supply_change
                if life.extra_supplies is not None and life.extra_supplies <= frame:
                    s.supply_cap += gd.EXTRA_SUPPLIES
            else:
                s.buildings_wip.append((name, life.done))
        elif name == "Larva":
            s.larvae += 1
        elif name == "Egg":
            pass                      # содержимое яйца учтено по рождённому юниту
        elif name in gd.WORKERS:
            if ready:
                s.workers += 1
            else:
                s.workers_wip += 1
        else:
            target = gd.COCOONS.get(raw)
            support = name in gd.SUPPORT or target in gd.SUPPORT
            if support and ready:
                s.supply_cap += gd.SUPPLY_PROVIDED["Overlord"]
            if target:
                (s.support_wip if support else s.army_wip)[canonical(target)] += 1
            elif support:
                (s.support if ready else s.support_wip)[name] += 1
            elif ready:
                s.army[name] += 1
                s.army_supply += supply
            else:
                s.army_wip[name] += 1
    s.supply_cap = min(s.supply_cap, gd.SUPPLY_LIMIT)

    for it in build.items:
        started = it.start <= frame
        finished = it.done is not None and it.done <= frame
        if it.kind == "upgrade" and finished:
            s.upgrades.append((it.name, it.done))
        elif it.kind == "upgrade" and started and not it.approx:
            s.upgrades_wip.append((it.name, it.start, it.done))
        elif (it.kind == "morph" and it.name in gd.BUILDING_MORPH_LOOPS
              and started and not finished):
            s.buildings_wip.append((it.name, it.done))
    s.upgrades.sort(key=lambda u: u[1])
    s.buildings_wip.sort(key=lambda b: (b[1] is None, b[1] or 0))
    return s
