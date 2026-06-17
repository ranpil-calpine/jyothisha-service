"""
PyJHora smoke test — verifies D1/D9/D10 chart computation and Vimsottari dasha.

Run with the venv:
    Run deactivate to exit any active venv, then:
  /jyothisha-service/.venv/Scripts/Activate.ps1
  python smoke_test.py

Expected output: all assertions pass, chart data printed to stdout.
"""

from jhora.panchanga.drik import Place
from jhora.horoscope.chart import charts
from jhora.horoscope.dhasa.graha import vimsottari
from jhora import utils

# ── Helpers ───────────────────────────────────────────────────────────────────

SIGN_NAMES = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]
PLANET_NAMES = [
    "Sun", "Moon", "Mars", "Mercury", "Jupiter",
    "Venus", "Saturn", "Rahu", "Ketu", "Uranus", "Neptune", "Pluto",
]

def label(planet_id):
    if planet_id == "L":
        return "Lagna"
    return PLANET_NAMES[planet_id] if planet_id < len(PLANET_NAMES) else f"P{planet_id}"

def print_chart(name, chart_data, n=5):
    print(f"\n{name}:")
    for row in chart_data[:n]:
        pid, (sign, lon) = row
        print(f"  {label(pid):10s}: {SIGN_NAMES[sign]} ({lon:.2f}°)")

# ── Test input ────────────────────────────────────────────────────────────────
# Sample birth: 15 Aug 1999, 06:45 local time, Pune (UTC+5:30)

DOB = (1999, 8, 15)   # (year, month, day) tuple
TOB = (6, 45, 0)      # (HH, MM, SS) local time tuple — PyJHora handles timezone via Place
PLACE = Place("Pune", 18.5204, 73.8567, +5.5)   # (name, lat, lon, utc_offset)
TODAY = (2026, 5, 3)
def main():
    # ── Test input ────────────────────────────────────────────────────────────────
    # Sample birth: 15 Aug 1999, 06:45 local time, Pune (UTC+5:30)

# ── Compute JD ────────────────────────────────────────────────────────────────
# API: julian_day_number(date_tuple, time_tuple) — both positional, no separate year/month/day args
jd_birth = utils.julian_day_number(DOB, TOB)
jd_today = utils.julian_day_number(TODAY, (12, 0, 0))
print(f"Birth JD : {jd_birth:.4f}")
print(f"Today JD : {jd_today:.4f}")
assert isinstance(jd_birth, float), "JD must be a float"
assert 2451000 < jd_birth < 2452000, f"Unexpected JD for 1999: {jd_birth}"
    DOB = (1999, 8, 15)   # (year, month, day) tuple
    TOB = (6, 45, 0)      # (HH, MM, SS) local time tuple — PyJHora handles timezone via Place
    PLACE = Place("Pune", 18.5204, 73.8567, +5.5)   # (name, lat, lon, utc_offset)
    TODAY = (2026, 5, 3)

# ── D1 (Rasi chart) ───────────────────────────────────────────────────────────
# API: rasi_chart(jd_at_dob, place_as_tuple) to list of [planet_id_or_'L', (sign_0based, lon_deg)]
#   Index 0 : Lagna ('L')
#   Index 1  : Sun (0)
#   Index 2  : Moon (1)
#   ... up to 12 entries including outer planets
d1 = charts.rasi_chart(jd_birth, PLACE)
print_chart("D1 Rasi chart", d1, n=10)
    # ── Compute JD ────────────────────────────────────────────────────────────────
    # API: julian_day_number(date_tuple, time_tuple) — both positional, no separate year/month/day args
    jd_birth = utils.julian_day_number(DOB, TOB)
    jd_today = utils.julian_day_number(TODAY, (12, 0, 0))
    print(f"Birth JD : {jd_birth:.4f}")
    print(f"Today JD : {jd_today:.4f}")
    assert isinstance(jd_birth, float), "JD must be a float"
    assert 2451000 < jd_birth < 2452000, f"Unexpected JD for 1999: {jd_birth}"

assert d1[0][0] == "L", "First entry must be Lagna"
lagna_sign, lagna_lon = d1[0][1]
assert 0 <= lagna_sign <= 11, f"Invalid lagna sign: {lagna_sign}"
assert lagna_sign == 4, f"Expected Leo lagna for this chart, got {SIGN_NAMES[lagna_sign]}"
print(f"\n  OK Lagna is {SIGN_NAMES[lagna_sign]} as expected")
    # ── D1 (Rasi chart) ───────────────────────────────────────────────────────────
    # API: rasi_chart(jd_at_dob, place_as_tuple) to list of [planet_id_or_'L', (sign_0based, lon_deg)]
    #   Index 0 : Lagna ('L')
    #   Index 1  : Sun (0)
    #   Index 2  : Moon (1)
    #   ... up to 12 entries including outer planets
    d1 = charts.rasi_chart(jd_birth, PLACE)
    print_chart("D1 Rasi chart", d1, n=10)

# ── D9 (Navamsa) ──────────────────────────────────────────────────────────────
# API: navamsa_chart(planet_positions_in_rasi) — takes D1 result, NOT jd
d9 = charts.navamsa_chart(d1)
print_chart("D9 Navamsa chart", d9, n=5)
assert d9[0][0] == "L", "D9 first entry must be Lagna"
print(f"  OK D9 computed successfully")
    assert d1[0][0] == "L", "First entry must be Lagna"
    lagna_sign, lagna_lon = d1[0][1]
    assert 0 <= lagna_sign <= 11, f"Invalid lagna sign: {lagna_sign}"
    assert lagna_sign == 4, f"Expected Leo lagna for this chart, got {SIGN_NAMES[lagna_sign]}"
    print(f"\n  OK Lagna is {SIGN_NAMES[lagna_sign]} as expected")

# ── D10 (Dasamsa / career chart) ─────────────────────────────────────────────
# API: dasamsa_chart(planet_positions_in_rasi) — takes D1 result, NOT jd
d10 = charts.dasamsa_chart(d1)
print_chart("D10 Dasamsa (career chart)", d10, n=5)
assert d10[0][0] == "L", "D10 first entry must be Lagna"
print(f"  OK D10 computed successfully")
    # ── D9 (Navamsa) ──────────────────────────────────────────────────────────────
    # API: navamsa_chart(planet_positions_in_rasi) — takes D1 result, NOT jd
    d9 = charts.navamsa_chart(d1)
    print_chart("D9 Navamsa chart", d9, n=5)
    assert d9[0][0] == "L", "D9 first entry must be Lagna"
    print(f"  OK D9 computed successfully")

# ── Vimsottari Dasha ──────────────────────────────────────────────────────────
# API: get_running_dhasa_for_given_date(current_jd, birth_jd, place)
#   Returns nested list — each level is [planet_tuple, start_date_tuple, end_date_tuple]
#   planet_tuple: (maha,) | (maha, antar) | (maha, antar, prati) | ...
#   date_tuple: (year, month, day, fractional_hour)
running = vimsottari.get_running_dhasa_for_given_date(jd_today, jd_birth, PLACE)
    # ── D10 (Dasamsa / career chart) ─────────────────────────────────────────────
    # API: dasamsa_chart(planet_positions_in_rasi) — takes D1 result, NOT jd
    d10 = charts.dasamsa_chart(d1)
    print_chart("D10 Dasamsa (career chart)", d10, n=5)
    assert d10[0][0] == "L", "D10 first entry must be Lagna"
    print(f"  OK D10 computed successfully")

maha_planets, maha_start, maha_end = running[0]
antar_planets, antar_start, antar_end = running[1]
    # ── Vimsottari Dasha ──────────────────────────────────────────────────────────
    # API: get_running_dhasa_for_given_date(current_jd, birth_jd, place)
    #   Returns nested list — each level is [planet_tuple, start_date_tuple, end_date_tuple]
    #   planet_tuple: (maha,) | (maha, antar) | (maha, antar, prati) | ...
    #   date_tuple: (year, month, day, fractional_hour)
    running = vimsottari.get_running_dhasa_for_given_date(jd_today, jd_birth, PLACE)

maha_name  = PLANET_NAMES[maha_planets[0]]
antar_name = PLANET_NAMES[antar_planets[1]]
    maha_planets, maha_start, maha_end = running[0]
    antar_planets, antar_start, antar_end = running[1]

print(f"\nVimsottari Dasha on {TODAY[0]}-{TODAY[1]:02d}-{TODAY[2]:02d}:")
print(f"  Mahadasha  : {maha_name}  ({maha_start[0]}-{maha_start[1]:02d} to {maha_end[0]}-{maha_end[1]:02d})")
print(f"  Antardasha : {maha_name}/{antar_name}  ({antar_start[0]}-{antar_start[1]:02d} to {antar_end[0]}-{antar_end[1]:02d})")
    maha_name  = PLANET_NAMES[maha_planets[0]]
    antar_name = PLANET_NAMES[antar_planets[1]]

assert len(maha_planets) == 1, "Mahadasha tuple should have 1 element"
assert len(antar_planets) == 2, "Antardasha tuple should have 2 elements"
assert maha_planets[0] == 7, f"Expected Rahu mahadasha for this chart, got {maha_name}"
print(f"  OK Rahu mahadasha confirmed")
    print(f"\nVimsottari Dasha on {TODAY[0]}-{TODAY[1]:02d}-{TODAY[2]:02d}:")
    print(f"  Mahadasha  : {maha_name}  ({maha_start[0]}-{maha_start[1]:02d} to {maha_end[0]}-{maha_end[1]:02d})")
    print(f"  Antardasha : {maha_name}/{antar_name}  ({antar_start[0]}-{antar_start[1]:02d} to {antar_end[0]}-{antar_end[1]:02d})")

# ── Summary ───────────────────────────────────────────────────────────────────
print("\n" + "="*50)
print("All assertions passed. PyJHora is working correctly.")
print("="*50)
print("""
    assert len(maha_planets) == 1, "Mahadasha tuple should have 1 element"
    assert len(antar_planets) == 2, "Antardasha tuple should have 2 elements"
    assert maha_planets[0] == 7, f"Expected Rahu mahadasha for this chart, got {maha_name}"
    print(f"  OK Rahu mahadasha confirmed")

    # ── Summary ───────────────────────────────────────────────────────────────────
    print("\n" + "="*50)
    print("All assertions passed. PyJHora is working correctly.")
    print("="*50)
    print("""
Key API notes for astrology_chart.py:
  JD:    utils.julian_day_number((y,m,d), (HH,MM,SS))
  Place: Place(name, lat, lon, utc_offset)  — utc_offset=+5.5 for IST
  D1:    charts.rasi_chart(jd, place)
  D9:    charts.navamsa_chart(d1_result)       -- takes D1 output, NOT jd
  D10:   charts.dasamsa_chart(d1_result)       -- takes D1 output, NOT jd
  Dasha: vimsottari.get_running_dhasa_for_given_date(current_jd, birth_jd, place)
         to running[0] = mahadasha, running[1] = antardasha
         to each entry: [planet_tuple, (y,m,d,fh_start), (y,m,d,fh_end)]
""")


if __name__ == "__main__":
    main()
