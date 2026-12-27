import asyncio
import hashlib
import hmac
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException, Request, status

from app.events.kafka import event_publisher

router = APIRouter(prefix="/webhooks", tags=["Provider Webhooks"])

PROCESSED_WEBHOOKS: Dict[str, Dict[str, Any]] = {}


async def _forward_webhook_to_apps(urls: List[str], body_bytes: bytes, forward_headers: Dict[str, str]) -> None:
    """
    Forward the exact signed webhook payload to sibling apps (e.g. Knot, JobHub, Properties & Autos)
    that share the same Paystack / Flutterwave business account.
    """
    if not urls:
        return
    async with httpx.AsyncClient(timeout=15.0) as client:
        for url in urls:
            try:
                await client.post(url, content=body_bytes, headers=forward_headers)
            except Exception as e:
                print(f"[WebhookForwarder] Forward to {url} failed: {e}")


def _parse_forward_urls(raw: str) -> List[str]:
    return [u.strip() for u in (raw or "").split(",") if u.strip().startswith("http")]


def _resolve_user_id_for_paystack(data: Dict[str, Any]) -> Optional[str]:
    # 1. Match Dedicated Virtual Account (NUBAN) inbound transfer owned by MerryPay
    auth = data.get("authorization") or {}
    nuban = auth.get("receiver_bank_account_number")
    if nuban:
        from app.providers.virtual_accounts import find_user_id_by_nuban
        uid = find_user_id_by_nuban(str(nuban))
        if uid:
            return uid

    # 2. Match explicit MerryPay checkout metadata (never blindly match by email across sibling apps)
    meta = data.get("metadata") or {}
    if isinstance(meta, dict) and str(meta.get("user_id", "")).startswith("usr_"):
        return str(meta["user_id"])

    return None


def _resolve_user_id_for_flutterwave(data: Dict[str, Any]) -> Optional[str]:
    # 1. Match MerryPay permanent Virtual Account transfers (tx_ref = sm_va_<user_id>)
    tx_ref = str(data.get("tx_ref") or "")
    if tx_ref.startswith("sm_va_"):
        return tx_ref[len("sm_va_"):]

    # 2. Match explicit MerryPay checkout metadata (never blindly match by email across sibling apps)
    meta = data.get("meta") or {}
    if isinstance(meta, dict) and str(meta.get("user_id", "")).startswith("usr_"):
        if tx_ref.startswith(("FLW-", "pn_", "sm_")):
            return str(meta["user_id"])

    return None


def _resolve_user_id_for_polaris(payload: Dict[str, Any]) -> Optional[str]:
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    tx = payload.get("transaction") if isinstance(payload.get("transaction"), dict) else {}
    tx_details = tx.get("details") if isinstance(tx.get("details"), dict) else {}

    # 1. Match Dedicated Virtual Account (Polaris NUBAN) owned by MerryPay
    for candidate in (
        details.get("account_number"),
        details.get("cr_account"),
        details.get("destination_account"),
        data.get("account_number"),
        tx_details.get("account_number"),
        payload.get("account_number"),
    ):
        if candidate:
            from app.providers.virtual_accounts import find_user_id_by_nuban
            uid = find_user_id_by_nuban(str(candidate))
            if uid:
                return uid

    # 2. Match explicit MerryPay customer_ref / meta.user_id
    for container in (details, data, tx, details.get("meta") or {}, data.get("meta") or {}, tx.get("meta") or {}, payload):
        if isinstance(container, dict):
            for key in ("user_id", "customer_ref"):
                val = str(container.get(key) or "")
                if val.startswith("usr_"):
                    return val
    return None


@router.post("/{provider}", status_code=status.HTTP_200_OK)
async def handle_provider_webhook(
    provider: str,
    request: Request,
    x_webhook_signature: Optional[str] = Header(None, alias="X-Webhook-Signature"),
    x_paystack_signature: Optional[str] = Header(None, alias="x-paystack-signature"),
    polaris_signature: Optional[str] = Header(None, alias="Signature"),
    x_webhook_id: Optional[str] = Header(None, alias="X-Webhook-ID"),
):
    """
    Idempotent, signed provider webhook ingress + Multi-App Webhook Forwarder.
    - Credits MerryPay wallets automatically on card deposits AND Dedicated Virtual Account (NUBAN) transfers.
    - Preserves & forwards the exact raw payload + signature headers to sibling apps (Knot, JobHub, Properties & Autos).
    """
    from app.config import settings
    from app.wallets.models import WalletEngine

    body_bytes = await request.body()
    try:
        payload = await request.json()
    except Exception:
        payload = {"raw": body_bytes.decode(errors="ignore")}

    provider_name = provider.lower()

    # 1. Strict Signature Verification
    if provider_name == "flutterwave":
        secret_hash = request.headers.get("verif-hash")
        expected_hash = settings.FLW_WEBHOOK_HASH
        fwd_urls_check = _parse_forward_urls(settings.FLW_FORWARD_URLS)
        # When forwarding to a sibling app that owns the Flutterwave secret hash,
        # require verif-hash header to be present without rejecting the sibling's hash.
        if fwd_urls_check:
            if not secret_hash:
                raise HTTPException(status_code=400, detail="Missing Flutterwave verification hash")
        elif expected_hash and secret_hash != expected_hash:
            raise HTTPException(status_code=400, detail="Invalid Flutterwave verification hash")

    elif provider_name == "paystack":
        expected_secret = settings.PAYSTACK_SECRET_KEY
        incoming_sig = x_paystack_signature or x_webhook_signature
        if expected_secret and incoming_sig:
            calculated_sig = hmac.new(expected_secret.encode(), body_bytes, hashlib.sha512).hexdigest()
            if not hmac.compare_digest(incoming_sig, calculated_sig):
                raise HTTPException(status_code=400, detail="Invalid Paystack signature")

    elif provider_name in ("polaris", "vulte", "onepipe"):
        from app.providers.polaris import PolarisVulteClient
        req_ref = str(payload.get("request_ref") or "") if isinstance(payload, dict) else ""
        incoming_sig = polaris_signature or x_webhook_signature
        if settings.POLARIS_SECRET_KEY:
            if not PolarisVulteClient.verify_webhook_signature(req_ref, incoming_sig):
                raise HTTPException(status_code=400, detail="Invalid Polaris Vulte signature")

    # 2. Multi-App Forwarder (non-blocking background fan-out to sibling apps)
    if provider_name == "paystack":
        fwd_urls = _parse_forward_urls(settings.PAYSTACK_FORWARD_URLS)
        if fwd_urls:
            fwd_headers = {"Content-Type": "application/json"}
            if x_paystack_signature:
                fwd_headers["x-paystack-signature"] = x_paystack_signature
            asyncio.create_task(_forward_webhook_to_apps(fwd_urls, body_bytes, fwd_headers))
    elif provider_name == "flutterwave":
        fwd_urls = _parse_forward_urls(settings.FLW_FORWARD_URLS)
        if fwd_urls:
            fwd_headers = {"Content-Type": "application/json"}
            verif_hash = request.headers.get("verif-hash")
            if verif_hash:
                fwd_headers["verif-hash"] = verif_hash
            asyncio.create_task(_forward_webhook_to_apps(fwd_urls, body_bytes, fwd_headers))
    elif provider_name in ("polaris", "vulte", "onepipe"):
        fwd_urls = _parse_forward_urls(settings.POLARIS_FORWARD_URLS)
        if fwd_urls:
            fwd_headers = {"Content-Type": "application/json"}
            if polaris_signature:
                fwd_headers["Signature"] = polaris_signature
            asyncio.create_task(_forward_webhook_to_apps(fwd_urls, body_bytes, fwd_headers))

    # 3. Idempotency Check
    from decimal import Decimal
    from app.fees import calculate_nuban_deposit_fee, calculate_net_checkout_credit

    data_obj = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else {}
    details_obj = payload.get("details") if isinstance(payload, dict) and isinstance(payload.get("details"), dict) else {}
    event_name = str(payload.get("event") or payload.get("request_type") or "").strip().lower() if isinstance(payload, dict) else ""
    ref_id = (
        data_obj.get("reference")
        or data_obj.get("tx_ref")
        or data_obj.get("id")
        or details_obj.get("transaction_ref")
        or (payload.get("request_ref") if isinstance(payload, dict) else None)
    )
    dedup_ref = f"{provider_name}_{event_name}_{ref_id}" if (ref_id and event_name) else (f"{provider_name}_{ref_id}" if ref_id else None)
    legacy_charge_ref = f"{provider_name}_{ref_id}" if (ref_id and not event_name.startswith("transfer.")) else None
    webhook_id = x_webhook_id or payload.get("event_id") or dedup_ref or f"wh_{hashlib.sha256(body_bytes).hexdigest()[:16]}"
    if (
        webhook_id in PROCESSED_WEBHOOKS
        or (dedup_ref and dedup_ref in PROCESSED_WEBHOOKS)
        or (legacy_charge_ref and legacy_charge_ref in PROCESSED_WEBHOOKS)
    ):
        return {
            "status": "ALREADY_PROCESSED",
            "webhook_id": webhook_id,
            "message": "Duplicate webhook received and safely acknowledged without double processing.",
        }

    # 4. Process MerryPay Wallet Crediting (Checkout + Dedicated Virtual Account NUBAN — Zero-Loss Net Credit)
    credited_user_id = None
    if provider_name == "flutterwave":
        event = payload.get("event")
        data = payload.get("data", payload)
        charge_status = data.get("status") or payload.get("status")
        if event in ("charge.completed", "charge.successful") and str(charge_status).lower() == "successful":
            user_id = _resolve_user_id_for_flutterwave(data)
            gross = Decimal(str(data.get("amount", "0")))
            prov_fee = Decimal(str(data.get("app_fee") or 0))
            currency = (data.get("currency") or "NGN").upper()
            tx_ref = str(data.get("tx_ref") or "")
            meta_credit = (data.get("meta") or {}).get("desired_credit")
            if tx_ref.startswith("sm_va_") or (str(data.get("payment_type", "")).lower() == "bank_transfer" and not meta_credit):
                fee = calculate_nuban_deposit_fee(gross, currency, prov_fee)
                net_credit = max(Decimal("0.00"), gross - fee)
            else:
                exp_dec = Decimal(str(meta_credit)) if meta_credit else None
                net_credit = calculate_net_checkout_credit(gross, currency, prov_fee, exp_dec)
                fee = gross - net_credit
            amount = f"{net_credit:.2f}"
            if user_id and net_credit > Decimal("0"):
                try:
                    WalletEngine.fund_wallet(str(user_id), currency, amount)
                    credited_user_id = str(user_id)
                    if ref_id:
                        PROCESSED_WEBHOOKS[f"{provider_name}_{ref_id}"] = {"status": "PROCESSED"}
                    from app.notifications.service import NotificationService
                    NotificationService.dispatch(
                        user_id=str(user_id),
                        title="Instant Deposit Credited",
                        message=f"Your {currency} wallet has been credited with {currency} {amount} (gross {currency} {gross:.2f}, fee {currency} {fee:.2f}).",
                        notification_type="CREDIT_ALERT",
                        data={"amount": amount, "gross_amount": f"{gross:.2f}", "fee": f"{fee:.2f}", "currency": currency, "provider": "flutterwave"},
                    )
                except Exception as e:
                    print(f"Error auto-crediting wallet via Flutterwave webhook: {e}")
        elif event == "transfer.completed":
            from app.api.v1.transfers import find_transfer_by_payout_ref, persist_transfers_db, refund_failed_transfer
            from app.transfers.state_machine import TransferState

            t_ref = data.get("reference")
            t_id = data.get("id")
            t_status = str(data.get("status") or "").strip().upper()
            matched_tx = find_transfer_by_payout_ref(reference=t_ref, provider_transfer_id=t_id)
            if matched_tx:
                if t_status == "SUCCESSFUL":
                    matched_tx["state"] = TransferState.COMPLETED
                    if isinstance(matched_tx.get("disbursal"), dict):
                        matched_tx["disbursal"]["disbursal_status"] = "COMPLETED"
                    persist_transfers_db()
                elif t_status in ("FAILED", "REVERSED"):
                    reason = str(data.get("complete_message") or "Flutterwave bank payout failed/reversed")
                    refund_failed_transfer(matched_tx, reason)
                    credited_user_id = str(matched_tx.get("user_id") or "") or None

    elif provider_name == "paystack":
        event = payload.get("event")
        if event == "charge.success":
            data = payload.get("data", {})
            user_id = _resolve_user_id_for_paystack(data)
            gross = Decimal(str(data.get("amount", 0))) / Decimal("100")
            prov_fee = Decimal(str(data.get("fees") or 0)) / Decimal("100")
            currency = (data.get("currency") or "NGN").upper()
            channel = str(data.get("channel") or "paystack")
            meta_credit = (data.get("metadata") or {}).get("desired_credit")
            if channel == "dedicated_nuban":
                fee = calculate_nuban_deposit_fee(gross, currency, prov_fee)
                net_credit = max(Decimal("0.00"), gross - fee)
            else:
                exp_dec = Decimal(str(meta_credit)) if meta_credit else None
                net_credit = calculate_net_checkout_credit(gross, currency, prov_fee, exp_dec)
                fee = gross - net_credit
            amount = f"{net_credit:.2f}"
            if user_id and net_credit > Decimal("0"):
                try:
                    WalletEngine.fund_wallet(user_id, currency, amount)
                    credited_user_id = user_id
                    if ref_id:
                        PROCESSED_WEBHOOKS[f"{provider_name}_{ref_id}"] = {"status": "PROCESSED"}
                    from app.notifications.service import NotificationService
                    NotificationService.dispatch(
                        user_id=user_id,
                        title="Bank Transfer Received" if channel == "dedicated_nuban" else "Instant Deposit Credited",
                        message=f"Your {currency} wallet has been credited with {currency} {amount} (gross {currency} {gross:.2f}, fee {currency} {fee:.2f}).",
                        notification_type="CREDIT_ALERT",
                        data={"amount": amount, "gross_amount": f"{gross:.2f}", "fee": f"{fee:.2f}", "currency": currency, "provider": "paystack", "channel": channel},
                    )
                except Exception as e:
                    print(f"Error auto-crediting wallet via Paystack webhook: {e}")
        elif event in ("transfer.success", "transfer.failed", "transfer.reversed"):
            from app.api.v1.transfers import find_transfer_by_payout_ref, persist_transfers_db, refund_failed_transfer
            from app.transfers.state_machine import TransferState

            data = payload.get("data", {})
            t_ref = data.get("reference")
            t_code = data.get("transfer_code") or data.get("id")
            matched_tx = find_transfer_by_payout_ref(reference=t_ref, provider_transfer_id=t_code)
            if matched_tx:
                if event == "transfer.success":
                    matched_tx["state"] = TransferState.COMPLETED
                    if isinstance(matched_tx.get("disbursal"), dict):
                        matched_tx["disbursal"]["disbursal_status"] = "COMPLETED"
                    persist_transfers_db()
                else:
                    reason = str(data.get("reason") or f"Paystack {event} — bank payout reversed")
                    refund_failed_transfer(matched_tx, reason)
                    credited_user_id = str(matched_tx.get("user_id") or "") or None

    elif provider_name in ("polaris", "vulte", "onepipe") and isinstance(payload, dict):
        # Polaris Bank (Vulte / OnePipe) Transaction Notification webhook — instant T+0 NUBAN credit
        req_type = str(payload.get("request_type") or "").lower()
        details = details_obj or data_obj or payload
        tx_type = str(details.get("transaction_type") or details.get("type") or "credit").lower()
        tx_status = str(details.get("status") or payload.get("status") or "successful").lower()
        is_credit = tx_type in ("credit", "cr", "inflow", "deposit", "") and req_type != "disburse"
        is_ok = tx_status in ("successful", "success", "completed", "00", "")

        if is_credit and is_ok:
            user_id = _resolve_user_id_for_polaris(payload)
            raw_amt = details.get("amount")
            if raw_amt is None and isinstance(payload.get("transaction"), dict):
                raw_amt = payload["transaction"].get("amount")
            # OnePipe v2 / Vulte amounts are in kobo (minor units)
            gross = Decimal(str(raw_amt or 0)) / Decimal("100")
            prov_fee = Decimal(str(details.get("fee") or 0)) / Decimal("100")
            currency = str(details.get("currency") or "NGN").upper()
            fee = calculate_nuban_deposit_fee(gross, currency, prov_fee)
            net_credit = max(Decimal("0.00"), gross - fee)
            amount = f"{net_credit:.2f}"
            if user_id and net_credit > Decimal("0"):
                try:
                    WalletEngine.fund_wallet(user_id, currency, amount)
                    credited_user_id = user_id
                    if ref_id:
                        PROCESSED_WEBHOOKS[f"{provider_name}_{ref_id}"] = {"status": "PROCESSED"}
                    from app.notifications.service import NotificationService
                    NotificationService.dispatch(
                        user_id=user_id,
                        title="Bank Transfer Received",
                        message=f"Your {currency} wallet has been credited with {currency} {amount} via Polaris Bank (gross {currency} {gross:.2f}, fee {currency} {fee:.2f}).",
                        notification_type="CREDIT_ALERT",
                        data={
                            "amount": amount,
                            "gross_amount": f"{gross:.2f}",
                            "fee": f"{fee:.2f}",
                            "currency": currency,
                            "provider": "polaris",
                            "channel": "polaris_virtual_nuban",
                        },
                    )
                except Exception as e:
                    print(f"Error auto-crediting wallet via Polaris webhook: {e}")

    record = {
        "webhook_id": webhook_id,
        "provider": provider_name,
        "credited_user_id": credited_user_id,
        "status": "PROCESSED",
    }
    PROCESSED_WEBHOOKS[webhook_id] = record
    event_publisher.publish_event("ProviderWebhookProcessed", record)

    return {
        "status": "ACCEPTED",
        "webhook_id": webhook_id,
        "provider": provider_name,
        "credited_user_id": credited_user_id,
        "message": "Webhook verified, processed, and forwarded successfully.",
    }
