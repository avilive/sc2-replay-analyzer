"""Каталог эталонов: хранение и запросы страницы."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from sc2build import web
from sc2build.reference import Catalog, Duplicate

from .fake import FakeReplay

INFO = dict(matchup="TvZ", pid=1, player="ByuN", opponent="Lambo", map="Tokamak LE",
            date="2026-01-31T10:00:00", version="5.0.17.98745")


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.replay = Path(tmp.name) / "a.SC2Replay"
        self.replay.write_bytes(b"first")
        self.catalog = Catalog(Path(tmp.name) / "reference")

    def test_empty_catalog_creates_nothing(self):
        self.assertEqual((self.catalog.builds(), self.catalog.files()), ([], {}))
        self.assertFalse(self.catalog.folder.exists())

    def test_same_name_adds_example_to_build(self):
        self.catalog.add(self.replay, name="2-1-1", note="описание", until=360, **INFO)
        self.replay.write_bytes(b"second")
        self.catalog.add(self.replay, name="2-1-1", **INFO)      # пустые поля не стирают прежние
        self.catalog.add(self.replay, name="2-1-1", **{**INFO, "matchup": "TvT"})
        self.assertEqual([(b["matchup"], b["note"], b["until"], len(b["examples"])) for b in self.catalog.builds()],
                         [("TvT", "", None, 1), ("TvZ", "описание", 360, 2)])
        self.assertEqual(len(self.catalog.files()), 2)

    def test_duplicate_is_refused_without_changes(self):
        self.catalog.add(self.replay, name="2-1-1", note="было", **INFO)
        with self.assertRaises(Duplicate):
            self.catalog.add(self.replay, name="2-1-1", note="стало", **INFO)
        self.assertEqual([b["note"] for b in self.catalog.builds()], ["было"])

    def test_replay_is_removed_with_its_last_example(self):
        first = self.catalog.add(self.replay, name="A", **INFO)
        second = self.catalog.add(self.replay, name="B", **INFO)
        self.assertTrue(self.catalog.delete(first))
        self.assertEqual(([b["name"] for b in self.catalog.builds()], len(self.catalog.files())), (["B"], 1))
        self.assertTrue(self.catalog.delete(second))
        self.assertEqual((self.catalog.builds(), self.catalog.files()), ([], {}))
        self.assertFalse(self.catalog.delete(second))
        self.assertTrue(self.replay.exists())


class Requests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / "replays"
        folder.mkdir()
        (folder / "game.SC2Replay").write_bytes(b"game")
        r = FakeReplay(races=("Terran", "Zerg"))
        r.init(466, "SupplyDepot", pid=1, done=946)
        parsed = r.parse()

        def read(path, mtime):
            if Path(path).read_bytes() == b"broken":
                raise ValueError("broken")
            return parsed
        for name, value in (("_parsed", read), ("_summary", lambda *a: {"date": "2026-01-31T10:00:00"})):
            patch = mock.patch.object(web, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.server = web.make_server(folder, 0, Path(tmp.name) / "icons", Path(tmp.name) / "reference",
                                      Path(tmp.name) / "settings.json")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None, kind="application/json", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(c.close)
        if data is None:
            c.request("GET", "/api/" + path)
        else:
            body = data if isinstance(data, bytes) else json.dumps(data)
            c.request("POST", "/api/" + path, body, {"Content-Type": kind, **headers})
        response = c.getresponse()
        body = response.read()
        return response.status, json.loads(body) if response.status != 403 else None

    def test_add_compare_delete(self):
        status, data = self.request("references/add", {
            "file": "game.SC2Replay", "pid": 1, "name": " 2-1-1 ", "until": "6:00", "event": "GSL"})
        build = data["builds"][0]
        example = build["examples"][0]
        self.assertEqual((status, build["name"], build["matchup"], build["until"]), (200, "2-1-1", "TvZ", 360))
        self.assertEqual((example["player"], example["opponent"], example["version"], example["missing"]),
                         ("P1", "P2", "5.0.17", False))
        status, data = self.request("compare?a=game.SC2Replay&pa=1&b=%s&pb=1" % example["file"])
        self.assertEqual((status, data["rows"][0]["seconds"], data["versions"]), (200, 0, ["5.0.17", "5.0.17"]))
        self.assertEqual(self.request("references/delete", {"id": example["id"]}), (200, {"builds": []}))
        self.assertEqual(self.request("references/delete", {"id": example["id"]})[0], 400)

    def test_upload_then_add(self):
        status, game = self.request("references/upload", b"from disk", "application/octet-stream")
        self.assertEqual((status, game["file"].split("/")[0]), (200, "upload"))
        self.assertEqual(self.request("references")[1], {"builds": []})     # до подтверждения не сохраняется
        status, data = self.request("references/add", {"file": game["file"], "pid": 2, "name": "Roach"})
        self.assertEqual((status, data["builds"][0]["matchup"]), (200, "ZvT"))

    def test_mistakes_are_explained(self):
        good = {"file": "game.SC2Replay", "pid": 1, "name": "2-1-1"}
        self.assertEqual(self.request("references/add", good)[0], 200)
        for change in ({}, {"name": " "}, {"name": "B", "until": "шесть"}, {"name": "B", "until": "0:00"},
                       {"name": "B", "pid": 7}, {"name": "B", "file": "../game.SC2Replay"},
                       {"name": "B", "file": "reference/../../replays/game.SC2Replay"}):
            with self.subTest(change):
                status, data = self.request("references/add", {**good, **change})
                self.assertEqual(status, 400)
                self.assertTrue(data["error"])
        self.assertEqual(self.request("references/add", b"[]")[0], 400)
        self.assertEqual(self.request("references/upload", b"broken", "application/octet-stream")[0], 400)
        self.assertEqual(len(self.request("references")[1]["builds"]), 1)

    def test_other_sites_cannot_change_anything(self):
        good = {"file": "game.SC2Replay", "pid": 1, "name": "2-1-1"}
        self.assertEqual(self.request("references/add", good, "text/plain")[0], 403)
        self.assertEqual(self.request("references/add", good, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.request("references/add", good, Host="evil.example")[0], 403)
        self.assertEqual(self.request("references")[1], {"builds": []})
