"""Сверка с настоящими реплеями из папки replays. В репозиторий они не входят:
без них эти тесты пропускаются."""
import unittest
from collections import Counter
from pathlib import Path

from sc2build.compare import compare
from sc2build.gamedata import SUPPLY_LIMIT
from sc2build.parser import parse
from sc2build.state import snapshot

FILES = sorted((Path(__file__).parent.parent / "replays").glob("*.SC2Replay"))


@unittest.skipUnless(FILES, "нет реплеев в папке replays")
class RealReplays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds = [p for f in FILES for p in parse(f).players]

    def test_agrees_with_game_statistics(self):
        ok, total = Counter(), 0
        for p in self.builds:
            for e in p.game_stats:
                s = snapshot(p, e.frame)
                total += 1
                ok["занятый лимит"] += s.supply == e.food_used
                ok["рабочие"] += s.workers == e.workers_active_count
                ok["потолок лимита"] += s.supply_cap == min(SUPPLY_LIMIT, e.food_made)
        # чуть ниже достигнутого: отменённый найм в реплее не виден
        for what, least in (("занятый лимит", 0.90), ("рабочие", 0.99), ("потолок лимита", 0.99)):
            with self.subTest(what):
                self.assertGreaterEqual(ok[what] / total, least)

    def test_self_comparison_has_no_differences(self):
        for p in self.builds:
            for row in compare(p, p):
                if row.number:
                    self.assertIs(row.a, row.b)
