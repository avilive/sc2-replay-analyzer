"""Локальная страница: сервер на стандартной библиотеке, доступен только с этого компьютера."""
import hashlib
import json
import re
import sys
import tempfile
import webbrowser
from collections import Counter
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import sc2reader

from .compare import compare, milestones
from . import folders, icons, reference
from .gamedata import LOOPS_PER_SECOND, patch
from .parser import parse
from .state import canonical, snapshot
from .text import STATUS, clock, pretty

PAGE = Path(__file__).parent / "static" / "index.html"
MINUTE = 60 * LOOPS_PER_SECOND
MAX_UPLOAD = 20 * 1024 * 1024      # реплеи весят до пары мегабайт


class ApiError(Exception):
    """Понятная пользователю причина отказа."""


@lru_cache(maxsize=64)
def _parsed(path, mtime):
    return parse(path)


@lru_cache(maxsize=2000)
def _summary(path, mtime):
    r = sc2reader.load_replay(path, load_level=2)
    return {
        "map": r.map_name, "date": r.date.isoformat(), "seconds": int(r.frames / LOOPS_PER_SECOND),
        "length": clock(r.frames),
        "players": [{"pid": p.pid, "name": p.name, "race": p.play_race,
                     "result": p.result, "human": p.is_human} for p in r.players],
    }


class Library:
    def __init__(self, folder, catalog, uploads):
        self.folder, self.catalog, self.uploads = Path(folder), catalog, Path(uploads)

    def _files(self):
        return {f.name: f for f in self.folder.glob("*.SC2Replay")}

    def replays(self):
        result = []
        for name, f in self._files().items():
            try:
                result.append({"file": name, **_summary(str(f), f.stat().st_mtime)})
            except Exception as e:      # один битый файл не должен прятать остальные
                result.append({"file": name, "error": "не удалось прочитать: %s" % type(e).__name__})
        result.sort(key=lambda r: r.get("date", ""), reverse=True)
        return {"folder": str(self.folder.resolve()), "replays": result}

    def _find(self, name):
        """Свой реплей - просто имя файла, эталон - reference/имя, загруженный - upload/имя."""
        place, _, short = name.rpartition("/")
        files = {"": self._files, "reference": self.catalog.files,
                 "upload": lambda: {f.name: f for f in self.uploads.iterdir()}}.get(place, dict)()
        if short not in files:
            raise ApiError("Реплей не найден: %s" % name)
        return files[short]

    def _load(self, name):
        # имя ищем в списке папки, а не собираем путь: наружу из неё не выйти
        f = self._find(name)
        try:
            return _parsed(str(f), f.stat().st_mtime)
        except Exception as e:
            raise ApiError("Не удалось разобрать %s: %s" % (name, e))

    def _player(self, name, pid):
        replay = self._load(name)
        for p in replay.players:
            if str(p.pid) == pid:
                return replay, p
        raise ApiError("В %s нет игрока %s" % (name, pid))

    def replay(self, file):
        r = self._load(file)
        return {
            "file": file, "map": r.map_name, "version": r.version, "length": clock(r.frames),
            "seconds": int(r.frames / LOOPS_PER_SECOND),
            "players": [{
                "pid": p.pid, "name": p.name, "race": p.race, "result": p.result,
                "items": [{**_item(i), "name": pretty(i.name), "kind": i.kind, "count": i.count,
                           "cap": snapshot(p, i.start).supply_cap}
                          for i in p.items if i.kind != "other"],
            } for p in r.players],
        }

    def state(self, file, t):
        r = self._load(file)
        try:
            frame = min(max(float(t), 0) * LOOPS_PER_SECOND, r.frames)
        except ValueError:
            raise ApiError("Неверное время: %s" % t)
        return {"players": [_state(p, frame) for p in r.players]}

    def compare(self, a, pa, b, pb):
        (ra, x), (rb, y) = self._player(a, pa), self._player(b, pb)
        until = min(ra.frames, rb.frames)
        return {
            "until": int(until / LOOPS_PER_SECOND),
            "versions": [patch(ra.version), patch(rb.version)],
            "crossRace": x.race != y.race,
            "rows": [{
                "name": pretty(r.name), "number": r.number,
                "a": r.a and _item(r.a), "b": r.b and _item(r.b),
                "seconds": r.seconds_delta, "supply": r.supply_delta,
                "repeated": r.repeated, "worker": r.worker,
            } for r in compare(x, y) if r.start <= until],
            "minutes": [{"clock": clock(f), "seconds": round(f / LOOPS_PER_SECOND), "a": m, "b": n}
                        for f, (m, n) in milestones(x, y, until, MINUTE)],
        }

    def choose_folder(self, settings):
        """Окно выбора папки открывается на этом же компьютере, поэтому путь со страницы не принимаем."""
        try:
            folder = folders.choose(self.folder.resolve())
        except folders.DialogError as e:
            raise ApiError(str(e))
        if folder is None:
            return {"changed": False}
        self.folder = folder
        try:
            folders.remember(folder, settings)
        except OSError:
            pass        # папка открыта, просто не запомнится до следующего запуска
        return {"changed": True}

    # --- Эталоны ---
    def references(self):
        files = self.catalog.files()
        return {"builds": [{
            "id": b["id"], "name": b["name"], "matchup": b["matchup"], "note": b["note"], "until": b["until"],
            "examples": [{**{k: e[k] for k in ("id", "pid", "player", "opponent", "map", "date", "event")},
                          "file": "reference/" + e["file"], "version": patch(e["version"]),
                          "missing": e["file"] not in files} for e in b["examples"]],
        } for b in self.catalog.builds()]}

    def upload(self, body):
        """Реплей с диска ждёт во временной папке, пока его не добавят в эталоны."""
        f = self.uploads / (hashlib.sha256(body).hexdigest()[:16] + ".SC2Replay")
        f.write_bytes(body)
        try:
            return self.replay("upload/" + f.name)
        except ApiError:
            f.unlink(missing_ok=True)
            raise ApiError("Этот файл не удалось прочитать как реплей StarCraft II.")

    def add_reference(self, data):
        file, name = _text(data, "file"), _text(data, "name")
        if not name:
            raise ApiError("Укажите название билда.")
        replay, player = self._player(file, _text(data, "pid"))
        if len(replay.players) != 2:
            raise ApiError("Эталоном может быть только партия один на один.")
        opponent = next(p for p in replay.players if p is not player)
        source = self._find(file)
        try:
            self.catalog.add(
                source, name=name, matchup="%sv%s" % (player.race[0], opponent.race[0]),
                pid=player.pid, player=player.name, opponent=opponent.name, map=replay.map_name,
                date=_summary(str(source), source.stat().st_mtime)["date"], version=replay.version,
                event=_text(data, "event"), note=_text(data, "note"), until=_until(_text(data, "until")))
        except reference.Duplicate:
            raise ApiError("Этот игрок из этой партии уже есть в билде «%s»." % name)
        return self.references()

    def delete_reference(self, data):
        if not self.catalog.delete(_text(data, "id")):
            raise ApiError("Такого эталона уже нет.")
        return self.references()


def _text(data, key):
    value = data.get(key)
    return "" if value is None else str(value).strip()


def _until(text):
    if not text:
        return None
    m = re.fullmatch(r"(\d{1,2}):([0-5]\d)", text)
    if not m or text in ("0:00", "00:00"):
        raise ApiError("Время задаётся как мин:сек, например 6:00.")
    return int(m.group(1)) * 60 + int(m.group(2))


def _item(i):
    return {"start": i.start / LOOPS_PER_SECOND, "clock": clock(i.start), "supply": int(i.supply),
            "approx": i.approx, "note": STATUS.get(i.status, ""),
            "icon": i.name if i.kind == "upgrade" else icons.icon_name(canonical(i.name))}


def _tiles(counter):
    """[название, количество, иконка] в постоянном порядке."""
    def place(name):
        icon = icons.icon_name(name)
        return icons.ORDER.get(icon, len(icons.ORDER)), name
    return [[pretty(n), counter[n], icons.icon_name(n)] for n in sorted(counter, key=place) if counter[n] > 0]


def _state(p, frame):
    s = snapshot(p, frame)
    worker = {"Terran": "SCV", "Zerg": "Drone", "Protoss": "Probe"}.get(p.race, "SCV")
    units = s.army + s.support + Counter({worker: s.workers, "MULE": s.mules, "Larva": s.larvae})
    return {
        "pid": p.pid, "supply": int(s.supply), "cap": s.supply_cap,
        "workers": s.workers, "workersWip": s.workers_wip, "mules": s.mules,
        "armySupply": s.army_supply, "units": _tiles(units),
        "unitsWip": _tiles(s.army_wip + s.support_wip + Counter({worker: s.workers_wip})),
        "larvae": s.larvae if p.race == "Zerg" else None,
        "buildings": _tiles(sum(s.buildings.values(), Counter())),
        "buildingsWip": [[pretty(n), clock(d) if d else None, icons.icon_name(n)] for n, d in s.buildings_wip],
        "upgrades": [[pretty(n), clock(d), n] for n, d in s.upgrades],
        "upgradesWip": [[pretty(n), int(100 * (frame - a) / (d - a)) if d else None,
                         clock(d) if d else None, n] for n, a, d in s.upgrades_wip],
    }


class _Server(ThreadingHTTPServer):
    # в Windows иначе две копии программы молча займут один порт
    allow_reuse_address = sys.platform != "win32"

    def server_close(self):
        super().server_close()
        self.uploads.cleanup()


def make_server(folder, port, icon_folder=icons.FOLDER, reference_folder=reference.FOLDER,
                settings=folders.SETTINGS):
    icon_files = icons.available(icon_folder)
    uploads = tempfile.TemporaryDirectory(prefix="sc2build-", ignore_cleanup_errors=True)
    library = Library(folder, reference.Catalog(reference_folder), uploads.name)
    routes = {"/api/replays": (lambda: {**library.replays(), "icons": sorted(icon_files)}, ()),
              "/api/replay": (library.replay, ("file",)),
              "/api/state": (library.state, ("file", "t")),
              "/api/compare": (library.compare, ("a", "pa", "b", "pb")),
              "/api/references": (library.references, ())}
    changes = {"/api/references/add": library.add_reference,
               "/api/references/delete": library.delete_reference,
               "/api/folder/choose": lambda data: library.choose_folder(settings)}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not self.local():
                return self.reply(403, "text/plain", b"forbidden")
            url = urlsplit(self.path)
            if url.path == "/":
                return self.reply(200, "text/html", PAGE.read_bytes())
            name = url.path.removeprefix("/icons/").removesuffix(".png")
            if name in icon_files:
                return self.reply(200, "image/png", (Path(icon_folder) / (name + ".png")).read_bytes(),
                                  cache="max-age=3600")
            if url.path not in routes:
                return self.json(404, {"error": "Нет такой страницы"})
            action, names = routes[url.path]
            query = parse_qs(url.query)
            try:
                missing = [n for n in names if n not in query]
                if missing:
                    raise ApiError("Не хватает параметров: " + ", ".join(missing))
                self.json(200, action(*(query[n][0] for n in names)))
            except ApiError as e:
                self.json(400, {"error": str(e)})

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if not size.isdecimal() or int(size) > MAX_UPLOAD:
                return self.json(400, {"error": "Файл слишком большой для реплея."})
            body = self.rfile.read(int(size))
            # форма на чужом сайте не может прислать такой тип без разрешения, а мы его не даём
            kind = self.headers.get("Content-Type", "").split(";")[0]
            origin = self.headers.get("Origin")
            if (not self.local() or origin and origin != "http://" + self.headers["Host"]
                    or kind not in ("application/json", "application/octet-stream")):
                return self.reply(403, "text/plain", b"forbidden")
            path = urlsplit(self.path).path
            try:
                if path == "/api/references/upload":
                    return self.json(200, library.upload(body))
                if path not in changes:
                    return self.json(404, {"error": "Нет такой страницы"})
                try:
                    data = json.loads(body)
                except ValueError:
                    data = None
                if not isinstance(data, dict):
                    raise ApiError("Неверный запрос.")
                self.json(200, changes[path](data))
            except ApiError as e:
                self.json(400, {"error": str(e)})

        def local(self):
            """Чужой сайт не доберётся до данных через подмену DNS."""
            return self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

        def json(self, code, data):
            self.reply(code, "application/json", json.dumps(data, ensure_ascii=False).encode("utf-8"))

        def reply(self, code, kind, body, cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", kind if kind == "image/png" else kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    try:
        server = _Server(("127.0.0.1", port), Handler)
    except OSError:
        uploads.cleanup()
        raise
    server.uploads = uploads
    return server


def serve(folder, port, open_browser):
    if folder is None:
        folder = folders.remembered()       # может не существовать: папку выберут на странице
    elif not Path(folder).is_dir():
        sys.exit("Папка не найдена: %s" % folder)
    icons.ensure()
    try:
        server = make_server(folder, port)
    except OSError:
        sys.exit("Порт %d занят. Укажите другой: --port %d" % (port, port + 1))
    url = "http://127.0.0.1:%d/" % server.server_port
    print("Страница: %s\nОстановить: Ctrl+C" % url, flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
