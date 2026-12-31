"""Имена иконок; при наличии реплеев - что для каждого юнита и здания иконка предусмотрена."""
import tempfile
import unittest
from pathlib import Path

from sc2build import icons
from sc2build.casc import CascError
from sc2build.parser import parse
from sc2build.state import snapshot

REPLAYS = sorted((Path(__file__).parent.parent / "replays").glob("*.SC2Replay"))


class Icons(unittest.TestCase):
    def test_addons_share_icons(self):
        self.assertEqual(icons.icon_name("BarracksReactor"), "Reactor")
        self.assertEqual(icons.icon_name("FactoryTechLab"), "TechLab")
        self.assertEqual(icons.icon_name("Barracks"), "Barracks")

    def test_missing_game_is_explained(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(CascError):
            icons.extract(tmp, Path(tmp) / "icons")

    @unittest.skipUnless(REPLAYS, "нет реплеев")
    def test_every_unit_in_replays_has_icon(self):
        unknown = set()
        for f in REPLAYS:
            r = parse(f)
            for p in r.players:
                for frame in range(0, r.frames, 672):
                    s = snapshot(p, frame)
                    names = {*s.army, *s.army_wip, *s.support, *s.support_wip, *(n for n, _ in s.buildings_wip)}
                    names.update(*s.buildings.values())
                    unknown |= {n for n in names if icons.icon_name(n) not in icons.ORDER}
        self.assertEqual(unknown, set())
