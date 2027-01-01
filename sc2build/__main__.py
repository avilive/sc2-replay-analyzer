"""Консоль: python -m sc2build show|state <реплей> | compare <реплей> [реплей] | check <файл или папка> | web [папка] | icons [папка игры]"""
import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from . import icons
from .compare import compare as match_builds, milestones
from .gamedata import BUILDING_GROUP_ORDER, LOOPS_PER_SECOND, SUPPLY_LIMIT
from .parser import parse
from .state import snapshot
from .text import STATUS, clock, pretty
from .web import serve


def parse_clock(text):
    m = re.fullmatch(r"(?:(\d+):)?(\d+)", text)
    if not m:
        raise argparse.ArgumentTypeError("время задаётся как мин:сек, например 5:00")
    return (int(m.group(1) or 0) * 60 + int(m.group(2))) * LOOPS_PER_SECOND


def load(args):
    if not Path(args.replay).is_file():
        sys.exit("Файл не найден: %s" % args.replay)
    r = parse(args.replay)
    if args.player and not any(args.player in (str(p.pid), p.name) for p in r.players):
        sys.exit("Нет такого игрока. Есть: " + ", ".join("%d %s" % (p.pid, p.name) for p in r.players))
    return r


def chosen(replay, args):
    return [p for p in replay.players if not args.player or args.player in (str(p.pid), p.name)]


def listed(counter):
    return ", ".join("%s x%d" % (pretty(n), c) for n, c in counter.most_common())


def state(args):
    r = load(args)
    if args.time > r.frames:
        sys.exit("Партия закончилась в %s, это раньше заданного времени." % clock(r.frames))
    print("%s | версия %s | состояние на %s из %s" % (
        r.map_name, r.version, clock(args.time), clock(r.frames)))
    for p in chosen(r, args):
        s = snapshot(p, args.time)
        print("\nИгрок %d: %s (%s)" % (p.pid, p.name, p.race))
        rows = [("Лимит", "%d/%d" % (s.supply, s.supply_cap))]
        extra = []
        if s.workers_wip:
            extra.append("строится %d" % s.workers_wip)
        if s.mules:
            extra.append("MULE %d" % s.mules)
        rows.append(("Рабочие", "%d%s" % (s.workers, " (%s)" % ", ".join(extra) if extra else "")))
        rows.append(("Армия", "%s (лимит %g)" % (listed(s.army), s.army_supply) if s.army else "нет"))
        if s.army_wip:
            rows.append(("  строится", listed(s.army_wip)))
        if p.race == "Zerg":
            rows.append(("Оверлорды", listed(s.support) or "нет"))
            if s.support_wip:
                rows.append(("  строится", listed(s.support_wip)))
            rows.append(("Личинки", str(s.larvae)))
        for group in BUILDING_GROUP_ORDER:
            if group in s.buildings:
                rows.append((group, listed(s.buildings[group])))
        if s.buildings_wip:
            rows.append(("  строится", ", ".join(
                "%s (%s)" % (pretty(n), "до " + clock(d) if d else "не достроено")
                for n, d in s.buildings_wip)))
        rows.append(("Улучшения", ", ".join(
            "%s (%s)" % (pretty(n), clock(d)) for n, d in s.upgrades) or "нет"))
        if s.upgrades_wip:
            rows.append(("  в работе", ", ".join(
                "%s (%d%%, до %s)" % (pretty(n), 100 * (args.time - a) / (d - a), clock(d)) if d
                else "%s (с %s, не завершено)" % (pretty(n), clock(a))
                for n, a, d in s.upgrades_wip)))
        for title, text in rows:
            print("  %-13s %s" % (title, text))


def show(args):
    r = load(args)
    print("%s | версия %s | длительность %s" % (r.map_name, r.version, clock(r.frames)))
    for p in chosen(r, args):
        print("\nИгрок %d: %s (%s), результат: %s" % (p.pid, p.name, p.race, p.result or "неизвестен"))
        print("%6s  %7s  %s" % ("Время", "Лимит", "Действие"))
        for it in p.items:
            if args.until and it.start > args.until:
                break
            if it.kind == "other" and not args.all or it.kind == "worker" and args.no_workers:
                continue
            note = STATUS.get(it.status, "")
            if it.approx:
                note = "время завершения, начало неизвестно"
            print("%6s  %3d/%-3d  %s%s%s" % (
                clock(it.start), int(it.supply), snapshot(p, it.start).supply_cap, pretty(it.name),
                " x%d" % it.count if it.count > 1 else "",
                "  (%s)" % note if note else ""))


def pick_players(replays, wanted):
    """Кого сравнивать: названных, обоих из одной партии или общего игрока двух партий."""
    def listing():
        return "\n".join("  %s: %s" % (Path(r.path).name, ", ".join(
            "%d %s (%s)" % (p.pid, p.name, p.race) for p in r.players)) for r in replays)

    def find(replay, who):
        for p in replay.players:
            if who in (str(p.pid), p.name):
                return p
        sys.exit("В %s нет игрока %s.\n%s" % (Path(replay.path).name, who, listing()))

    first, second = replays[0], replays[-1]
    if wanted:
        return find(first, wanted[0]), find(second, wanted[1])
    if len(replays) == 1:
        if len(first.players) != 2:
            sys.exit("В партии не два игрока, укажите их через -p.\n" + listing())
        return tuple(first.players)
    common = {p.name for p in first.players if p.is_human} & {p.name for p in second.players if p.is_human}
    if len(common) != 1:
        sys.exit("Непонятно, кого сравнивать. Укажите игроков, например: -p 1 2\n" + listing())
    name = common.pop()
    return find(first, name), find(second, name)


def signed_clock(seconds):
    return "%s%d:%02d" % ("-" if seconds < 0 else "+" if seconds else " ",
                          abs(seconds) // 60, abs(seconds) % 60)


def compare(args):
    if len(args.replays) > 2:
        sys.exit("Сравнить можно один или два реплея.")
    replays = []
    for path in args.replays:
        if not Path(path).is_file():
            sys.exit("Файл не найден: %s" % path)
        replays.append(parse(path))
    a, b = pick_players(replays, args.players)
    until = min(r.frames for r in replays)
    if args.until and args.until > until:
        print("Сравнение до %s: дальше одна из партий уже закончилась." % clock(until))
    elif args.until:
        until = args.until

    for label, p, r in (("A", a, replays[0]), ("B", b, replays[-1])):
        print("%s: %s (%s), %s, результат: %s, длительность %s" % (
            label, p.name, p.race, r.map_name, p.result or "неизвестен", clock(r.frames)))
    print("Разница = B минус A: плюс значит, что B сделал позже или при большем лимите.")
    if a.race != b.race:
        print("Расы разные: попарно сопоставлены только базы, газ, снабжение и рабочие.")

    rows = [r for r in match_builds(a, b) if r.start <= until]
    shown = [r for r in rows if (args.units or not r.repeated) and (args.workers or not r.worker)]
    numbered = {r.name for r in shown if r.number > 1}
    print("\n%-32s %-13s  %-13s  %-13s" % ("", "      A", "      B", "   Разница"))
    print("%-32s %6s %5s   %6s %5s   %6s %5s" % ("Действие", *("время", "лимит") * 3))
    for r in shown:
        title = pretty(r.name) + (" #%d" % r.number if r.number and r.name in numbered else "")
        cells = []
        for it in (r.a, r.b):
            cells += [("~" if it.approx else "") + clock(it.start), int(it.supply)] if it else ["-", ""]
        delta = [signed_clock(r.seconds_delta), "%+d" % r.supply_delta] if r.comparable else ["", ""]
        notes = ["%s: %s" % (label, STATUS[it.status]) for label, it in (("A", r.a), ("B", r.b))
                 if it and it.status in STATUS]
        print(("%-32s %6s %5s   %6s %5s   %6s %5s  %s" % (
            title, *cells, *delta, "; ".join(notes))).rstrip())

    both = sum(1 for r in shown if r.a and r.b)
    print("\nЕсть у обоих: %d, только у A: %d, только у B: %d" % (
        both, sum(1 for r in shown if not r.b), sum(1 for r in shown if not r.a)))
    hidden = []
    if not args.units and any(r.repeated for r in rows):
        hidden.append("повторные юниты (--units)")
    if not args.workers and any(r.worker for r in rows):
        hidden.append("рабочие (--workers)")
    if hidden:
        print("Скрыты: " + ", ".join(hidden))

    points = milestones(a, b, until, 60 * LOOPS_PER_SECOND)
    if points:
        print("\n%-6s %-19s %-19s %-19s %-15s" % ("Время", "Лимит", "Рабочие", "Лимит армии", "Базы"))
        for frame, (x, y) in points:
            print(("%-6s " % clock(frame) + " ".join(
                "%-19s" % ("%5g %5g  %+5g" % (m, n, n - m)) for m, n in zip(x, y))).rstrip())
        print("В каждом столбце: A, B, разница.")


def check(args):
    """Сверка с независимыми данными реплея: статистикой лимита и командами игрока."""
    path = Path(args.path)
    files = sorted(path.glob("*.SC2Replay")) if path.is_dir() else [path]
    total, exact = 0, 0
    state_total, state_diffs = Counter(), defaultdict(list)
    anchored, loose, unknown, no_supply = Counter(), defaultdict(list), Counter(), set()
    for f in files:
        try:
            r = parse(f)
        except Exception as e:
            print("ОШИБКА %s: %s: %s" % (f.name, type(e).__name__, e))
            continue
        for p in r.players:
            no_supply |= p.unknown_supply
            diffs = [(p.supply_at(fr) - food, fr) for fr, food in p.stats]
            ok = sum(1 for d, _ in diffs if d == 0)
            total, exact = total + len(diffs), exact + ok
            top = max(diffs, key=lambda d: abs(d[0]), default=(0, 0))
            print("%-34s %-14s %-8s лимит совпал %3d/%3d, макс. расхождение %+g на %s" % (
                f.name[:34], p.name[:14], p.race, ok, len(diffs), top[0], clock(top[1])))
            for e in p.game_stats:
                s = snapshot(p, e.frame)
                army = sum(p.minerals.get(n, 0) * c for n, c in s.army.items())
                for what, delta in (
                        ("рабочие", s.workers - e.workers_active_count),
                        ("потолок лимита", s.supply_cap - min(SUPPLY_LIMIT, e.food_made)),
                        ("армия (по цене)", army - e.minerals_used_current_army)):
                    state_total[what] += 1
                    if delta:
                        state_diffs[what].append("%s %s %s %+g" % (f.stem, p.name, clock(e.frame), delta))
            # Найм обязан начаться либо по команде, либо сразу за предыдущим в том же здании.
            finished = defaultdict(list)
            for it in p.raw_items:
                if it.producer:
                    finished[it.producer].append(it.done)
            frames = defaultdict(list)
            for fr, name in p.commands:
                frames[name].append(fr)
            for it in p.raw_items:
                if it.approx:
                    unknown[it.name] += 1
                if it.approx or it.kind not in ("unit", "worker") or not it.producer or not p.is_human:
                    continue
                stem = it.name.replace("Fighter", "")
                cmds = [c for n, fs in frames.items() if n.endswith(stem) for c in fs]
                gaps = [it.start - c for c in cmds] + [it.start - d for d in finished[it.producer]]
                gap = min(gaps, key=abs, default=None)
                if gap is not None and abs(gap) <= 4:
                    anchored[it.name] += 1
                else:
                    loose[it.name].append(gap)
    print("\nЛимит: точное совпадение %d из %d замеров (%.1f%%)" % (exact, total, 100 * exact / max(total, 1)))
    for what, n in state_total.items():
        bad = state_diffs[what]
        print("Состояние, %s: совпало %d из %d (%.1f%%)" % (what, n - len(bad), n, 100 * (n - len(bad)) / n))
        for line in bad[:args.details]:
            print("  расхождение:", line)
    a, l = sum(anchored.values()), sum(map(len, loose.values()))
    print("Начало найма подтверждено (±4 цикла, 0.2 с): %d из %d (%.1f%%)" % (a, a + l, 100 * a / max(a + l, 1)))
    for n, g in sorted(loose.items(), key=lambda x: -len(x[1])):
        print("  не подтверждено %s: %d из %d, отклонения %s" % (n, len(g), len(g) + anchored[n], Counter(g).most_common(6)))
    if no_supply:
        print("Нет лимита в справочнике:", sorted(no_supply))
    if unknown:
        print("Начало неизвестно:", dict(unknown))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="sc2build", description="Билд-ордер из реплея StarCraft II")
    sub = ap.add_subparsers(required=True)
    s = sub.add_parser("show", help="показать билд-ордер")
    s.add_argument("replay")
    s.add_argument("-p", "--player", help="номер или имя игрока")
    s.add_argument("-u", "--until", type=parse_clock, help="до какого времени, например 5:00")
    s.add_argument("--no-workers", action="store_true", help="скрыть рабочих")
    s.add_argument("--all", action="store_true", help="показать и опухоли слизи")
    s.set_defaults(run=show)
    t = sub.add_parser("state", help="показать состояние на момент времени")
    t.add_argument("replay")
    t.add_argument("time", type=parse_clock, help="время по часам игры, например 5:00")
    t.add_argument("-p", "--player", help="номер или имя игрока")
    t.set_defaults(run=state)
    m = sub.add_parser("compare", help="сравнить два билда из одной или двух партий")
    m.add_argument("replays", nargs="+", metavar="replay", help="один или два реплея")
    m.add_argument("-p", "--players", nargs=2, metavar=("A", "B"), help="номера или имена игроков")
    m.add_argument("-u", "--until", type=parse_clock, help="до какого времени, например 5:00")
    m.add_argument("--units", action="store_true", help="все юниты, а не только первый каждого типа")
    m.add_argument("--workers", action="store_true", help="показать рабочих")
    m.set_defaults(run=compare)
    c = sub.add_parser("check", help="сверить расчёт с данными реплея")
    c.add_argument("path")
    c.add_argument("--details", type=int, default=0, metavar="N",
                   help="показать до N расхождений по каждому показателю состояния")
    c.set_defaults(run=check)
    w = sub.add_parser("web", help="открыть страницу в браузере")
    w.add_argument("folder", nargs="?", help="папка с реплеями, по умолчанию последняя выбранная на странице или replays")
    w.add_argument("--port", type=int, default=8765)
    w.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    w.set_defaults(run=lambda a: serve(a.folder, a.port, not a.no_browser))
    i = sub.add_parser("icons", help="заново извлечь иконки из установленной игры")
    i.add_argument("game", nargs="?", help="папка StarCraft II, если не найдена сама")
    i.set_defaults(run=lambda a: icons.run(a.game))
    args = ap.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
