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
from app.fees import ELECTRICITY_CONVENIENCE_FEE_NGN
from app.providers.bill_lookup import (
    lookup_mobile_network,
    verify_meter,
    get_power_billers,
    flw_configured,
    vtpass_configured,
    vtpass_base_url,
    vtpass_get_headers,
    vtpass_post_headers,
    VTPASS_AIRTIME_SERVICES,
    VTPASS_DATA_SERVICES,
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
NG_OPERATOR_CODES = {o["code"] for o in NG_OPERATORS}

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
    return next((o["name"] for o in NG_OPERATORS if o["code"] == code), code)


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
            token = (
                data.get("purchased_code")
                or data.get("mainToken")
                or data.get("token")
                or tx.get("token")
            )
            if isinstance(token, str) and token.lower().startswith("token :"):
                token = token.split(":", 1)[1].strip()
            return {
                "provider": "VTPASS",
                "provider_reference": tx.get("transactionId") or data.get("requestId") or body.get("request_id"),
                "token": token,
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
def _classify_data_plan(name: str, validity: str = "", amount: Decimal = Decimal("0")) -> tuple[str, bool]:
    """Categorize Nigerian data plans like OPay / Airtel (Daily, Weekly, Monthly, Night, Broadband, XtraValue, Hot)."""
    text = f"{name} {validity}".lower()
    if any(k in text for k in ("xtravalue", "xtra value", "talk", "voice", "combo", "xtradata")):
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
    is_hot = amount in (Decimal("500"), Decimal("600"), Decimal("1000"), Decimal("1500"), Decimal("2000"), Decimal("2500"), Decimal("3000"), Decimal("3500")) or ("hot" in text) or ("mega" in text) or ("awoof" in text)
    return cat, is_hot


async def _live_data_plans(operator_code: str) -> List[Dict[str, Any]]:
    op = operator_code.upper()
    if vtpass_configured():
        service_id = VTPASS_DATA_SERVICES.get(op)
        if service_id:
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(
                        f"{vtpass_base_url()}/service-variations",
                        params={"serviceID": service_id},
                        headers=vtpass_get_headers(),
                    )
                    data = resp.json()
                variations = (data.get("content") or {}).get("variations") or (data.get("content") or {}).get("varations") or []
                plans: List[Dict[str, Any]] = []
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
                    plan_cat, is_hot = _classify_data_plan(name, "", amount)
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
                    })
                if plans:
                    plans.sort(key=lambda p: Decimal(p["amount"]))
                    return plans
            except Exception:
                pass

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
    """Detect the CURRENT network of a Nigerian number (live HLR lookup handles ported numbers)."""
    _require_nigeria_request(country)
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return {"detected": False, "reason": "INCOMPLETE_NUMBER", "message": "Enter the full 11-digit number."}
    _require_nigerian_phone(phone)
    return await lookup_mobile_network(phone, SUPPORTED_COUNTRY, NG_OPERATORS)


@router.get("/operators")
def get_telco_operators(country: str = SUPPORTED_COUNTRY):
    _require_nigeria_request(country)
    return {"country": SUPPORTED_COUNTRY, "count": len(NG_OPERATORS), "operators": NG_OPERATORS}


@router.get("/data-plans")
async def get_data_plans(operator_code: str = "MTN", country: str = SUPPORTED_COUNTRY):
    _require_nigeria_request(country)
    op = operator_code.upper()
    if op not in NG_OPERATOR_CODES:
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
    _require_nigerian_phone(payload.phone_number)
    user_id = current_user["user_id"]
    amount = Decimal(payload.amount)
    if amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Data bundle amount must be greater than zero.")

    net = await _resolve_network(payload.phone_number, payload.operator_code)
    live_catalog_enabled = vtpass_configured() or flw_configured()
    catalog_item = _DATA_CATALOG_CACHE.get(payload.plan_id)
    if not catalog_item and live_catalog_enabled:
        await _live_data_plans(net["operator_code"])
        catalog_item = _DATA_CATALOG_CACHE.get(payload.plan_id)
    if catalog_item and not any(k in str(catalog_item.get("name", "")).upper()
                                for k in ({"9MOBILE": ("9MOBILE", "ETISALAT")}.get(net["operator_code"], (net["operator_code"],)))):
        raise HTTPException(
            status_code=409,
            detail=f"This number is on {net['operator_name']}. Please choose a {net['operator_name']} data plan.",
        )
    if live_catalog_enabled and not catalog_item:
        raise HTTPException(status_code=400, detail="This data plan is no longer available. Please reload the plans.")

    local_wallet = _debit_local_wallet(user_id, amount)
    tx_id = f"dat_{uuid.uuid4().hex[:10]}"
    if vtpass_configured() and (catalog_item or {}).get("provider") == "VTPASS":
        provider_res = await _call_vtpass_pay({
            "request_id": _vtpass_request_id(),
            "serviceID": catalog_item["service_id"],
            "billersCode": payload.phone_number,
            "variation_code": catalog_item["variation_code"],
            "amount": float(amount),
            "phone": payload.phone_number,
        })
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
