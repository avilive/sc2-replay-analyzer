"""Иконки юнитов и зданий из установленной игры.

Графика принадлежит Blizzard, поэтому в репозиторий она не входит: каждый извлекает её
из своей копии игры в локальную папку icons.
"""
import io
import re
import sys
from pathlib import Path

from PIL import Image

from .casc import CascError, Storage

FOLDER = Path(__file__).parent.parent / "icons"

UNITS = {
    "terran": "SCV MULE Marine Marauder Reaper Ghost Hellion Hellbat WidowMine Cyclone SiegeTank "
              "Thor Viking Medivac Liberator Banshee Raven Battlecruiser",
    "zerg": "Larva Drone Overlord Overseer Queen Zergling Baneling Roach Ravager Hydralisk Lurker "
            "Mutalisk Corruptor BroodLord Infestor SwarmHost Viper Ultralisk",
    "protoss": "Probe Zealot Stalker Sentry Adept HighTemplar DarkTemplar Archon Observer WarpPrism "
               "Immortal Colossus Disruptor Phoenix VoidRay Oracle Tempest Carrier Mothership",
}
BUILDINGS = {
    "terran": "CommandCenter OrbitalCommand PlanetaryFortress SupplyDepot Refinery Barracks Factory "
              "Starport EngineeringBay Armory GhostAcademy FusionCore Bunker MissileTurret SensorTower "
              "Reactor TechLab",
    "zerg": "Hatchery Lair Hive Extractor SpawningPool EvolutionChamber RoachWarren BanelingNest "
            "HydraliskDen LurkerDen Spire GreaterSpire InfestationPit UltraliskCavern NydusNetwork "
            "SpineCrawler SporeCrawler",
    "protoss": "Nexus Pylon Assimilator Gateway WarpGate Forge CyberneticsCore TwilightCouncil "
               "RoboticsFacility RoboticsBay Stargate FleetBeacon TemplarArchive DarkShrine "
               "PhotonCannon ShieldBattery",
}
# Файлы, названные в игре не так, как сам объект.
FILE_NAMES = {
    "Hellbat": "btn-unit-terran-hellionbattlemode",
    "VoidRay": "btn-unit-protoss-warpray",
    "OrbitalCommand": "btn-techupgrade-terran-orbitalcommand",
    "SensorTower": "btn-building-terran-sensordome",
    "RoboticsBay": "btn-building-protoss-roboticssupportbay",
    "TemplarArchive": "btn-building-protoss-templararchives",
}

# Порядок на странице постоянный: значки не должны прыгать, когда меняется количество.
ORDER = {name: i for i, name in enumerate(
    " ".join([*UNITS.values(), *BUILDINGS.values()]).split())}


def icon_name(name):
    """Пристройки разных зданий выглядят одинаково: Barracks Reactor -> Reactor."""
    m = re.fullmatch(r".*(Reactor|TechLab)", name)
    return m.group(1) if m else name


def available(folder=FOLDER):
    return {f.stem for f in Path(folder).glob("*.png")}


def find_game():
    """Папка игры из файла, который сама игра оставляет в документах."""
    info = Path.home() / "Documents" / "StarCraft II" / "ExecuteInfo.txt"
    if info.is_file():
        m = re.search(r"executable\s*=\s*(.+)", info.read_text("utf-8", errors="replace"))
        if m and len(Path(m.group(1).strip()).parents) > 2:
            return Path(m.group(1).strip()).parents[2]
    return Path("C:/Program Files (x86)/StarCraft II")


def extract(game=None, folder=FOLDER):
    storage = Storage(game or find_game())
    folder.mkdir(parents=True, exist_ok=True)
    done, missing = 0, []
    for kind, races in (("unit", UNITS), ("building", BUILDINGS)):
        for race, names in races.items():
            for name in names.split():
                file = FILE_NAMES.get(name, "btn-%s-%s-%s" % (kind, race, name.lower()))
                try:
                    data = storage.read("assets/textures/%s.dds" % file)
                    Image.open(io.BytesIO(data)).convert("RGBA").save(folder / (name + ".png"))
                    done += 1
                except (CascError, OSError) as e:
                    missing.append("%s (%s)" % (name, e))
    return done, missing


def ensure():
    """При первом запуске страницы; без игры на компьютере страница покажет названия."""
    if available():
        return
    print("Первый запуск: беру иконки из установленной игры…", flush=True)
    try:
        extract()
    except (CascError, OSError) as e:
        print("Иконок не будет, вместо них названия: %s" % e)


def run(game):
    print("Читаю файлы игры, это займёт до минуты…", flush=True)
    try:
        done, missing = extract(game)
    except (CascError, OSError) as e:
        sys.exit("Иконки не извлечены: %s\nПапку игры можно указать: icons \"путь к StarCraft II\"" % e)
    print("Готово: %d иконок в %s" % (done, FOLDER))
    if missing:
        print("Не найдены: " + ", ".join(missing))
