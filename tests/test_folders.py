"""Выбор папки с реплеями на странице."""
import http.client
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from sc2build import folders, web


class Memory(unittest.TestCase):
    def test_last_choice_is_used_while_it_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings, chosen = Path(tmp) / "settings.json", Path(tmp) / "Мои игры"
            self.assertEqual(folders.remembered(settings), folders.DEFAULT)
            chosen.mkdir()
            folders.remember(chosen, settings)
            self.assertEqual(folders.remembered(settings), chosen)
            chosen.rmdir()
            self.assertEqual(folders.remembered(settings), folders.DEFAULT)
            settings.write_text("мусор", "utf-8")
            self.assertEqual(folders.remembered(settings), folders.DEFAULT)


class Dialog(unittest.TestCase):
    def answer(self, code, text):
        return mock.patch.object(folders.subprocess, "run",
                                 return_value=subprocess.CompletedProcess([], code, text, ""))

    def test_answers(self):
        with self.answer(0, "D:/Мои игры\n"):
            self.assertEqual(folders.choose("."), Path("D:/Мои игры"))
        with self.answer(0, "\n"):
            self.assertIsNone(folders.choose("."))
        with self.answer(1, ""), self.assertRaises(folders.DialogError):
            folders.choose(".")

    def test_second_window_is_not_opened(self):
        with folders._busy, self.assertRaises(folders.DialogError):
            folders.choose(".")


class Page(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("old", "new"):
            (self.root / name).mkdir()
            (self.root / name / (name + ".SC2Replay")).write_bytes(b"")
        self.server = web.make_server(self.root / "old", 0, self.root / "icons", self.root / "reference",
                                      self.root / "settings.json")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, kind="application/json"):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, "{}" if method == "POST" else None, {"Content-Type": kind})
        response = c.getresponse()
        return response.status, response.read()

    def files(self):
        return [r["file"] for r in json.loads(self.request("GET", "/api/replays")[1])["replays"]]

    def test_choice_switches_folder_and_is_remembered(self):
        with mock.patch.object(folders, "choose", return_value=None):
            self.assertEqual(json.loads(self.request("POST", "/api/folder/choose")[1]), {"changed": False})
        self.assertEqual(self.files(), ["old.SC2Replay"])
        with mock.patch.object(folders, "choose", return_value=self.root / "new"):
            self.assertEqual(json.loads(self.request("POST", "/api/folder/choose")[1]), {"changed": True})
        self.assertEqual(self.files(), ["new.SC2Replay"])
        self.assertEqual(folders.remembered(self.root / "settings.json"), self.root / "new")

    def test_failures(self):
        with mock.patch.object(folders, "choose", side_effect=folders.DialogError("занято")) as choose:
            status, body = self.request("POST", "/api/folder/choose")
            self.assertEqual((status, json.loads(body)["error"]), (400, "занято"))
            self.assertEqual(self.request("POST", "/api/folder/choose", "text/plain")[0], 403)
            self.assertEqual(choose.call_count, 1)      # чужой сайт окно не откроет
