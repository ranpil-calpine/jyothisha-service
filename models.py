from enum import Enum
from typing import Optional
from pydantic import BaseModel


class CertaintyTier(str, Enum):
    EXACT = "EXACT"
    APPROXIMATE = "APPROXIMATE"


class ComputeRequest(BaseModel):
    date: str             # ISO-8601 date "1999-08-15"
    time: str             # 24-hour local time "06:45"
    place: str            # City name e.g. "Pune"
    certaintyTier: CertaintyTier
    confirmedLat: Optional[float] = None
    confirmedLon: Optional[float] = None
    confirmedUtcOffset: Optional[float] = None  # hours, computed from timezone + birth date


class PlacementRow(BaseModel):
    planet: str           # "Lagna", "Sun", "Moon", etc.
    sign: int             # 0=Aries … 11=Pisces
    rashiName: str        # English sign name, e.g. "Leo"
    rashiLord: str        # Lord of the sign, e.g. "Sun"
    longitude: float      # degrees within sign
    house: Optional[int] = None        # 1–12 whole-sign house; None for Lagna itself
    isRetrograde: bool = False          # True if planet is vakri at birth; always False for Lagna
    nakshatra: Optional[str] = None     # populated for D1 only
    nakshatraIndex: Optional[int] = None
    nakshatraPada: Optional[int] = None
    nakshatraLord: Optional[str] = None


class PlanetDignity(BaseModel):
    planet: str        # "Sun", "Moon", etc.
    sign: int          # 0–11
    rashiName: str     # English rashi name
    dignityScore: int  # 0–5 (PyJHora house_strengths_of_planets value)
    dignityLabel: str  # "Debilitated" | "Enemy" | "Neutral" | "Friend" | "Exalted" | "Own Sign" | "Moolatrikona"
    isMoolatrikona: bool = False   # True when Own Sign AND sign == moola_trikona_of_planets sign


class YogaResult(BaseModel):
    yoga: str          # Human-readable yoga name, e.g. "Hamsa Yoga"
    present: bool
    planets: list[str] # Planets involved, e.g. ["Jupiter"] or ["Sun", "Saturn"]
    description: str   # One-line classical description


class DashaPeriod(BaseModel):
    mahaDashaPlanet: str
    antarDashaPlanet: str
    antarEndApprox: str   # e.g. "Dec 2026"


class AntarDashaPeriod(BaseModel):
    planet: str
    start: str      # "Jul 2025"
    end: str        # "Jan 2027"
    isCurrent: bool = False


class MahaDashaPeriod(BaseModel):
    planet: str
    start: str
    end: str
    isCurrent: bool = False
    antarDashas: list[AntarDashaPeriod] = []


class NarayanaPeriod(BaseModel):
    mahadasha_sign: str   # e.g. "Aries"
    antardasha_sign: str  # e.g. "Scorpio"
    end_date: str         # ISO date "YYYY-MM-DD"


class PanchangaInfo(BaseModel):
    tithiIndex: int        # 1–30
    tithiName: str         # e.g. "Pratipada", "Purnima", "Amavasya"
    tithiLord: str         # Ruling planet name
    paksha: str            # "Shukla" (waxing, 1–15) or "Krishna" (waning, 16–30)
    varaIndex: int         # 0–6 (0=Sunday)
    varaName: str          # "Sunday"…"Saturday"
    varaLord: str          # Ruling planet name


class SadeSatiInfo(BaseModel):
    active: bool
    phase: Optional[str] = None   # "rising" | "peak" | "setting"
    description: str


class BhavaShift(BaseModel):
    planet: str
    rashiHouse: int
    bhavaHouse: int
    strength: float   # 0.0 (barely entered house) → 1.0 (firmly at cusp center)


class ComputeResponse(BaseModel):
    certaintyTier: str
    d1: list[PlacementRow]
    d9: Optional[list[PlacementRow]] = None   # None if APPROXIMATE
    d10: Optional[list[PlacementRow]] = None  # None if APPROXIMATE
    dasha: DashaPeriod
    dashaType: str = "Vimshottari"
    dashaSeed: str = "Moon"
    dashaTypeReason: Optional[str] = None
    dashaSeedReason: Optional[str] = None
    narayanaDasha: Optional[NarayanaPeriod] = None
    cityResolved: str     # city name as resolved (may be "Bangalore (fallback)")
    lat: float
    lng: float
    planetDignities: list[PlanetDignity]
    yogas: list[YogaResult]
    panchanga: PanchangaInfo
    sadeSati: Optional[SadeSatiInfo] = None
    dashaTable: list[MahaDashaPeriod] = []
    combustData: dict[str, float] = {}
    # planet_name -> combustion intensity 0–1 (only combust planets present)
    bhavaChalit: Optional[dict[str, int]] = None
    # raw planet_name -> bhava_house; None for APPROXIMATE charts
    bhavaShifts: list[BhavaShift] = []
    # only planets where bhava_house != rashi_house, with cusp-proximity strength


class TransitResponse(BaseModel):
    placements: list[PlacementRow]
    date: str


class TransitRequest(BaseModel):
    date: str   # ISO-8601 date "2024-06-04"
    place: str
    confirmedLat: Optional[float] = None
    confirmedLon: Optional[float] = None
    confirmedUtcOffset: Optional[float] = None


class SolarReturnRequest(BaseModel):
    date: str
    time: str
    place: str
    confirmedLat: Optional[float] = None
    confirmedLon: Optional[float] = None
    confirmedUtcOffset: Optional[float] = None


class SolarReturnResponse(BaseModel):
    placements: list[PlacementRow]
    solarReturnDate: str


class PratyantaraPeriod(BaseModel):
    planet: str
    start: str      # "Jan 2025"
    end: str        # "Mar 2025"
    isCurrent: bool = False


class PratyantaraRequest(BaseModel):
    date: str           # "1982-03-15"
    time: str           # "06:30"
    place: str          # "Bangalore"
    maha_planet: str    # "Saturn"
    antar_planet: str   # "Rahu"
    confirmedLat: Optional[float] = None
    confirmedLon: Optional[float] = None
    confirmedUtcOffset: Optional[float] = None


class PratyantaraResponse(BaseModel):
    maha_planet: str
    antar_planet: str
    pratyantaraDashas: list[PratyantaraPeriod]
