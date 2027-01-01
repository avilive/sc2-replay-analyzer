"""Справочные данные, которых нет (или которые неверны) в sc2reader.

Все длительности в игровых циклах: 16 циклов = 1 игровая секунда,
на скорости Faster 22.4 цикла = 1 секунда на часах игры.
"""
import re

LOOPS_PER_SECOND = 22.4
LOOPS_PER_GAME_SECOND = 16

# Ускорение нексуса: +50% к скорости на 20 секунд (проверено по реплеям 5.0.17).
CHRONO_ABILITY = "ChronoBoostEnergyCost"
CHRONO_LOOPS = 448
CHRONO_BONUS = 0.5

WORKERS = {"SCV", "Probe", "Drone"}

# Поправки к лимиту из sc2reader: там эти юниты записаны под другим именем или с нулём.
SUPPLY_OVERRIDES = {
    "VikingFighter": 2, "HellionTank": 2,
    "SwarmHostMP": 3, "SwarmHostBurrowedMP": 3, "DisruptorPhased": 3,
    "Liberator": 3, "LiberatorAG": 3,
    "LurkerMP": 3, "LurkerMPEgg": 3, "LurkerMPBurrowed": 3,
}

# Поправки к длительности найма из sc2reader (в циклах), измерены по реплеям 5.0.17.
# Значения с пометкой "1 замер" стоит перепроверить на новых реплеях.
UNIT_LOOPS_OVERRIDES = {
    "Reaper": 717,
    "Cyclone": 720,
    "Liberator": 960,
    "VikingFighter": 672,
    "WidowMine": 480,
    "HellionTank": 480,  # из sc2reader (BattleHellion), в реплеях не встречался
    "SwarmHostMP": 640,  # из sc2reader (SwarmHost), в реплеях не встречался
    "Raven": 768,        # 1 замер
    "Stalker": 608,
    "Observer": 400,     # 1 замер
    "Sentry": 512,       # 1 замер
}

# Превращения с промежуточным коконом: начало видно в реплее точно.
COCOONS = {
    "BanelingCocoon": "Baneling",
    "RavagerCocoon": "Ravager",
    "LurkerMPEgg": "Lurker",
    "OverlordCocoon": "Overseer",
    "TransportOverlordCocoon": "OverlordTransport",
    "BroodLordCocoon": "BroodLord",
}

# Превращения зданий: в реплее видно только завершение.
BUILDING_MORPH_LOOPS = {
    "OrbitalCommand": 35 * 16,
    "PlanetaryFortress": 50 * 16,
    "Lair": 80 * 16,
    "Hive": 100 * 16,
    "GreaterSpire": 100 * 16,
}

# Длительность исследований, измеренная по реплеям (от команды до завершения).
UPGRADE_LOOPS = {
    "Stimpack": 2240,
    "ShieldWall": 1760,
    "InterferenceMatrix": 1280,
    "BattlecruiserEnableSpecializations": 2240,
    "BansheeCloak": 1760,
    "WarpGateResearch": 2240,
    "zerglingmovementspeed": 1760,
    "GlialReconstitution": 1760,
    "EvolveMuscularAugments": 1440,
    "CentrificalHooks": 1600,
}
LEVEL_LOOPS = {1: 2560, 2: 3040}

# Команда исследования -> имя улучшения в событии завершения.
_UPGRADE_BY_COMMAND = {
    # встретились в реплеях
    "ResearchCombatShield": "ShieldWall",
    "ResearchWeaponRefit": "BattlecruiserEnableSpecializations",
    "ResearchCloakingField": "BansheeCloak",
    "ResearchWarpGate": "WarpGateResearch",
    "ResearchBlink": "BlinkTech",
    "EvolveMetabolicBoost": "zerglingmovementspeed",
    "EvolveCentrifugalHooks": "CentrificalHooks",
    "EvolveMuscularAugments": "EvolveMuscularAugments",
    "EvolveGroovedSpines": "EvolveGroovedSpines",
    # ещё не проверены на реплеях
    "ResearchConcussiveShells": "PunisherGrenades",
    "ResearchDrillingClaws": "DrillClaws",
    "UpgradeStructureArmor": "TerranBuildingArmor",
    "ResearchAdeptPiercingAttack": "AdeptPiercingAttack",
    "ResearchGraviticBoosters": "ObserverGraviticBooster",
    "ResearchAnionPulseCrystals": "PhoenixRangeUpgrade",
    "EvolvePneumatizedCarapace": "overlordspeed",
    "EvolveAdrenalGlands": "zerglingattackspeed",
}

# Внутреннее имя -> название в игре.
DISPLAY_NAMES = {
    "ShieldWall": "Combat Shield",
    "BattlecruiserEnableSpecializations": "Weapon Refit",
    "BansheeCloak": "Cloaking Field",
    "WarpGateResearch": "Warp Gate",
    "BlinkTech": "Blink",
    "zerglingmovementspeed": "Metabolic Boost",
    "zerglingattackspeed": "Adrenal Glands",
    "overlordspeed": "Pneumatized Carapace",
    "CentrificalHooks": "Centrifugal Hooks",
    "EvolveMuscularAugments": "Muscular Augments",
    "EvolveGroovedSpines": "Grooved Spines",
    "PunisherGrenades": "Concussive Shells",
    "VikingFighter": "Viking",
}

_LEVEL_FAMILIES = {
    "TerranInfantryWeapons": "TerranInfantryWeapons",
    "TerranInfantryArmor": "TerranInfantryArmors",
    "VehicleWeapons": "TerranVehicleWeapons",
    "ShipWeapons": "TerranShipWeapons",
    "GroundWeapons": "ProtossGroundWeapons",
    "GroundArmor": "ProtossGroundArmors",
    "Shields": "ProtossShields",
    "AirWeapons": "ProtossAirWeapons",
    "AirArmor": "ProtossAirArmors",
    "FlyerAttacks": "ZergFlyerWeapons",
    "FlyerCarapace": "ZergFlyerArmors",
}

_COMMAND_RE = re.compile(r"^(Research|Evolve|Upgrades?)(?!To[A-Z])(.+)$")


def upgrade_for_command(command):
    """Имя улучшения для команды или None, если команда не про исследование."""
    m = _COMMAND_RE.match(command or "")
    if not m:
        return None
    if command in _UPGRADE_BY_COMMAND:
        return _UPGRADE_BY_COMMAND[command]
    body = m.group(2)
    level = re.match(r"^(.*?)(?:Level)?([123])$", body)
    if level:
        family = _LEVEL_FAMILIES.get(level.group(1), level.group(1))
        return "%sLevel%s" % (family, level.group(2))
    return body


def upgrade_loops(name):
    level = re.search(r"Level([123])$", name)
    if level:
        return LEVEL_LOOPS.get(int(level.group(1)))
    return UPGRADE_LOOPS.get(name)


# --- Состояние на момент времени ---

SUPPLY_LIMIT = 200
EXTRA_SUPPLIES_ABILITY = "ExtraSupplies"   # сброс припасов с орбитальной станции
EXTRA_SUPPLIES = 8

# Цена в минералах нужна только для самопроверки армии. Поправки к sc2reader
# получены из статистики игры 5.0.17.
MINERALS_OVERRIDES = {"Queen": 175, "Viking": 125, "Liberator": 150, "Hellbat": 100}
SUPPLY_PROVIDED = {
    "CommandCenter": 15, "OrbitalCommand": 15, "PlanetaryFortress": 15, "Nexus": 15,
    "Hatchery": 6, "Lair": 6, "Hive": 6,
    "SupplyDepot": 8, "Pylon": 8, "Overlord": 8,
}
# В 5.0.16 базы давали меньше лимита, в 5.0.17 это отменили (по статистике игры в реплеях;
# у нексуса не проверено, реплеев протосса этой версии не было).
BASE_SUPPLY_CHANGE = {"5.0.16": -2}


def patch(version):
    """5.0.17.98745 -> 5.0.17: номер сборки на баланс не влияет."""
    return ".".join(version.split(".")[:3])

# Имена, которые не сводятся к общему простым отбрасыванием суффикса режима.
SAME_UNIT = {
    "VikingFighter": "Viking", "VikingAssault": "Viking",
    "HellionTank": "Hellbat",
    "OverlordTransport": "Overlord",
}
SUPPORT = {"Overlord", "Overseer", "OverlordTransport"}

_BUILDING_GROUPS = {
    "Базы": {"CommandCenter", "OrbitalCommand", "PlanetaryFortress", "Nexus",
             "Hatchery", "Lair", "Hive"},
    "Производство": {"Barracks", "Factory", "Starport", "Gateway", "WarpGate",
                     "RoboticsFacility", "Stargate"},
    "Технологии": {"EngineeringBay", "Armory", "GhostAcademy", "FusionCore",
                   "Forge", "CyberneticsCore", "TwilightCouncil", "RoboticsBay",
                   "FleetBeacon", "TemplarArchive", "DarkShrine",
                   "SpawningPool", "EvolutionChamber", "RoachWarren", "BanelingNest",
                   "HydraliskDen", "LurkerDen", "Spire", "GreaterSpire", "InfestationPit",
                   "UltraliskCavern", "NydusNetwork"},
    "Оборона": {"Bunker", "MissileTurret", "PhotonCannon", "ShieldBattery",
                "SpineCrawler", "SporeCrawler"},
    "Газ": {"Refinery", "Assimilator", "Extractor"},
    "Снабжение": {"SupplyDepot", "Pylon"},
}
BUILDING_GROUP_ORDER = ["Базы", "Производство", "Пристройки", "Технологии",
                        "Оборона", "Газ", "Снабжение", "Прочее"]
BASES = _BUILDING_GROUPS["Базы"]


def building_group(name):
    if name.endswith(("Reactor", "TechLab")):
        return "Пристройки"
    for group, names in _BUILDING_GROUPS.items():
        if name in names:
            return group
    return "Прочее"


# --- Сравнение билдов ---

# Для разных рас сопоставляется то, что выполняет одну и ту же роль.
SHARED_ROLES = {
    "SCV": "Рабочий", "Probe": "Рабочий", "Drone": "Рабочий",
    "SupplyDepot": "Снабжение", "Pylon": "Снабжение", "Overlord": "Снабжение",
    "CommandCenter": "База", "Nexus": "База", "Hatchery": "База",
    "Refinery": "Газ", "Assimilator": "Газ", "Extractor": "Газ",
}
