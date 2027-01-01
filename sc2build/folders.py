"""Папка с реплеями: окно выбора и память о последнем выборе."""
import json
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parent.parent
SETTINGS = ROOT / "settings.json"
DEFAULT = ROOT / "replays"

# Окно живёт в отдельном процессе: tkinter работает только в главном потоке, а сервер отвечает из других.
_DIALOG = """
import sys, tkinter
from tkinter import filedialog
try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)   # иначе на масштабе больше 100% окно размыто
except (AttributeError, OSError):
    pass
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)                    # иначе окно откроется позади браузера
print(filedialog.askdirectory(parent=root, initialdir=sys.argv[1], mustexist=True, title="Папка с реплеями"))
"""
_busy = threading.Lock()


class DialogError(Exception):
    """Окно выбора не открылось."""


def choose(start):
    """Папка, выбранная пользователем, или None, если окно закрыли."""
    if not _busy.acquire(blocking=False):
        raise DialogError("Окно выбора папки уже открыто, посмотрите на панели задач.")
    try:
        done = subprocess.run([sys.executable, "-X", "utf8", "-c", _DIALOG, str(start)],
                              capture_output=True, encoding="utf-8",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    finally:
        _busy.release()
    if done.returncode:
        raise DialogError("Не удалось открыть окно выбора папки.")
    return Path(done.stdout.strip()) if done.stdout.strip() else None


def remembered(settings=SETTINGS):
    """Последняя выбранная папка; если её нет или она пропала - replays рядом с программой."""
    try:
        folder = Path(json.loads(Path(settings).read_text("utf-8"))["folder"])
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT
    return folder if folder.is_dir() else DEFAULT


def remember(folder, settings=SETTINGS):
    Path(settings).write_text(json.dumps({"folder": str(folder)}, ensure_ascii=False), "utf-8")
