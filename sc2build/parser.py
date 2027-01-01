"""Извлечение билд-ордера из реплея: время начала, действие, лимит."""
from collections import defaultdict
from dataclasses import dataclass, field, replace

import sc2reader
from sc2reader.events import tracker as _tracker

from . import gamedata as gd


def _keep_creator_fields():
    """sc2reader отбрасывает поля 7-9 события рождения: кто и какой способностью
    произвёл юнита. Без них не узнать здание, поэтому сохраняем их сами."""
    original = _tracker.UnitBornEvent.__init__
    if getattr(original, "_keeps_creator", False):
        return

    def init(self, frames, data, build):
        original(self, frames, data, build)
        index, recycle, ability = data.get(7), data.get(8), data.get(9)
        self.creator_id = None if index is None else index << 18 | recycle
        self.creator_ability = (ability or b"").decode("utf8")

    init._keeps_creator = True
    _tracker.UnitBornEvent.__init__ = init


_keep_creator_fields()


@dataclass
class BuildItem:
    start: int                 # цикл начала
    name: str
    kind: str                  # worker | unit | building | morph | upgrade | other
    done: int | None = None    # цикл завершения
    count: int = 1
    supply: float = 0          # занятый лимит сразу после начала, как в клиенте игры
    status: str = "done"       # done | lost (отменено/уничтожено) | unfinished
    approx: bool = False       # начало неизвестно, показано завершение
    producer: int | None = None


@dataclass
class Life:
    """История одного юнита или здания от начала производства до смерти."""
    start: int
    role: str                       # unit | building | mule
    types: list                     # (цикл, имя, лимит)
    done: int | None = None         # None - ещё не достроен
    died: int | None = None
    extra_supplies: int | None = None   # с какого цикла склад даёт дополнительный лимит
    drone_until: int | None = None  # до этого цикла здание удерживает рабочего зерга

    def type_at(self, frame):
        current = self.types[0]
        for t in self.types:
            if t[0] > frame:
                break
            current = t
        return current[1], current[2]


@dataclass
class PlayerBuild:
    pid: int
    name: str
    race: str
    result: str | None
    is_human: bool
    items: list = field(default_factory=list)
    supply_changes: list = field(default_factory=list)  # (цикл, изменение)
    stats: list = field(default_factory=list)           # (цикл, лимит по данным игры)
    game_stats: list = field(default_factory=list)      # PlayerStatsEvent целиком
    commands: list = field(default_factory=list)        # (цикл, имя команды)
    lives: list = field(default_factory=list)
    minerals: dict = field(default_factory=dict)        # цена юнитов, для самопроверки
    unknown_supply: set = field(default_factory=set)    # юниты без лимита в справочнике
    base_supply_change: int = 0                         # поправка патча к лимиту от базы

    def supply_at(self, frame):
        return sum(d for f, d in self.supply_changes if f <= frame)


@dataclass
class ReplayBuild:
    path: str
    map_name: str
    version: str
    frames: int
    players: list


def production_start(done, loops, chrono_starts):
    """Начало найма по завершению, длительности и моментам ускорения здания."""
    windows = []
    for s in sorted(chrono_starts):
        if windows and s <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], s + gd.CHRONO_LOOPS)
        else:
            windows.append([s, s + gd.CHRONO_LOOPS])
    left, now = float(loops), float(done)
    for s, e in reversed(windows):
        if s >= now:
            continue
        e = min(e, now)
        if left <= now - e:          # закончили раньше, чем дошли до окна
            break
        left -= now - e
        rate = 1 + gd.CHRONO_BONUS
        if left <= (e - s) * rate:
            return round(e - left / rate)
        left -= (e - s) * rate
        now = s
    return round(now - left)


class _UnitData:
    def __init__(self, datapack):
        self._supply, self.loops, self.minerals = {}, {}, {}
        for u in datapack.units.values():
            self._supply.setdefault(u.name, u.supply)
            self.minerals.setdefault(u.name, u.minerals)
        self.minerals.update(gd.MINERALS_OVERRIDES)
        for a in datapack.abilities.values():
            if (a.is_build and a.build_unit and a.build_time
                    and a.name.startswith(("Train", "Build", "Morph"))):
                self.loops[a.build_unit.name] = round(a.build_time * gd.LOOPS_PER_GAME_SECOND)
        self._supply.update(gd.SUPPLY_OVERRIDES)
        self.loops.update(gd.UNIT_LOOPS_OVERRIDES)

    def supply(self, name, default=0):
        return self._supply.get(name, default)


def _command_index(replay):
    commands, chrono, supplies = defaultdict(list), defaultdict(list), []
    last = {}
    for e in replay.game_events:
        if not getattr(e, "player", None):
            continue
        if type(e).__name__ == "CommandManagerStateEvent":
            # повтор предыдущей команды (зажатая или повторно нажатая клавиша)
            if last.get(e.player.pid):
                commands[e.player.pid].append((e.frame, last[e.player.pid]))
            continue
        if not hasattr(e, "has_ability"):
            continue
        name = e.ability_name if e.has_ability else None
        last[e.player.pid] = None if name == gd.CHRONO_ABILITY else name
        if name == gd.EXTRA_SUPPLIES_ABILITY:
            supplies.append((e.frame, getattr(e, "target_unit_id", None)))
        if name == gd.CHRONO_ABILITY:
            target = getattr(e, "target_unit_id", None)
            if target:
                chrono[target].append(e.frame)
        elif name:
            commands[e.player.pid].append((e.frame, name))
    return commands, chrono, supplies


def _tracker_pass(replay, builds, data, chrono, supplies):
    """Один проход по событиям объектов: строки билда и изменения лимита."""
    owner, supply, type_name, lives = {}, {}, {}, {}
    egg_start, open_init, deaths = {}, {}, {}
    drone_built = set()

    for e in replay.tracker_events:
        if type(e).__name__ == "UnitDiedEvent":
            deaths[e.unit_id] = e.frame
    # Рабочий зерга числится живым, пока строит; умирает в момент готовности здания.
    drone_deaths = defaultdict(set)

    def change(pid, frame, delta):
        if delta:
            builds[pid].supply_changes.append((frame, delta))

    def finish_drone(uid, frame):
        """Вернуть лимит, снятый при закладке: дальше его учтёт смерть рабочего."""
        if uid in drone_built:
            drone_built.discard(uid)
            pid = owner[uid]
            near = [f for f in drone_deaths[pid] if frame <= f <= frame + 2]
            until = near[0] if near else frame
            change(pid, until, +1)
            lives[uid].drone_until = until

    def add_life(uid, pid, life):
        lives[uid] = life
        builds[pid].lives.append(life)

    drones = {e.unit_id: e.control_pid for e in replay.tracker_events
              if type(e).__name__ == "UnitBornEvent" and e.unit_type_name == "Drone"}
    for uid, pid in drones.items():
        if uid in deaths:
            drone_deaths[pid].add(deaths[uid])

    for e in replay.tracker_events:
        kind = type(e).__name__

        if kind == "PlayerStatsEvent" and e.pid in builds:
            builds[e.pid].stats.append((e.frame, e.food_used))
            builds[e.pid].game_stats.append(e)

        elif kind == "UnitBornEvent" and e.control_pid in builds:
            pid, name, ability = e.control_pid, e.unit_type_name, e.creator_ability
            if ability.startswith("Halluc"):
                continue
            uid = e.unit_id
            owner[uid], type_name[uid] = pid, name
            trained = "Train" in ability
            if trained and data.supply(name, None) is None:
                builds[pid].unknown_supply.add(name)
            # без способности - стартовые юниты; прочие (MULE, турели) лимит не занимают
            supply[uid] = data.supply(name) if (trained or not ability) else 0
            start, approx = e.frame, False
            if trained:
                if e.creator_id in egg_start:
                    start = egg_start[e.creator_id]
                elif name in data.loops:
                    start = production_start(e.frame, data.loops[name], chrono[e.creator_id])
                else:
                    approx = True
                builds[pid].items.append(BuildItem(
                    start, name, "worker" if name in gd.WORKERS else "unit",
                    done=e.frame, approx=approx, producer=e.creator_id))
            change(pid, start, supply[uid])
            role = None
            if name == "MULE":
                role = "mule"
            elif trained or not ability:
                if name in gd.BASES:
                    role = "building"
                elif supply[uid] or name in gd.WORKERS or name in gd.SUPPORT or name == "Larva":
                    role = "unit"
            if role:
                add_life(uid, pid, Life(start, role, [(start, name, supply[uid])], done=e.frame))

        elif kind == "UnitInitEvent" and e.control_pid in builds:
            pid, name, uid = e.control_pid, e.unit_type_name, e.unit_id
            owner[uid], type_name[uid] = pid, name
            supply[uid] = data.supply(name)
            change(pid, e.frame, supply[uid])
            creep = name.startswith("CreepTumor")
            item_kind = "other" if creep else "unit" if supply[uid] else "building"
            item = BuildItem(e.frame, name, item_kind, status="unfinished")
            open_init[uid] = item
            builds[pid].items.append(item)
            if not creep:
                add_life(uid, pid, Life(e.frame, item_kind, [(e.frame, name, supply[uid])]))
            if builds[pid].race == "Zerg" and item_kind == "building" and name != "NydusCanal":
                drone_built.add(uid)
                lives[uid].drone_until = replay.frames + 1
                change(pid, e.frame, -1)

        elif kind == "UnitDoneEvent" and e.unit_id in open_init:
            item = open_init.pop(e.unit_id)
            item.done, item.status = e.frame, "done"
            if e.unit_id in lives:
                lives[e.unit_id].done = e.frame
            finish_drone(e.unit_id, e.frame)

        elif kind == "UnitDiedEvent" and e.unit_id in owner:
            uid = e.unit_id
            if uid in open_init:
                item = open_init.pop(uid)
                item.done, item.status = e.frame, "lost"
                finish_drone(uid, e.frame)
            if uid in lives:
                lives[uid].died = e.frame
            change(owner[uid], e.frame, -supply.pop(uid, 0))
            del owner[uid]

        elif kind == "UnitTypeChangeEvent":
            uid, name = e.unit_id, e.unit_type_name
            if name == "Egg":
                egg_start[uid] = e.frame
            if uid in lives and name in ("Egg", "Larva"):
                lives[uid].types.append((e.frame, name, 0))
            if uid not in owner or name in ("Egg", "Larva"):
                continue
            pid, before = owner[uid], type_name[uid]
            type_name[uid] = name
            new = data.supply(name, supply[uid])
            change(pid, e.frame, new - supply[uid])
            supply[uid] = new
            if uid in lives:
                lives[uid].types.append((e.frame, name, new))
            if name in gd.COCOONS:
                item = BuildItem(e.frame, gd.COCOONS[name], "morph", status="unfinished")
                open_init[uid] = item
                builds[pid].items.append(item)
            elif before in gd.COCOONS and uid in open_init:
                item = open_init.pop(uid)
                item.done = e.frame
                item.status = "done" if name == item.name or name.startswith(item.name) else "lost"
            elif name in gd.BUILDING_MORPH_LOOPS and before != name + "Flying":
                builds[pid].items.append(BuildItem(
                    e.frame - gd.BUILDING_MORPH_LOOPS[name], name, "morph", done=e.frame))

    for frame, uid in supplies:
        # берём момент команды: сам сброс происходит на 1-3 секунды позже
        if uid in lives and lives[uid].extra_supplies is None:
            lives[uid].extra_supplies = frame


def _add_upgrades(replay, builds):
    """Начало исследования берём из команды, но не раньше, чем позволяет длительность:
    так второе улучшение в очереди не получает время нажатия кнопки."""
    for b in builds.values():
        pending = defaultdict(list)
        for frame, command in b.commands:
            name = gd.upgrade_for_command(command)
            if name:
                pending[name].append(frame)
        done_names = set()
        for e in replay.tracker_events:
            if type(e).__name__ != "UpgradeCompleteEvent" or e.pid != b.pid or e.frame == 0:
                continue
            name = e.upgrade_type_name
            if name.startswith("Spray"):
                continue
            done_names.add(name)
            candidates = [f for f in pending[name] if f < e.frame]
            loops = gd.upgrade_loops(name)
            earliest = e.frame - loops if loops else None
            if candidates and earliest is not None:
                # последняя команда, после которой исследование успевало завершиться
                fits = [f for f in candidates if f <= earliest + 3]
                start = max(fits[-1], earliest) if fits else candidates[0]
            elif candidates:
                start = candidates[-1]
            else:
                start = earliest
            b.items.append(BuildItem(
                e.frame if start is None else start, name, "upgrade",
                done=e.frame, approx=start is None))
        for name, frames in pending.items():
            if name not in done_names:
                b.items.append(BuildItem(frames[-1], name, "upgrade", status="unfinished"))


def _merge_same_moment(items):
    """Одинаковые действия одного цикла (пара зерглингов, несколько личинок) - одна строка."""
    merged = {}
    for it in sorted(items, key=lambda i: i.start):
        key = (it.start, it.name, it.status, it.approx)
        if key in merged:
            merged[key].count += it.count
        else:
            merged[key] = replace(it)      # копия: исходные строки нужны сравнению
    return list(merged.values())


def parse(path):
    replay = sc2reader.load_replay(str(path), load_level=4)
    if not replay.tracker_events:
        raise ValueError("в реплее нет событий объектов (версия игры старше 2.0.8)")
    data = _UnitData(replay.datapack)
    commands, chrono, supplies = _command_index(replay)
    builds = {
        p.pid: PlayerBuild(p.pid, p.name, p.play_race, p.result, p.is_human,
                           commands=commands[p.pid], minerals=data.minerals,
                           base_supply_change=gd.BASE_SUPPLY_CHANGE.get(gd.patch(replay.release_string), 0))
        for p in replay.players
    }
    _tracker_pass(replay, builds, data, chrono, supplies)
    _add_upgrades(replay, builds)
    for b in builds.values():
        b.raw_items = list(b.items)
        b.items = _merge_same_moment(b.items)
        for it in b.items + b.raw_items:
            it.supply = b.supply_at(it.start)
    return ReplayBuild(str(path), replay.map_name, replay.release_string,
                       replay.frames, list(builds.values()))
