"""Построчная сверка с экраном Build Order клиента игры: Lockdown LE, 13:17, TvZ.
Строки переписаны со скриншотов. Реплей в репозиторий не входит, без него тест пропускается."""
import unittest
from pathlib import Path

from sc2build.__main__ import clock
from sc2build.parser import parse
from sc2build.state import snapshot

REPLAY = Path(__file__).parent.parent / "replays" / "Lockdown LE (2).SC2Replay"

TERRAN = """
0:00 SCV 13/15
0:12 SCV 14/15
0:17 SupplyDepot 14/15
0:24 SCV 15/15
0:39 SCV 16/23
0:40 Barracks 16/23
0:44 Refinery 16/23
0:51 SCV 17/23
1:03 SCV 18/23
1:15 SCV 19/23
1:27 OrbitalCommand 19/23
1:30 Reaper 20/23
1:44 CommandCenter 20/23
1:55 SCV 21/23
1:58 Barracks 21/23
2:08 BarracksReactor 21/23
2:09 SupplyDepot 21/23
2:14 SCV 22/23
2:23 Factory 22/23
2:27 Refinery 22/23
"""

ZERG = """
0:06 Drone 13/14
0:07 Drone 14/14
0:15 Drone 14/14
0:22 Overlord 15/14
0:40 Drone 16/22
0:40 Drone 17/22
0:52 Hatchery 16/22
0:55 Drone 17/22
1:04 Extractor 16/22
1:11 SpawningPool 15/22
1:13 Drone 16/22
1:17 Drone 17/22
1:30 Drone 18/22
1:34 Drone 19/22
1:58 Zergling 20/22
1:58 Zergling 20/22
1:58 Zergling 21/22
1:58 Zergling 21/22
2:03 Queen 23/28
2:05 Overlord 23/28
"""


@unittest.skipUnless(REPLAY.is_file(), "нет реплея Lockdown LE (2)")
class GameClient(unittest.TestCase):
    maxDiff = None

    def test_rows_are_the_same(self):
        for build, screen in zip(parse(REPLAY).players, (TERRAN, ZERG)):
            expected = screen.split("\n")[1:-1]
            # клиент не показывает отменённое, а каждого зерглинга пишет отдельной строкой
            ours = ["%s %s %d/%d" % (clock(i.start), i.name, i.supply,
                                     snapshot(build, i.start).supply_cap)
                    for i in build.items if i.status != "lost" for _ in range(i.count)]
            with self.subTest(build.race):
                self.assertEqual(ours[:len(expected)], expected)
