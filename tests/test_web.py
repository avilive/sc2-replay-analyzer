"""Локальный сервер страницы."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from sc2build import web

from .fake import FakeReplay


class Web(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "replays"
        self.folder.mkdir()
        (self.folder / "game.SC2Replay").write_bytes(b"")
        self.icons = Path(tmp.name) / "icons"
        self.icons.mkdir()
        (self.icons / "Marine.png").write_bytes(b"picture")
        (Path(tmp.name) / "secret.png").write_bytes(b"")
        (Path(tmp.name) / "secret.SC2Replay").write_bytes(b"")

        r = FakeReplay()
        cc, *_ = r.start("CommandCenter", "SCV", "SCV", "Marine")
        r.init(466, "SupplyDepot", pid=1, done=946)
        r.init(383, "SupplyDepot", pid=2, done=863)
        parsed = r.parse()
        patch = mock.patch.object(web, "_parsed", return_value=parsed)
        patch.start()
        self.addCleanup(patch.stop)

        self.reference = Path(tmp.name) / "reference"
        self.server = web.make_server(self.folder, 0, self.icons, self.reference, Path(tmp.name) / "settings.json")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, host=None, **query):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(c.close)
        c.request("GET", path + ("?" + urlencode(query) if query else ""),
                  headers={"Host": host} if host else {})
        response = c.getresponse()
        return response.status, response.read()

    def api(self, path, **query):
        status, body = self.get("/api/" + path, **query)
        return status, json.loads(body)

    def test_page(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("Анализ реплеев", body.decode("utf-8"))

    def test_replay_and_state(self):
        status, data = self.api("replay", file="game.SC2Replay")
        item = data["players"][0]["items"][0]
        self.assertEqual((status, item["clock"], item["name"], item["supply"], item["cap"]),
                         (200, "0:20", "Supply Depot", 3, 15))
        status, data = self.api("state", file="game.SC2Replay", t=60)
        me = data["players"][0]
        self.assertEqual((status, me["workers"], me["cap"], me["units"]),
                         (200, 2, 23, [["SCV", 2, "SCV"], ["Marine", 1, "Marine"]]))
        self.assertEqual(me["buildings"], [["Command Center", 1, "CommandCenter"], ["Supply Depot", 1, "SupplyDepot"]])

    def test_build_order_icons(self):
        r = FakeReplay()
        r.start("CommandCenter", "SCV")
        r.init(400, "RefineryRich", done=900)
        r.born(3000, "VikingFighter", ability="StarportTrain", creator=1)
        r.upgraded(5000, "Stimpack")
        with mock.patch.object(web, "_parsed", return_value=r.parse()):
            _, data = self.api("replay", file="game.SC2Replay")
        self.assertEqual({i["name"]: i["icon"] for i in data["players"][0]["items"]},
                         {"Refinery Rich": "Refinery", "Viking": "Viking", "Stimpack": "Stimpack"})

    def test_upgrades_in_state(self):
        r = FakeReplay()
        r.start("CommandCenter", "SCV")
        r.upgraded(5000, "MedivacCaduceusReactor")
        r.command(5000, "ResearchStimpack")
        r.upgraded(7240, "Stimpack")
        with mock.patch.object(web, "_parsed", return_value=r.parse()):
            _, data = self.api("state", file="game.SC2Replay", t=275)
        me = data["players"][0]
        self.assertEqual(me["upgrades"], [["Medivac Caduceus Reactor", "3:43", "MedivacCaduceusReactor"]])
        self.assertEqual(me["upgradesWip"], [["Stimpack", 51, "5:23", "Stimpack"]])

    def test_compare(self):
        status, data = self.api("compare", a="game.SC2Replay", pa=1, b="game.SC2Replay", pb=2)
        self.assertEqual((status, data["rows"][0]["seconds"]), (200, -3))

    def test_compare_icons_of_different_races(self):
        r = FakeReplay(races=("Terran", "Protoss"))
        r.init(466, "SupplyDepot", pid=1, done=946)
        r.init(383, "Pylon", pid=2, done=783)
        with mock.patch.object(web, "_parsed", return_value=r.parse()):
            _, data = self.api("compare", a="game.SC2Replay", pa=1, b="game.SC2Replay", pb=2)
        row = data["rows"][0]
        self.assertEqual((row["name"], row["a"]["icon"], row["b"]["icon"]), ("Снабжение", "SupplyDepot", "Pylon"))

    def test_broken_file_does_not_hide_the_list(self):
        status, data = self.api("replays")
        self.assertEqual(status, 200)
        self.assertEqual([r["file"] for r in data["replays"]], ["game.SC2Replay"])
        self.assertIn("error", data["replays"][0])

    def test_files_outside_folder_are_refused(self):
        for name in ("../secret.SC2Replay", str(self.folder.parent / "secret.SC2Replay"), "none"):
            with self.subTest(name):
                self.assertEqual(self.api("replay", file=name)[0], 400)

    def test_icons(self):
        self.assertEqual(self.api("replays")[1]["icons"], ["Marine"])
        self.assertEqual(self.get("/icons/Marine.png"), (200, b"picture"))
        for path in ("/icons/Zealot.png", "/icons/../secret.png", "/icons/%2e%2e/secret.png"):
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)

    def test_bad_requests_explain_themselves(self):
        for path, query in (("state", {"file": "game.SC2Replay", "t": "abc"}),
                            ("state", {"file": "game.SC2Replay"}),
                            ("compare", {"a": "game.SC2Replay", "pa": 9, "b": "game.SC2Replay", "pb": 1})):
            with self.subTest(path=path, query=query):
                status, data = self.api(path, **query)
                self.assertEqual(status, 400)
                self.assertTrue(data["error"])

    def test_other_sites_are_refused(self):
        self.assertEqual(self.get("/api/replays", host="evil.example")[0], 403)
