"""Иконки юнитов, зданий и улучшений из установленной игры.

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
            "SpineCrawler SporeCrawler NydusCanal",
    "protoss": "Nexus Pylon Assimilator Gateway WarpGate Forge CyberneticsCore TwilightCouncil "
               "RoboticsFacility RoboticsBay Stargate FleetBeacon TemplarArchive DarkShrine "
               "PhotonCannon ShieldBattery",
}
# Файлы, названные в игре не так, как сам объект.
FILE_NAMES = {
    "Hellbat": "btn-unit-terran-hellionbattlemode",
    "VoidRay": "btn-unit-protoss-warpray",
    "OrbitalCommand": "btn-techupgrade-terran-orbitalcommand",
    "NydusCanal": "btn-building-zerg-nydusworm",
    "SensorTower": "btn-building-terran-sensordome",
    "RoboticsBay": "btn-building-protoss-roboticssupportbay",
    "TemplarArchive": "btn-building-protoss-templararchives",
}

# Улучшения: имя в реплее -> файл, по полю Icon в данных самой игры (gamedata/upgradedata.xml).
UPGRADES = {
    "Stimpack": "btn-ability-terran-stimpack-color",
    "ShieldWall": "btn-techupgrade-terran-combatshield-color",
    "PunisherGrenades": "btn-ability-terran-punishergrenade-color",
    "HighCapacityBarrels": "btn-upgrade-terran-infernalpreigniter",
    "DrillClaws": "btn-upgrade-terran-researchdrillingclaws",
    "SmartServos": "btn-upgrade-terran-transformationservos",
    "CycloneLockOnDamageUpgrade": "btn-upgrade-terran-magfieldaccelerator",
    "BansheeCloak": "btn-ability-terran-cloak-color",
    "BansheeSpeed": "btn-upgrade-terran-hyperflightrotors",
    "InterferenceMatrix": "btn-upgrade-terran-interferencematrix",
    "RavenCorvidReactor": "btn-upgrade-terran-corvidreactor",
    "MedivacCaduceusReactor": "btn-upgrade-terran-caduceusreactor",
    "LiberatorAGRangeUpgrade": "btn-upgrade-terran-advanceballistics",
    "BattlecruiserEnableSpecializations": "btn-ability-terran-yamatogun-color",
    "PersonalCloaking": "btn-ability-terran-cloak-color",
    "HiSecAutoTracking": "btn-upgrade-terran-hisecautotracking",
    "TerranBuildingArmor": "btn-upgrade-terran-buildingarmor",
    "Burrow": "btn-ability-zerg-burrow-color",
    "overlordspeed": "btn-upgrade-zerg-pneumatizedcarapace",
    "zerglingmovementspeed": "btn-upgrade-zerg-metabolicboost",
    "zerglingattackspeed": "btn-upgrade-zerg-adrenalglands",
    "CentrificalHooks": "btn-upgrade-zerg-centrifugalhooks",
    "GlialReconstitution": "btn-upgrade-zerg-glialreconstitution",
    "TunnelingClaws": "btn-upgrade-zerg-tunnelingclaws",
    "EvolveGroovedSpines": "btn-upgrade-zerg-hotsgroovedspines",
    "EvolveMuscularAugments": "btn-upgrade-zerg-evolvemuscularaugments",
    "Frenzy": "btn-upgrade-zerg-frenzy",
    "DiggingClaws": "btn-upgrade-zerg-adaptivetalons",
    "LurkerRange": "btn-upgrade-kerrigan-seismicspines",
    "NeuralParasite": "btn-ability-zerg-neuralparasite-color",
    "MicrobialShroud": "btn-ability-zerg-darkswarm",
    "ChitinousPlating": "btn-upgrade-zerg-chitinousplating",
    "AnabolicSynthesis": "btn-upgrade-zerg-anabolicsynthesis",
    "WarpGateResearch": "btn-building-protoss-warpgate",
    "Charge": "btn-ability-protoss-charge-color",
    "BlinkTech": "btn-ability-protoss-blink-color",
    "AdeptPiercingAttack": "btn-upgrade-protoss-resonatingglaives-orange",
    "PsiStormTech": "btn-ability-protoss-psistorm-color",
    "DarkTemplarBlinkUpgrade": "btn-ability-protoss-stealth-blink",
    "ObserverGraviticBooster": "btn-upgrade-protoss-graviticbooster",
    "GraviticDrive": "btn-upgrade-protoss-graviticdrive",
    "ExtendedThermalLance": "btn-upgrade-protoss-extendedthermallance",
    "PhoenixRangeUpgrade": "btn-upgrade-protoss-phoenixrange",
    "VoidRaySpeedUpgrade": "btn-upgrade-protoss-fluxvanes",
    "TempestGroundAttackUpgrade": "btn-ability-protoss-disruptionblast",
    # в данных игры без иконки, файлы подобраны по названию
    "BosonicCore": "btn-upgrade-protoss-researchbosoniccore",
    "GravitySling": "btn-upgrade-protoss-researchgravitysling",
}
for _name, _file in {
    "TerranInfantryWeapons": "terran-infantryweaponslevel",
    "TerranInfantryArmors": "terran-infantryarmorlevel",
    "TerranVehicleWeapons": "terran-vehicleweaponslevel",
    "TerranVehicleArmors": "terran-vehicleplatinglevel",
    "TerranVehicleAndShipArmors": "terran-vehicleplatinglevel",
    "TerranShipWeapons": "terran-shipweaponslevel",
    "TerranShipArmors": "terran-shipplatinglevel",
    "ZergMeleeWeapons": "zerg-meleeattacks-level",
    "ZergMissileWeapons": "zerg-missileattacks-level",
    "ZergGroundArmors": "zerg-groundcarapace-level",
    "ZergFlyerWeapons": "zerg-airattacks-level",
    "ZergFlyerArmors": "zerg-flyercarapace-level",
    "ProtossGroundWeapons": "protoss-groundweaponslevel",
    "ProtossGroundArmors": "protoss-groundarmorlevel",
    "ProtossShields": "protoss-shieldslevel",
    "ProtossAirWeapons": "protoss-airweaponslevel",
    "ProtossAirArmors": "protoss-airarmorlevel",
}.items():
    for _level in "123":
        UPGRADES[_name + "Level" + _level] = "btn-upgrade-" + _file + _level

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
    files = {name: FILE_NAMES.get(name, "btn-%s-%s-%s" % (kind, race, name.lower()))
             for kind, races in (("unit", UNITS), ("building", BUILDINGS))
             for race, names in races.items() for name in names.split()}
    done, missing = 0, []
    for name, file in {**files, **UPGRADES}.items():
        try:
            data = storage.read("assets/textures/%s.dds" % file)
            Image.open(io.BytesIO(data)).convert("RGBA").save(folder / (name + ".png"))
            done += 1
        except (CascError, OSError) as e:
            missing.append("%s (%s)" % (name, e))
    return done, missing


def ensure():
    """При первом запуске страницы; без игры на компьютере страница покажет названия."""
    if not (ORDER.keys() | UPGRADES.keys()) - available():   # в папке от прежней версии есть не всё
        return
    print("Беру иконки из установленной игры…", flush=True)
    try:
        extract()
    except (CascError, OSError) as e:
        print("Без недостающих иконок, вместо них названия: %s" % e)


def run(game):
    print("Читаю файлы игры, это займёт до минуты…", flush=True)
    try:
        done, missing = extract(game)
    except (CascError, OSError) as e:
        sys.exit("Иконки не извлечены: %s\nПапку игры можно указать: icons \"путь к StarCraft II\"" % e)
    print("Готово: %d иконок в %s" % (done, FOLDER))
    if missing:
        print("Не найдены: " + ", ".join(missing))
