# Jyotisha Service

A small [FastAPI](https://fastapi.tiangolo.com/) microservice that computes
Vedic astrology charts — rāśi (D1), navāṁśa (D9) and daśāṁśa (D10) charts,
planetary dignities, yogas, daśās, pañcāṅga, transits, solar returns and
pratyantara sub-periods — using [PyJHora](https://github.com/naturalstupid/PyJHora)
and the [Swiss Ephemeris](https://www.astro.com/swisseph/).

It is the open-source astrology-computation component of the Prajna Jyothi
application. It is deliberately self-contained: it accepts a birth date, time
and coordinates and returns chart data over HTTP. It performs **no geocoding**
(callers supply coordinates), stores **no data**, and contains **no application
or business logic** — only astronomical and classical-astrology computation.

## License

This service is licensed under the **GNU Affero General Public License v3.0** —
see [LICENSE](LICENSE).

It builds on PyJHora and the Swiss Ephemeris, both AGPL-3.0. See [NOTICE](NOTICE)
for attribution and for the source-availability offer required by AGPL §13.

The canonical public source repository is
<https://github.com/ranpil-calpine/jyothisha-service>.

## Running locally

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8001
```

The `ephe/` directory holds the Swiss Ephemeris data files required for
accurate True Node positions under the TRUE_PUSHYA ayanāṁśa.

## Endpoints

| Method | Path            | Purpose                                  |
| ------ | --------------- | ---------------------------------------- |
| GET    | `/health`       | Liveness check                           |
| POST   | `/compute`      | Natal chart and derived data             |
| POST   | `/transits`     | Transit positions for a given date       |
| POST   | `/solar-return` | Solar return chart                       |
| POST   | `/pratyantara`  | Pratyantara sub-periods for an antardaśā |

All chart endpoints require `confirmedLat`, `confirmedLon` and
`confirmedUtcOffset` in the request body; place-name resolution is the
responsibility of the calling application.
