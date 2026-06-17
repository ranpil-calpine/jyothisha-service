import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from types import SimpleNamespace

import pytest

import chart


def test_compute_chart_includes_nakshatra_and_retrograde(monkeypatch):
    d1_raw = [
        ("L", (0, 0.0)),
        (0, (2, 15.0)),   # Sun in Gemini 15° → Ardra nakshatra
        (7, (5, 1.0)),    # Rahu
        (8, (7, 10.0)),   # Ketu
    ]
    d9_raw = [
        (0, (3, 5.0)),
        (7, (6, 20.0)),
    ]
    d10_raw = [
        (0, (4, 10.0)),
        (7, (8, 15.0)),
    ]

    monkeypatch.setattr(chart.charts, "rasi_chart", lambda jd_birth, place: d1_raw)
    monkeypatch.setattr(chart.charts, "navamsa_chart", lambda d1: d9_raw)
    monkeypatch.setattr(chart.charts, "dasamsa_chart", lambda d1: d10_raw)
    monkeypatch.setattr(chart, "planets_in_retrograde", lambda jd_birth, place: [0])
    monkeypatch.setattr(chart, "_compute_yogas", lambda d1, d9: [])
    monkeypatch.setattr(chart.vimsottari, "get_running_dhasa_for_given_date", lambda jd_today, jd_birth, place: [((1, 0), None, (2030, 1, 1)), ((0, 2), None, (2031, 1, 1))])

    request = chart.ComputeRequest(
        date="2000-01-01",
        time="12:00",
        place="Test Place",
        certaintyTier=chart.CertaintyTier.EXACT,
        confirmedLat=0.0,
        confirmedLon=0.0,
        confirmedUtcOffset=0.0,
    )

    response = chart.compute_chart(request)

    sun = next(row for row in response.d1 if row.planet == "Sun")
    rahu = next(row for row in response.d1 if row.planet == "Rahu")
    ketu = next(row for row in response.d1 if row.planet == "Ketu")

    assert sun.isRetrograde is True
    assert rahu.isRetrograde is True
    assert ketu.isRetrograde is True

    assert sun.nakshatra == "Ardra"
    assert sun.nakshatraIndex == 6
    assert sun.nakshatraPada == 3
    assert sun.nakshatraLord == "Rahu"

    assert response.d9[0].nakshatra is None
    assert response.d9[0].nakshatraLord is None
    assert response.d10[0].nakshatra is None
    assert response.d10[0].nakshatraLord is None
