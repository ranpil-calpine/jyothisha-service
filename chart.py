import importlib
import logging
from datetime import date as _date, datetime
from pathlib import Path
from fastapi import HTTPException

import swisseph as swe
from jhora.panchanga.drik import Place, nakshatra_pada, planets_in_retrograde, solar_longitude, tithi, vaara, set_ayanamsa_mode
from jhora.panchanga import drik
from jhora.panchanga import pancha_paksha
from jhora.horoscope.chart import charts
from jhora.horoscope.dhasa.graha import vimsottari
from jhora.horoscope.dhasa.graha.applicability import applicability_check
from jhora.horoscope.dhasa.raasi import narayana as narayana_module
from jhora import utils
from jhora import const
from jhora.horoscope.chart import yoga as yoga_module
from jhora.horoscope.chart import raja_yoga
from jhora.horoscope.chart import house as house_module
from jhora import utils as jhora_utils

from models import CertaintyTier, ComputeRequest, ComputeResponse, PlacementRow, DashaPeriod, NarayanaPeriod, PlanetDignity, YogaResult, PanchangaInfo, SadeSatiInfo, AntarDashaPeriod, MahaDashaPeriod, BhavaShift, PratyantaraPeriod, PratyantaraRequest, PratyantaraResponse, TransitRequest
from dasha_patches import apply_patches as _apply_dasha_patches
_apply_dasha_patches()

logger = logging.getLogger(__name__)

# Point Swiss Ephemeris at the repo's ephe/ directory so True Node works with
# TRUE_PUSHYA ayanamsa (requires sepl/semo .se1 binary files, not just Moshier).
_EPHE_PATH = Path(__file__).parent / "ephe"
swe.set_ephe_path(str(_EPHE_PATH))

# PyJHora does not auto-initialize the Swiss Ephemeris ayanamsa on import.
# Must call set_ayanamsa_mode() explicitly; without it swe defaults to De Luce,
# giving wrong nakshatra positions and therefore wrong dasha dates.
set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)  # TRUE_PUSHYA (PVRN Rao)

# ── Planet / sign name tables ─────────────────────────────────────────────────

PLANET_NAMES = [
    "Sun", "Moon", "Mars", "Mercury", "Jupiter",
    "Venus", "Saturn", "Rahu", "Ketu",
    "Uranus", "Neptune", "Pluto",
]
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

RASHI_NAMES = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

DIGNITY_LABELS = {
    5: "Own Sign",
    4: "Exalted",
    3: "Friend",
    2: "Neutral",
    1: "Enemy",
    0: "Debilitated",
}

# Signs owned by each classical planet (0=Sun…6=Saturn); Rahu/Ketu excluded
# Sign indices: 0=Aries 1=Taurus 2=Gemini 3=Cancer 4=Leo 5=Virgo
#              6=Libra 7=Scorpio 8=Sagittarius 9=Capricorn 10=Aquarius 11=Pisces
_PLANET_OWN_SIGNS: dict[int, list[int]] = {
    0: [4],         # Sun  → Leo
    1: [3],         # Moon → Cancer
    2: [0, 7],      # Mars → Aries, Scorpio
    3: [2, 5],      # Mercury → Gemini, Virgo
    4: [8, 11],     # Jupiter → Sagittarius, Pisces
    5: [1, 6],      # Venus → Taurus, Libra
    6: [9, 10],     # Saturn → Capricorn, Aquarius
}

_DUSTHANA_HOUSES = frozenset({6, 8, 12})
_KENDRA_HOUSES   = frozenset({1, 4, 7, 10})
_TRIKONA_HOUSES  = frozenset({1, 5, 9})

NAKSHATRA_NAMES = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
    "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni",
    "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha",
    "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishtha",
    "Shatabhisha", "Purva Bhadrapada", "Uttara Bhadrapada", "Revati",
]

# Rahu (7) and Ketu (8) are always retrograde by convention in Vedic astrology
ALWAYS_RETROGRADE_PIDS = {7, 8}

# Classical planet IDs (0–8); exclude Uranus/Neptune/Pluto (9–11)
CLASSICAL_PLANET_IDS = list(range(9))

# ── Conditional dasha selection constants ────────────────────────────────────

PLANET_NAME_TO_PID: dict[str, int] = {name: idx for idx, name in enumerate(PLANET_NAMES[:9])}

# Reverse map: sign → classical lord (Sun–Saturn only; excludes Rahu/Ketu)
_SIGN_LORD: dict[int, int] = {
    sign: pid for pid, signs in _PLANET_OWN_SIGNS.items() for sign in signs
}

DASHA_CONTROLLER: dict[str, str] = {
    "shodasottari":       "Jupiter",
    "dwadasottari":       "Ketu",
    "ashtottari":         "Mars",
    "panchottari":        "Venus",
    "satabdika":          "Sun",
    "chaturaaseeti_sama": "Saturn",
    "dwisatpathi":        "Rahu",
    "shashtisama":        "Moon",
    "shattrimsa_sama":    "Mercury",
}

DASHA_DISPLAY_NAME: dict[str, str] = {
    "shodasottari":       "Shodasottari",
    "dwadasottari":       "Dwadasottari",
    "ashtottari":         "Ashtottari",
    "panchottari":        "Panchottari",
    "satabdika":          "Sataabdika",
    "chaturaaseeti_sama": "Chaturaaseeti Sama",
    "dwisatpathi":        "Dwisaptati Sama",
    "shashtisama":        "Shashtisama",
    "shattrimsa_sama":    "Shattrimsa Sama",
    "Vimshottari":        "Vimshottari",
}

# Maps pyjhora key → pyjhora module name (they differ for 3 of the 9)
_DASHA_MODULE_NAMES: dict[str, str] = {
    "ashtottari":         "ashtottari",
    "chaturaaseeti_sama": "chathuraaseethi_sama",
    "dwadasottari":       "dwadasottari",
    "dwisatpathi":        "dwisatpathi",
    "panchottari":        "panchottari",
    "satabdika":          "sataatbika",
    "shashtisama":        "shastihayani",
    "shattrimsa_sama":    "shattrimsa_sama",
    "shodasottari":       "shodasottari",
}

# Maps dasha key → immediate_children function name for pratyantara computation.
# Always use *_immediate_children — never get_dhasa_bhukthi(level=3) — to
# guarantee proportional sub-period durations across all dasha types.
_DASHA_CHILDREN_FN: dict[str, str] = {
    # 6 patched modules (proportional via dasha_patches.py, require jd_at_dob kwarg):
    "satabdika":          "sataatbika_immediate_children",
    "shodasottari":       "shodasottari_immediate_children",
    "dwadasottari":       "dwadasottari_immediate_children",
    "panchottari":        "panchottari_immediate_children",
    "shashtisama":        "shastihayani_immediate_children",
    "shattrimsa_sama":    "shattrimsa_sama_immediate_children",
    # 3 unpatched modules (already proportional in PyJHora):
    "ashtottari":         "ashtottari_immediate_children",
    "chaturaaseeti_sama": "chathuraaseethi_sama_immediate_children",
    "dwisatpathi":        "dwisatpathi_immediate_children",
}

_DASHA_GET_DHASAS: dict[str, str] = {
    "ashtottari": "get_ashtottari_dhasa_bhukthi",
}

_PATCHED_DASHA_KEYS = frozenset({
    "satabdika", "shodasottari", "dwadasottari",
    "panchottari", "shashtisama", "shattrimsa_sama",
})

# Eligibility threshold: pyjhora dignity score >= 3 means "Friend" or better
_ELIGIBILITY_THRESHOLD = 3

# Classical Sun combustion orbs (degrees) for each planet ID
_COMBUSTION_ORBS: dict[int, float] = {
    1: 12.0,   # Moon
    2: 17.0,   # Mars
    3: 13.0,   # Mercury (use direct orb; retrograde orb 14° handled conservatively)
    4: 11.0,   # Jupiter
    5: 10.0,   # Venus (retrograde orb 8°; use larger for safety)
    6: 15.0,   # Saturn
}


# ── Conditional dasha helper functions ───────────────────────────────────────

def _lagna_longitude(d1_raw: list) -> float:
    """Return full ecliptic longitude (0–360°) of the ascendant from d1_raw."""
    for entry in d1_raw:
        pid, (sign, lon) = entry
        if pid == "L":
            return int(sign) * 30.0 + float(lon)
    raise ValueError("Lagna ('L') not found in d1_raw")


def _lagna_sign_from_raw(d1_raw: list) -> int:
    for entry in d1_raw:
        pid, (sign, _) = entry
        if pid == "L":
            return int(sign)
    raise ValueError("Lagna not found in d1_raw")


def _pid_to_sign(d1_raw: list) -> dict[int, int]:
    return {int(pid): int(sign) for pid, (sign, _) in d1_raw if isinstance(pid, int)}


def get_planet_house(planet_name: str, d1_raw: list, lagna_sign: int) -> int | None:
    pid = PLANET_NAME_TO_PID.get(planet_name)
    if pid is None:
        return None
    for entry in d1_raw:
        p, (sign, _) = entry
        if p == pid:
            return (int(sign) - lagna_sign) % 12 + 1
    return None


def is_conjunct_9th_or_10th_lord(planet_name: str, d1_raw: list, lagna_sign: int) -> bool:
    planet_pid = PLANET_NAME_TO_PID.get(planet_name)
    if planet_pid is None:
        return False
    pid_sign = _pid_to_sign(d1_raw)
    planet_sign = pid_sign.get(planet_pid)
    if planet_sign is None:
        return False

    ninth_sign  = (lagna_sign + 8) % 12
    tenth_sign  = (lagna_sign + 9) % 12
    ninth_lord_pid  = _SIGN_LORD.get(ninth_sign)
    tenth_lord_pid  = _SIGN_LORD.get(tenth_sign)

    for lord_pid in (ninth_lord_pid, tenth_lord_pid):
        if lord_pid is None or lord_pid == planet_pid:
            continue
        if pid_sign.get(lord_pid) == planet_sign:
            return True
    return False


def is_combust(planet_name: str, d1_raw: list) -> bool:
    pid = PLANET_NAME_TO_PID.get(planet_name)
    if pid is None or pid == 0:  # Sun cannot be combust
        return False
    orb = _COMBUSTION_ORBS.get(pid)
    if orb is None:
        return False
    pid_sign = _pid_to_sign(d1_raw)
    sun_sign  = pid_sign.get(0)
    p_sign    = pid_sign.get(pid)
    if sun_sign is None or p_sign is None:
        return False
    sun_lon = sun_sign * 30.0
    p_lon   = p_sign   * 30.0
    for entry in d1_raw:
        p2, (s2, l2) = entry
        if p2 == 0:
            sun_lon = int(s2) * 30.0 + float(l2)
        elif p2 == pid:
            p_lon   = int(s2) * 30.0 + float(l2)
    diff = abs((sun_lon - p_lon + 180.0) % 360.0 - 180.0)
    return diff <= orb


def combustion_intensity(planet_name: str, d1_raw: list) -> float:
    """Return combustion intensity 0–1 (0 = not combust).

    Formula: 1 - (distance_from_sun / max_orb), clamped to [0, 1].
    1.0 = conjunct Sun exactly; values approaching 0 = at the combustion boundary.
    """
    pid = PLANET_NAME_TO_PID.get(planet_name)
    if pid is None or pid == 0:
        return 0.0
    orb = _COMBUSTION_ORBS.get(pid)
    if orb is None:
        return 0.0
    sun_lon = 0.0
    p_lon = 0.0
    found_sun = found_planet = False
    for entry in d1_raw:
        p2, (s2, l2) = entry
        if p2 == 0:
            sun_lon = int(s2) * 30.0 + float(l2)
            found_sun = True
        elif p2 == pid:
            p_lon = int(s2) * 30.0 + float(l2)
            found_planet = True
    if not (found_sun and found_planet):
        return 0.0
    dist = abs((sun_lon - p_lon + 180.0) % 360.0 - 180.0)
    if dist > orb:
        return 0.0
    return max(0.0, min(1.0, 1.0 - dist / orb))


def is_afflicted_by_6th_8th_lord(planet_name: str, d1_raw: list, lagna_sign: int) -> bool:
    planet_pid = PLANET_NAME_TO_PID.get(planet_name)
    if planet_pid is None:
        return False
    pid_sign = _pid_to_sign(d1_raw)
    planet_sign = pid_sign.get(planet_pid)
    if planet_sign is None:
        return False

    sixth_sign  = (lagna_sign + 5) % 12
    eighth_sign = (lagna_sign + 7) % 12
    sixth_lord_pid  = _SIGN_LORD.get(sixth_sign)
    eighth_lord_pid = _SIGN_LORD.get(eighth_sign)

    for lord_pid in (sixth_lord_pid, eighth_lord_pid):
        if lord_pid is None or lord_pid == planet_pid:
            continue
        if pid_sign.get(lord_pid) == planet_sign:
            return True
    return False


def is_conjunct_any_planet(planet_name: str, d1_raw: list) -> bool:
    """True if Rahu or Ketu shares a house with any non-shadow graha (Sun–Saturn)."""
    pid = PLANET_NAME_TO_PID.get(planet_name)
    if pid not in (7, 8):
        return False
    pid_sign = _pid_to_sign(d1_raw)
    node_sign = pid_sign.get(pid)
    if node_sign is None:
        return False
    for other_pid in range(7):  # Sun(0)–Saturn(6)
        if pid_sign.get(other_pid) == node_sign:
            return True
    return False


def _planet_strength_score(planet_name: str, d1_raw: list, lagna_sign: int) -> int:
    pid = PLANET_NAME_TO_PID.get(planet_name)
    if pid is None:
        return 0
    pid_sign = _pid_to_sign(d1_raw)
    sign = pid_sign.get(pid)
    if sign is None:
        return 0
    score = const.house_strengths_of_planets[pid][sign]  # 0–5
    # Parivartana: planet functions as if in its own sign — use the better score
    exchange_sign = _parivartana_exchange_sign(pid, d1_raw)
    if exchange_sign is not None:
        score = max(score, const.house_strengths_of_planets[pid][exchange_sign])
    if is_conjunct_9th_or_10th_lord(planet_name, d1_raw, lagna_sign):
        score += 1
    if is_combust(planet_name, d1_raw) or is_afflicted_by_6th_8th_lord(planet_name, d1_raw, lagna_sign):
        score -= 2
    if planet_name in ("Rahu", "Ketu") and is_conjunct_any_planet(planet_name, d1_raw):
        score = max(score, _ELIGIBILITY_THRESHOLD)
    # Yoga karaka: most auspicious functional benefic for this lagna gets +1
    if pid in _yoga_karaka_pids(lagna_sign):
        score = min(score + 1, 5)
    return score


def _house_priority(planet_name: str, d1_raw: list, lagna_sign: int) -> int:
    house = get_planet_house(planet_name, d1_raw, lagna_sign)
    if house in (1, 4, 7, 10):
        return 2
    if house in (5, 9):
        return 1
    return 0


def check_shodasottari(jd_birth: float, place: Place, lagna_long: float) -> str | None:
    """Return eligibility reason string if chart qualifies for Shodasottari, else None."""
    try:
        paksha = pancha_paksha._get_paksha(jd_birth, place)
    except Exception:
        return None
    lagna_in_sign  = lagna_long % 30.0
    lagna_sign_idx = int(lagna_long // 30)
    odd_sign       = (lagna_sign_idx % 2 == 0)
    first_hora     = lagna_in_sign < 15.0
    in_sun_hora    = (odd_sign and first_hora) or (not odd_sign and not first_hora)
    in_moon_hora   = not in_sun_hora
    if paksha == 1 and in_sun_hora:
        return "Shukla paksha (waxing Moon) with lagna in Sun hora"
    if paksha == 2 and in_moon_hora:
        return "Krishna paksha (waning Moon) with lagna in Moon hora"
    return None


def check_shattrimsa_sama(jd_birth: float, place: Place, lagna_long: float) -> str | None:
    """Return eligibility reason string if chart qualifies for Shattrimsa Sama, else None."""
    try:
        sunrise_jd = drik.sunrise(jd_birth, place)[2]
        sunset_jd  = drik.sunset(jd_birth, place)[2]
    except Exception:
        return None
    is_daytime     = sunrise_jd <= jd_birth < sunset_jd
    lagna_in_sign  = lagna_long % 30.0
    lagna_sign_idx = int(lagna_long // 30)
    odd_sign       = (lagna_sign_idx % 2 == 0)
    first_hora     = lagna_in_sign < 15.0
    in_sun_hora    = (odd_sign and first_hora) or (not odd_sign and not first_hora)
    in_moon_hora   = not in_sun_hora
    if is_daytime and in_sun_hora:
        return "born during daytime with lagna in Sun hora"
    if not is_daytime and in_moon_hora:
        return "born at night with lagna in Moon hora"
    return None


# Birth-condition descriptions for applicability_check dashas (PVR Narasimha Rao)
_DASHA_ELIGIBILITY_REASONS: dict[str, str] = {
    "ashtottari":         "Rahu in a kendra or trikona from lagna lord, but not occupying lagna",
    "dwadasottari":       "lagna falls in a navamsa owned by Venus (Taurus or Libra navamsa)",
    "panchottari":        "lagna falls in Cancer in dwadasamsa (D12)",
    "satabdika":          "lagna in the same sign in rasi (D1) and navamsa (D9)",
    "chaturaaseeti_sama": "10th lord is in the 10th house",
    "dwisatpathi":        "lagna lord in 7th house, or 7th lord in lagna",
    "shashtisama":        "Sun is in lagna",
}


def select_primary_dasha(
    applicable: list[str], d1_raw: list, lagna_sign: int,
    eligibility_reasons: dict[str, str] | None = None,
) -> tuple[str, str, str | None]:
    """Return (pyjhora_key, display_name, reason_or_None) for the primary dasha."""
    candidates = []
    for dasha_key in applicable:
        controller = DASHA_CONTROLLER.get(dasha_key)
        if controller is None:
            continue
        score = _planet_strength_score(controller, d1_raw, lagna_sign)
        if score >= _ELIGIBILITY_THRESHOLD:
            priority = _house_priority(controller, d1_raw, lagna_sign)
            candidates.append((score, priority, dasha_key, controller))
    if not candidates:
        return ("Vimshottari", "Vimshottari", None)
    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    score, _priority, winner, controller = candidates[0]
    display = DASHA_DISPLAY_NAME[winner]
    house = get_planet_house(controller, d1_raw, lagna_sign)
    house_str = _HOUSE_ORD[house] if house else "unknown house"
    birth_condition = (eligibility_reasons or {}).get(winner, "birth chart conditions met")
    reason = (
        f"{display} dasha applies: {birth_condition}. "
        f"{controller} (controller planet, strength {score}/5, placed in {house_str} house) "
        f"is strong — Vimshottari superseded."
    )
    return (winner, display, reason)


def _get_running_conditional_dasha(
    dasha_key: str, jd_today: float, jd_birth: float, place: Place, seed_planet: int | str = 1
):
    """Import the appropriate dasha module and return its running dasha."""
    module_name = _DASHA_MODULE_NAMES.get(dasha_key)
    if module_name is None:
        raise ValueError(f"Unknown dasha key: {dasha_key}")
    mod = importlib.import_module(f"jhora.horoscope.dhasa.graha.{module_name}")
    return mod.get_running_dhasa_for_given_date(
        jd_today, jd_birth, place, dhasa_starting_planet=seed_planet
    )


def _moon_weakness_reasons(d1_raw: list, panchanga: PanchangaInfo) -> list[str]:
    """Return list of reasons why Moon is too weak to serve as dasha seed."""
    reasons: list[str] = []
    pid_sign = _pid_to_sign(d1_raw)
    moon_sign = pid_sign.get(1)
    if moon_sign is None:
        return reasons

    lagna_sign = _lagna_sign_from_raw(d1_raw)
    moon_house = (moon_sign - lagna_sign) % 12 + 1

    moon_lon: float | None = None
    sun_lon: float | None = None
    for entry in d1_raw:
        pid, (sign, lon) = entry
        if pid == 1:
            moon_lon = int(sign) * 30.0 + float(lon)
        elif pid == 0:
            sun_lon = int(sign) * 30.0 + float(lon)

    if panchanga.paksha == "Krishna" and moon_lon is not None and sun_lon is not None:
        diff = abs((moon_lon - sun_lon + 180.0) % 360.0 - 180.0)
        if diff <= 72.0:
            reasons.append(f"waning (Krishna paksha) and within {diff:.0f}° of Sun")

    if pid_sign.get(7) == moon_sign:
        reasons.append("Rahu conjunct Moon")
    elif pid_sign.get(8) == moon_sign:
        reasons.append("Ketu conjunct Moon")

    quad_signs = {(moon_sign + offset) % 12 for offset in (3, 6, 9)}
    occupied = {sign for pid, sign in pid_sign.items() if pid not in (1, 7, 8)}
    if not quad_signs.intersection(occupied):
        reasons.append("no planets in Moon's quadrants")

    if moon_house == 8:
        reasons.append("Moon in 8th house")

    if moon_sign == 7 and moon_lon is not None and (moon_lon % 30.0) < 5.0:
        reasons.append("Moon deeply debilitated in Scorpio")

    if moon_lon is not None:
        lon_in_sign = moon_lon % 30.0
        if moon_sign in (0, 4, 8) and lon_in_sign <= 1.0:
            reasons.append("Moon at gandanta (fire sign cusp)")
        elif moon_sign in (3, 7, 11) and lon_in_sign >= 29.0:
            reasons.append("Moon at gandanta (water sign cusp)")

    return reasons


def _lagna_weakness_reasons(d1_raw: list, lagna_sign: int) -> list[str]:
    """Return list of reasons why Lagna is too weak to serve as dasha seed."""
    reasons: list[str] = []
    lagna_lord_pid = _SIGN_LORD.get(lagna_sign)
    if lagna_lord_pid is None:
        return reasons
    pid_sign = _pid_to_sign(d1_raw)
    lord_sign = pid_sign.get(lagna_lord_pid)
    if lord_sign is None:
        return reasons
    lord_name = PLANET_NAMES[lagna_lord_pid]
    if const.house_strengths_of_planets[lagna_lord_pid][lord_sign] == 0:
        reasons.append(f"{lord_name} (lagna lord) is debilitated")
    if is_combust(lord_name, d1_raw):
        reasons.append(f"{lord_name} (lagna lord) is combust")
    if (lord_sign - lagna_sign) % 12 + 1 == 8:
        reasons.append(f"{lord_name} (lagna lord) is in 8th house")
    return reasons


def _is_moon_weak(d1_raw: list, panchanga: PanchangaInfo) -> bool:
    """True if Moon is too weak to serve as the dasha seed nakshatra."""
    pid_sign = _pid_to_sign(d1_raw)
    moon_sign = pid_sign.get(1)
    if moon_sign is None:
        return False

    lagna_sign = _lagna_sign_from_raw(d1_raw)
    moon_house = (moon_sign - lagna_sign) % 12 + 1

    moon_lon: float | None = None
    sun_lon: float | None = None
    for entry in d1_raw:
        pid, (sign, lon) = entry
        if pid == 1:
            moon_lon = int(sign) * 30.0 + float(lon)
        elif pid == 0:
            sun_lon = int(sign) * 30.0 + float(lon)

    # 1. Krishna paksha AND within 72° of Sun (waning and near combust)
    if panchanga.paksha == "Krishna" and moon_lon is not None and sun_lon is not None:
        diff = abs((moon_lon - sun_lon + 180.0) % 360.0 - 180.0)
        if diff <= 72.0:
            return True

    # 2. Rahu or Ketu conjunct Moon
    if pid_sign.get(7) == moon_sign or pid_sign.get(8) == moon_sign:
        return True

    # 3. All quadrants from Moon empty (no planet in 4th, 7th, 10th from Moon)
    quad_signs = {(moon_sign + offset) % 12 for offset in (3, 6, 9)}
    occupied = {sign for pid, sign in pid_sign.items() if pid not in (1, 7, 8)}
    if not quad_signs.intersection(occupied):
        return True

    # 4. Moon in 8th house from Lagna
    if moon_house == 8:
        return True

    # 5. Deep debilitation: Scorpio (sign 7), within 5° of debilitation point (3°)
    if moon_sign == 7 and moon_lon is not None and (moon_lon % 30.0) < 5.0:
        return True

    # 6. Gandanta: within 1° of water→fire sign boundary
    if moon_lon is not None:
        lon_in_sign = moon_lon % 30.0
        if moon_sign in (0, 4, 8) and lon_in_sign <= 1.0:    # first 1° of fire signs
            return True
        if moon_sign in (3, 7, 11) and lon_in_sign >= 29.0:  # last 1° of water signs
            return True

    return False


def _is_lagna_weak(d1_raw: list, lagna_sign: int) -> bool:
    """True if Lagna is too weak to serve as the dasha seed nakshatra."""
    lagna_lord_pid = _SIGN_LORD.get(lagna_sign)
    if lagna_lord_pid is None:
        return False
    pid_sign = _pid_to_sign(d1_raw)
    lord_sign = pid_sign.get(lagna_lord_pid)
    if lord_sign is None:
        return False
    if const.house_strengths_of_planets[lagna_lord_pid][lord_sign] == 0:
        return True
    if is_combust(PLANET_NAMES[lagna_lord_pid], d1_raw):
        return True
    if (lord_sign - lagna_sign) % 12 + 1 == 8:
        return True
    return False


def _dasha_seed_planet(d1_raw: list, lagna_sign: int, panchanga: PanchangaInfo):
    """Return (dhasa_starting_planet, reason_or_None): 1=Moon, 'L'=Lagna, 0=Sun."""
    moon_reasons = _moon_weakness_reasons(d1_raw, panchanga)
    if not moon_reasons:
        return 1, None
    moon_reason = "Moon weak: " + "; ".join(moon_reasons)
    lagna_reasons = _lagna_weakness_reasons(d1_raw, lagna_sign)
    if not lagna_reasons:
        return "L", moon_reason + " — falling back to Lagna nakshatra."
    lagna_reason = "Lagna lord weak: " + "; ".join(lagna_reasons)
    return 0, f"{moon_reason}. {lagna_reason} — falling back to Sun nakshatra."


def _yoga_karaka_pids(lagna_sign: int) -> list[int]:
    """Return PIDs of planets that own a non-lagna kendra AND a non-lagna trikona for lagna_sign."""
    kendra_signs  = {(lagna_sign + 3) % 12, (lagna_sign + 6) % 12, (lagna_sign + 9) % 12}
    trikona_signs = {(lagna_sign + 4) % 12, (lagna_sign + 8) % 12}
    return [
        pid for pid, signs in _PLANET_OWN_SIGNS.items()
        if any(s in kendra_signs for s in signs) and any(s in trikona_signs for s in signs)
    ]


def _parivartana_exchange_sign(pid: int, d1_raw: list) -> int | None:
    """If pid is in mutual sign exchange (parivartana), return the sign it exchanges into, else None."""
    pid_sign    = _pid_to_sign(d1_raw)
    cur_sign    = pid_sign.get(pid)
    if cur_sign is None:
        return None
    sign_lord   = _SIGN_LORD.get(cur_sign)
    if sign_lord is None or sign_lord == pid:
        return None
    lord_sign   = pid_sign.get(sign_lord)
    if lord_sign in _PLANET_OWN_SIGNS.get(pid, []):
        return lord_sign
    return None


_HOUSE_ORD = {1:"1st",2:"2nd",3:"3rd",4:"4th",5:"5th",6:"6th",
              7:"7th",8:"8th",9:"9th",10:"10th",11:"11th",12:"12th"}


def _compute_yoga_karakas(d1_raw: list, lagna_sign: int) -> list[YogaResult]:
    """Detect yoga karaka planets (own a non-lagna kendra + non-lagna trikona from lagna_sign)."""
    yk_pids = _yoga_karaka_pids(lagna_sign)
    if not yk_pids:
        return []

    kendra_sn  = {(lagna_sign + 3) % 12, (lagna_sign + 6) % 12, (lagna_sign + 9) % 12}
    trikona_sn = {(lagna_sign + 4) % 12, (lagna_sign + 8) % 12}
    pid_sign   = _pid_to_sign(d1_raw)

    results = []
    for pid in yk_pids:
        name  = PLANET_NAMES[pid]
        owned = _PLANET_OWN_SIGNS[pid]
        k_str = " and ".join(_HOUSE_ORD[(s - lagna_sign) % 12 + 1] for s in owned if s in kendra_sn)
        t_str = " and ".join(_HOUSE_ORD[(s - lagna_sign) % 12 + 1] for s in owned if s in trikona_sn)
        cur   = pid_sign.get(pid)
        if cur is not None:
            h     = (cur - lagna_sign) % 12 + 1
            dig   = DIGNITY_LABELS.get(const.house_strengths_of_planets[pid][cur], "Unknown")
            place = f"currently in {_HOUSE_ORD[h]} house ({dig})"
        else:
            place = "placement unknown"
        results.append(YogaResult(
            yoga="Yoga Karaka",
            present=True,
            planets=[name],
            description=(
                f"{name} owns the {t_str} trikona and {k_str} kendra — "
                f"the yoga karaka (most auspicious functional benefic) for this lagna. "
                f"{place.capitalize()}."
            ),
        ))
    return results


def _parse_narayana_dasha(running: list) -> NarayanaPeriod | None:
    try:
        maha_tuple, _, _        = running[0]
        antar_tuple, _, antar_end = running[1]
        maha_sign  = int(maha_tuple[0])
        antar_sign = int(antar_tuple[1])
        y, m, d, _ = antar_end
        return NarayanaPeriod(
            mahadasha_sign=RASHI_NAMES[maha_sign],
            antardasha_sign=RASHI_NAMES[antar_sign],
            end_date=f"{int(y):04d}-{int(m):02d}-{int(d):02d}",
        )
    except Exception:
        logger.warning("Failed to parse Narayana dasha output")
        return None


def _planet_label(pid) -> str:
    if pid == "L":
        return "Lagna"
    return PLANET_NAMES[pid] if isinstance(pid, int) and pid < len(PLANET_NAMES) else f"P{pid}"



# ── Chart parsing helpers ─────────────────────────────────────────────────────

def _parse_chart(
    raw: list,
    retrograde_pids: set[int] | None = None,
    include_nakshatra: bool = False,
) -> list[PlacementRow]:
    # Derive lagna sign first so every planet can carry its whole-sign house number
    lagna_sign: int | None = None
    for entry in raw:
        pid, (sign, _) = entry
        if pid == "L":
            lagna_sign = int(sign)
            break

    rows = []
    for entry in raw:
        pid, (sign, lon) = entry
        sign_i = int(sign)
        lon_f = round(float(lon), 4)

        is_retro = False
        if isinstance(pid, int):
            if pid in ALWAYS_RETROGRADE_PIDS:
                is_retro = True
            elif retrograde_pids is not None and pid in retrograde_pids:
                is_retro = True

        # Whole-sign house: 1-based offset from Lagna sign (Lagna itself has no house number)
        house: int | None = None
        if lagna_sign is not None and pid != "L":
            house = (sign_i - lagna_sign) % 12 + 1

        nak_name: str | None = None
        nak_index: int | None = None
        nak_pada: int | None = None
        nak_lord: str | None = None

        if include_nakshatra:
            abs_lon = sign_i * 30 + lon_f
            nak_index, nak_pada, _ = nakshatra_pada(abs_lon)
            nak_name = NAKSHATRA_NAMES[nak_index - 1]
            nak_lord_pid = const.nakshatra_lords[nak_index - 1]
            nak_lord = PLANET_NAMES[nak_lord_pid]

        rows.append(PlacementRow(
            planet=_planet_label(pid),
            sign=sign_i,
            rashiName=RASHI_NAMES[sign_i],
            rashiLord=PLANET_NAMES[_SIGN_LORD[sign_i]],
            longitude=lon_f,
            house=house,
            isRetrograde=is_retro,
            nakshatra=nak_name,
            nakshatraIndex=nak_index,
            nakshatraPada=nak_pada,
            nakshatraLord=nak_lord,
        ))
    return rows


def _parse_dasha(running: list) -> DashaPeriod:
    maha_tuple, _maha_start, _maha_end = running[0]
    antar_tuple, _antar_start, antar_end = running[1]
    maha_planet  = PLANET_NAMES[maha_tuple[0]]
    antar_planet = PLANET_NAMES[antar_tuple[1]]
    end_month = MONTH_NAMES[int(antar_end[1]) - 1]
    end_year  = int(antar_end[0])
    return DashaPeriod(
        mahaDashaPlanet=maha_planet,
        antarDashaPlanet=antar_planet,
        antarEndApprox=f"{end_month} {end_year}",
    )


def _now_local_jd(utc_offset: float) -> float:
    """Return current JD in the same 'local JD' coordinate system PyJHora expects.

    PyJHora takes birth time as local time passed to swe.julday (treated as UTC), so all
    dasha boundaries are offsets from that 'local JD'. jd_today must use the same coordinate:
    current UTC JD + utc_offset/24 gives the equivalent local-time JD for right now.
    """
    now = datetime.utcnow()
    jd_utc = utils.julian_day_number((now.year, now.month, now.day), (now.hour, now.minute, now.second))
    return jd_utc + utc_offset / 24.0


def _angle_diff(a: float, b: float) -> float:
    diff = (a - b + 180.0) % 360.0 - 180.0
    return diff


def _julian_day_local(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> float:
    return utils.julian_day_number((year, month, day), (hour, minute, 0))


def _compute_dignities(d1_raw: list) -> list[PlanetDignity]:
    """
    Derive exaltation/debilitation/dignity status for each classical planet
    from D1 placements using PyJHora's house_strengths_of_planets table.
    """
    # Build a planet_id -> (sign, longitude) lookup from d1_raw
    pid_to_sign: dict[int, int] = {}
    for entry in d1_raw:
        pid, (sign, _lon) = entry
        if isinstance(pid, int) and pid in CLASSICAL_PLANET_IDS:
            pid_to_sign[pid] = int(sign)

    result = []
    for pid in CLASSICAL_PLANET_IDS:
        if pid not in pid_to_sign:
            continue
        sign = pid_to_sign[pid]
        score = const.house_strengths_of_planets[pid][sign]
        is_moola = (
            score == 5
            and pid < 7
            and len(const.moola_trikona_of_planets) > pid
            and const.moola_trikona_of_planets[pid] == sign
        )
        dignity_label = "Moolatrikona" if is_moola else DIGNITY_LABELS[score]
        result.append(PlanetDignity(
            planet=PLANET_NAMES[pid],
            sign=sign,
            rashiName=RASHI_NAMES[sign],
            dignityScore=score,
            dignityLabel=dignity_label,
            isMoolatrikona=is_moola,
        ))
    return result


def _angular_distance(a: float, b: float) -> float:
    """Shortest arc between two ecliptic longitudes (degrees)."""
    d = abs(a - b) % 360.0
    return d if d <= 180.0 else 360.0 - d


def _compute_bhava_chalit(
    jd: float, place, planet_names: list[str], d1_raw: list
) -> tuple[dict[str, int], list[dict]]:
    """Bhava Chalit house map + shift list with cusp-proximity strength.

    Returns ({planet_name: bhava_house}, [shift_dicts]) or ({}, []) on failure.
    Only called for EXACT certaintyTier — Lagna degree must be known precisely.

    NOTE: bhava_chart() output format is assumed as [(rasi, (start_lon, cusp_lon,
    end_lon, [planet_ids])), ...]. Verify against live PyJHora if this fails.
    """
    try:
        from jhora.horoscope.chart import charts as _charts
        bhava = _charts.bhava_chart(jd, place, bhava_madhya_method=1)

        # Extract lagna_sign ONCE before any loops
        lagna_sign: int | None = None
        for entry in d1_raw:
            if entry[0] == "L":
                lagna_sign = int(entry[1][0]) % 12
                break
        if lagna_sign is None:
            return {}, []

        # Build planet_id -> bhava_house and cusp data from bhava_chart() output
        pid_to_bhava: dict[int, int] = {}
        pid_to_house_data: dict[int, tuple] = {}
        for house_idx, (_rasi, house_data) in enumerate(bhava):
            house_num = house_idx + 1
            for pid in (house_data[3] if len(house_data) >= 4 else []):
                if isinstance(pid, int) and 0 <= pid < len(planet_names):
                    pid_to_bhava[pid] = house_num
                    pid_to_house_data[pid] = house_data

        # Build planet_id -> rashi_house and ecliptic longitude from d1_raw
        pid_to_rashi: dict[int, int] = {}
        pid_to_lon: dict[int, float] = {}
        for entry in d1_raw:
            pid, (sign, lon) = entry
            if isinstance(pid, int) and 0 <= pid < len(planet_names):
                pid_to_rashi[pid] = (int(sign) - lagna_sign) % 12 + 1
                pid_to_lon[pid] = int(sign) * 30.0 + float(lon)

        bhava_map: dict[str, int] = {}
        shifts: list[dict] = []

        for pid, bhava_house in pid_to_bhava.items():
            name = planet_names[pid]
            bhava_map[name] = bhava_house
            rashi_house = pid_to_rashi.get(pid)
            if rashi_house and bhava_house != rashi_house:
                strength = 0.5  # default when longitude unavailable
                if pid in pid_to_lon and pid in pid_to_house_data:
                    p_lon = pid_to_lon[pid]
                    hd = pid_to_house_data[pid]
                    start_lon, end_lon = hd[0], hd[2]
                    dist_to_boundary = min(
                        _angular_distance(p_lon, start_lon),
                        _angular_distance(p_lon, end_lon),
                    )
                    strength = round(min(1.0, dist_to_boundary / 15.0), 2)
                shifts.append({
                    "planet": name,
                    "rashiHouse": rashi_house,
                    "bhavaHouse": bhava_house,
                    "strength": strength,
                })

        return bhava_map, shifts
    except Exception:
        return {}, []


_TITHI_NAMES = [
    "Pratipada", "Dwitiya", "Tritiya", "Chaturthi", "Panchami",
    "Shashthi", "Saptami", "Ashtami", "Navami", "Dashami",
    "Ekadashi", "Dwadashi", "Trayodashi", "Chaturdashi", "Purnima",
    "Pratipada", "Dwitiya", "Tritiya", "Chaturthi", "Panchami",
    "Shashthi", "Saptami", "Ashtami", "Navami", "Dashami",
    "Ekadashi", "Dwadashi", "Trayodashi", "Chaturdashi", "Amavasya",
]
# Tithi lords cycle through Sun–Saturn (1=Pratipada→Sun, 2=Dwitiya→Moon, …, 7→Saturn, then repeats)
# Purnima (15) is ruled by Moon; Amavasya (30) is ruled by Sun in classical texts.
_TITHI_LORD_CYCLE = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
_TITHI_LORDS = [_TITHI_LORD_CYCLE[(i) % 7] for i in range(30)]
_TITHI_LORDS[14] = "Moon"   # Purnima — Moon
_TITHI_LORDS[29] = "Sun"    # Amavasya — Sun

_VARA_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
_VARA_LORDS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]


def _compute_panchanga(jd: float, place: Place) -> PanchangaInfo:
    try:
        tithi_val = tithi(jd, place)
        tithi_index = max(1, min(30, int(tithi_val[0])))
    except Exception:
        tithi_index = 1
    try:
        vara_index = int(vaara(jd, place)) % 7
    except Exception:
        vara_index = 0
    paksha = "Shukla" if tithi_index <= 15 else "Krishna"
    return PanchangaInfo(
        tithiIndex=tithi_index,
        tithiName=_TITHI_NAMES[tithi_index - 1],
        tithiLord=_TITHI_LORDS[tithi_index - 1],
        paksha=paksha,
        varaIndex=vara_index,
        varaName=_VARA_NAMES[vara_index],
        varaLord=_VARA_LORDS[vara_index],
    )


def _compute_yogas(d1_raw: list, d9_raw: list | None) -> list[YogaResult]:
    """
    Check for career-relevant yogas using PyJHora functions.
    d1_raw must include Lagna ('L') as an entry — charts.rasi_chart() provides this.
    d9_raw is required for Neecha Bhanga Rule 4; pass None for APPROXIMATE certainty.
    """
    # PyJHora yoga functions expect planet_positions in format:
    # [[planet_id_or_'L', (sign, longitude)], ...]
    planet_positions = d1_raw  # rasi_chart already includes lagna

    results: list[YogaResult] = []

    # ── Pancha Mahapurusha Yogas ──────────────────────────────────────────────

    yoga_checks = [
        (
            yoga_module.hamsa_yoga_from_planet_positions,
            "Hamsa Yoga",
            ["Jupiter"],
            "Jupiter in Sagittarius, Pisces, or Cancer in a Kendra from Lagna — wisdom, teaching, advisory roles",
        ),
        (
            yoga_module.ruchaka_yoga_from_planet_positions,
            "Ruchaka Yoga",
            ["Mars"],
            "Mars in Aries, Scorpio, or Capricorn in a Kendra — leadership, discipline, physical or defence careers",
        ),
        (
            yoga_module.bhadra_yoga_from_planet_positions,
            "Bhadra Yoga",
            ["Mercury"],
            "Mercury in Gemini or Virgo in a Kendra — analytical, communication, and technical strengths",
        ),
        (
            yoga_module.sasa_yoga_from_planet_positions,
            "Sasa Yoga",
            ["Saturn"],
            "Saturn in Capricorn, Aquarius, or Libra in a Kendra — structured, long-horizon, administrative roles",
        ),
        (
            yoga_module.maalavya_yoga_from_planet_positions,
            "Maalavya Yoga",
            ["Venus"],
            "Venus in Taurus, Libra, or Pisces in a Kendra — creative, aesthetic, people-facing careers",
        ),
    ]

    for fn, name, planets, desc in yoga_checks:
        try:
            present = bool(fn(planet_positions))
        except Exception:
            present = False
        results.append(YogaResult(yoga=name, present=present, planets=planets, description=desc))

    # ── Gaja Kesari Yoga ──────────────────────────────────────────────────────

    try:
        gk_present = bool(yoga_module.gaja_kesari_yoga_from_planet_positions(planet_positions))
    except Exception:
        gk_present = False
    results.append(YogaResult(
        yoga="Gaja Kesari Yoga",
        present=gk_present,
        planets=["Jupiter", "Moon"],
        description="Jupiter in Kendra from Moon — reputation, public recognition, advisory influence",
    ))

    # ── Raja Yogas (need planet pairs) ───────────────────────────────────────

    try:
        h_to_p = jhora_utils.get_house_planet_list_from_planet_positions(planet_positions)
        pairs = raja_yoga.get_raja_yoga_pairs_from_planet_positions(planet_positions)
    except Exception:
        pairs = []

    dharma_found_pairs: list[str] = []
    vipareetha_found_pairs: list[str] = []
    neecha_bhanga_found_planets: list[str] = []

    for p1, p2 in pairs:
        try:
            if raja_yoga.dharma_karmadhipati_raja_yoga_from_planet_positions(planet_positions, p1, p2):
                dharma_found_pairs.append(f"{PLANET_NAMES[p1]}-{PLANET_NAMES[p2]}")
        except Exception:
            pass

        try:
            if raja_yoga.vipareetha_raja_yoga_from_planet_positions(planet_positions, p1, p2):
                vipareetha_found_pairs.append(f"{PLANET_NAMES[p1]}-{PLANET_NAMES[p2]}")
        except Exception:
            pass

        try:
            if raja_yoga.neecha_bhanga_raja_yoga_from_planet_positions(planet_positions, p1, p2):
                # Rules 1–3 (PyJHora): record which planets in this pair are debilitated
                p_to_h = jhora_utils.get_planet_to_house_dict_from_chart(h_to_p)
                for pid in [p1, p2]:
                    if isinstance(pid, int) and pid in CLASSICAL_PLANET_IDS:
                        sign = p_to_h.get(pid)
                        if sign is not None and const.house_strengths_of_planets[pid][sign] == const._DEBILITATED_NEECHAM:
                            name_str = PLANET_NAMES[pid]
                            if name_str not in neecha_bhanga_found_planets:
                                neecha_bhanga_found_planets.append(name_str)
        except Exception:
            pass

    # ── Neecha Bhanga Rules 4 & 5 (implemented here; not in PyJHora) ─────────

    # Build D1 planet-to-sign lookup (excluding Lagna)
    p_to_h_d1: dict[int, int] = {}
    for entry in d1_raw:
        pid, (sign, _) = entry
        if isinstance(pid, int) and pid in CLASSICAL_PLANET_IDS:
            p_to_h_d1[pid] = int(sign)

    # Build D9 planet-to-sign lookup if available
    p_to_h_d9: dict[int, int] = {}
    if d9_raw:
        for entry in d9_raw:
            pid, (sign, _) = entry
            if isinstance(pid, int) and pid in CLASSICAL_PLANET_IDS:
                p_to_h_d9[pid] = int(sign)

    # Lagna sign and Moon sign from D1 (needed for Kendra checks)
    lagna_sign: int | None = None
    for entry in d1_raw:
        pid, (sign, _) = entry
        if pid == "L":
            lagna_sign = int(sign)
            break
    moon_sign = p_to_h_d1.get(1)  # Moon = planet ID 1

    for pid in CLASSICAL_PLANET_IDS:
        d1_sign = p_to_h_d1.get(pid)
        if d1_sign is None:
            continue
        if const.house_strengths_of_planets[pid][d1_sign] != const._DEBILITATED_NEECHAM:
            continue  # not debilitated in D1 — rules 4/5 not applicable
        if PLANET_NAMES[pid] in neecha_bhanga_found_planets:
            continue  # already confirmed via rules 1–3

        # Rule 4: debilitated planet is Exalted in D9
        if d9_raw and pid in p_to_h_d9:
            d9_sign = p_to_h_d9[pid]
            if const.house_strengths_of_planets[pid][d9_sign] >= const._EXALTED_UCCHAM:
                neecha_bhanga_found_planets.append(PLANET_NAMES[pid])
                continue

        # Rule 5: the planet that gets exalted in the debilitated planet's D1 sign
        # is in a Kendra from Lagna or Moon
        # Find which planet is exalted in d1_sign
        exalting_planet: int | None = None
        for other_pid in range(7):  # Sun–Saturn only (Rahu/Ketu exaltation less classical)
            if const.house_strengths_of_planets[other_pid][d1_sign] >= const._EXALTED_UCCHAM:
                exalting_planet = other_pid
                break
        if exalting_planet is not None and exalting_planet in p_to_h_d1:
            ep_sign = p_to_h_d1[exalting_planet]
            kendra_from_lagna = house_module.quadrants_of_the_raasi(lagna_sign) if lagna_sign is not None else []
            kendra_from_moon  = house_module.quadrants_of_the_raasi(moon_sign)  if moon_sign  is not None else []
            if ep_sign in kendra_from_lagna or ep_sign in kendra_from_moon:
                neecha_bhanga_found_planets.append(PLANET_NAMES[pid])

    # Determine whether Rule 4 was skipped (APPROXIMATE — no D9)
    any_debilitated = any(
        const.house_strengths_of_planets[pid][sign] == const._DEBILITATED_NEECHAM
        for pid, sign in p_to_h_d1.items()
    )
    nb_description = (
        "Debilitation of a planet cancelled by specific chart conditions — apparent weakness transforms into strength"
        if d9_raw or not any_debilitated
        else "Debilitation of a planet cancelled by specific chart conditions — apparent weakness transforms into strength (note: Rule 4 / Navamsa exaltation not evaluated — birth time certainty is APPROXIMATE)"
    )

    results.append(YogaResult(
        yoga="Dharma Karmadhipati Yoga",
        present=bool(dharma_found_pairs),
        planets=list({p for pair in dharma_found_pairs for p in pair.split("-")}),
        description="9th and 10th house lords in association — career aligned with dharma and higher purpose",
    ))

    results.append(YogaResult(
        yoga="Vipareetha Raja Yoga",
        present=bool(vipareetha_found_pairs),
        planets=list({p for pair in vipareetha_found_pairs for p in pair.split("-")}),
        description="Lords of 6th, 8th, or 12th in mutual association — success through unconventional or adversarial paths",
    ))

    results.append(YogaResult(
        yoga="Neecha Bhanga Raja Yoga",
        present=bool(neecha_bhanga_found_planets),
        planets=neecha_bhanga_found_planets,
        description=nb_description,
    ))

    return results


def _compute_parivartana(d1_raw: list) -> list[YogaResult]:
    """
    Detect Parivartana Yogas (mutual sign exchange) among the 7 classical planets.
    Returns one YogaResult per exchange found; returns nothing when no exchanges exist.

    Classification:
      Maha Parivartana  — both planets in kendras/trikonas (no dusthana involved)
      Dainya Parivartana — at least one planet in a dusthana (6/8/12)
      Parivartana        — all other exchanges (e.g. 2nd/11th, 3rd/2nd)
    """
    lagna_sign: int | None = None
    for entry in d1_raw:
        pid, (sign, _) = entry
        if pid == "L":
            lagna_sign = int(sign)
            break
    if lagna_sign is None:
        return []

    pid_to_sign: dict[int, int] = {}
    for entry in d1_raw:
        pid, (sign, _) = entry
        if isinstance(pid, int) and pid in _PLANET_OWN_SIGNS:
            pid_to_sign[pid] = int(sign)

    pid_to_house: dict[int, int] = {
        pid: (sign - lagna_sign) % 12 + 1
        for pid, sign in pid_to_sign.items()
    }

    results: list[YogaResult] = []
    planet_ids = list(_PLANET_OWN_SIGNS.keys())

    for i, p1 in enumerate(planet_ids):
        for p2 in planet_ids[i + 1:]:
            if p1 not in pid_to_sign or p2 not in pid_to_sign:
                continue
            if pid_to_sign[p1] not in _PLANET_OWN_SIGNS[p2]:
                continue
            if pid_to_sign[p2] not in _PLANET_OWN_SIGNS[p1]:
                continue

            h1, h2 = pid_to_house[p1], pid_to_house[p2]
            n1, n2 = PLANET_NAMES[p1], PLANET_NAMES[p2]

            if h1 in _DUSTHANA_HOUSES or h2 in _DUSTHANA_HOUSES:
                yoga_name = "Dainya Parivartana Yoga"
                desc = (
                    f"{n1} (house {h1}) and {n2} (house {h2}) exchange signs. "
                    f"A dusthana is involved — career results flow through adversity, "
                    f"research, foreign environments, or hidden channels rather than "
                    f"mainstream visibility. Success is possible but comes through challenge."
                )
            elif (h1 in _KENDRA_HOUSES or h1 in _TRIKONA_HOUSES) and \
                 (h2 in _KENDRA_HOUSES or h2 in _TRIKONA_HOUSES):
                yoga_name = "Maha Parivartana Yoga"
                desc = (
                    f"{n1} (house {h1}) and {n2} (house {h2}) exchange signs. "
                    f"Both planets are in angular or trinal houses — this is a powerful "
                    f"combination that effectively merges the themes of houses {h1} and {h2}, "
                    f"strongly supporting career and life purpose."
                )
            else:
                yoga_name = "Parivartana Yoga"
                desc = (
                    f"{n1} (house {h1}) and {n2} (house {h2}) exchange signs. "
                    f"Each planet functions as though it also occupies the other's house, "
                    f"linking the themes of houses {h1} and {h2}."
                )

            results.append(YogaResult(
                yoga=yoga_name,
                present=True,
                planets=[n1, n2],
                description=desc,
            ))

    return results


def _compute_sade_sati(natal_moon_sign: int, current_saturn_sign: int) -> SadeSatiInfo:
    rising_sign  = (natal_moon_sign - 1) % 12
    setting_sign = (natal_moon_sign + 1) % 12
    if current_saturn_sign == natal_moon_sign:
        return SadeSatiInfo(active=True, phase="peak",
            description="Saturn transiting natal Moon sign — peak Sade Sati phase.")
    elif current_saturn_sign == rising_sign:
        return SadeSatiInfo(active=True, phase="rising",
            description="Saturn in the sign before natal Moon — Sade Sati rising phase.")
    elif current_saturn_sign == setting_sign:
        return SadeSatiInfo(active=True, phase="setting",
            description="Saturn in the sign after natal Moon — Sade Sati setting phase.")
    return SadeSatiInfo(active=False, description="No active Sade Sati.")


def _compute_dasha_table(
    dasha_key: str, jd_birth: float, place: Place, jd_today: float, seed_planet
) -> list[MahaDashaPeriod]:
    """Return all mahadashas and their antardashas for the birth chart."""
    y_b, m_b, d_b, fh_b = utils.jd_to_gregorian(jd_birth)
    dob = drik.Date(int(y_b), int(m_b), int(d_b))
    tob = (fh_b, 0, 0)

    try:
        if dasha_key == "Vimshottari":
            _, rows = vimsottari.get_vimsottari_dhasa_bhukthi(
                jd_birth, place,
                dhasa_starting_planet=seed_planet,
                dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
            )
        else:
            module_name = _DASHA_MODULE_NAMES.get(dasha_key)
            if not module_name:
                return []
            mod = importlib.import_module(f"jhora.horoscope.dhasa.graha.{module_name}")
            extra = {"round_duration": False} if dasha_key in _PATCHED_DASHA_KEYS else {}
            dhasa_fn_name = _DASHA_GET_DHASAS.get(dasha_key, "get_dhasa_bhukthi")
            dhasa_fn = getattr(mod, dhasa_fn_name)
            try:
                rows = dhasa_fn(
                    dob, tob, place,
                    dhasa_starting_planet=seed_planet,
                    dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
                    **extra,
                )
            except TypeError:
                # Unpatched modules (ashtottari, chaturaaseeti_sama, dwisatpathi) use
                # (jd_birth, place) rather than (dob, tob, place)
                rows = dhasa_fn(
                    jd_birth, place,
                    dhasa_starting_planet=seed_planet,
                    dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
                )
    except Exception:
        logger.warning("Failed to compute dasha table for %s", dasha_key)
        return []

    result: list[MahaDashaPeriod] = []
    for lords_tuple, start_tuple, duration_years in rows:
        maha_pid = lords_tuple[0]
        antar_pid = lords_tuple[1]
        start_jd = utils.julian_day_number(
            drik.Date(int(start_tuple[0]), int(start_tuple[1]), int(start_tuple[2])),
            (start_tuple[3], 0, 0),
        )
        end_jd    = start_jd + duration_years * const.sidereal_year
        end_tuple = utils.jd_to_gregorian(end_jd)
        start_str = f"{MONTH_NAMES[int(start_tuple[1]) - 1]} {int(start_tuple[0])}"
        end_str   = f"{MONTH_NAMES[int(end_tuple[1]) - 1]} {int(end_tuple[0])}"
        antar_current = start_jd <= jd_today < end_jd

        if not result or result[-1].planet != PLANET_NAMES[maha_pid]:
            result.append(MahaDashaPeriod(
                planet=PLANET_NAMES[maha_pid],
                start=start_str,
                end=end_str,
                isCurrent=antar_current,
                antarDashas=[],
            ))
        else:
            result[-1].end = end_str
            if antar_current:
                result[-1].isCurrent = True

        result[-1].antarDashas.append(AntarDashaPeriod(
            planet=PLANET_NAMES[antar_pid],
            start=start_str,
            end=end_str,
            isCurrent=antar_current,
        ))

    return result


# ── Pratyantara dasha (level 3) computation ──────────────────────────────────

def _compute_pratyantara_for_antar(
    dasha_key: str,
    jd_birth: float,
    place: Place,
    seed_planet,
    maha_pid: int,
    antar_pid: int,
    start_tuple: tuple,   # (year, month, day, frac_hour) from PyJHora
    end_tuple: tuple,     # same format
    jd_today: float,
) -> list[PratyantaraPeriod]:
    """Return pratyantara sub-periods for one antardasha.

    Always uses *_immediate_children — never get_dhasa_bhukthi(level=3) — to
    guarantee proportional durations for all dasha types.
    """
    try:
        if dasha_key == "Vimshottari":
            children = vimsottari.vimsottari_immediate_children(
                parent_lords=(maha_pid, antar_pid),
                parent_start=start_tuple,
                parent_end=end_tuple,
                antardhasa_option=1,
                dhasa_starting_planet=seed_planet,
            )
        else:
            module_name = _DASHA_MODULE_NAMES.get(dasha_key)
            children_fn_name = _DASHA_CHILDREN_FN.get(dasha_key)
            if not module_name or not children_fn_name:
                return []
            mod = importlib.import_module(f"jhora.horoscope.dhasa.graha.{module_name}")
            children_fn = getattr(mod, children_fn_name)

            if dasha_key in _PATCHED_DASHA_KEYS:
                children = children_fn(
                    parent_lords=(maha_pid, antar_pid),
                    parent_start=start_tuple,
                    parent_end=end_tuple,
                    jd_at_dob=jd_birth,
                    place=place,
                    antardhasa_option=1,
                )
            else:
                # Unpatched module — try patched-style signature first, fall back
                try:
                    children = children_fn(
                        parent_lords=(maha_pid, antar_pid),
                        parent_start=start_tuple,
                        parent_end=end_tuple,
                        jd_at_dob=jd_birth,
                        place=place,
                        antardhasa_option=1,
                    )
                except TypeError:
                    children = children_fn(
                        parent_lords=(maha_pid, antar_pid),
                        parent_start=start_tuple,
                        parent_end=end_tuple,
                    )

        result: list[PratyantaraPeriod] = []
        for row in children:
            lords_t, s_t, e_t = row[0], row[1], row[2]
            pratyantar_pid = lords_t[2]
            s_jd = utils.julian_day_number(
                drik.Date(int(s_t[0]), int(s_t[1]), int(s_t[2])), (s_t[3], 0, 0)
            )
            e_jd = utils.julian_day_number(
                drik.Date(int(e_t[0]), int(e_t[1]), int(e_t[2])), (e_t[3], 0, 0)
            )
            s_str = f"{MONTH_NAMES[int(s_t[1]) - 1]} {int(s_t[0])}"
            e_str = f"{MONTH_NAMES[int(e_t[1]) - 1]} {int(e_t[0])}"
            result.append(PratyantaraPeriod(
                planet=PLANET_NAMES[pratyantar_pid],
                start=s_str,
                end=e_str,
                isCurrent=(s_jd <= jd_today < e_jd),
            ))
        return result
    except Exception:
        logger.warning(
            "Pratyantara failed for %s maha=%s antar=%s", dasha_key, maha_pid, antar_pid
        )
        return []


def compute_pratyantara_for_request(req: PratyantaraRequest) -> PratyantaraResponse:
    """Return pratyantara sub-periods for the requested maha/antar pair."""
    try:
        y, m, d = [int(x) for x in req.date.split("-")]
        hh, mm  = [int(x) for x in req.time.split(":")]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid date/time format: {exc}") from exc

    if req.confirmedLat is None or req.confirmedLon is None or req.confirmedUtcOffset is None:
        raise HTTPException(
            status_code=422,
            detail="confirmedLat, confirmedLon and confirmedUtcOffset are required",
        )
    place = Place(req.place, req.confirmedLat, req.confirmedLon, req.confirmedUtcOffset)

    swe.set_ephe_path(str(_EPHE_PATH))
    set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

    jd_birth = utils.julian_day_number((y, m, d), (hh, mm, 0))
    jd_today = _now_local_jd(utc_offset)

    maha_pid = PLANET_NAME_TO_PID.get(req.maha_planet)
    antar_pid = PLANET_NAME_TO_PID.get(req.antar_planet)
    if maha_pid is None or antar_pid is None:
        return PratyantaraResponse(
            maha_planet=req.maha_planet,
            antar_planet=req.antar_planet,
            pratyantaraDashas=[],
        )

    # Determine dasha type (same logic as compute_chart)
    try:
        d1_raw = charts.rasi_chart(jd_birth, place)
        lagna_sign = _lagna_sign_from_raw(d1_raw)
        lagna_long = _lagna_longitude(d1_raw)
        panchanga = _compute_panchanga(jd_birth, place)
        seed_planet, _ = _dasha_seed_planet(d1_raw, lagna_sign, panchanga)

        try:
            applicable = applicability_check((y, m, d), (hh, mm, 0), place)
        except Exception:
            applicable = []

        eligibility_reasons: dict[str, str] = {
            k: v for k, v in _DASHA_ELIGIBILITY_REASONS.items() if k in applicable
        }
        shodasottari_reason = check_shodasottari(jd_birth, place, lagna_long)
        if shodasottari_reason:
            applicable.append("shodasottari")
            eligibility_reasons["shodasottari"] = shodasottari_reason
        shattrimsa_reason = check_shattrimsa_sama(jd_birth, place, lagna_long)
        if shattrimsa_reason:
            applicable.append("shattrimsa_sama")
            eligibility_reasons["shattrimsa_sama"] = shattrimsa_reason

        dasha_key, _, _ = select_primary_dasha(applicable, d1_raw, lagna_sign, eligibility_reasons)
        if dasha_key == "ashtottari":
            dasha_key = "Vimshottari"
    except Exception:
        logger.warning("Pratyantara: dasha selection failed; defaulting to Vimshottari")
        dasha_key = "Vimshottari"
        seed_planet = 1

    # Re-assert ayanamsa after conditional dasha applicability checks may reset it
    swe.set_ephe_path(str(_EPHE_PATH))
    set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

    # Find the target antardasha row to obtain start_tuple and end_tuple
    y_b, m_b, d_b, fh_b = utils.jd_to_gregorian(jd_birth)
    dob = drik.Date(int(y_b), int(m_b), int(d_b))
    tob = (fh_b, 0, 0)

    start_tuple: tuple | None = None
    end_tuple: tuple | None = None

    try:
        if dasha_key == "Vimshottari":
            _, rows = vimsottari.get_vimsottari_dhasa_bhukthi(
                jd_birth, place,
                dhasa_starting_planet=seed_planet,
                dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
            )
        else:
            module_name = _DASHA_MODULE_NAMES.get(dasha_key)
            if not module_name:
                return PratyantaraResponse(
                    maha_planet=req.maha_planet,
                    antar_planet=req.antar_planet,
                    pratyantaraDashas=[],
                )
            mod = importlib.import_module(f"jhora.horoscope.dhasa.graha.{module_name}")
            extra = {"round_duration": False} if dasha_key in _PATCHED_DASHA_KEYS else {}
            dhasa_fn_name = _DASHA_GET_DHASAS.get(dasha_key, "get_dhasa_bhukthi")
            dhasa_fn = getattr(mod, dhasa_fn_name)
            try:
                rows = dhasa_fn(
                    dob, tob, place,
                    dhasa_starting_planet=seed_planet,
                    dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
                    **extra,
                )
            except TypeError:
                rows = dhasa_fn(
                    jd_birth, place,
                    dhasa_starting_planet=seed_planet,
                    dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
                )

        for lords_tuple, s_tuple, duration_years in rows:
            if lords_tuple[0] == maha_pid and lords_tuple[1] == antar_pid:
                start_jd = utils.julian_day_number(
                    drik.Date(int(s_tuple[0]), int(s_tuple[1]), int(s_tuple[2])),
                    (s_tuple[3], 0, 0),
                )
                end_jd = start_jd + float(duration_years) * const.sidereal_year
                start_tuple = s_tuple
                end_tuple = utils.jd_to_gregorian(end_jd)
                break
    except Exception:
        logger.warning(
            "Pratyantara: failed to find antardasha row for %s/%s in %s",
            req.maha_planet, req.antar_planet, dasha_key,
        )

    if start_tuple is None or end_tuple is None:
        return PratyantaraResponse(
            maha_planet=req.maha_planet,
            antar_planet=req.antar_planet,
            pratyantaraDashas=[],
        )

    pratyantar_list = _compute_pratyantara_for_antar(
        dasha_key, jd_birth, place, seed_planet,
        maha_pid, antar_pid, start_tuple, end_tuple, jd_today,
    )
    return PratyantaraResponse(
        maha_planet=req.maha_planet,
        antar_planet=req.antar_planet,
        pratyantaraDashas=pratyantar_list,
    )


# ── Main computation ──────────────────────────────────────────────────────────

def compute_chart(request: ComputeRequest) -> ComputeResponse:
    try:
        y, m, d = [int(x) for x in request.date.split("-")]
        hh, mm  = [int(x) for x in request.time.split(":")]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid date/time format: {exc}") from exc

    if request.confirmedLat is None or request.confirmedLon is None or request.confirmedUtcOffset is None:
        raise HTTPException(
            status_code=422,
            detail="confirmedLat, confirmedLon and confirmedUtcOffset are required",
        )
    lat, lon, utc_offset, city_resolved = (
        request.confirmedLat, request.confirmedLon, request.confirmedUtcOffset, request.place
    )

    place = Place(request.place, lat, lon, utc_offset)

    # Re-assert ayanamsa and ephe path on every request.
    # The swe global sid-mode can be reset by other PyJHora modules between requests.
    swe.set_ephe_path(str(_EPHE_PATH))
    set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

    try:
        jd_birth = utils.julian_day_number((y, m, d), (hh, mm, 0))
        jd_today = _now_local_jd(utc_offset)

        d1_raw = charts.rasi_chart(jd_birth, place)

        d9_raw  = charts.navamsa_chart(d1_raw) \
                  if request.certaintyTier == CertaintyTier.EXACT else None
        d10_raw = charts.dasamsa_chart(d1_raw) \
                  if request.certaintyTier == CertaintyTier.EXACT else None

        # Retrograde set for birth time (excludes Rahu/Ketu; handled via ALWAYS_RETROGRADE_PIDS)
        try:
            retro_pids = set(planets_in_retrograde(jd_birth, place))
        except Exception:
            logger.warning("planets_in_retrograde failed; retrograde data will be unavailable")
            retro_pids = set()

        lagna_sign = _lagna_sign_from_raw(d1_raw)

        # Compute derived qualities; d9_raw passed for Neecha Bhanga Rule 4
        planet_dignities = _compute_dignities(d1_raw)
        yogas = _compute_yogas(d1_raw, d9_raw)
        yogas.extend(_compute_parivartana(d1_raw))
        yogas.extend(_compute_yoga_karakas(d1_raw, lagna_sign))
        panchanga = _compute_panchanga(jd_birth, place)

        # Re-assert before conditional dasha block — applicability_check() calls
        # charts.divisional_chart() internally which can reset swe's sid-mode.
        swe.set_ephe_path(str(_EPHE_PATH))
        set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

        # ── Conditional dasha selection (PVR Narasimha Rao's algorithm) ─────────
        lagna_long = _lagna_longitude(d1_raw)

        try:
            applicable = applicability_check((y, m, d), (hh, mm, 0), place)
        except Exception:
            logger.warning("applicability_check failed; using Vimshottari")
            applicable = []

        # Collect birth-condition reasons for each eligible dasha
        eligibility_reasons: dict[str, str] = {
            k: v for k, v in _DASHA_ELIGIBILITY_REASONS.items() if k in applicable
        }

        shodasottari_reason = check_shodasottari(jd_birth, place, lagna_long)
        if shodasottari_reason:
            applicable.append("shodasottari")
            eligibility_reasons["shodasottari"] = shodasottari_reason

        shattrimsa_reason = check_shattrimsa_sama(jd_birth, place, lagna_long)
        if shattrimsa_reason:
            applicable.append("shattrimsa_sama")
            eligibility_reasons["shattrimsa_sama"] = shattrimsa_reason

        dasha_key, dasha_type, dasha_type_reason = select_primary_dasha(
            applicable, d1_raw, lagna_sign, eligibility_reasons
        )

        # Ashtottari: fall back to Vimshottari — start-date calculation has a
        # wrap-around bug in PyJHora for natives whose seed nakshatra falls in
        # Rahu's range (nakshatras 26-2), producing a future MD start rather than
        # the correct past date.
        if dasha_key == "ashtottari":
            dasha_key = "Vimshottari"
            dasha_type = "Vimshottari"

        # Moon-weak → Lagna → Sun seed nakshatra fallback (applies to all dasha systems)
        seed_planet, seed_reason = _dasha_seed_planet(d1_raw, lagna_sign, panchanga)

        if dasha_key == "Vimshottari":
            running = vimsottari.get_running_dhasa_for_given_date(
                jd_today, jd_birth, place, dhasa_starting_planet=seed_planet
            )
        else:
            try:
                running = _get_running_conditional_dasha(
                    dasha_key, jd_today, jd_birth, place, seed_planet=seed_planet
                )
            except Exception as exc:
                logger.exception(
                    "Conditional dasha '%s' failed in _get_running_conditional_dasha; falling back to Vimshottari",
                    dasha_key,
                )
                running = vimsottari.get_running_dhasa_for_given_date(
                    jd_today, jd_birth, place, dhasa_starting_planet=seed_planet
                )
                dasha_key  = "Vimshottari"
                dasha_type = "Vimshottari"

        # Re-assert before Narayana — conditional dasha modules may have reset sid-mode.
        swe.set_ephe_path(str(_EPHE_PATH))
        set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

        # ── Narayana dasha (secondary, EXACT tier only) ────────────────────────
        narayana_dasha: NarayanaPeriod | None = None
        if request.certaintyTier == CertaintyTier.EXACT:
            try:
                narayana_running = narayana_module.get_running_dhasa_for_given_date(
                    jd_today, jd_birth, place
                )
                narayana_dasha = _parse_narayana_dasha(narayana_running)
            except Exception:
                logger.warning("Narayana dasha computation failed")

        # Re-assert again — narayana/conditional dasha modules may have reset sid-mode.
        swe.set_ephe_path(str(_EPHE_PATH))
        set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

        natal_moon_sign = next(int(sign) for pid, (sign, _) in d1_raw if pid == 1)
        today_rasi = charts.rasi_chart(jd_today, place)
        current_saturn_sign = next(int(sign) for pid, (sign, _) in today_rasi if pid == 6)
        sade_sati = _compute_sade_sati(natal_moon_sign, current_saturn_sign)

        _combust_eligible = [n for n in PLANET_NAME_TO_PID if n not in ("Sun", "Rahu", "Ketu")]
        combust_data: dict[str, float] = {}
        for _name in _combust_eligible:
            _intensity = combustion_intensity(_name, d1_raw)
            if _intensity > 0:
                combust_data[_name] = round(_intensity, 4)

        bhava_chalit_map: dict[str, int] = {}
        bhava_shifts_raw: list[dict] = []
        if request.certaintyTier == CertaintyTier.EXACT:
            bhava_chalit_map, bhava_shifts_raw = _compute_bhava_chalit(
                jd_birth, place, PLANET_NAMES, d1_raw
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("PyJHora computation failed for %s %s %s", request.date, request.time, request.place)
        raise HTTPException(status_code=502, detail="Chart computation failed") from exc

    return ComputeResponse(
        certaintyTier=request.certaintyTier.value,
        d1=_parse_chart(d1_raw, retro_pids, include_nakshatra=True),
        d9=_parse_chart(d9_raw, retro_pids)  if d9_raw  else None,
        d10=_parse_chart(d10_raw, retro_pids) if d10_raw else None,
        dasha=_parse_dasha(running),
        dashaType=dasha_type,
        dashaSeed={1: "Moon", "L": "Lagna", 0: "Sun"}.get(seed_planet, "Moon"),
        dashaTypeReason=dasha_type_reason,
        dashaSeedReason=seed_reason,
        narayanaDasha=narayana_dasha,
        cityResolved=city_resolved,
        lat=lat,
        lng=lon,
        planetDignities=planet_dignities,
        yogas=yogas,
        panchanga=panchanga,
        sadeSati=sade_sati,
        dashaTable=_compute_dasha_table(dasha_key, jd_birth, place, jd_today, seed_planet),
        combustData=combust_data,
        bhavaChalit=bhava_chalit_map if bhava_chalit_map else None,
        bhavaShifts=[BhavaShift(**s) for s in bhava_shifts_raw],
    )


def _resolve_place_for_date(
    place_name: str,
    confirmed_lat: float | None = None,
    confirmed_lon: float | None = None,
    confirmed_utc_offset: float | None = None,
) -> tuple[Place, str]:
    if confirmed_lat is None or confirmed_lon is None or confirmed_utc_offset is None:
        raise HTTPException(
            status_code=422,
            detail="confirmedLat, confirmedLon and confirmedUtcOffset are required",
        )
    return Place(place_name, confirmed_lat, confirmed_lon, confirmed_utc_offset), place_name


def _parse_query_chart(jd: float, place: Place, include_nakshatra: bool = False) -> list[PlacementRow]:
    try:
        retro_pids = set(planets_in_retrograde(jd, place))
    except Exception:
        retro_pids = set()
    return _parse_chart(charts.rasi_chart(jd, place), retro_pids, include_nakshatra=include_nakshatra)


def compute_transits(request: "TransitRequest") -> dict:
    swe.set_ephe_path(str(_EPHE_PATH))
    set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

    try:
        y, m, d = [int(x) for x in request.date.split("-")]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid date format: {exc}") from exc

    jd = _julian_day_local(y, m, d, 12, 0)
    place_obj, _city_resolved = _resolve_place_for_date(
        request.place,
        request.confirmedLat, request.confirmedLon, request.confirmedUtcOffset,
    )
    placements = _parse_query_chart(jd, place_obj, include_nakshatra=False)
    return {
        "placements": placements,
        "date": request.date,
    }


def _find_solar_return_jd(target_longitude: float, approx_jd: float, place: Place) -> float:
    step = 0.25
    max_days = 7
    samples = []
    for offset in range(int(-max_days / step), int(max_days / step) + 1):
        jd = approx_jd + offset * step
        value = solar_longitude(jd - place.timezone / 24.0)
        samples.append((jd, _angle_diff(value, target_longitude)))

    bracket = None
    for prev, curr in zip(samples, samples[1:]):
        if prev[1] == 0 or curr[1] == 0:
            return prev[0] if prev[1] == 0 else curr[0]
        if prev[1] < 0 < curr[1] or prev[1] > 0 > curr[1]:
            bracket = (prev[0], curr[0])
            break

    if bracket is None:
        raise HTTPException(status_code=502, detail="Could not locate the solar return moment")

    low, high = bracket
    low_val = solar_longitude(low - place.timezone / 24.0)
    high_val = solar_longitude(high - place.timezone / 24.0)
    low_diff = _angle_diff(low_val, target_longitude)
    high_diff = _angle_diff(high_val, target_longitude)

    for _ in range(60):
        mid = (low + high) / 2.0
        mid_val = solar_longitude(mid - place.timezone / 24.0)
        mid_diff = _angle_diff(mid_val, target_longitude)
        if abs(mid_diff) < 0.001:
            return mid
        if low_diff * mid_diff <= 0:
            high = mid
            high_diff = mid_diff
        else:
            low = mid
            low_diff = mid_diff

    return (low + high) / 2.0


def compute_solar_return(request: "SolarReturnRequest") -> dict:
    swe.set_ephe_path(str(_EPHE_PATH))
    set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)

    try:
        y, m, d = [int(x) for x in request.date.split("-")]
        hh, mm = [int(x) for x in request.time.split(":")]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid date/time format: {exc}") from exc

    place_obj, _city_resolved = _resolve_place_for_date(
        request.place,
        request.confirmedLat, request.confirmedLon, request.confirmedUtcOffset,
    )
    jd_birth = utils.julian_day_number((y, m, d), (hh, mm, 0))
    natal_sun = solar_longitude(jd_birth - place_obj.timezone / 24.0)

    current_year = datetime.utcnow().year
    try:
        approx_dt = datetime(current_year, m, d, hh, mm)
    except ValueError:
        approx_dt = datetime(current_year, min(m, 2), min(d, 28), hh, mm)

    approx_jd = utils.julian_day_number((approx_dt.year, approx_dt.month, approx_dt.day), (approx_dt.hour, approx_dt.minute, 0))
    solar_return_jd = _find_solar_return_jd(natal_sun, approx_jd, place_obj)
    placements = _parse_query_chart(solar_return_jd, place_obj, include_nakshatra=False)

    local_y, local_m, local_d, local_hours = utils.jd_to_local(solar_return_jd, place_obj)
    hour = int(local_hours)
    minute = int((local_hours - hour) * 60)
    solar_return_timestamp = f"{local_y:04d}-{local_m:02d}-{local_d:02d}T{hour:02d}:{minute:02d}:00"

    return {
        "placements": placements,
        "solarReturnDate": solar_return_timestamp,
    }
