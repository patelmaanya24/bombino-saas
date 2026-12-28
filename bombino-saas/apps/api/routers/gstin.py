import re
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException

from config import settings

router = APIRouter()

_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")

_GST_STATE_CODES: dict[str, str] = {
    "01": "JAMMU AND KASHMIR",
    "02": "HIMACHAL PRADESH",
    "03": "PUNJAB",
    "04": "CHANDIGARH",
    "05": "UTTARAKHAND",
    "06": "HARYANA",
    "07": "DELHI",
    "08": "RAJASTHAN",
    "09": "UTTAR PRADESH",
    "10": "BIHAR",
    "11": "SIKKIM",
    "12": "ARUNACHAL PRADESH",
    "13": "NAGALAND",
    "14": "MANIPUR",
    "15": "MIZORAM",
    "16": "TRIPURA",
    "17": "MEGHALAYA",
    "18": "ASSAM",
    "19": "WEST BENGAL",
    "20": "JHARKHAND",
    "21": "ODISHA",
    "22": "CHHATTISGARH",
    "23": "MADHYA PRADESH",
    "24": "GUJARAT",
    "26": "DADRA AND NAGAR HAVELI AND DAMAN AND DIU",
    "27": "MAHARASHTRA",
    "29": "KARNATAKA",
    "30": "GOA",
    "31": "LAKSHADWEEP",
    "32": "KERALA",
    "33": "TAMIL NADU",
    "34": "PUDUCHERRY",
    "35": "ANDAMAN AND NICOBAR ISLANDS",
    "36": "TELANGANA",
    "37": "ANDHRA PRADESH",
    "38": "LADAKH",
    "97": "OTHER TERRITORY",
}


def _format_address(pradr: Any) -> str:
    if not isinstance(pradr, dict):
        return ""
    adr_str = pradr.get("adr")
    if isinstance(adr_str, str) and adr_str.strip():
        return adr_str.strip()
    addr = pradr.get("addr")
    if isinstance(addr, dict):
        parts = [
            addr.get("bno"),
            addr.get("flno"),
            addr.get("bnm"),
            addr.get("st"),
            addr.get("loc"),
            addr.get("dst"),
            addr.get("stcd"),
            addr.get("pncd"),
        ]
        return ", ".join(str(p).strip() for p in parts if p and str(p).strip())
    return ""


def _normalize_provider_response(provider: str, gstin: str, raw: dict[str, Any], fallback_state: str, state_code: str) -> dict[str, Any]:
    if provider == "appyflow":
        if raw.get("error"):
            raise HTTPException(status_code=404, detail=raw.get("message") or "GSTIN not found")
        info = raw.get("taxpayerInfo") or raw.get("data") or {}
    else:
        # gstincheck / default structure
        if raw.get("flag") is False:
            raise HTTPException(status_code=404, detail=raw.get("message") or "GSTIN not found")
        info = raw.get("data") or raw.get("taxpayerInfo") or {}

    if not isinstance(info, dict) or not info:
        raise HTTPException(status_code=404, detail="No taxpayer details returned for this GSTIN")

    legal_name = str(info.get("lgnm") or "").strip()
    trade_name = str(info.get("tradeNam") or info.get("tradeName") or "").strip()
    address = _format_address(info.get("pradr"))
    pradr_addr = info.get("pradr", {}).get("addr", {}) if isinstance(info.get("pradr"), dict) else {}
    state = str(pradr_addr.get("stcd") or fallback_state or "").strip().upper()
    status = str(info.get("sts") or "").strip()

    return {
        "gstin": gstin,
        "validFormat": True,
        "liveLookup": True,
        "source": provider,
        "name": trade_name or legal_name,
        "legalName": legal_name,
        "tradeName": trade_name,
        "address": address,
        "state": state,
        "stateCode": state_code,
        "status": status,
    }


@router.get("/{gstin}", summary="Lookup taxpayer details by GSTIN")
async def lookup_gstin(gstin: str):
    clean = gstin.strip().upper()
    if not _GSTIN_RE.match(clean):
        raise HTTPException(
            status_code=400,
            detail="Invalid GSTIN format. Expected 15-character GSTIN (e.g. 24AAWPP4999H1ZQ).",
        )

    state_code = clean[:2]
    fallback_state = _GST_STATE_CODES.get(state_code, "")

    api_key = (settings.GST_API_KEY or "").strip()
    if not api_key:
        return {
            "gstin": clean,
            "validFormat": True,
            "liveLookup": False,
            "source": "state_code_only",
            "name": "",
            "legalName": "",
            "tradeName": "",
            "address": "",
            "state": fallback_state,
            "stateCode": state_code,
            "status": "",
            "message": "GST_API_KEY not configured on server. State & code auto-filled from GSTIN prefix.",
        }

    provider = (settings.GST_API_PROVIDER or "gstincheck").strip().lower()
    if provider == "custom" and settings.GST_API_URL:
        url = settings.GST_API_URL.format(key=api_key, gstin=clean)
    elif provider == "appyflow":
        url = f"https://appyflow.in/api/verifyGST?gstNo={clean}&key_secret={api_key}"
    else:
        provider = "gstincheck"
        url = f"https://sheet.gstincheck.co.in/check/{api_key}/{clean}"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach GST verification service: {exc}")

    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"GST verification provider returned HTTP {resp.status_code}")

    try:
        raw = resp.json()
    except Exception:
        raise HTTPException(status_code=502, detail="GST verification provider returned invalid JSON")

    return _normalize_provider_response(provider, clean, raw, fallback_state, state_code)
