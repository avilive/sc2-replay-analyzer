"""Искусственный реплей: тестам не нужны настоящие файлы.

Парсер различает события по имени класса, поэтому имена здесь те же, что в sc2reader.
"""
from types import SimpleNamespace
from unittest import mock

from sc2reader.data import datapacks

from sc2build import parser


def _event(class_name, **fields):
    return type(class_name, (SimpleNamespace,), {})(**fields)


class FakeReplay:
    def __init__(self, races=("Terran", "Terran"), frames=20000):
        self.datapack = datapacks["LotV"]["97364"]
        self.map_name, self.release_string, self.frames = "Test LE", "5.0.17", frames
        self.players = [
            SimpleNamespace(pid=i, name="P%d" % i, play_race=race, result=None, is_human=True)
            for i, race in enumerate(races, 1)]
        self.tracker_events = [_event("PlayerSetupEvent", frame=0, pid=p.pid) for p in self.players]
        self.game_events = []
        self._next_id = 1000

    def new_id(self):
        self._next_id += 1
        return self._next_id

    # --- события объектов ---
    def born(self, frame, name, pid=1, ability="", creator=None):
        uid = self.new_id()
        self.tracker_events.append(_event(
            "UnitBornEvent", frame=frame, control_pid=pid, unit_type_name=name,
            unit_id=uid, creator_ability=ability, creator_id=creator))
        return uid

    def start(self, *names, pid=1):
        return [self.born(0, n, pid) for n in names]

    def init(self, frame, name, pid=1, done=None):
        uid = self.new_id()
        self.tracker_events.append(_event(
            "UnitInitEvent", frame=frame, control_pid=pid, unit_type_name=name, unit_id=uid))
        if done is not None:
            self.done(done, uid)
        return uid

    def done(self, frame, uid):
        self.tracker_events.append(_event("UnitDoneEvent", frame=frame, unit_id=uid))

    def died(self, frame, uid):
        self.tracker_events.append(_event("UnitDiedEvent", frame=frame, unit_id=uid))

    def morph(self, frame, uid, name):
        self.tracker_events.append(_event(
            "UnitTypeChangeEvent", frame=frame, unit_id=uid, unit_type_name=name))

    def upgraded(self, frame, name, pid=1):
        self.tracker_events.append(_event(
            "UpgradeCompleteEvent", frame=frame, pid=pid, upgrade_type_name=name))

    def egg(self, start, done, name, pid=1, count=1):
        """Личинка -> яйцо -> юнит, в том же порядке событий, что и в игре."""
        larva = self.born(max(start - 1, 0), "Larva", pid)
        self.morph(start, larva, "Egg")
        units = [self.born(done, name, pid, "LarvaTrain", larva) for _ in range(count)]
        self.morph(done, larva, "Larva")
        self.died(done, larva)
        return units

    # --- команды игрока ---
    def command(self, frame, ability, pid=1, target=None):
        self.game_events.append(_event(
            "BasicCommandEvent", frame=frame, player=SimpleNamespace(pid=pid),
            has_ability=True, ability_name=ability, target_unit_id=target))

    def repeat(self, frame, pid=1):
        self.game_events.append(_event(
            "CommandManagerStateEvent", frame=frame, player=SimpleNamespace(pid=pid), state=1))

    def parse(self):
        """Прогнать через настоящий parse(), подменив только чтение файла."""
        self.tracker_events.sort(key=lambda e: e.frame)   # порядок внутри цикла сохраняется
        self.game_events.sort(key=lambda e: e.frame)
        with mock.patch.object(parser.sc2reader, "load_replay", return_value=self):
            return parser.parse("fake.SC2Replay")

    def build(self, pid=1):
        return next(p for p in self.parse().players if p.pid == pid)
