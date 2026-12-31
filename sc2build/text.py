"""Время и названия в том виде, в каком их видит человек."""
import re

from .gamedata import DISPLAY_NAMES, LOOPS_PER_SECOND

STATUS = {"lost": "отменено/уничтожено", "unfinished": "не завершено"}


def clock(frame):
    s = int(frame / LOOPS_PER_SECOND)
    return "%d:%02d" % (s // 60, s % 60)


def pretty(name):
    if name in DISPLAY_NAMES:
        return DISPLAY_NAMES[name]
    name = re.sub(r"([a-z])([A-Z0-9])", r"\1 \2", name)
    return name[0].upper() + name[1:]
