"""
Polaris Bank Open Banking (Vulte / SureGate) Client — powered by OnePipe v2.

Provides T+0 Nigerian Naira (NGN) banking rails:
  1. Dedicated Virtual Accounts (`open_account` via `PolarisVirtual`)
  2. Instant Bank Payouts (`disburse` via `Polaris`)
  3. Transaction Status Queries (`/v2/transact/query`)
  4. Webhook Signature Verification (`Signature: MD5(request_ref;secret_key)`)
"""
from decimal import Decimal
import hashlib
import hmac
import re
import uuid
from typing import Any, Dict, Optional

import httpx

from app.config import settings


def _normalize_ng_phone(phone: Optional[str]) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("234") and len(digits) == 13:
        return digits
    if digits.startswith("0") and len(digits) == 11:
        return "234" + digits[1:]
    if len(digits) == 10:
        return "234" + digits
    return digits or "2348000000000"


class PolarisVulteClient:
    """
    Async client for Polaris Bank Vulte / SureGate Open Banking (`/v2/transact`).
    """

    @classmethod
    def is_configured(cls) -> bool:
        return bool(settings.POLARIS_API_KEY and settings.POLARIS_SECRET_KEY)

    @classmethod
    def is_live(cls) -> bool:
        return cls.is_configured() and (settings.POLARIS_MOCK_MODE or "Live").strip().lower() == "live"

    @classmethod
    def base_url(cls) -> str:
        return (settings.POLARIS_BASE_URL or "https://api.openbanking.vulte.ng").rstrip("/")

    @classmethod
    def compute_signature(cls, request_ref: str, secret_key: Optional[str] = None) -> str:
        secret = secret_key if secret_key is not None else settings.POLARIS_SECRET_KEY
        raw = f"{request_ref};{secret}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    @classmethod
    def verify_webhook_signature(cls, request_ref: str, incoming_signature: Optional[str]) -> bool:
        if not settings.POLARIS_SECRET_KEY:
            return True
        if not request_ref or not incoming_signature:
            return False
        expected = cls.compute_signature(request_ref, settings.POLARIS_SECRET_KEY)
        return hmac.compare_digest(incoming_signature.strip().lower(), expected.lower())

    @classmethod
    def _headers(cls, request_ref: str) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {settings.POLARIS_API_KEY}",
            "Signature": cls.compute_signature(request_ref),
            "Content-Type": "application/json",
        }

    @classmethod
    async def open_virtual_account(
        cls,
        user: Dict[str, Any],
        bvn: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Provision a permanent 10-digit Polaris Bank NUBAN via `open_account` (`PolarisVirtual`).
        """
        if not cls.is_configured():
            return {"status": "ERROR", "message": "Polaris Bank (Vulte) API credentials are not configured."}

        user_id = str(user.get("user_id") or uuid.uuid4().hex[:12])
        first_name = (user.get("first_name") or "MerryPay").strip()
        last_name = (user.get("last_name") or "Customer").strip()
        email = (user.get("email") or f"{user_id}@sendmoni.aventiqtech.online").strip()
        mobile_no = _normalize_ng_phone(user.get("phone"))
        request_ref = f"sm_va_{uuid.uuid4().hex[:14]}"
        tx_ref = f"sm_polaris_va_{user_id}_{uuid.uuid4().hex[:6]}"

        details: Dict[str, Any] = {
            "name_on_account": f"MerryPay / {first_name} {last_name}".strip(),
        }
        if bvn and bvn.strip():
            details["bvn"] = bvn.strip()

        payload: Dict[str, Any] = {
            "request_ref": request_ref,
            "request_type": "open_account",
            "auth": {
                "type": None,
                "secure": None,
                "auth_provider": "PolarisVirtual",
                "route_mode": None,
            },
            "transaction": {
                "mock_mode": settings.POLARIS_MOCK_MODE or "Live",
                "transaction_ref": tx_ref,
                "transaction_desc": f"MerryPay Polaris Virtual Account for {first_name} {last_name}",
                "transaction_ref_parent": None,
                "amount": 0,
                "customer": {
                    "customer_ref": user_id,
                    "firstname": first_name,
                    "surname": last_name,
                    "email": email,
                    "mobile_no": mobile_no,
                },
                "meta": {
                    "user_id": user_id,
                    "app_id": settings.POLARIS_APP_ID,
                    "platform": "MerryPay",
                },
                "details": details,
            },
        }

        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(
                    f"{cls.base_url()}/v2/transact",
                    headers=cls._headers(request_ref),
                    json=payload,
                )
                data = resp.json()
        except Exception as e:
            return {"status": "ERROR", "message": f"Network error contacting Polaris Vulte: {e}"}

        top_status = str(data.get("status") or "").lower()
        body_data = data.get("data") or {}
        prov_resp = body_data.get("provider_response") or {}
        if not isinstance(prov_resp, dict):
            prov_resp = {}

        account_number = (
            prov_resp.get("account_number")
            or body_data.get("account_number")
            or (prov_resp.get("meta") or {}).get("account_number")
        )
        if resp.status_code in (200, 201) and top_status in ("successful", "success") and account_number:
            account_name = (
                prov_resp.get("account_name")
                or body_data.get("account_name")
                or f"MerryPay / {first_name} {last_name}"
            )
            return {
                "status": "SUCCESS",
                "provider": "POLARIS",
                "bank_name": prov_resp.get("bank_name") or "Polaris Bank",
                "bank_code": prov_resp.get("bank_code") or "076",
                "bank_slug": "polaris-vulte",
                "account_number": str(account_number).strip(),
                "account_name": account_name,
                "currency": "NGN",
                "provider_reference": prov_resp.get("reference") or body_data.get("transaction_ref") or tx_ref,
                "request_ref": request_ref,
                "settlement": "T+0",
                "assigned": True,
            }

        err_msg = (
            data.get("message")
            or prov_resp.get("message")
            or body_data.get("error")
            or "Polaris Bank could not provision a Virtual Account."
        )
        return {"status": "ERROR", "message": str(err_msg), "raw": data}

    @classmethod
    async def disburse(
        cls,
        transfer_id: str,
        account_bank: str,
        account_number: str,
        amount: str,
        recipient_name: str,
        narration: Optional[str] = None,
        customer: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Execute an instant NGN bank payout via Polaris Vulte `disburse` (`auth_provider: Polaris`).
        Amount is sent in kobo (minor units) per OnePipe v2 specification.
        """
        if not cls.is_configured():
            return {"status": "ERROR", "message": "Polaris Bank (Vulte) API credentials are not configured."}

        request_ref = f"sm_disb_{uuid.uuid4().hex[:14]}"
        tx_ref = f"payout_{transfer_id}"
        amount_kobo = int((Decimal(str(amount)) * Decimal("100")).quantize(Decimal("1")))

        name_parts = (recipient_name or "MerryPay Recipient").strip().split()
        first_name = (customer or {}).get("first_name") or (name_parts[0] if name_parts else "MerryPay")
        last_name = (customer or {}).get("last_name") or (" ".join(name_parts[1:]) if len(name_parts) > 1 else "Recipient")
        cust_ref = str((customer or {}).get("user_id") or transfer_id)
        email = (customer or {}).get("email") or "payouts@sendmoni.aventiqtech.online"
        mobile_no = _normalize_ng_phone((customer or {}).get("phone"))

        payload: Dict[str, Any] = {
            "request_ref": request_ref,
            "request_type": "disburse",
            "auth": {
                "type": None,
                "secure": None,
                "auth_provider": "Polaris",
                "route_mode": None,
            },
            "transaction": {
                "mock_mode": settings.POLARIS_MOCK_MODE or "Live",
                "transaction_ref": tx_ref,
                "transaction_desc": narration or f"MerryPay Transfer {transfer_id}",
                "transaction_ref_parent": None,
                "amount": amount_kobo,
                "customer": {
                    "customer_ref": cust_ref,
                    "firstname": first_name,
                    "surname": last_name,
                    "email": email,
                    "mobile_no": mobile_no,
                },
                "meta": {
                    "transfer_id": transfer_id,
                    "app_id": settings.POLARIS_APP_ID,
                    "platform": "MerryPay",
                },
                "details": {
                    "destination_account": account_number.strip(),
                    "destination_bank_code": str(account_bank).strip(),
                    "otp_override": True,
                },
            },
        }

        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(
                    f"{cls.base_url()}/v2/transact",
                    headers=cls._headers(request_ref),
                    json=payload,
                )
                data = resp.json()
        except Exception as e:
            return {"status": "ERROR", "message": f"Network error contacting Polaris Vulte: {e}"}

        top_status = str(data.get("status") or "").lower()
        body_data = data.get("data") or {}
        if not isinstance(body_data, dict):
            body_data = {}
        prov_resp = body_data.get("provider_response") or {}
        if not isinstance(prov_resp, dict):
            prov_resp = {}
        inner_error = body_data.get("error") or data.get("errors")
        prov_code = str(body_data.get("provider_response_code") or prov_resp.get("response_code") or "00").strip()

        if (
            resp.status_code in (200, 201)
            and top_status in ("successful", "success", "pending", "processing")
            and not inner_error
            and prov_code in ("00", "09", "0", "")
        ):
            disbursal_status = "COMPLETED" if top_status in ("successful", "success") and prov_code in ("00", "") else "PENDING"
            return {
                "status": "SUCCESS",
                "gateway": "POLARIS",
                "disbursal_status": disbursal_status,
                "provider_transfer_id": prov_resp.get("reference") or body_data.get("transaction_ref") or tx_ref,
                "reference": tx_ref,
                "request_ref": request_ref,
                "raw": data,
            }

        err_msg = (
            data.get("message")
            or prov_resp.get("message")
            or body_data.get("error")
            or "Polaris Bank disbursement failed."
        )
        return {
            "status": "ERROR",
            "gateway": "POLARIS",
            "message": str(err_msg),
            "code": "PROVIDER_DISBURSAL_FAILED",
            "raw": data,
        }

    @classmethod
    async def query_transaction(cls, request_ref: str, transaction_ref: Optional[str] = None) -> Dict[str, Any]:
        """
        Query a Polaris Vulte / OnePipe v2 transaction status (`/v2/transact/query`).
        """
        if not cls.is_configured():
            return {"status": "ERROR", "message": "Polaris Bank (Vulte) API credentials are not configured."}

        query_ref = f"sm_qry_{uuid.uuid4().hex[:14]}"
        payload = {
            "request_ref": query_ref,
            "request_type": "disburse",
            "auth": {
                "type": None,
                "secure": None,
                "auth_provider": "Polaris",
                "route_mode": None,
            },
            "transaction": {
                "transaction_ref": transaction_ref or request_ref,
            },
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{cls.base_url()}/v2/transact/query",
                    headers=cls._headers(query_ref),
                    json=payload,
                )
                return resp.json()
        except Exception as e:
            return {"status": "ERROR", "message": f"Network error querying Polaris Vulte: {e}"}
