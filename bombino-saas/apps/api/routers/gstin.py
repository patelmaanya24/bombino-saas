import re
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from models import Client

router = APIRouter()

_CREATE_GSTIN_CACHE_SQL = text("""
CREATE TABLE IF NOT EXISTS gstin_cache (
    gstin VARCHAR(20) PRIMARY KEY,
    name VARCHAR(255) DEFAULT '',
    legal_name VARCHAR(255) DEFAULT '',
    trade_name VARCHAR(255) DEFAULT '',
    address TEXT DEFAULT '',
    state VARCHAR(80) DEFAULT '',
    state_code VARCHAR(10) DEFAULT '',
    phone VARCHAR(40) DEFAULT '',
    status VARCHAR(40) DEFAULT '',
    source VARCHAR(40) DEFAULT '',
    updated_at TIMESTAMPTZ DEFAULT now()
)
""")
_gstin_cache_ready = False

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
    elif provider == "gstinapi":
        if raw.get("error") or raw.get("success") is False:
            raise HTTPException(status_code=404, detail=str(raw.get("message") or raw.get("error") or "GSTIN not found"))
        info = raw.get("data") or raw.get("taxpayerInfo") or (raw if (raw.get("lgnm") or raw.get("tradeNam") or raw.get("legal_name") or raw.get("trade_name")) else {})
    else:
        # gstincheck / default structure
        if raw.get("flag") is False:
            raise HTTPException(status_code=404, detail=raw.get("message") or "GSTIN not found")
        info = raw.get("data") or raw.get("taxpayerInfo") or {}

    if not isinstance(info, dict) or not info:
        raise HTTPException(status_code=404, detail="No taxpayer details returned for this GSTIN")

    legal_name = str(info.get("lgnm") or info.get("legal_name") or info.get("legalName") or "").strip()
    trade_name = str(info.get("tradeNam") or info.get("tradeName") or info.get("trade_name") or "").strip()
    pradr_addr = info.get("pradr", {}).get("addr", {}) if isinstance(info.get("pradr"), dict) else {}
    address = _format_address(info.get("pradr"))
    if not address:
        raw_addr = info.get("address") or info.get("principal_address") or info.get("adr") or ""
        if isinstance(raw_addr, str) and raw_addr.strip():
            address = raw_addr.strip()
            pincode = str(info.get("pincode") or info.get("pncd") or "").strip()
            if pincode and pincode not in address:
                address = f"{address}, {pincode}"
    state = str(
        (pradr_addr.get("stcd") if isinstance(pradr_addr, dict) else "")
        or info.get("state")
        or info.get("stcd")
        or fallback_state
        or ""
    ).strip().upper()
    status = str(info.get("sts") or info.get("status") or "").strip()
    # Note: public GSTN registries generally do not expose private mobile numbers;
    # capture one if the provider happens to include it.
    phone_candidates = [
        info.get("mobile"),
        info.get("mob"),
        info.get("phone"),
        info.get("contactNo"),
        pradr_addr.get("mb") if isinstance(pradr_addr, dict) else None,
        pradr_addr.get("mobile") if isinstance(pradr_addr, dict) else None,
    ]
    phone = next((str(p).strip() for p in phone_candidates if p and str(p).strip()), "")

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
        "phone": phone,
        "status": status,
    }


@router.get("/{gstin}", summary="Lookup taxpayer details by GSTIN")
async def lookup_gstin(gstin: str, db: AsyncSession = Depends(get_db)):
    global _gstin_cache_ready
    clean = gstin.strip().upper()
    if not _GSTIN_RE.match(clean):
        raise HTTPException(
            status_code=400,
            detail="Invalid GSTIN format. Expected 15-character GSTIN (e.g. 24AAWPP4999H1ZQ).",
        )

    state_code = clean[:2]
    fallback_state = _GST_STATE_CODES.get(state_code, "")

    # 1. Check existing active clients in DB first (instant, 0 API credits)
    try:
        client_res = await db.execute(
            select(Client).where(Client.is_deleted == False, Client.gstin == clean).limit(1)
        )
        existing_client = client_res.scalar_one_or_none()
        if existing_client:
            return {
                "gstin": clean,
                "validFormat": True,
                "liveLookup": True,
                "source": "existing_client",
                "name": existing_client.name or "",
                "legalName": existing_client.name or "",
                "tradeName": existing_client.name or "",
                "address": existing_client.address or "",
                "state": (existing_client.state or fallback_state).upper(),
                "stateCode": state_code,
                "phone": existing_client.phone or "",
                "status": "Saved Client",
            }
    except Exception:
        pass

    # 2. Check gstin_cache table in DB (instant, 0 API credits)
    try:
        if not _gstin_cache_ready:
            await db.execute(_CREATE_GSTIN_CACHE_SQL)
            await db.execute(text("ALTER TABLE gstin_cache ADD COLUMN IF NOT EXISTS phone VARCHAR(40) DEFAULT ''"))
            await db.commit()
            _gstin_cache_ready = True
        cache_res = await db.execute(
            text("SELECT name, legal_name, trade_name, address, state, state_code, phone, status FROM gstin_cache WHERE gstin = :g"),
            {"g": clean},
        )
        cached = cache_res.first()
        if cached and (cached[0] or "").strip() and (cached[0] or "").strip().lower() != "appyflow technologies":
            return {
                "gstin": clean,
                "validFormat": True,
                "liveLookup": True,
                "source": "cache",
                "name": cached[0] or "",
                "legalName": cached[1] or "",
                "tradeName": cached[2] or "",
                "address": cached[3] or "",
                "state": cached[4] or fallback_state,
                "stateCode": cached[5] or state_code,
                "phone": cached[6] or "",
                "status": cached[7] or "",
            }
    except Exception:
        pass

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
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=3.0)) as client:
            if provider == "custom" and settings.GST_API_URL:
                url = settings.GST_API_URL.format(key=api_key, gstin=clean)
                resp = await client.get(url)
            elif provider == "appyflow":
                resp = await client.post(
                    "https://appyflow.in/api/verifyGST",
                    json={"key_secret": api_key, "gstNo": clean},
                )
            elif provider == "gstinapi":
                resp = await client.get(
                    f"https://www.gstinapi.in/v1/gstin/{clean}",
                    headers={"x-api-key": api_key},
                )
            else:
                provider = "gstincheck"
                url = f"https://sheet.gstincheck.co.in/check/{api_key}/{clean}"
                resp = await client.get(url)
    except httpx.RequestError:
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
            "message": "GST registry timed out — State & code filled from GSTIN prefix. Enter Name/Address manually.",
        }

    if resp.status_code >= 400:
        detail = f"GST verification provider returned HTTP {resp.status_code}"
        try:
            err_body = resp.json()
            if isinstance(err_body, dict):
                detail = str(err_body.get("message") or err_body.get("detail") or err_body.get("error") or detail)
        except Exception:
            pass
        raise HTTPException(status_code=502, detail=detail)

    try:
        raw = resp.json()
    except Exception:
        raise HTTPException(status_code=502, detail="GST verification provider returned invalid JSON")

    normalized = _normalize_provider_response(provider, clean, raw, fallback_state, state_code)

    # 3. Save to gstin_cache only when a real business name was returned
    if normalized.get("name") and normalized["name"].strip().lower() != "appyflow technologies":
        try:
            await db.execute(
                text("""
                    INSERT INTO gstin_cache (gstin, name, legal_name, trade_name, address, state, state_code, phone, status, source, updated_at)
                    VALUES (:gstin, :name, :legal_name, :trade_name, :address, :state, :state_code, :phone, :status, :source, now())
                    ON CONFLICT (gstin) DO UPDATE SET
                        name = EXCLUDED.name,
                        legal_name = EXCLUDED.legal_name,
                        trade_name = EXCLUDED.trade_name,
                        address = EXCLUDED.address,
                        state = EXCLUDED.state,
                        state_code = EXCLUDED.state_code,
                        phone = EXCLUDED.phone,
                        status = EXCLUDED.status,
                        source = EXCLUDED.source,
                        updated_at = now()
                """),
                {
                    "gstin": clean,
                    "name": normalized["name"],
                    "legal_name": normalized["legalName"],
                    "trade_name": normalized["tradeName"],
                    "address": normalized["address"],
                    "state": normalized["state"],
                    "state_code": normalized["stateCode"],
                    "phone": normalized.get("phone", ""),
                    "status": normalized["status"],
                    "source": provider,
                },
            )
            await db.commit()
        except Exception:
            pass

    return normalized
