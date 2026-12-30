"""Время начала: найм, ускорение нексуса, превращения, улучшения."""
import argparse
import random
import unittest

from sc2reader.events.tracker import UnitBornEvent

from sc2build import gamedata as gd
from sc2build.__main__ import clock, parse_clock
from sc2build.parser import production_start

from .fake import FakeReplay

SCV = 272


def finish(start, loops, chronos):
    """Прямой расчёт цикл за циклом, независимый от проверяемой формулы."""
    done, frame = 0.0, start
    while done < loops:
        boosted = any(c <= frame < c + gd.CHRONO_LOOPS for c in chronos)
        done += 1 + gd.CHRONO_BONUS if boosted else 1
        frame += 1
    return frame


class ProductionStart(unittest.TestCase):
    def test_without_chrono(self):
        self.assertEqual(production_start(1000, SCV, []), 1000 - SCV)

    def test_fully_boosted(self):
        self.assertEqual(production_start(1181, 270, [900]), 1181 - 180)

    def test_boost_ends_midway_as_in_real_replay(self):
        # Fear and Faith LE, протосс: рабочий 1:06.29 - 1:15.80, ускорение в 0:51.47
        self.assertAlmostEqual(production_start(1698, SCV, [1153]), 1485, delta=1)

    def test_boost_outside_production_changes_nothing(self):
        self.assertEqual(production_start(5000, SCV, [1000, 5000, 6000]), 5000 - SCV)

    def test_overlapping_boosts_do_not_stack(self):
        self.assertEqual(production_start(1500, 300, [1200, 1210]), 1300)

    def test_matches_frame_by_frame_simulation(self):
        rnd = random.Random(1)
        for _ in range(300):
            start, loops = rnd.randint(500, 3000), rnd.randint(200, 1500)
            chronos = [rnd.randint(0, 4500) for _ in range(rnd.randint(0, 4))]
            with self.subTest(start=start, loops=loops, chronos=chronos):
                self.assertAlmostEqual(
                    production_start(finish(start, loops, chronos), loops, chronos), start, delta=1)


class ItemStart(unittest.TestCase):
    def only(self, build, name):
        items = [i for i in build.items if i.name == name]
        self.assertEqual(len(items), 1, items)
        return items[0]

    def test_trained_unit_starts_before_birth(self):
        r = FakeReplay()
        cc, = r.start("CommandCenter")
        r.born(1000, "SCV", ability="CommandCenterTrain", creator=cc)
        item = self.only(r.build(), "SCV")
        self.assertEqual((item.start, item.done, item.kind), (1000 - SCV, 1000, "worker"))

    def test_chrono_applies_only_to_its_target(self):
        r = FakeReplay(("Protoss", "Terran"))
        first, second = r.start("Nexus", "Nexus")
        r.command(700, gd.CHRONO_ABILITY, target=first)
        r.born(1000, "Probe", ability="NexusTrain", creator=first)
        r.born(1001, "Probe", ability="NexusTrain", creator=second)
        starts = {i.done: i.start for i in r.build().items}
        self.assertEqual(starts[1001], 1001 - SCV)
        self.assertEqual(starts[1000], round(1000 - SCV / 1.5))

    def test_building_starts_at_placement(self):
        r = FakeReplay()
        r.init(390, "SupplyDepot", done=870)
        item = self.only(r.build(), "SupplyDepot")
        self.assertEqual((item.start, item.done, item.status), (390, 870, "done"))

    def test_zerg_unit_starts_with_egg(self):
        r = FakeReplay(("Zerg", "Terran"))
        r.egg(285, 685, "Overlord")
        self.assertEqual(self.only(r.build(), "Overlord").start, 285)

    def test_cocoon_shows_what_it_becomes(self):
        r = FakeReplay(("Zerg", "Terran"))
        roach, = r.egg(100, 532, "Roach")
        r.morph(1000, roach, "RavagerCocoon")
        r.morph(1200, roach, "Ravager")
        item = self.only(r.build(), "Ravager")
        self.assertEqual((item.start, item.done, item.status), (1000, 1200, "done"))

    def test_cancelled_cocoon_is_lost(self):
        r = FakeReplay(("Zerg", "Terran"))
        ling, = r.start("Zergling")
        r.morph(1000, ling, "BanelingCocoon")
        r.morph(1050, ling, "Zergling")
        self.assertEqual(self.only(r.build(), "Baneling").status, "lost")

    def test_orbital_start_and_landing(self):
        r = FakeReplay()
        cc, = r.start("CommandCenter")
        r.morph(3000, cc, "OrbitalCommand")
        r.morph(4000, cc, "OrbitalCommandFlying")
        r.morph(4500, cc, "OrbitalCommand")       # посадка - не новое улучшение
        self.assertEqual(self.only(r.build(), "OrbitalCommand").start, 3000 - 35 * 16)

    def test_unknown_duration_is_marked(self):
        r = FakeReplay()
        gate, = r.start("Gateway")
        r.born(2000, "UnknownUnit", ability="GatewayTrain", creator=gate)
        build = r.build()
        item = self.only(build, "UnknownUnit")
        self.assertTrue(item.approx)
        self.assertEqual(item.start, 2000)
        self.assertEqual(build.unknown_supply, {"UnknownUnit"})

    def test_hallucination_and_mule_are_not_build_items(self):
        r = FakeReplay()
        r.born(1000, "Phoenix", ability="HallucinationPhoenix", creator=1)
        r.born(1000, "MULE", ability="CalldownMULE", creator=1)
        self.assertEqual(r.build().items, [])

    def test_replay_without_object_events_is_rejected(self):
        r = FakeReplay()
        r.tracker_events.clear()
        with self.assertRaises(ValueError):
            r.parse()

    def test_creator_is_read_from_real_event(self):
        # на этих трёх полях держится весь расчёт найма, а sc2reader их отбрасывает
        data = {0: 256, 1: 1, 2: b"SCV", 3: 2, 4: 2, 5: 148, 6: 25, 7: 243, 8: 1,
                9: b"CommandCenterTrain"}
        event = UnitBornEvent(281, data, 98745)
        self.assertEqual(event.creator_id, 243 << 18 | 1)
        self.assertEqual(event.creator_ability, "CommandCenterTrain")
        old = UnitBornEvent(281, {k: v for k, v in data.items() if k < 7}, 98745)
        self.assertEqual((old.creator_id, old.creator_ability), (None, ""))


class Upgrades(unittest.TestCase):
    STIM = gd.UPGRADE_LOOPS["Stimpack"]

    def upgrade(self, r, name):
        return next(i for i in r.build().items if i.name == name)

    def test_starts_at_command(self):
        r = FakeReplay()
        r.command(4000, "ResearchStimpack")
        r.upgraded(4000 + self.STIM, "Stimpack")
        self.assertEqual(self.upgrade(r, "Stimpack").start, 4000)

    def test_queued_starts_when_queue_reaches_it(self):
        r = FakeReplay()
        r.command(1000, "ResearchStimpack")
        r.upgraded(9000, "Stimpack")
        self.assertEqual(self.upgrade(r, "Stimpack").start, 9000 - self.STIM)

    def test_restart_after_cancel_uses_last_possible_command(self):
        r = FakeReplay()
        for frame in (1000, 3000, 3500):          # 3500: нажато, когда уже исследуется
            r.command(frame, "ResearchStimpack")
        r.upgraded(3000 + self.STIM, "Stimpack")
        self.assertEqual(self.upgrade(r, "Stimpack").start, 3000)

    def test_repeated_key_press_repeats_last_command(self):
        # отменил и нажал ту же клавишу ещё раз: реплей хранит это отдельным событием
        r = FakeReplay()
        r.command(1000, "ResearchBlink")
        r.repeat(3000)
        r.command(3100, gd.CHRONO_ABILITY, target=1)
        r.repeat(3200)                             # повтор ускорения, а не исследования
        r.upgraded(5700, "BlinkTech")
        self.assertEqual(self.upgrade(r, "BlinkTech").start, 3000)

    def test_without_commands_uses_duration(self):
        r = FakeReplay()                           # так бывает у компьютера
        r.upgraded(9000, "Stimpack")
        r.upgraded(9500, "NeverSeenUpgrade")
        build = r.build()
        by_name = {i.name: i for i in build.items}
        self.assertEqual(by_name["Stimpack"].start, 9000 - self.STIM)
        self.assertTrue(by_name["NeverSeenUpgrade"].approx)

    def test_unfinished_is_kept(self):
        r = FakeReplay()
        r.command(5000, "ResearchCombatShield")
        item = self.upgrade(r, "ShieldWall")
        self.assertEqual((item.start, item.status), (5000, "unfinished"))

    def test_cosmetic_and_starting_upgrades_are_skipped(self):
        r = FakeReplay()
        r.upgraded(0, "SomethingAtStart")
        r.upgraded(1000, "SprayTerran")
        self.assertEqual(r.build().items, [])

    def test_command_names(self):
        for command, name in {
            "UpgradeTerranInfantryWeapons1": "TerranInfantryWeaponsLevel1",
            "UpgradeTerranInfantryArmor2": "TerranInfantryArmorsLevel2",
            "ResearchZergMeleeWeaponsLevel1": "ZergMeleeWeaponsLevel1",
            "ResearchZergGroundArmorsLevel2": "ZergGroundArmorsLevel2",
            "UpgradesShields3": "ProtossShieldsLevel3",
            "EvolveMetabolicBoost": "zerglingmovementspeed",
            "ResearchEvolveMuscularAugments": "EvolveMuscularAugments",
            "ResearchBlink": "BlinkTech",
            "UpgradeToOrbitalCommand": None,
            "TrainMarine": None,
            None: None,
        }.items():
            with self.subTest(command=command):
                self.assertEqual(gd.upgrade_for_command(command), name)


class Clock(unittest.TestCase):
    def test_format(self):
        self.assertEqual([clock(f) for f in (0, 22, 23, 1344, 6720)],
                         ["0:00", "0:00", "0:01", "1:00", "5:00"])

    def test_parse(self):
        self.assertEqual(parse_clock("5:00"), 300 * gd.LOOPS_PER_SECOND)
        self.assertEqual(parse_clock("90"), 90 * gd.LOOPS_PER_SECOND)
        for bad in ("abc", "-1", "1:2:3", ""):
            with self.subTest(text=bad), self.assertRaises(argparse.ArgumentTypeError):
                parse_clock(bad)
