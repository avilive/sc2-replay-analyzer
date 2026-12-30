"""Сравнение двух билдов."""
import contextlib
import io
import unittest
from unittest import mock

from sc2build import __main__ as cli
from sc2build.compare import compare, milestones

from .fake import FakeReplay


def table(rows):
    return {(r.name, r.number): r for r in rows}


class Matching(unittest.TestCase):
    def test_nth_building_with_nth_building(self):
        r = FakeReplay()
        for frame in (1000, 2000, 3000):
            r.init(frame, "Barracks", pid=1, done=frame + 1040)
        for frame in (1100, 1500):
            r.init(frame, "Barracks", pid=2, done=frame + 1040)
        a, b = r.parse().players
        rows = table(compare(a, b))
        self.assertEqual((rows["Barracks", 2].a.start, rows["Barracks", 2].b.start), (2000, 1500))
        self.assertIsNone(rows["Barracks", 3].b)
        self.assertIsNone(rows["Barracks", 3].seconds_delta)

    def test_cancelled_building_does_not_shift_numbers(self):
        r = FakeReplay()
        cancelled = r.init(1000, "CommandCenter", pid=1)
        r.died(1100, cancelled)
        r.init(2000, "CommandCenter", pid=1, done=3600)
        r.init(2100, "CommandCenter", pid=2, done=3700)
        a, b = r.parse().players
        rows = table(compare(a, b))
        self.assertEqual((rows["CommandCenter", 1].a.start, rows["CommandCenter", 1].b.start), (2000, 2100))
        self.assertEqual(rows["CommandCenter", 0].a.status, "lost")

    def test_delta_agrees_with_displayed_clock(self):
        # 0:20.8 и 0:17.1: на экране 0:20 и 0:17, значит разница -3, а не -4
        r = FakeReplay()
        r.start("Marine", "Marine", pid=2)
        r.init(466, "SupplyDepot", pid=1, done=946)
        r.init(383, "SupplyDepot", pid=2, done=863)
        a, b = r.parse().players
        row = compare(a, b)[0]
        self.assertEqual((cli.clock(row.a.start), cli.clock(row.b.start)), ("0:20", "0:17"))
        self.assertEqual((row.seconds_delta, row.supply_delta), (-3, 2))

    def test_no_delta_when_start_is_unknown(self):
        r = FakeReplay()
        r.command(5000, "ResearchNeverSeen", pid=1)
        r.upgraded(8000, "NeverSeen", pid=1)
        r.upgraded(8000, "NeverSeen", pid=2)
        a, b = r.parse().players
        row = compare(a, b)[0]
        self.assertTrue(row.a and row.b)
        self.assertIsNone(row.seconds_delta)
        self.assertIsNone(row.supply_delta)

    def test_zergling_pair_is_one_action(self):
        r = FakeReplay(("Zerg", "Zerg"))
        r.egg(1000, 1384, "Zergling", pid=1, count=2)
        r.egg(1000, 1384, "Zergling", pid=1, count=2)
        r.egg(1200, 1584, "Zergling", pid=2, count=2)
        a, b = r.parse().players
        self.assertEqual(sorted(table(compare(a, b))), [("Zergling", 1), ("Zergling", 2)])

    def test_repeated_units_and_workers_are_flagged(self):
        r = FakeReplay()
        for frame in (1000, 1400):
            r.born(frame, "Marine", ability="BarracksTrain", creator=1)
            r.born(frame, "SCV", ability="CommandCenterTrain", creator=2)
            r.init(frame, "SupplyDepot", done=frame + 480)
        a, b = r.parse().players
        rows = table(compare(a, b))
        self.assertEqual([rows["Marine", n].repeated for n in (1, 2)], [False, True])
        self.assertFalse(rows["SupplyDepot", 2].repeated)
        self.assertTrue(rows["SCV", 1].worker)

    def test_different_races_match_by_role(self):
        r = FakeReplay(("Protoss", "Terran"))
        r.init(400, "Pylon", pid=1, done=800)
        r.init(900, "Gateway", pid=1, done=1940)
        r.init(420, "SupplyDepot", pid=2, done=900)
        r.init(950, "Barracks", pid=2, done=1990)
        a, b = r.parse().players
        rows = table(compare(a, b))
        self.assertEqual(rows["Снабжение", 1].a.name, "Pylon")
        self.assertEqual(rows["Снабжение", 1].b.name, "SupplyDepot")
        self.assertIsNone(rows["Gateway", 1].b)
        self.assertIsNone(rows["Barracks", 1].a)

    def test_swap_only_changes_sign(self):
        r = FakeReplay()
        r.start("Marine", pid=1)
        r.init(1000, "Barracks", pid=1, done=2040)
        r.init(1500, "Barracks", pid=2, done=2540)
        a, b = r.parse().players
        forward, back = compare(a, b)[0], compare(b, a)[0]
        self.assertNotEqual(forward.seconds_delta, 0)
        self.assertEqual((forward.seconds_delta, forward.supply_delta),
                         (-back.seconds_delta, -back.supply_delta))


class Milestones(unittest.TestCase):
    def test_last_minute_is_included(self):
        a, b = FakeReplay().parse().players
        for minutes in range(1, 15):
            points = milestones(a, b, cli.parse_clock("%d:00" % minutes), cli.parse_clock("1:00"))
            self.assertEqual([cli.clock(f) for f, _ in points],
                             ["%d:00" % m for m in range(1, minutes + 1)])

    def test_values(self):
        r = FakeReplay()
        r.start("CommandCenter", "SCV", "SCV", "Marine", pid=1)
        r.start("CommandCenter", "CommandCenter", "SCV", pid=2)
        a, b = r.parse().players
        self.assertEqual(milestones(a, b, 1344, 1344), [(1344, [(3, 2, 1, 1), (1, 1, 0, 2)])])


class PickPlayers(unittest.TestCase):
    def replay(self, *names):
        r = FakeReplay()
        for player, name in zip(r.players, names):
            player.name = name
        return r.parse()

    def names(self, replays, wanted=None):
        return tuple(p.name for p in cli.pick_players(replays, wanted))

    def test_both_from_one_game(self):
        self.assertEqual(self.names([self.replay("me", "foe")]), ("me", "foe"))

    def test_common_player_of_two_games(self):
        games = [self.replay("me", "foe"), self.replay("other", "me")]
        self.assertEqual(self.names(games), ("me", "me"))

    def test_explicit_choice(self):
        games = [self.replay("me", "foe"), self.replay("other", "me")]
        self.assertEqual(self.names(games, ["2", "other"]), ("foe", "other"))

    def test_ambiguous_or_missing_player_stops(self):
        same = [self.replay("me", "foe"), self.replay("me", "foe")]
        for replays, wanted in ((same, None), (same, ["me", "nobody"])):
            with self.subTest(wanted=wanted), self.assertRaises(SystemExit):
                self.names(replays, wanted)


class Output(unittest.TestCase):
    def test_table_text(self):
        r = FakeReplay()
        r.init(466, "SupplyDepot", pid=1, done=946)
        r.init(383, "SupplyDepot", pid=2, done=863)
        r.init(900, "Bunker", pid=2)
        out = io.StringIO()
        args = mock.Mock(replays=["x"], players=None, until=None, units=False, workers=False)
        with mock.patch.object(cli, "parse", return_value=r.parse()), \
                mock.patch.object(cli.Path, "is_file", return_value=True), \
                contextlib.redirect_stdout(out):
            cli.compare(args)
        lines = [line.split() for line in out.getvalue().splitlines()]
        self.assertIn("Supply Depot 0:20 0 0:17 0 -0:03 +0".split(), lines)
        self.assertIn("Bunker - 0:40 0 B: не завершено".split(), lines)
