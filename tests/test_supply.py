"""Лимит: занятый, перед действием и потолок."""
import unittest

from sc2build import gamedata as gd
from sc2build.__main__ import clock
from sc2build.state import snapshot

from .fake import FakeReplay


class SupplyCap(unittest.TestCase):
    def test_bases_gave_less_in_5_0_16(self):
        for version, cap in (("5.0.15.95841", 23), ("5.0.16.97563", 21), ("5.0.17.98745", 23)):
            with self.subTest(version):
                r = FakeReplay()
                r.release_string = version
                r.start("OrbitalCommand", "SupplyDepot")
                self.assertEqual(snapshot(r.build(), 10).supply_cap, cap)


class SupplyUsed(unittest.TestCase):
    def test_production_counts_from_its_start(self):
        r = FakeReplay()
        cc, *_ = r.start("CommandCenter", *["SCV"] * 12)
        r.born(1000, "SCV", ability="CommandCenterTrain", creator=cc)
        build = r.build()
        start = 1000 - 272
        self.assertEqual([build.supply_at(f) for f in (0, start - 1, start, 1000)], [12, 12, 13, 13])
        self.assertEqual(build.items[0].supply, 13)      # в строке - лимит после начала

    def test_same_moment_items_share_supply(self):
        r = FakeReplay()
        cc, *_ = r.start("CommandCenter", *["SCV"] * 12)
        for _ in range(2):
            r.born(1000, "SCV", ability="CommandCenterTrain", creator=cc)
        build = r.build()
        self.assertEqual([(i.count, i.supply) for i in build.items], [(2, 14)])
        # исходные строки остаются отдельными: на них опирается сравнение
        self.assertEqual([(i.count, i.supply) for i in build.raw_items], [(1, 14), (1, 14)])

    def test_death_frees_supply(self):
        r = FakeReplay()
        tank, _ = r.start("SiegeTank", "Marine")
        r.morph(100, tank, "SiegeTankSieged")
        r.died(500, tank)
        build = r.build()
        self.assertEqual([build.supply_at(f) for f in (0, 100, 499, 500)], [4, 4, 4, 1])

    def test_library_gaps_are_filled(self):
        r = FakeReplay()
        port, = r.start("Starport")
        r.born(3000, "VikingFighter", ability="StarportTrain", creator=port)
        r.born(6000, "Liberator", ability="StarportTrain", creator=port)
        build = r.build()
        self.assertEqual((build.supply_at(3000), build.supply_at(6000)), (2, 5))
        self.assertEqual(build.unknown_supply, set())

    def test_free_units_take_no_supply(self):
        r = FakeReplay()
        r.born(1000, "MULE", ability="CalldownMULE", creator=1)
        r.born(1000, "Phoenix", ability="HallucinationPhoenix", creator=1)
        r.born(1000, "AutoTurret", ability="BuildAutoTurret", creator=1)
        self.assertEqual(r.build().supply_at(2000), 0)

    def test_players_do_not_mix(self):
        r = FakeReplay()
        r.start("Marine", "Marine", pid=1)
        r.start("Marine", pid=2)
        self.assertEqual((r.build(1).supply_at(0), r.build(2).supply_at(0)), (2, 1))


    def test_rows_match_game_client(self):
        # Экран Build Order клиента, Lockdown LE, 9:51: SCV 19, Reaper 20, а Orbital
        # Command и Factory лимит не меняют. Значит, клиент показывает его после начала.
        def at(minutes, seconds):
            return round((minutes * 60 + seconds + 0.5) * gd.LOOPS_PER_SECOND)

        r = FakeReplay()
        cc, *_ = r.start("CommandCenter", *["SCV"] * 18)
        r.born(at(1, 17) + 272, "SCV", ability="CommandCenterTrain", creator=cc)
        r.born(at(1, 26) + 717, "Reaper", ability="BarracksTrain", creator=1)
        r.morph(at(1, 29) + 560, cc, "OrbitalCommand")
        r.init(at(1, 40), "Factory", done=at(1, 40) + 960)
        self.assertEqual([(clock(i.start), i.name, i.supply) for i in r.build().items], [
            ("1:17", "SCV", 19), ("1:26", "Reaper", 20),
            ("1:29", "OrbitalCommand", 20), ("1:40", "Factory", 20)])


class ZergSupply(unittest.TestCase):
    def setUp(self):
        self.r = FakeReplay(("Zerg", "Terran"))
        self.drones = self.r.start(*["Drone"] * 12)

    def test_zergling_pair_is_one_supply_and_one_row(self):
        self.r.egg(1000, 1384, "Zergling", count=2)
        build = self.r.build()
        self.assertEqual((build.supply_at(999), build.supply_at(1000)), (12, 13))
        self.assertEqual([(i.name, i.count) for i in build.items], [("Zergling", 2)])

    def test_drone_is_spent_at_placement(self):
        self.r.init(500, "SpawningPool", done=1540)
        self.r.died(1541, self.drones[0])        # игра снимает рабочего циклом позже
        build = self.r.build()
        self.assertEqual([build.supply_at(f) for f in (499, 500, 1540, 1541, 2000)],
                         [12, 11, 11, 11, 11])
        self.assertEqual(build.items[0].supply, 11)
        self.assertEqual([snapshot(build, f).workers for f in (499, 500, 1540, 1541)], [12, 11, 11, 11])

    def test_cancelled_building_returns_drone(self):
        pool = self.r.init(500, "Extractor")
        self.r.died(600, pool)
        build = self.r.build()
        self.assertEqual([build.supply_at(f) for f in (500, 600)], [11, 12])
        self.assertEqual(snapshot(build, 600).workers, 12)
        self.assertEqual(build.items[0].status, "lost")

    def test_creep_tumor_costs_nothing(self):
        self.r.init(500, "CreepTumorQueen", done=700)
        build = self.r.build()
        self.assertEqual(build.supply_at(1000), 12)
        self.assertEqual(build.items[0].kind, "other")

    def test_ravager_adds_supply_from_cocoon(self):
        roach, = self.r.start("Roach")
        self.r.morph(1000, roach, "RavagerCocoon")
        self.r.morph(1200, roach, "Ravager")
        build = self.r.build()
        self.assertEqual([build.supply_at(f) for f in (999, 1000, 1200)], [14, 15, 15])


class SupplyCap(unittest.TestCase):
    def caps(self, build, *frames):
        return [snapshot(build, f).supply_cap for f in frames]

    def test_grows_when_building_is_ready(self):
        r = FakeReplay()
        r.start("CommandCenter")
        depot = r.init(400, "SupplyDepot", done=880)
        r.morph(900, depot, "SupplyDepotLowered")
        r.died(2000, depot)
        self.assertEqual(self.caps(r.build(), 879, 880, 900, 2000), [15, 23, 23, 15])

    def test_overlord_morph_keeps_cap(self):
        r = FakeReplay(("Zerg", "Terran"))
        _, overlord = r.start("Hatchery", "Overlord")
        r.morph(1000, overlord, "OverlordCocoon")
        r.morph(1300, overlord, "Overseer")
        self.assertEqual(self.caps(r.build(), 0, 1000, 1300), [14, 14, 14])

    def test_extra_supplies(self):
        r = FakeReplay()
        r.start("CommandCenter")
        depot = r.init(400, "SupplyDepot", done=880)
        r.command(3000, gd.EXTRA_SUPPLIES_ABILITY, target=depot)
        self.assertEqual(self.caps(r.build(), 2999, 3000), [23, 31])

    def test_never_above_200(self):
        r = FakeReplay()
        r.start(*["CommandCenter"] * 20)
        self.assertEqual(self.caps(r.build(), 0), [gd.SUPPLY_LIMIT])
