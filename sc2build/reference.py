"""Каталог эталонных билдов: реплеи в папке reference и описание к ним в SQLite.

Билд (например, "2-1-1") - это имя и матчап; у него может быть несколько исполнений,
каждое - игрок в конкретном реплее. Реплей копируется в папку каталога, поэтому исходный
файл можно удалить. Сам билд-ордер в базе не хранится: он каждый раз берётся из реплея,
и исправления в расчёте действуют и на эталоны.
"""
import hashlib
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

FOLDER = Path(__file__).parent.parent / "reference"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS build (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    matchup TEXT NOT NULL,              -- со стороны исполнителя: TvZ
    note TEXT NOT NULL DEFAULT '',
    until INTEGER,                      -- до какой секунды билд имеет смысл
    UNIQUE (name, matchup)
);
CREATE TABLE IF NOT EXISTS example (
    id INTEGER PRIMARY KEY,
    build_id INTEGER NOT NULL REFERENCES build(id),
    file TEXT NOT NULL,
    pid INTEGER NOT NULL,
    player TEXT NOT NULL,
    opponent TEXT NOT NULL,
    map TEXT NOT NULL,
    date TEXT NOT NULL,
    version TEXT NOT NULL,
    event TEXT NOT NULL DEFAULT '',
    UNIQUE (build_id, file, pid)
);
"""


class Duplicate(Exception):
    """Такое исполнение в этом билде уже есть."""


class Catalog:
    def __init__(self, folder=FOLDER):
        self.folder = Path(folder)
        self.path = self.folder / "catalog.db"

    @contextmanager
    def _open(self):
        # соединение на каждый запрос: сервер отвечает из разных потоков
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.executescript(_SCHEMA)
            yield db

    def files(self):
        return {f.name: f for f in self.folder.glob("*.SC2Replay")}

    def builds(self):
        if not self.path.is_file():
            return []
        with self._open() as db:
            builds = {b["id"]: {**dict(b), "examples": []}
                      for b in db.execute("SELECT * FROM build ORDER BY matchup, name")}
            for e in db.execute("SELECT * FROM example ORDER BY date DESC, id"):
                builds[e["build_id"]]["examples"].append(dict(e))
        return list(builds.values())

    def add(self, source, *, name, matchup, pid, player, opponent, map, date, version,
            event="", note="", until=None):
        """Добавить исполнение; билд с таким именем и матчапом дополняется, а не создаётся заново."""
        source = Path(source)
        self.folder.mkdir(parents=True, exist_ok=True)
        # имя по содержимому: один реплей не хранится дважды, одноимённые не затирают друг друга
        file = hashlib.sha256(source.read_bytes()).hexdigest()[:16] + ".SC2Replay"
        with self._open() as db:
            db.execute("INSERT OR IGNORE INTO build (name, matchup) VALUES (?, ?)", (name, matchup))
            build = db.execute("SELECT id FROM build WHERE name = ? AND matchup = ?",
                               (name, matchup)).fetchone()["id"]
            if note:
                db.execute("UPDATE build SET note = ? WHERE id = ?", (note, build))
            if until:
                db.execute("UPDATE build SET until = ? WHERE id = ?", (until, build))
            try:
                example = db.execute(
                    "INSERT INTO example (build_id, file, pid, player, opponent, map, date, version, event)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (build, file, pid, player, opponent, map, date, version, event)).lastrowid
            except sqlite3.IntegrityError:
                raise Duplicate
            if not (self.folder / file).is_file():
                shutil.copyfile(source, self.folder / file)
        return example

    def delete(self, example):
        """Убрать исполнение; пустой билд и никому не нужный реплей уходят вместе с ним."""
        if not self.path.is_file():
            return False
        with self._open() as db:
            row = db.execute("SELECT * FROM example WHERE id = ?", (example,)).fetchone()
            if not row:
                return False
            db.execute("DELETE FROM example WHERE id = ?", (example,))
            db.execute("DELETE FROM build WHERE id = ? AND id NOT IN (SELECT build_id FROM example)",
                       (row["build_id"],))
            unused = not db.execute("SELECT 1 FROM example WHERE file = ?", (row["file"],)).fetchone()
        if unused:
            (self.folder / row["file"]).unlink(missing_ok=True)
        return True
