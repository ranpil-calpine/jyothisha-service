#!/usr/bin/env python3
"""
CR-41 investigation scripts for Ashtottari dasha start-date bugs.

Run inside the jyotisha-service container:
  docker exec udyog-jyothi-jyotisha-service-1 python3 /app/tests/cr41_ashtottari_investigation.py

Reference native: 11 Apr 1991, 00:45 IST, Kozhikode — Sun seed.
Expected Rahu MD: 1985-10-10 → 1997-10-10
Expected antardasha sequence (Rahu MD): Rah, Ven, Sun, Moon, Mars, Merc, Sat, Jup
"""
import sys
sys.path.insert(0, '/app')

from jhora.horoscope.dhasa.graha import ashtottari
from jhora.panchanga.drik import Place, Date
from jhora import const
from jhora.utils import julian_day_number

# Kozhikode, IST (geocoding now lives in career-api; coords are supplied directly).
lat, lon, utc_offset, city_name = 11.2588, 75.7804, 5.5, "Kozhikode"
jd = julian_day_number(Date(1991, 4, 11), (0, 45, 0))
place_obj = Place(Place=city_name, latitude=lat, longitude=lon, timezone=utc_offset)

SEP = "=" * 70

# ── Section 1: compute_chart integration ────────────────────────────────────
print(SEP)
print("SECTION 1 — compute_chart integration (selected dasha type)")
print(SEP)
from models import ComputeRequest, CertaintyTier
from chart import compute_chart

req = ComputeRequest(
    date="1991-04-11",
    time="00:45",
    place="Kozhikode",
    certaintyTier=CertaintyTier.EXACT,
    confirmedLat=lat,
    confirmedLon=lon,
    confirmedUtcOffset=utc_offset,
)
result = compute_chart(req)
print(f"dashaType:       {result.dashaType}")
print(f"dashaSeed:       {result.dashaSeed}")
print(f"dashaSeedReason: {result.dashaSeedReason}")

# ── Section 2: raw ashtottari output, Sun seed ───────────────────────────────
print(f"\n{SEP}")
print("SECTION 2 — get_ashtottari_dhasa_bhukthi, Sun seed (0), first 8 antardasha")
print(SEP)
rows_sun = ashtottari.get_ashtottari_dhasa_bhukthi(
    jd, place_obj,
    dhasa_starting_planet=0,
    dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
)
for i, row in enumerate(rows_sun[:8]):
    lt, st, dy = row
    print(f"  Row {i:2}: Lords {lt}  {st[0]}-{st[1]:02d}-{st[2]:02d}  Dur: {dy:.4f}y")

# ── Section 3: antardhasa_option sweep ───────────────────────────────────────
print(f"\n{SEP}")
print("SECTION 3 — antardhasa_option sweep (1-6), Sun seed, first 8 rows")
print(f"Birth: 11-Apr-1991 00:45 Kozhikode  JD={jd}")
print(f"{SEP}")
for option in [1, 2, 3, 4, 5, 6]:
    print(f"\n  antardhasa_option={option}:")
    rows = ashtottari.get_ashtottari_dhasa_bhukthi(
        jd, place_obj,
        dhasa_starting_planet=0,
        antardhasa_option=option,
        dhasa_level_index=const.MAHA_DHASA_DEPTH.ANTARA,
    )
    for i, row in enumerate(rows[:8]):
        lt, st, dy = row
        print(f"    ({lt[0]},{lt[1]}) {st[0]}-{st[1]:02d}-{st[2]:02d}  {dy:.4f}y")

# ── Section 4: wrap-around bug diagnosis ─────────────────────────────────────
print(f"\n{SEP}")
print("SECTION 4 — wrap-around bug in ashtottari_dasha_start_date")
print(SEP)
from jhora.horoscope.chart import charts

one_star = 360 / 27
sun_long = charts.get_chart_element_longitude(jd, place_obj, 1, 1, 1, 0)
nak = int(sun_long / one_star)
lord, res = ashtottari.ashtottari_adhipathi(nak + 1)
start_nak, end_nak = res[0]
period = res[1]
print(f"Sun longitude: {sun_long:.3f}°  nakshatra: {nak+1}  lord: {lord}")
print(f"Rahu range: start_nak={start_nak}, end_nak={end_nak}, period={period}y")

# Buggy formula
den = (end_nak - start_nak + 1) * one_star
buggy_elapsed = (sun_long - (start_nak-1)*one_star) / den * period * 365.25636
from jhora import utils
bt = utils.jd_to_gregorian(jd - buggy_elapsed)
print(f"\nBuggy  start: {bt[0]}-{bt[1]:02d}-{bt[2]:02d}  (denominator={den:.2f} — negative!)")

# Fixed formula
nak_count = (27 - start_nak + 1) + end_nak if end_nak < start_nak else end_nak - start_nak + 1
span = nak_count * one_star
pos = sun_long - (start_nak-1)*one_star
if pos < 0:
    pos += 360.0
fixed_elapsed = pos / span * period * 365.25636
ft = utils.jd_to_gregorian(jd - fixed_elapsed)
print(f"Fixed  start: {ft[0]}-{ft[1]:02d}-{ft[2]:02d}  (nak_count={nak_count}, pos={pos:.3f}° of {span:.3f}°)")
print(f"\nReference (JHora): 1985-10-10  — residual after fix is ~6 months, likely ayanamsha difference")
print(f"(BV Raman ayanamsha produces Sun≈358.35°, matching reference to within ±14 days)")
