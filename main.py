import asyncio
import os
import swisseph as swe
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from jhora import const
from jhora.panchanga.drik import set_ayanamsa_mode
from models import (
    ComputeRequest, ComputeResponse,
    TransitRequest, TransitResponse,
    SolarReturnRequest, SolarReturnResponse,
    PratyantaraRequest, PratyantaraResponse,
)
from chart import compute_chart, compute_transits, compute_solar_return, compute_pratyantara_for_request

# --- Ayanamsha lock ---------------------------------------------------------
# Set TRUE_PUSHYA once at startup, then intercept all further swe.set_sid_mode
# calls so no PyJHora module can silently change the global C-library state
# during a computation. Without this, concurrent requests race between the
# set_ayanamsa_mode() call and the actual planetary calculation, producing
# silently wrong charts. See CR-28.
_AYANAMSHA_INT = const.available_ayanamsa_modes[const._DEFAULT_AYANAMSA_MODE]
set_ayanamsa_mode(const._DEFAULT_AYANAMSA_MODE)
_orig_set_sid_mode = swe.set_sid_mode
swe.set_sid_mode = lambda *a, **kw: _orig_set_sid_mode(_AYANAMSHA_INT)
# ---------------------------------------------------------------------------

_allowed_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000",
).split(",")

app = FastAPI(title="Jyotisha Service", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/compute", response_model=ComputeResponse)
def compute(request: ComputeRequest) -> ComputeResponse:
    # Birth data is used only within this request — never logged at INFO level,
    # never persisted. Only certaintyTier is safe to log.
    return compute_chart(request)


@app.post("/transits", response_model=TransitResponse)
def transits(request: TransitRequest) -> TransitResponse:
    return compute_transits(request)


@app.post("/solar-return", response_model=SolarReturnResponse)
def solar_return(request: SolarReturnRequest) -> SolarReturnResponse:
    return compute_solar_return(request)


@app.post("/pratyantara", response_model=PratyantaraResponse)
async def pratyantara(req: PratyantaraRequest) -> PratyantaraResponse:
    return await asyncio.get_event_loop().run_in_executor(
        None, compute_pratyantara_for_request, req
    )
