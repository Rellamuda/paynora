"""
SendMoni Bills & Utilities — NIGERIA ONLY.

Airtime, Mobile Data and Electricity are available only to Nigerian-resident accounts (NGN wallet)
and only for Nigerian phone numbers and Nigerian electricity meters.

- Mobile network: verified live (HLR / MNP lookup, so ported numbers are detected correctly) when a
  lookup key is configured; otherwise detected from the NCC numbering prefix and clearly flagged as
  unverified so the user can change it before paying. The network is re-checked server-side at purchase.
- Electricity: the meter is validated live against every Nigerian electricity company via Flutterwave.
  The company that recognises the meter is the detected company, and the customer name / address come
  from the utility itself. No guessing, no placeholder names.
"""
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from decimal import Decimal
from datetime import datetime, timezone, timedelta
import uuid
import random
import re
import httpx
from app.api.v1.auth import get_current_user
from app.wallets.models import WalletEngine, resolve_local_currency, persist_wallets_db
from app.storage import load_section, save_section
from app.config import settings
from app.fees import (
    ELECTRICITY_CONVENIENCE_FEE_NGN,
    TV_CONVENIENCE_FEE_NGN,
    EDUCATION_CONVENIENCE_FEE_NGN,
    INTL_AIRTIME_MARKUP_RATE,
)
from app.providers.bill_lookup import (
    lookup_mobile_network,
    verify_meter,
    verify_tv_smartcard,
    verify_jamb_profile,
    verify_smile_account,
    get_power_billers,
    flw_configured,
    vtpass_configured,
    vtpass_base_url,
    vtpass_get_headers,
    vtpass_post_headers,
    VTPASS_AIRTIME_SERVICES,
    VTPASS_DATA_SERVICES,
    VTPASS_DATA_SERVICE_LISTS,
    VTPASS_TV_PROVIDERS,
    VTPASS_EDU_SERVICES,
    NG_PREFIX_MAP,
    to_e164,
)

router = APIRouter(prefix="/bills", tags=["Bills & Utilities (Nigeria)"])
FLW_BASE = "https://api.flutterwave.com/v3"
FLW_BILLS_URL = f"{FLW_BASE}/bills"

SUPPORTED_COUNTRY = "NG"
NG_OPERATORS: List[Dict[str, str]] = [
    {"id": "mtn_ng", "name": "MTN Nigeria", "code": "MTN", "icon": "🟡"},
    {"id": "airtel_ng", "name": "Airtel Nigeria", "code": "AIRTEL", "icon": "🔴"},
    {"id": "glo_ng", "name": "Globacom (Glo)", "code": "GLO", "icon": "🟢"},
    {"id": "9mobile_ng", "name": "9mobile", "code": "9MOBILE", "icon": "🟢"},
]
NG_DATA_OPERATORS: List[Dict[str, str]] = [
    *NG_OPERATORS,
    {"id": "smile_ng", "name": "Smile 4G LTE (Data & SmileVoice)", "code": "SMILE", "icon": "🟣"},
    {"id": "spectranet_ng", "name": "Spectranet 4G Broadband", "code": "SPECTRANET", "icon": "🔵"},
]
NG_OPERATOR_CODES = {o["code"] for o in NG_OPERATORS}
NG_DATA_OPERATOR_CODES = {o["code"] for o in NG_DATA_OPERATORS}

# Static NG electricity companies (used only for display / manual selection when live list is unavailable)
NG_DISCOS: List[Dict[str, str]] = [
    {"code": "IKEDC", "name": "Ikeja Electric (IKEDC)"},
    {"code": "EKEDC", "name": "Eko Electricity (EKEDC)"},
    {"code": "AEDC", "name": "Abuja Electricity (AEDC)"},
    {"code": "IBEDC", "name": "Ibadan Electricity (IBEDC)"},
    {"code": "EEDC", "name": "Enugu Electricity (EEDC)"},
    {"code": "PHED", "name": "Port Harcourt Electricity (PHED)"},
    {"code": "KEDCO", "name": "Kano Electricity (KEDCO)"},
    {"code": "KAEDCO", "name": "Kaduna Electric (KAEDCO)"},
    {"code": "JED", "name": "Jos Electricity (JED)"},
    {"code": "BEDC", "name": "Benin Electricity (BEDC)"},
    {"code": "ABEDC", "name": "Aba Electric (ABEDC)"},
    {"code": "YEDC", "name": "Yola Electricity (YEDC)"},
]

# Fallback NGN data plans (used only when the live Flutterwave data catalogue is unavailable)
_FALLBACK_PLAN_PRICES = ["350.00", "600.00", "1500.00", "3500.00", "6500.00", "10000.00"]
_FALLBACK_PLAN_SPECS = [
    ("1gb_1d", "1GB Daily", "1GB", "1 Day"),
    ("2_5gb_2d", "2.5GB 2-Day", "2.5GB", "2 Days"),
    ("6gb_7d", "6GB Weekly", "6GB", "7 Days"),
    ("12gb_30d", "12GB Monthly", "12GB", "30 Days"),
    ("25gb_30d", "25GB Monthly", "25GB", "30 Days"),
    ("40gb_30d", "40GB Monthly", "40GB", "30 Days"),
]
_DATA_CATALOG_CACHE: Dict[str, Dict[str, Any]] = {}  # plan_id -> flutterwave item


# ---------------------------------------------------------------------------
# Nigeria lock
# ---------------------------------------------------------------------------
NIGERIA_ONLY_MSG = "Airtime, Data and Electricity payments are currently available in Nigeria only."


def _require_nigeria_request(country_iso: Optional[str]) -> None:
    if (country_iso or SUPPORTED_COUNTRY).upper() != SUPPORTED_COUNTRY:
        raise HTTPException(status_code=400, detail=NIGERIA_ONLY_MSG)


def _require_nigerian_user(current_user: dict) -> None:
    if (current_user.get("country_iso") or "").upper() != SUPPORTED_COUNTRY:
        raise HTTPException(status_code=403, detail=NIGERIA_ONLY_MSG + " Your account is registered outside Nigeria.")


def _require_nigerian_phone(phone: str) -> str:
    e164 = to_e164(phone, SUPPORTED_COUNTRY) or ""
    digits = re.sub(r"\D", "", e164)
    if not (digits.startswith("234") and len(digits) == 13):
        raise HTTPException(status_code=400, detail="Enter a valid 11-digit Nigerian phone number (e.g. 0803 123 4567).")
    return e164


def _ng_prefix_operator(phone: str) -> Optional[str]:
    e164 = to_e164(phone, SUPPORTED_COUNTRY) or ""
    d = re.sub(r"\D", "", e164)
    local = "0" + d[3:] if d.startswith("234") else d
    return NG_PREFIX_MAP.get(local[:4])


def _operator_name(code: str) -> str:
    return next((o["name"] for o in NG_DATA_OPERATORS if o["code"] == code), code)


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------
class AirtimePurchaseRequest(BaseModel):
    phone_number: str
    operator_code: Optional[str] = None
    amount: str
    country_iso: str = SUPPORTED_COUNTRY


class DataBundlePurchaseRequest(BaseModel):
    phone_number: str
    operator_code: Optional[str] = None
    plan_id: str
    amount: str
    country_iso: str = SUPPORTED_COUNTRY


class ValidateMeterRequest(BaseModel):
    disco_code: Optional[str] = None  # optional manual company (Flutterwave biller_code)
    meter_number: str
    meter_type: str = "PREPAID"
    country_iso: str = SUPPORTED_COUNTRY


class ElectricityPaymentRequest(BaseModel):
    disco_code: Optional[str] = None
    meter_number: str
    meter_type: str = "PREPAID"
    amount: str
    customer_name: Optional[str] = None
    country_iso: str = SUPPORTED_COUNTRY


class AirtimeReversalRequest(BaseModel):
    transaction_id: str


class AirtimeToCashRequest(BaseModel):
    phone_number: str
    operator_code: Optional[str] = None
    airtime_amount: str
    category: str = "AIRTIME"  # AIRTIME, DATA, or ELECTRICITY
    share_pin: Optional[str] = None
    country_iso: str = SUPPORTED_COUNTRY


AIRTIME_TRANSACTIONS: Dict[str, Dict[str, Any]] = load_section("bills_transactions", {})
AIRTIME_TO_CASH_PAYOUT_RATE = Decimal("0.90")  # 90% cash payout (10% conversion fee)


def persist_bills_db() -> None:
    save_section("bills_transactions", AIRTIME_TRANSACTIONS)


def _local_wallet(user_id: str) -> Dict[str, Any]:
    wallets = WalletEngine.get_user_wallets(user_id)
    local_ccy = resolve_local_currency(user_id)
    w = next((w for w in wallets if w["currency"] == local_ccy), wallets[0] if wallets else None)
    if not w:
        raise HTTPException(status_code=400, detail="Local currency wallet not found.")
    return w


def _debit_local_wallet(user_id: str, amount: Decimal) -> Dict[str, Any]:
    w = _local_wallet(user_id)
    bal = Decimal(w["available_balance"])
    if bal < amount:
        raise HTTPException(status_code=400, detail=f"Insufficient {w['currency']} wallet balance.")
    w["available_balance"] = f"{(bal - amount):.2f}"
    persist_wallets_db()
    return w


def _credit_local_wallet(user_id: str, amount: Decimal) -> Dict[str, Any]:
    w = _local_wallet(user_id)
    w["available_balance"] = f"{(Decimal(w['available_balance']) + amount):.2f}"
    persist_wallets_db()
    return w


# ---------------------------------------------------------------------------
# VTpass & Flutterwave bill payment
# ---------------------------------------------------------------------------
def _vtpass_request_id() -> str:
    """VTpass requires YYYYMMDDHHII (Africa/Lagos UTC+1) + alphanumeric suffix."""
    lagos_now = datetime.now(timezone.utc) + timedelta(hours=1)
    return f"{lagos_now.strftime('%Y%m%d%H%M')}{uuid.uuid4().hex[:8]}"


async def _call_vtpass_pay(body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Execute a live bill payment via VTpass /api/pay.
    Returns normalized provider data on success, {"_error": msg} on rejection, or None when unconfigured.
    """
    if not vtpass_configured():
        return None
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{vtpass_base_url()}/pay",
                json=body,
                headers=vtpass_post_headers(),
            )
            data = resp.json()
        code = str(data.get("code") or "")
        tx = (data.get("content") or {}).get("transactions") or {}
        tx_status = str(tx.get("status") or "").lower()
        if code == "000" and tx_status != "failed":
            cards = data.get("cards") or []
            tokens_list = data.get("tokens") or []
            formatted_cards = []
            if isinstance(cards, list):
                for c in cards:
                    if isinstance(c, dict):
                        pin_v = c.get("Pin") or c.get("pin") or ""
                        ser_v = c.get("Serial") or c.get("serial") or ""
                        if pin_v and ser_v:
                            formatted_cards.append(f"PIN: {pin_v} (Serial: {ser_v})")
                        elif pin_v:
                            formatted_cards.append(str(pin_v))
            token = (
                ("; ".join(formatted_cards) if formatted_cards else None)
                or (", ".join(str(t) for t in tokens_list) if isinstance(tokens_list, list) and tokens_list else None)
                or data.get("Pin")
                or data.get("purchased_code")
                or data.get("mainToken")
                or data.get("token")
                or tx.get("token")
            )
            if isinstance(token, str) and token.lower().startswith("token :"):
                token = token.split(":", 1)[1].strip()
            if isinstance(token, str) and token.lower().startswith("pin :"):
                token = token.split(":", 1)[1].strip()
            return {
                "provider": "VTPASS",
                "provider_reference": tx.get("transactionId") or data.get("requestId") or body.get("request_id"),
                "token": token,
                "cards": cards if isinstance(cards, list) else [],
                "units": data.get("units") or data.get("mainTokenUnits") or "",
                "raw": data,
            }
        msg = str(data.get("response_description") or data.get("message") or "VTpass rejected this bill payment.")
        if "insufficient" in msg.lower() or "wallet" in msg.lower():
            msg = "VTpass merchant wallet has insufficient NGN funds to vend this bill. Please top up your VTpass wallet."
        return {"_error": msg}
    except Exception as e:
        return {"_error": f"Could not reach VTpass ({e}). You have not been charged."}


async def _call_flw_bills(customer: str, amount: Decimal, biller_type: str, reference: str) -> Optional[Dict[str, Any]]:
    """
    Execute a live bill payment via Flutterwave /v3/bills.
    - Airtime uses type="AIRTIME"
    - Data & Electricity use the exact item["biller_name"] from /v3/bill-categories
    Returns provider data on success, {"_error": msg} on rejection, or None when no live key is configured.
    """
    if not flw_configured():
        return None
    body = {
        "country": SUPPORTED_COUNTRY,
        "customer": customer,
        "amount": float(amount),
        "recurrence": "ONCE",
        "type": biller_type,
        "reference": reference,
    }
    headers = {"Authorization": f"Bearer {settings.FLW_SECRET_KEY}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(FLW_BILLS_URL, json=body, headers=headers)
            data = resp.json()
        if resp.status_code in (200, 201) and data.get("status") == "success":
            return data.get("data") or {}
        msg = str(data.get("message") or "The bill provider rejected this payment.")
        if "insufficient funds in your wallet" in msg.lower():
            msg = "Flutterwave merchant wallet has insufficient NGN funds to vend this bill. Please top up your Flutterwave business wallet."
        return {"_error": msg}
    except Exception as e:
        return {"_error": f"Could not reach the bill provider ({e}). You have not been charged."}


# ---------------------------------------------------------------------------
# Network verification used by the app AND re-run at purchase time
# ---------------------------------------------------------------------------
async def _resolve_network(phone: str, user_selected: Optional[str]) -> Dict[str, Any]:
    """
    Decide which network to vend on:
      1. Live HLR result (handles ported numbers) always wins.
      2. Otherwise the network the user confirmed / selected in the app.
      3. Otherwise the NCC numbering prefix.
    """
    net = await lookup_mobile_network(phone, SUPPORTED_COUNTRY, NG_OPERATORS)
    selected = (user_selected or "").upper() or None
    if selected and selected not in NG_OPERATOR_CODES:
        raise HTTPException(status_code=400, detail="Unsupported network. Choose MTN, Airtel, Glo or 9mobile.")

    if net.get("detected") and net.get("verified") and net.get("operator_code") in NG_OPERATOR_CODES:
        code = net["operator_code"]
        return {
            "operator_code": code,
            "operator_name": _operator_name(code),
            "network_verified": True,
            "network_method": net.get("method"),
            "ported": net.get("ported"),
            "operator_corrected": bool(selected and selected != code),
        }
    code = selected or (net.get("operator_code") if net.get("detected") else None)
    if not code:
        raise HTTPException(status_code=400, detail="Please select the mobile network for this number.")
    return {
        "operator_code": code,
        "operator_name": _operator_name(code),
        "network_verified": False,
        "network_method": "USER_CONFIRMED" if selected else "NUMBER_PREFIX",
        "ported": None,
        "operator_corrected": False,
    }


# ---------------------------------------------------------------------------
# Data plans (live Flutterwave catalogue with fallback)
# ---------------------------------------------------------------------------
def _classify_data_plan(name: str, validity: str = "", amount: Decimal = Decimal("0"), service_id: str = "") -> tuple[str, bool]:
    """Categorize Nigerian data plans (SME, SmileVoice, Broadband, Daily, Weekly, Monthly, Night, XtraValue, Hot)."""
    text = f"{name} {validity} {service_id}".lower()
    if "sme" in text:
        cat = "SME"
    elif "smilevoice" in text:
        cat = "XtraValue"
    elif "spectranet" in text:
        cat = "Broadband"
    elif any(k in text for k in ("xtravalue", "xtra value", "talk", "voice", "combo", "xtradata")):
        cat = "XtraValue"
    elif any(k in text for k in ("broadband", "mifi", "router", "hynet", "5g", "home", "unlimited", "hy-net", "fiber")):
        cat = "Broadband"
    elif any(k in text for k in ("night", "weekend", "social", "tiktok", "youtube", "instagram", "whatsapp", "opera", "streaming", "binge")):
        cat = "Night"
    elif any(k in text for k in ("monthly", "30 day", "30-day", "30days", "60 day", "90 day", "yearly", "annual", "365", "month")):
        cat = "Monthly"
    elif any(k in text for k in ("weekly", "7 day", "7-day", "7days", "14 day", "14-day", "2 week", "week")):
        cat = "Weekly"
    elif any(k in text for k in ("daily", "1 day", "1-day", "2 day", "2-day", "3 day", "3-day", "24hr", "24 hr", "day")):
        cat = "Daily"
    else:
        if amount <= Decimal("800"):
            cat = "Daily"
        elif amount <= Decimal("2000"):
            cat = "Weekly"
        else:
            cat = "Monthly"
    is_hot = ("sme" in text) or amount in (Decimal("500"), Decimal("600"), Decimal("1000"), Decimal("1500"), Decimal("2000"), Decimal("2500"), Decimal("3000"), Decimal("3500")) or ("hot" in text) or ("mega" in text) or ("awoof" in text)
    return cat, is_hot


async def _live_data_plans(operator_code: str) -> List[Dict[str, Any]]:
    op = operator_code.upper()
    if vtpass_configured():
        service_ids = VTPASS_DATA_SERVICE_LISTS.get(op) or ([VTPASS_DATA_SERVICES[op]] if op in VTPASS_DATA_SERVICES else [])
        if service_ids:
            plans: List[Dict[str, Any]] = []
            async with httpx.AsyncClient(timeout=15.0) as client:
                for service_id in service_ids:
                    try:
                        resp = await client.get(
                            f"{vtpass_base_url()}/service-variations",
                            params={"serviceID": service_id},
                            headers=vtpass_get_headers(),
                        )
                        data = resp.json()
                        variations = (data.get("content") or {}).get("variations") or (data.get("content") or {}).get("varations") or []
                        for item in variations:
                            var_code = str(item.get("variation_code") or "").strip()
                            name = str(item.get("name") or var_code).strip()
                            if not var_code:
                                continue
                            try:
                                amount = Decimal(str(item.get("variation_amount") or 0))
                            except Exception:
                                continue
                            if amount <= 0:
                                continue
                            plan_id = f"vtpass_{service_id}_{var_code}"
                            _DATA_CATALOG_CACHE[plan_id] = {
                                **item,
                                "provider": "VTPASS",
                                "service_id": service_id,
                                "variation_code": var_code,
                                "name": name,
                            }
                            plan_cat, is_hot = _classify_data_plan(name, "", amount, service_id)
                            plans.append({
                                "id": plan_id,
                                "name": name,
                                "allowance": name.replace(op, "").strip() or name,
                                "validity": "",
                                "category": plan_cat,
                                "is_hot": is_hot,
                                "amount": f"{amount:.2f}",
                                "currency": "NGN",
                                "live": True,
                                "provider": "VTPASS",
                                "service_id": service_id,
                            })
                    except Exception:
                        continue
            if plans:
                plans.sort(key=lambda p: Decimal(p["amount"]))
                return plans

    if not settings.FLW_SECRET_KEY:
        return []
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{FLW_BASE}/bill-categories",
                params={"data_bundle": 1, "country": SUPPORTED_COUNTRY},
                headers={"Authorization": f"Bearer {settings.FLW_SECRET_KEY}"},
            )
            data = resp.json()
    except Exception:
        return []
    if data.get("status") != "success":
        return []
    keys = {"9MOBILE": ("9MOBILE", "ETISALAT")}.get(op, (op,))
    plans = []
    for item in data.get("data") or []:
        name = str(item.get("name") or item.get("biller_name") or "")
        if not any(k in name.upper() for k in keys):
            continue
        try:
            amount = Decimal(str(item.get("amount") or 0))
        except Exception:
            continue
        if amount <= 0:
            continue
        plan_id = f"flw_{item.get('item_code')}"
        _DATA_CATALOG_CACHE[plan_id] = item
        validity_str = item.get("validity_period") and f"{item['validity_period']} days" or ""
        plan_cat, is_hot = _classify_data_plan(name, validity_str, amount)
        plans.append({
            "id": plan_id,
            "name": name,
            "allowance": name.replace(op, "").strip() or name,
            "validity": validity_str,
            "category": plan_cat,
            "is_hot": is_hot,
            "amount": f"{amount:.2f}",
            "currency": "NGN",
            "live": True,
        })
    plans.sort(key=lambda p: Decimal(p["amount"]))
    return plans


def _fallback_data_plans(operator_code: str) -> List[Dict[str, Any]]:
    op = operator_code.upper()
    out = []
    for (pid, label, allow, validity), price in zip(_FALLBACK_PLAN_SPECS, _FALLBACK_PLAN_PRICES):
        plan_cat, is_hot = _classify_data_plan(label, validity, Decimal(price))
        out.append({
            "id": f"{op.lower()}_{pid}",
            "name": f"{op} {label}",
            "allowance": allow,
            "validity": validity,
            "category": plan_cat,
            "is_hot": is_hot,
            "amount": price,
            "currency": "NGN",
            "live": False,
        })
    return out


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/availability")
def bills_availability():
    return {"supported_countries": [SUPPORTED_COUNTRY], "message": NIGERIA_ONLY_MSG}


@router.get("/detect-operator")
async def detect_operator_endpoint(phone: str, country: str = SUPPORTED_COUNTRY):
    """Detect the CURRENT network of a Nigerian number (live HLR lookup handles ported numbers + 07020 Smile)."""
    _require_nigeria_request(country)
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return {"detected": False, "reason": "INCOMPLETE_NUMBER", "message": "Enter the full 11-digit number."}
    _require_nigerian_phone(phone)
    return await lookup_mobile_network(phone, SUPPORTED_COUNTRY, NG_DATA_OPERATORS)


@router.get("/operators")
def get_telco_operators(country: str = SUPPORTED_COUNTRY):
    _require_nigeria_request(country)
    return {"country": SUPPORTED_COUNTRY, "count": len(NG_OPERATORS), "operators": NG_OPERATORS}


@router.get("/data-operators")
def get_data_operators(country: str = SUPPORTED_COUNTRY):
    _require_nigeria_request(country)
    return {"country": SUPPORTED_COUNTRY, "count": len(NG_DATA_OPERATORS), "operators": NG_DATA_OPERATORS}


class VerifySmileAccountRequest(BaseModel):
    account_or_phone: str


@router.post("/smile/verify")
async def verify_smile_endpoint(payload: VerifySmileAccountRequest):
    res = await verify_smile_account(payload.account_or_phone)
    if res["status"] == "UNAVAILABLE":
        raise HTTPException(status_code=503, detail=res["message"])
    if res["status"] != "VALID":
        raise HTTPException(status_code=404, detail=res["message"])
    return res


@router.get("/data-plans")
async def get_data_plans(operator_code: str = "MTN", country: str = SUPPORTED_COUNTRY):
    _require_nigeria_request(country)
    op = operator_code.upper()
    if op not in NG_DATA_OPERATOR_CODES:
        raise HTTPException(status_code=400, detail="Unsupported network.")
    plans = await _live_data_plans(op)
    live = bool(plans)
    if not plans:
        plans = _fallback_data_plans(op)
    return {"operator": op, "country": SUPPORTED_COUNTRY, "live_catalog": live, "count": len(plans), "plans": plans}


@router.get("/electricity-providers")
async def get_electricity_providers(country: str = SUPPORTED_COUNTRY):
    """Nigerian electricity companies (live Flutterwave list when available) for manual selection."""
    _require_nigeria_request(country)
    billers = await get_power_billers(SUPPORTED_COUNTRY)
    if billers:
        seen, providers = set(), []
        for b in billers:
            if b["biller_code"] in seen:
                continue
            seen.add(b["biller_code"])
            providers.append({"code": b["biller_code"], "name": b["biller_name"] or b["name"]})
        return {"country": SUPPORTED_COUNTRY, "live": True, "count": len(providers), "providers": providers}
    return {"country": SUPPORTED_COUNTRY, "live": False, "count": len(NG_DISCOS), "providers": NG_DISCOS}


@router.post("/validate-meter")
async def validate_electricity_meter(payload: ValidateMeterRequest):
    """
    Auto-detect the electricity company AND the real meter owner by validating the meter live
    against every Nigerian electricity company.
    """
    _require_nigeria_request(payload.country_iso)
    meter = re.sub(r"\D", "", payload.meter_number)
    if not (10 <= len(meter) <= 13):
        raise HTTPException(status_code=400, detail="Nigerian meter numbers are 10–13 digits. Please check the number.")
    result = await verify_meter(meter, payload.meter_type, SUPPORTED_COUNTRY, payload.disco_code)
    if result["status"] == "UNAVAILABLE":
        raise HTTPException(status_code=503, detail=result["message"])
    if result["status"] != "VALID":
        raise HTTPException(status_code=404, detail=result["message"])
    return result


@router.post("/airtime")
async def purchase_airtime(payload: AirtimePurchaseRequest, current_user: dict = Depends(get_current_user)):
    _require_nigeria_request(payload.country_iso)
    _require_nigerian_user(current_user)
    _require_nigerian_phone(payload.phone_number)
    user_id = current_user["user_id"]
    amount = Decimal(payload.amount)
    if amount < Decimal("50"):
        raise HTTPException(status_code=400, detail="Minimum airtime amount is ₦50.")

    net = await _resolve_network(payload.phone_number, payload.operator_code)
    local_wallet = _debit_local_wallet(user_id, amount)
    tx_id = f"air_{uuid.uuid4().hex[:10]}"

    if vtpass_configured():
        provider_res = await _call_vtpass_pay({
            "request_id": _vtpass_request_id(),
            "serviceID": VTPASS_AIRTIME_SERVICES[net["operator_code"]],
            "amount": float(amount),
            "phone": payload.phone_number,
        })
    else:
        provider_res = await _call_flw_bills(payload.phone_number, amount, "AIRTIME", tx_id)

    if provider_res and "_error" in provider_res:
        _credit_local_wallet(user_id, amount)
        raise HTTPException(status_code=400, detail=f"{provider_res['_error']} Your wallet has been refunded.")

    record = {
        "status": "SUCCESSFUL",
        "category": "AIRTIME",
        "transaction_id": tx_id,
        "user_id": user_id,
        "provider": (provider_res or {}).get("provider", "FLUTTERWAVE" if provider_res else "SANDBOX"),
        "provider_reference": (provider_res or {}).get("provider_reference") or (provider_res or {}).get("flw_ref", tx_id),
        "phone_number": payload.phone_number,
        "operator": net["operator_code"],
        **net,
        "amount": f"{amount:.2f}",
        "fee": "0.00",
        "total_debited": f"{amount:.2f}",
        "currency": local_wallet["currency"],
        "wallet_balance_after": local_wallet["available_balance"],
        "live_provider": provider_res is not None,
        "reversible": False,
        "reversed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": f"{net['operator_name']} airtime of ₦{amount:.2f} sent to {payload.phone_number}.",
    }
    AIRTIME_TRANSACTIONS[tx_id] = record
    persist_bills_db()
    return record


@router.post("/data")
async def purchase_data_bundle(payload: DataBundlePurchaseRequest, current_user: dict = Depends(get_current_user)):
    _require_nigeria_request(payload.country_iso)
    _require_nigerian_user(current_user)
    selected_op = (payload.operator_code or "").strip().upper()
    is_broadband = selected_op in ("SMILE", "SPECTRANET")
    raw_digits = re.sub(r"\D", "", payload.phone_number or "")
    if is_broadband:
        if len(raw_digits) < 10:
            raise HTTPException(
                status_code=400,
                detail="Enter a valid 10-digit Smile Account ID / 11-digit phone number." if selected_op == "SMILE" else "Enter a valid 11-digit Nigerian phone number to receive the Spectranet PIN.",
            )
        net = {
            "operator_code": selected_op,
            "operator_name": _operator_name(selected_op),
            "network_verified": True,
            "network_method": "BROADBAND_DIRECT",
            "ported": False,
            "operator_corrected": False,
        }
    else:
        _require_nigerian_phone(payload.phone_number)
        net = await _resolve_network(payload.phone_number, payload.operator_code)
    user_id = current_user["user_id"]
    amount = Decimal(payload.amount)
    if amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Data bundle amount must be greater than zero.")

    live_catalog_enabled = vtpass_configured() or flw_configured()
    catalog_item = _DATA_CATALOG_CACHE.get(payload.plan_id)
    if not catalog_item and live_catalog_enabled:
        await _live_data_plans(net["operator_code"])
        catalog_item = _DATA_CATALOG_CACHE.get(payload.plan_id)
    allowed_keys = {
        "9MOBILE": ("9MOBILE", "ETISALAT"),
        "SMILE": ("SMILE", "MIDNITE", "BUMPAVALUE", "ANYTIME", "GB", "MB"),
        "SPECTRANET": ("SPECTRANET",),
    }.get(net["operator_code"], (net["operator_code"],))
    if catalog_item and not any(k in str(catalog_item.get("name", "")).upper() for k in allowed_keys):
        raise HTTPException(
            status_code=409,
            detail=f"This number is on {net['operator_name']}. Please choose a {net['operator_name']} data plan.",
        )
    if live_catalog_enabled and not catalog_item:
        raise HTTPException(status_code=400, detail="This data plan is no longer available. Please reload the plans.")

    billers_code = payload.phone_number
    if selected_op == "SMILE":
        if len(raw_digits) == 11 and raw_digits.startswith("07020"):
            billers_code = "234" + raw_digits[1:]
        else:
            billers_code = raw_digits
    notify_phone = re.sub(r"\D", "", str(current_user.get("phone") or "")) or raw_digits
    if len(notify_phone) == 10 and not notify_phone.startswith("0"):
        notify_phone = "08011111111"

    local_wallet = _debit_local_wallet(user_id, amount)
    tx_id = f"dat_{uuid.uuid4().hex[:10]}"
    if vtpass_configured() and (catalog_item or {}).get("provider") == "VTPASS":
        vt_body: Dict[str, Any] = {
            "request_id": _vtpass_request_id(),
            "serviceID": catalog_item["service_id"],
            "billersCode": billers_code,
            "variation_code": catalog_item["variation_code"],
            "amount": float(amount),
            "phone": payload.phone_number if not is_broadband else notify_phone,
        }
        if catalog_item["service_id"] == "spectranet":
            vt_body["quantity"] = 1
        provider_res = await _call_vtpass_pay(vt_body)
    else:
        biller_type = (catalog_item or {}).get("biller_name") or payload.plan_id
        provider_res = await _call_flw_bills(payload.phone_number, amount, biller_type, tx_id)

    if provider_res and "_error" in provider_res:
        _credit_local_wallet(user_id, amount)
        raise HTTPException(status_code=400, detail=f"{provider_res['_error']} Your wallet has been refunded.")

    record = {
        "status": "SUCCESSFUL",
        "category": "DATA",
        "transaction_id": tx_id,
        "user_id": user_id,
        "provider": (provider_res or {}).get("provider", "FLUTTERWAVE" if provider_res else "SANDBOX"),
        "provider_reference": (provider_res or {}).get("provider_reference") or (provider_res or {}).get("flw_ref", tx_id),
        "phone_number": payload.phone_number,
        "operator": net["operator_code"],
        **net,
        "plan_id": payload.plan_id,
        "amount": f"{amount:.2f}",
        "fee": "0.00",
        "total_debited": f"{amount:.2f}",
        "currency": local_wallet["currency"],
        "wallet_balance_after": local_wallet["available_balance"],
        "token": (provider_res or {}).get("token"),
        "cards": (provider_res or {}).get("cards", []),
        "live_provider": provider_res is not None,
        "reversible": False,
        "reversed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": f"{net['operator_name']} data bundle activated on {payload.phone_number}.",
    }
    AIRTIME_TRANSACTIONS[tx_id] = record
    persist_bills_db()
    return record


@router.post("/electricity")
async def purchase_electricity(payload: ElectricityPaymentRequest, current_user: dict = Depends(get_current_user)):
    _require_nigeria_request(payload.country_iso)
    _require_nigerian_user(current_user)
    user_id = current_user["user_id"]
    amount = Decimal(payload.amount)
    if amount < Decimal("500"):
        raise HTTPException(status_code=400, detail="Minimum electricity payment is ₦500.")

    meter = re.sub(r"\D", "", payload.meter_number)
    verified = await verify_meter(meter, payload.meter_type, SUPPORTED_COUNTRY, payload.disco_code)
    if verified["status"] == "UNAVAILABLE":
        raise HTTPException(status_code=503, detail=verified["message"] + " You have not been charged.")
    if verified["status"] != "VALID":
        raise HTTPException(status_code=404, detail=verified["message"])

    fee = ELECTRICITY_CONVENIENCE_FEE_NGN
    total_debit = amount + fee
    local_wallet = _debit_local_wallet(user_id, total_debit)
    tx_id = f"pwr_{uuid.uuid4().hex[:10]}"
    if vtpass_configured() and verified.get("provider") == "VTPASS":
        phone_for_token = str(current_user.get("phone") or meter)
        provider_res = await _call_vtpass_pay({
            "request_id": _vtpass_request_id(),
            "serviceID": verified["biller_name"],
            "billersCode": meter,
            "variation_code": payload.meter_type.lower(),
            "amount": float(amount),
            "phone": phone_for_token,
        })
    else:
        provider_res = await _call_flw_bills(meter, amount, verified["biller_name"], tx_id)

    if provider_res and "_error" in provider_res:
        _credit_local_wallet(user_id, total_debit)
        raise HTTPException(status_code=400, detail=f"{provider_res['_error']} Your wallet has been refunded.")

    provider_token = (provider_res or {}).get("recharge_token") or (provider_res or {}).get("token") or (provider_res or {}).get("extra")
    if provider_token:
        token_formatted = str(provider_token)
    elif provider_res is None:
        raw = "".join(str(random.randint(0, 9)) for _ in range(20))
        token_formatted = "-".join(raw[i:i + 4] for i in range(0, 20, 4)) + " (TEST MODE)"
    else:
        token_formatted = "Token will be sent by SMS from your electricity company"

    record = {
        "status": "SUCCESSFUL",
        "category": "ELECTRICITY",
        "transaction_id": tx_id,
        "user_id": user_id,
        "provider": (provider_res or {}).get("provider", "FLUTTERWAVE" if provider_res else "SANDBOX"),
        "provider_reference": (provider_res or {}).get("provider_reference") or (provider_res or {}).get("flw_ref", tx_id),
        "disco": verified["biller_code"],
        "disco_name": verified["disco_name"],
        "operator": verified["biller_code"],
        "operator_name": verified["disco_name"],
        "phone_number": meter,
        "meter_number": meter,
        "meter_type": payload.meter_type.upper(),
        "customer_name": verified["customer_name"],
        "address": verified.get("address", ""),
        "amount": f"{amount:.2f}",
        "fee": f"{fee:.2f}",
        "total_debited": f"{total_debit:.2f}",
        "currency": local_wallet["currency"],
        "wallet_balance_after": local_wallet["available_balance"],
        "token": token_formatted,
        "units": (provider_res or {}).get("units", ""),
        "live_provider": provider_res is not None,
        "reversible": False,
        "reversed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": f"Electricity payment of ₦{amount:.2f} to {verified['disco_name']} for {verified['customer_name']}.",
    }
    AIRTIME_TRANSACTIONS[tx_id] = record
    persist_bills_db()
    return record


@router.get("/airtime/recent")
def get_recent_airtime_purchases(current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    items = [tx for tx in reversed(list(AIRTIME_TRANSACTIONS.values())) if tx.get("user_id") == user_id]
    return {"count": len(items), "transactions": items[:25]}


@router.post("/airtime/reverse")
def reverse_airtime_purchase(payload: AirtimeReversalRequest, current_user: dict = Depends(get_current_user)):
    """
    Disabled for security & regulatory compliance:
    Nigerian mobile operators (MTN, Airtel, Glo, 9mobile), electricity DisCos, and Flutterwave
    do not allow reversing completed airtime, data, or electricity token purchases.
    Failed bill payments are already automatically refunded to your wallet at purchase time.
    """
    raise HTTPException(
        status_code=403,
        detail="Completed airtime, data, and electricity purchases cannot be reversed once fulfilled by the network or electricity provider. Failed transactions are refunded automatically.",
    )


@router.post("/airtime-to-cash")
def convert_airtime_to_cash(payload: AirtimeToCashRequest, current_user: dict = Depends(get_current_user)):
    """
    Disabled for security & regulatory compliance:
    Unverified airtime, mobile data, and electricity-to-cash conversion is not permitted.
    """
    raise HTTPException(
        status_code=403,
        detail="Airtime, data, and electricity-to-cash conversion is disabled. Nigerian telcos, DisCos, Paystack, and Flutterwave do not support direct unit-to-cash conversion.",
    )


# ===========================================================================
# 4. Cable TV Subscriptions (DStv, GOtv, StarTimes, Showmax) — Nigeria
# ===========================================================================
_TV_IDS = {p["id"] for p in VTPASS_TV_PROVIDERS}
_FALLBACK_TV_BOUQUETS: Dict[str, List[Dict[str, str]]] = {
    "dstv": [
        {"variation_code": "dstv-padi", "name": "DStv Padi", "amount": "4400.00"},
        {"variation_code": "dstv-yanga", "name": "DStv Yanga", "amount": "6000.00"},
        {"variation_code": "dstv-confam", "name": "DStv Confam", "amount": "11000.00"},
        {"variation_code": "dstv79", "name": "DStv Compact", "amount": "19000.00"},
        {"variation_code": "dstv7", "name": "DStv Compact Plus", "amount": "30000.00"},
        {"variation_code": "dstv3", "name": "DStv Premium", "amount": "44500.00"},
    ],
    "gotv": [
        {"variation_code": "gotv-smallie", "name": "GOtv Smallie", "amount": "1900.00"},
        {"variation_code": "gotv-jinja", "name": "GOtv Jinja", "amount": "3900.00"},
        {"variation_code": "gotv-jolli", "name": "GOtv Jolli", "amount": "5800.00"},
        {"variation_code": "gotv-max", "name": "GOtv Max", "amount": "8500.00"},
        {"variation_code": "gotv-supa", "name": "GOtv Supa", "amount": "11400.00"},
    ],
    "startimes": [
        {"variation_code": "nova", "name": "StarTimes Nova (Monthly)", "amount": "1900.00"},
        {"variation_code": "basic", "name": "StarTimes Basic (Monthly)", "amount": "3700.00"},
        {"variation_code": "smart", "name": "StarTimes Smart (Monthly)", "amount": "4700.00"},
        {"variation_code": "classic", "name": "StarTimes Classic (Monthly)", "amount": "5500.00"},
        {"variation_code": "super", "name": "StarTimes Super (Monthly)", "amount": "9000.00"},
    ],
    "showmax": [
        {"variation_code": "mobile_only", "name": "Showmax Mobile Only (Monthly)", "amount": "1600.00"},
        {"variation_code": "full", "name": "Showmax Entertainment All Devices", "amount": "3500.00"},
        {"variation_code": "sports_mobile_only", "name": "Showmax Premier League Mobile", "amount": "3200.00"},
    ],
}


class VerifyTVSmartcardRequest(BaseModel):
    service_id: str
    smartcard_number: str


class PurchaseTVSubscriptionRequest(BaseModel):
    service_id: str
    smartcard_number: str
    variation_code: str
    amount: str
    subscription_type: str = "change"  # change | renew
    phone: Optional[str] = None
    customer_name: Optional[str] = None


@router.get("/tv/providers")
def get_tv_providers():
    return {"country": SUPPORTED_COUNTRY, "count": len(VTPASS_TV_PROVIDERS), "providers": VTPASS_TV_PROVIDERS}


@router.get("/tv/bouquets")
async def get_tv_bouquets(service_id: str = "dstv"):
    sid = (service_id or "dstv").strip().lower()
    if sid not in _TV_IDS:
        raise HTTPException(status_code=400, detail="Unsupported TV provider. Choose dstv, gotv, startimes, or showmax.")
    bouquets: List[Dict[str, Any]] = []
    if vtpass_configured():
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{vtpass_base_url()}/service-variations",
                    params={"serviceID": sid},
                    headers=vtpass_get_headers(),
                )
                data = resp.json()
            variations = (data.get("content") or {}).get("variations") or (data.get("content") or {}).get("varations") or []
            for v in variations:
                vc = str(v.get("variation_code") or "").strip()
                nm = str(v.get("name") or vc).strip()
                if not vc:
                    continue
                try:
                    amt = Decimal(str(v.get("variation_amount") or 0))
                except Exception:
                    continue
                if amt <= 0:
                    continue
                bouquets.append({
                    "id": f"tv_{sid}_{vc}",
                    "variation_code": vc,
                    "name": nm,
                    "amount": f"{amt:.2f}",
                    "currency": "NGN",
                    "live": True,
                })
        except Exception:
            pass
    live = bool(bouquets)
    if not bouquets:
        bouquets = [
            {
                "id": f"tv_{sid}_{b['variation_code']}",
                "variation_code": b["variation_code"],
                "name": b["name"],
                "amount": b["amount"],
                "currency": "NGN",
                "live": False,
            }
            for b in _FALLBACK_TV_BOUQUETS.get(sid, [])
        ]
    return {"service_id": sid, "live_catalog": live, "count": len(bouquets), "bouquets": bouquets}


@router.post("/tv/verify")
async def verify_tv_account(payload: VerifyTVSmartcardRequest):
    sid = payload.service_id.strip().lower()
    if sid not in _TV_IDS:
        raise HTTPException(status_code=400, detail="Unsupported TV provider.")
    res = await verify_tv_smartcard(sid, payload.smartcard_number)
    if res["status"] == "UNAVAILABLE":
        raise HTTPException(status_code=503, detail=res["message"])
    if res["status"] != "VALID":
        raise HTTPException(status_code=404, detail=res["message"])
    return res


@router.post("/tv/pay")
async def purchase_tv_subscription(payload: PurchaseTVSubscriptionRequest, current_user: dict = Depends(get_current_user)):
    _require_nigerian_user(current_user)
    sid = payload.service_id.strip().lower()
    if sid not in _TV_IDS:
        raise HTTPException(status_code=400, detail="Unsupported TV provider.")
    user_id = current_user["user_id"]
    amount = Decimal(payload.amount)
    if amount < Decimal("500"):
        raise HTTPException(status_code=400, detail="Minimum TV subscription amount is ₦500.")

    card = re.sub(r"\D", "", payload.smartcard_number)
    prov_meta = next(p for p in VTPASS_TV_PROVIDERS if p["id"] == sid)
    customer_name = (payload.customer_name or "").strip()
    if prov_meta["requires_smartcard"] and vtpass_configured():
        verified = await verify_tv_smartcard(sid, card)
        if verified["status"] == "UNAVAILABLE":
            raise HTTPException(status_code=503, detail=verified["message"] + " You have not been charged.")
        if verified["status"] != "VALID":
            raise HTTPException(status_code=404, detail=verified["message"])
        customer_name = verified.get("customer_name") or customer_name

    if not vtpass_configured():
        raise HTTPException(status_code=503, detail="Cable TV subscriptions are coming soon. You have not been charged.")

    fee = TV_CONVENIENCE_FEE_NGN
    total_debit = amount + fee
    local_wallet = _debit_local_wallet(user_id, total_debit)
    tx_id = f"tv_{uuid.uuid4().hex[:10]}"
    phone = re.sub(r"\D", "", str(payload.phone or current_user.get("phone") or "08011111111")) or "08011111111"

    provider_res = None
    if vtpass_configured():
        vt_body: Dict[str, Any] = {
            "request_id": _vtpass_request_id(),
            "serviceID": sid,
            "billersCode": card,
            "variation_code": payload.variation_code,
            "amount": float(amount),
            "phone": phone,
        }
        if sid in ("dstv", "gotv"):
            vt_body["subscription_type"] = (payload.subscription_type or "change").lower()
            vt_body["quantity"] = 1
        provider_res = await _call_vtpass_pay(vt_body)
        if provider_res and "_error" in provider_res:
            _credit_local_wallet(user_id, total_debit)
            raise HTTPException(status_code=400, detail=f"{provider_res['_error']} Your wallet has been refunded.")

    record = {
        "status": "SUCCESSFUL",
        "category": "TV",
        "transaction_id": tx_id,
        "user_id": user_id,
        "provider": (provider_res or {}).get("provider", "SANDBOX"),
        "provider_reference": (provider_res or {}).get("provider_reference", tx_id),
        "operator": sid.upper(),
        "operator_name": prov_meta["name"],
        "phone_number": card,
        "smartcard_number": card,
        "variation_code": payload.variation_code,
        "customer_name": customer_name or "Verified Subscriber",
        "amount": f"{amount:.2f}",
        "fee": f"{fee:.2f}",
        "total_debited": f"{total_debit:.2f}",
        "currency": local_wallet["currency"],
        "wallet_balance_after": local_wallet["available_balance"],
        "token": (provider_res or {}).get("token"),
        "live_provider": provider_res is not None,
        "reversible": False,
        "reversed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": f"{prov_meta['short_name']} subscription (₦{amount:.2f}) activated for {card}.",
    }
    AIRTIME_TRANSACTIONS[tx_id] = record
    persist_bills_db()
    return record


# ===========================================================================
# 5. Education Exam PINs (WAEC Result, WAEC Registration, JAMB UTME/DE)
# ===========================================================================
_EDU_IDS = {s["id"] for s in VTPASS_EDU_SERVICES}
_FALLBACK_EDU_VARIATIONS: Dict[str, List[Dict[str, str]]] = {
    "waec": [
        {"variation_code": "waecdirect", "name": "WAEC Result Checker PIN (WASSCE/GCE)", "amount": "3800.00"},
    ],
    "waec-registration": [
        {"variation_code": "waec-registraion", "name": "WAEC Private Candidate Registration PIN", "amount": "28500.00"},
    ],
    "jamb": [
        {"variation_code": "utme-no-mock", "name": "JAMB UTME PIN (Without Mock)", "amount": "6200.00"},
        {"variation_code": "utme-mock", "name": "JAMB UTME PIN (With Mock)", "amount": "7700.00"},
        {"variation_code": "de", "name": "JAMB Direct Entry (DE) PIN", "amount": "5700.00"},
    ],
}


class VerifyJambProfileRequest(BaseModel):
    profile_id: str
    variation_code: str = "utme-no-mock"


class PurchaseEducationPinRequest(BaseModel):
    service_id: str
    variation_code: str
    amount: str
    phone: str
    profile_id: Optional[str] = None
    quantity: int = 1


@router.get("/education/services")
def get_education_services():
    return {"country": SUPPORTED_COUNTRY, "count": len(VTPASS_EDU_SERVICES), "services": VTPASS_EDU_SERVICES}


@router.get("/education/variations")
async def get_education_variations(service_id: str = "waec"):
    sid = (service_id or "waec").strip().lower()
    if sid not in _EDU_IDS:
        raise HTTPException(status_code=400, detail="Unsupported education service. Choose waec, waec-registration, or jamb.")
    items: List[Dict[str, Any]] = []
    if vtpass_configured():
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{vtpass_base_url()}/service-variations",
                    params={"serviceID": sid},
                    headers=vtpass_get_headers(),
                )
                data = resp.json()
            variations = (data.get("content") or {}).get("variations") or (data.get("content") or {}).get("varations") or []
            for v in variations:
                vc = str(v.get("variation_code") or "").strip()
                nm = str(v.get("name") or vc).strip()
                if not vc:
                    continue
                try:
                    amt = Decimal(str(v.get("variation_amount") or 0))
                except Exception:
                    continue
                if amt <= 0:
                    continue
                items.append({
                    "id": f"edu_{sid}_{vc}",
                    "variation_code": vc,
                    "name": nm,
                    "amount": f"{amt:.2f}",
                    "currency": "NGN",
                    "live": True,
                })
        except Exception:
            pass
    live = bool(items)
    if not items:
        items = [
            {
                "id": f"edu_{sid}_{b['variation_code']}",
                "variation_code": b["variation_code"],
                "name": b["name"],
                "amount": b["amount"],
                "currency": "NGN",
                "live": False,
            }
            for b in _FALLBACK_EDU_VARIATIONS.get(sid, [])
        ]
    return {"service_id": sid, "live_catalog": live, "count": len(items), "variations": items}


@router.post("/education/verify")
async def verify_education_profile(payload: VerifyJambProfileRequest):
    res = await verify_jamb_profile(payload.profile_id, payload.variation_code)
    if res["status"] == "UNAVAILABLE":
        raise HTTPException(status_code=503, detail=res["message"])
    if res["status"] != "VALID":
        raise HTTPException(status_code=404, detail=res["message"])
    return res


@router.post("/education/pay")
async def purchase_education_pin(payload: PurchaseEducationPinRequest, current_user: dict = Depends(get_current_user)):
    _require_nigerian_user(current_user)
    sid = payload.service_id.strip().lower()
    if sid not in _EDU_IDS:
        raise HTTPException(status_code=400, detail="Unsupported education service.")
    user_id = current_user["user_id"]
    qty = max(1, min(int(payload.quantity or 1), 10))
    unit_amount = Decimal(payload.amount)
    if unit_amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Invalid PIN amount.")
    amount = unit_amount * qty

    svc_meta = next(s for s in VTPASS_EDU_SERVICES if s["id"] == sid)
    phone = re.sub(r"\D", "", payload.phone or str(current_user.get("phone") or ""))
    if len(phone) < 10:
        raise HTTPException(status_code=400, detail="Enter a valid Nigerian phone number to receive the PIN.")

    candidate_name = ""
    profile_id = re.sub(r"\D", "", payload.profile_id or "")
    if sid == "jamb":
        if len(profile_id) < 8:
            raise HTTPException(status_code=400, detail="JAMB requires a valid 10-digit JAMB Profile ID.")
        if vtpass_configured():
            verified = await verify_jamb_profile(profile_id, payload.variation_code)
            if verified["status"] == "UNAVAILABLE":
                raise HTTPException(status_code=503, detail=verified["message"] + " You have not been charged.")
            if verified["status"] != "VALID":
                raise HTTPException(status_code=404, detail=verified["message"])
            candidate_name = verified.get("customer_name") or ""

    if not vtpass_configured():
        raise HTTPException(status_code=503, detail="Education PIN vending is coming soon. You have not been charged.")

    fee = EDUCATION_CONVENIENCE_FEE_NGN
    total_debit = amount + fee
    local_wallet = _debit_local_wallet(user_id, total_debit)
    tx_id = f"edu_{uuid.uuid4().hex[:10]}"

    provider_res = None
    if vtpass_configured():
        vt_body: Dict[str, Any] = {
            "request_id": _vtpass_request_id(),
            "serviceID": sid,
            "variation_code": payload.variation_code,
            "amount": float(amount),
            "phone": phone,
            "quantity": qty,
        }
        if sid == "jamb":
            vt_body["billersCode"] = profile_id
        provider_res = await _call_vtpass_pay(vt_body)
        if provider_res and "_error" in provider_res:
            _credit_local_wallet(user_id, total_debit)
            raise HTTPException(status_code=400, detail=f"{provider_res['_error']} Your wallet has been refunded.")

    pin_display = (provider_res or {}).get("token")
    if not pin_display and provider_res is None:
        raw_pin = "".join(str(random.randint(0, 9)) for _ in range(12))
        pin_display = f"{raw_pin[:4]}-{raw_pin[4:8]}-{raw_pin[8:]} (TEST MODE)"

    record = {
        "status": "SUCCESSFUL",
        "category": "EDUCATION",
        "transaction_id": tx_id,
        "user_id": user_id,
        "provider": (provider_res or {}).get("provider", "SANDBOX"),
        "provider_reference": (provider_res or {}).get("provider_reference", tx_id),
        "operator": sid.upper(),
        "operator_name": svc_meta["name"],
        "phone_number": profile_id or phone,
        "profile_id": profile_id or None,
        "candidate_name": candidate_name or None,
        "variation_code": payload.variation_code,
        "quantity": qty,
        "amount": f"{amount:.2f}",
        "fee": f"{fee:.2f}",
        "total_debited": f"{total_debit:.2f}",
        "currency": local_wallet["currency"],
        "wallet_balance_after": local_wallet["available_balance"],
        "token": pin_display,
        "cards": (provider_res or {}).get("cards", []),
        "live_provider": provider_res is not None,
        "reversible": False,
        "reversed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": f"{svc_meta['short_name']} purchased successfully.",
    }
    AIRTIME_TRANSACTIONS[tx_id] = record
    persist_bills_db()
    return record


# ===========================================================================
# 6. International Airtime (150+ Countries via VTpass `foreign-airtime`)
# ===========================================================================
_INTL_NGN_FX: Dict[str, Decimal] = {
    "USD": Decimal("1500.00"),
    "EUR": Decimal("1630.00"),
    "GBP": Decimal("1920.00"),
    "CAD": Decimal("1095.00"),
    "GHS": Decimal("98.00"),
    "KES": Decimal("11.65"),
    "ZAR": Decimal("82.50"),
    "XAF": Decimal("2.50"),
    "XOF": Decimal("2.50"),
    "GMD": Decimal("22.00"),
    "AED": Decimal("408.50"),
    "INR": Decimal("18.00"),
    "NGN": Decimal("1.00"),
}

_FALLBACK_INTL_COUNTRIES: List[Dict[str, str]] = [
    {"code": "GH", "name": "Ghana", "currency": "GHS", "prefix": "233"},
    {"code": "KE", "name": "Kenya", "currency": "KES", "prefix": "254"},
    {"code": "ZA", "name": "South Africa", "currency": "ZAR", "prefix": "27"},
    {"code": "CM", "name": "Cameroon", "currency": "XAF", "prefix": "237"},
    {"code": "GB", "name": "United Kingdom", "currency": "GBP", "prefix": "44"},
    {"code": "US", "name": "United States", "currency": "USD", "prefix": "1"},
    {"code": "CA", "name": "Canada", "currency": "CAD", "prefix": "1"},
    {"code": "IN", "name": "India", "currency": "INR", "prefix": "91"},
]


def _estimate_intl_ngn(name: str, variation_amount: Any, variation_rate: Any, fixed_price: str, country_currency: str, custom_foreign_amount: Optional[Decimal] = None) -> tuple[Decimal, Decimal]:
    """
    Compute guaranteed-profit NGN base cost & extracted foreign face value for International Airtime.
    1. Live VTpass fixed NGN variation_amount (> 0) wins directly.
    2. Live VTpass variation_rate * foreign_amount wins for variable top-ups.
    3. Sandbox 0.00 fallback parses numeric face value + currency from variation name.
    """
    try:
        v_amt = Decimal(str(variation_amount or "0"))
    except Exception:
        v_amt = Decimal("0")
    try:
        v_rate = Decimal(str(variation_rate or "0"))
    except Exception:
        v_rate = Decimal("0")

    m = re.search(r"(\d+(?:\.\d+)?)\s*(USD|EUR|GBP|CAD|GHS|KES|ZAR|XAF|XOF|GMD|AED|INR)?", name.upper())
    parsed_val = Decimal(m.group(1)) if m else Decimal("10")
    parsed_ccy = (m.group(2) if (m and m.group(2)) else (country_currency or "USD")).upper()
    face_amount = custom_foreign_amount if (custom_foreign_amount and custom_foreign_amount > 0) else parsed_val

    if v_amt > 0 and str(fixed_price).lower() == "yes":
        return v_amt.quantize(Decimal("0.01")), face_amount
    if v_rate > 0:
        return (v_rate * face_amount).quantize(Decimal("0.01")), face_amount

    fx = _INTL_NGN_FX.get(parsed_ccy, Decimal("1500.00"))
    computed = (face_amount * fx).quantize(Decimal("0.01"))
    return max(computed, Decimal("500.00")), face_amount


class PurchaseIntlAirtimeRequest(BaseModel):
    country_code: str
    operator_id: str
    operator_name: Optional[str] = None
    product_type_id: str = "1"
    variation_code: str
    recipient_phone: str
    amount_ngn: str
    foreign_amount: Optional[str] = None
    country_currency: str = "USD"


@router.get("/intl-airtime/countries")
async def get_intl_airtime_countries():
    if vtpass_configured():
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{vtpass_base_url()}/get-international-airtime-countries",
                    headers=vtpass_get_headers(),
                )
                data = resp.json()
            countries = [
                c for c in ((data.get("content") or {}).get("countries") or [])
                if str(c.get("code") or "").upper() != "NG"
            ]
            if countries:
                return {"live": True, "count": len(countries), "countries": countries}
        except Exception:
            pass
    return {"live": False, "count": len(_FALLBACK_INTL_COUNTRIES), "countries": _FALLBACK_INTL_COUNTRIES}


@router.get("/intl-airtime/product-types")
async def get_intl_airtime_product_types(country_code: str = "GH"):
    cc = country_code.strip().upper()
    if vtpass_configured():
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{vtpass_base_url()}/get-international-airtime-product-types",
                    params={"code": cc},
                    headers=vtpass_get_headers(),
                )
                data = resp.json()
            types = data.get("content") or []
            if isinstance(types, list) and types:
                return {"country_code": cc, "live": True, "product_types": types}
        except Exception:
            pass
    return {"country_code": cc, "live": False, "product_types": [{"product_type_id": 1, "name": "Mobile Top Up"}]}


@router.get("/intl-airtime/operators")
async def get_intl_airtime_operators(country_code: str = "GH", product_type_id: str = "1"):
    cc = country_code.strip().upper()
    if vtpass_configured():
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{vtpass_base_url()}/get-international-airtime-operators",
                    params={"code": cc, "product_type_id": product_type_id},
                    headers=vtpass_get_headers(),
                )
                data = resp.json()
            ops = data.get("content") or []
            if isinstance(ops, list) and ops:
                return {"country_code": cc, "live": True, "operators": ops}
        except Exception:
            pass
    return {
        "country_code": cc,
        "live": False,
        "operators": [{"operator_id": "1", "name": f"{cc} Mobile Operator"}],
    }


@router.get("/intl-airtime/variations")
async def get_intl_airtime_variations(operator_id: str, product_type_id: str = "1", currency: str = "USD"):
    items: List[Dict[str, Any]] = []
    if vtpass_configured():
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{vtpass_base_url()}/service-variations",
                    params={
                        "serviceID": "foreign-airtime",
                        "operator_id": operator_id,
                        "product_type_id": product_type_id,
                    },
                    headers=vtpass_get_headers(),
                )
                data = resp.json()
            variations = (data.get("content") or {}).get("variations") or (data.get("content") or {}).get("varations") or []
            for v in variations:
                vc = str(v.get("variation_code") or "").strip()
                nm = str(v.get("name") or vc).strip()
                if not vc:
                    continue
                fixed = str(v.get("fixedPrice") or "Yes")
                base_ngn, face_val = _estimate_intl_ngn(
                    nm,
                    v.get("variation_amount"),
                    v.get("variation_rate"),
                    fixed,
                    currency,
                )
                fee_ngn = (base_ngn * INTL_AIRTIME_MARKUP_RATE).quantize(Decimal("0.01"))
                items.append({
                    "variation_code": vc,
                    "name": nm,
                    "fixed_price": fixed.lower() == "yes",
                    "variation_rate": str(v.get("variation_rate") or "0"),
                    "foreign_amount": f"{face_val:.2f}",
                    "amount_ngn": f"{base_ngn:.2f}",
                    "fee_ngn": f"{fee_ngn:.2f}",
                    "total_ngn": f"{(base_ngn + fee_ngn):.2f}",
                    "currency": "NGN",
                    "live": True,
                })
        except Exception:
            pass
    return {"operator_id": operator_id, "count": len(items), "variations": items[:40]}


@router.post("/intl-airtime/pay")
async def purchase_intl_airtime(payload: PurchaseIntlAirtimeRequest, current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    base_ngn = Decimal(payload.amount_ngn)
    if base_ngn < Decimal("200"):
        raise HTTPException(status_code=400, detail="Minimum international airtime amount is ₦200 equivalent.")
    fee_ngn = (base_ngn * INTL_AIRTIME_MARKUP_RATE).quantize(Decimal("0.01"))
    total_ngn = base_ngn + fee_ngn

    recipient_digits = re.sub(r"\D", "", payload.recipient_phone or "")
    if len(recipient_digits) < 7:
        raise HTTPException(status_code=400, detail="Enter a valid international phone number including country code.")

    # Debit user's NGN wallet if available; otherwise convert to user's active local/USD wallet
    wallets = WalletEngine.get_user_wallets(user_id)
    ngn_w = next((w for w in wallets if w["currency"] == "NGN"), None)
    if ngn_w:
        bal = Decimal(ngn_w["available_balance"])
        if bal < total_ngn:
            raise HTTPException(status_code=400, detail=f"Insufficient NGN wallet balance (requires ₦{total_ngn:.2f}).")
        ngn_w["available_balance"] = f"{(bal - total_ngn):.2f}"
        debited_wallet = ngn_w
        debited_amount = total_ngn
        debited_fee = fee_ngn
        debited_base = base_ngn
    else:
        w = wallets[0] if wallets else None
        if not w:
            raise HTTPException(status_code=400, detail="No active wallet found.")
        w_fx = _INTL_NGN_FX.get(w["currency"], Decimal("1500.00"))
        debited_base = (base_ngn / w_fx).quantize(Decimal("0.01"))
        debited_fee = (fee_ngn / w_fx).quantize(Decimal("0.01"))
        debited_amount = debited_base + debited_fee
        bal = Decimal(w["available_balance"])
        if bal < debited_amount:
            raise HTTPException(status_code=400, detail=f"Insufficient {w['currency']} wallet balance.")
        w["available_balance"] = f"{(bal - debited_amount):.2f}"
        debited_wallet = w
    persist_wallets_db()

    tx_id = f"int_{uuid.uuid4().hex[:10]}"
    foreign_amt = Decimal(payload.foreign_amount or "10")
    sender_phone = re.sub(r"\D", "", str(current_user.get("phone") or "08011111111")) or "08011111111"

    provider_res = None
    if vtpass_configured():
        vt_body = {
            "request_id": _vtpass_request_id(),
            "serviceID": "foreign-airtime",
            "billersCode": recipient_digits,
            "variation_code": payload.variation_code,
            "amount": float(foreign_amt),
            "phone": sender_phone,
            "operator_id": payload.operator_id,
            "country_code": payload.country_code.upper(),
            "product_type_id": payload.product_type_id,
            "email": current_user.get("email") or "customer@sendmoni.com",
        }
        provider_res = await _call_vtpass_pay(vt_body)
        if provider_res and "_error" in provider_res:
            debited_wallet["available_balance"] = f"{(Decimal(debited_wallet['available_balance']) + debited_amount):.2f}"
            persist_wallets_db()
            raise HTTPException(status_code=400, detail=f"{provider_res['_error']} Your wallet has been refunded.")

    op_label = payload.operator_name or f"{payload.country_code.upper()} International Top-Up"
    record = {
        "status": "SUCCESSFUL",
        "category": "INTL_AIRTIME",
        "transaction_id": tx_id,
        "user_id": user_id,
        "provider": (provider_res or {}).get("provider", "SANDBOX"),
        "provider_reference": (provider_res or {}).get("provider_reference", tx_id),
        "country_code": payload.country_code.upper(),
        "operator": payload.operator_id,
        "operator_name": op_label,
        "phone_number": f"+{recipient_digits}",
        "variation_code": payload.variation_code,
        "amount": f"{debited_base:.2f}",
        "fee": f"{debited_fee:.2f}",
        "total_debited": f"{debited_amount:.2f}",
        "currency": debited_wallet["currency"],
        "wallet_balance_after": debited_wallet["available_balance"],
        "live_provider": provider_res is not None,
        "reversible": False,
        "reversed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": f"International airtime sent to +{recipient_digits} ({op_label}).",
    }
    AIRTIME_TRANSACTIONS[tx_id] = record
    persist_bills_db()
    return record
