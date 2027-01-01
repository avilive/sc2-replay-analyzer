"""Имена иконок; при наличии реплеев - что для каждого юнита и здания иконка предусмотрена."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sc2build import gamedata, icons
from sc2build.casc import CascError
from sc2build.parser import parse
from sc2build.state import snapshot

REPLAYS = sorted((Path(__file__).parent.parent / "replays").glob("*.SC2Replay"))


class Icons(unittest.TestCase):
    def test_addons_share_icons(self):
        self.assertEqual(icons.icon_name("BarracksReactor"), "Reactor")
        self.assertEqual(icons.icon_name("FactoryTechLab"), "TechLab")
        self.assertEqual(icons.icon_name("Barracks"), "Barracks")

    def test_upgrades_do_not_overwrite_units(self):
        self.assertEqual(icons.UPGRADES.keys() & icons.ORDER.keys(), set())

    def test_every_known_upgrade_has_icon(self):
        known = {*gamedata.UPGRADE_LOOPS, *gamedata._UPGRADE_BY_COMMAND.values()}
        known |= {"%sLevel%d" % (f, n) for f in gamedata._LEVEL_FAMILIES.values() for n in (1, 2, 3)}
        self.assertEqual(known - icons.UPGRADES.keys(), set())

    def test_incomplete_folder_is_refilled(self):
        for present, calls in (({"Marine"}, 1), ({*icons.ORDER, *icons.UPGRADES}, 0)):
            with self.subTest(present), mock.patch.object(icons, "available", return_value=present), \
                    mock.patch.object(icons, "extract") as extract, mock.patch("builtins.print"):
                icons.ensure()
                self.assertEqual(extract.call_count, calls)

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
