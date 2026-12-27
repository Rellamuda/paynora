from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from decimal import Decimal
from datetime import datetime, timezone
import uuid
from typing import List, Dict, Any, Optional
from app.transfers.state_machine import TransferState
from app.events.kafka import event_publisher
from app.notifications.service import NotificationService
from app.receipts.generator import ReceiptGenerator
from app.api.v1.auth import get_current_user
from app.wallets.models import WalletEngine, persist_wallets_db
from app.fx.engine import FXEngine
from app.fees import calculate_bank_transfer_fee
from app.storage import load_section, save_section

router = APIRouter(prefix="/transfers", tags=["Transfers"])

class CreateTransferRequest(BaseModel):
    source_currency: str
    source_amount: str
    recipient_name: str
    source_country: str = "NG"
    destination_country: str = "GB"
    recipient_currency_mode: str = "CHOICE"
    destination_currency: str | None = None
    gateway: str | None = None
    payout_method: str | None = None
    narration: str | None = None
    account_details: Dict[str, Any] | None = None

class SelectRecipientCurrencyRequest(BaseModel):
    selected_currency: str
    payout_method: str = "LOCAL_BANK"

class ResolveAccountRequest(BaseModel):
    account_number: str
    account_bank: Optional[str] = None
    currency: str = "NGN"
    country: Optional[str] = None

class DisbursePayoutRequest(BaseModel):
    account_bank: str
    account_number: str
    amount: str
    currency: str
    recipient_name: str
    narration: str | None = None

# Persistent transfer store (zero dummy transfers for new accounts)
TRANSFERS_LIST: List[Dict[str, Any]] = load_section("transfers_list", [])


def persist_transfers_db() -> None:
    save_section("transfers_list", TRANSFERS_LIST)


def find_transfer_by_payout_ref(reference: Optional[str] = None, provider_transfer_id: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    """Locate a transfer record by its payout reference (`payout_trf_...`) or upstream gateway transfer ID/code."""
    ref_str = str(reference or "").strip()
    prov_str = str(provider_transfer_id or "").strip()
    for tx in TRANSFERS_LIST:
        disb = tx.get("disbursal") if isinstance(tx.get("disbursal"), dict) else {}
        tx_ref = str(disb.get("reference") or tx.get("payout_reference") or "").strip()
        tx_prov = str(disb.get("provider_transfer_id") or tx.get("provider_transfer_id") or "").strip()
        if ref_str and (tx_ref == ref_str or f"payout_{tx.get('transfer_id')}" == ref_str or tx.get("transfer_id") == ref_str):
            return tx
        if prov_str and tx_prov and tx_prov == prov_str:
            return tx
    return None


def refund_failed_transfer(tx: Dict[str, Any], reason: str = "Bank payout failed or reversed") -> Optional[Dict[str, Any]]:
    """
    Idempotently refund a debited transfer's full amount + fee back to the sender's wallet.
    Returns the updated wallet if refunded, or None if already refunded / never debited.
    """
    if tx.get("refunded") is True or str(tx.get("state")) == TransferState.REFUNDED:
        return None

    was_debited = tx.get("debited")
    if was_debited is False:
        tx["state"] = TransferState.FAILED
        tx["failure_reason"] = reason
        persist_transfers_db()
        return None

    # For older records created before `debited` flag existed, check `total_debited` or `wallet_balance_after`
    if was_debited is None and tx.get("wallet_balance_after") is None and not tx.get("total_debited"):
        return None

    user_id = str(tx.get("user_id") or "")
    src_curr = str(tx.get("source_currency") or "NGN").upper()
    if not user_id:
        return None

    total_str = tx.get("total_debited")
    if total_str:
        refund_dec = Decimal(str(total_str))
    else:
        amt_dec = Decimal(str(tx.get("source_amount") or "0"))
        fee_dec = Decimal(str(tx.get("estimated_fee") or "0"))
        refund_dec = amt_dec + fee_dec

    if refund_dec <= Decimal("0"):
        return None

    wallet = WalletEngine.fund_wallet(user_id, src_curr, f"{refund_dec:.2f}")
    tx["state"] = TransferState.REFUNDED
    tx["refunded"] = True
    tx["refund_amount"] = f"{refund_dec:.2f}"
    tx["refund_reason"] = reason
    tx["refunded_at"] = datetime.now(timezone.utc).isoformat()
    if isinstance(tx.get("disbursal"), dict):
        tx["disbursal"]["disbursal_status"] = "REFUNDED"
    persist_transfers_db()

    NotificationService.dispatch(
        user_id=user_id,
        title="Transfer Refunded to Wallet",
        message=f"{src_curr} {refund_dec:.2f} has been refunded to your {src_curr} wallet ({reason}).",
        notification_type="CREDIT_ALERT",
        data={
            "transfer_id": tx.get("transfer_id"),
            "refund_amount": f"{refund_dec:.2f}",
            "currency": src_curr,
            "reason": reason,
        },
    )
    event_publisher.publish_event("TransferRefunded", {
        "transfer_id": tx.get("transfer_id"),
        "user_id": user_id,
        "refund_amount": f"{refund_dec:.2f}",
        "currency": src_curr,
        "reason": reason,
    })
    return wallet


IDEMPOTENCY_CACHE = {}

@router.get("/banks")
async def list_supported_banks(country: str = "NG"):
    """Fetch commercial banks for real-time account routing and resolution."""
    from app.providers.banking import BankingEngine
    banks = await BankingEngine.get_banks(country)
    return {
        "country": country.upper(),
        "count": len(banks),
        "banks": banks
    }

@router.post("/resolve-account")
async def resolve_bank_account(payload: ResolveAccountRequest):
    """Real-time account resolution endpoint verifying beneficiary bank & legal full name from account number."""
    from app.providers.banking import BankingEngine
    result = await BankingEngine.resolve_account(
        account_number=payload.account_number,
        bank_code=payload.account_bank,
        currency=payload.currency,
        country=payload.country,
    )
    if result.get("status") == "ERROR":
        raise HTTPException(status_code=400, detail=result.get("message", "Account verification failed"))
    return result

@router.get("")
async def list_transfers(current_user: dict = Depends(get_current_user)):
    """
    Unified chronological transaction history for the authenticated user:
    combines Bank/Cross-Border Transfers, Bills & Utilities (Airtime, Data, Electricity),
    and App-to-App (P2P) transfers. Also auto-reconciles any in-flight or OTP-held bank payouts.
    """
    from app.providers.banking import BankingEngine

    user_id = current_user.get("user_id")
    unified: List[Dict[str, Any]] = []

    # Auto-reconcile any stuck / OTP-held / pending bank payouts for this user before listing
    dirty = False
    for tx in TRANSFERS_LIST:
        if tx.get("user_id") != user_id or tx.get("refunded") is True:
            continue
        disb = tx.get("disbursal") if isinstance(tx.get("disbursal"), dict) else None
        disb_status = str((disb or {}).get("disbursal_status") or tx.get("disbursal_status") or "").upper()
        tx_state = str(tx.get("state") or "").upper()
        needs_check = (
            disb_status in ("OTP", "PENDING", "FAILED", "REVERSED", "ABANDONED", "ERROR")
            or tx_state in ("PAYOUT_PROCESSING", "PAYMENT_PENDING")
            or (disb is None and tx.get("wallet_balance_after") is not None and tx.get("debited") is not False)
        )
        if needs_check:
            try:
                ver = await BankingEngine.verify_payout_status(tx)
                outcome = ver.get("outcome")
                if outcome == "FAILED_OR_UNSENT":
                    refund_failed_transfer(tx, ver.get("reason") or "Bank payout did not complete")
                elif outcome == "COMPLETED" and tx.get("state") != TransferState.COMPLETED:
                    tx["state"] = TransferState.COMPLETED
                    if isinstance(tx.get("disbursal"), dict):
                        tx["disbursal"]["disbursal_status"] = "COMPLETED"
                    dirty = True
            except Exception:
                pass
    if dirty:
        persist_transfers_db()

    # 1. Bank & Cross-Border Transfers
    for tx in TRANSFERS_LIST:
        if tx.get("user_id") == user_id or tx.get("sender_user_id") == user_id or tx.get("recipient_user_id") == user_id:
            item = dict(tx)
            item.setdefault("category", item.get("payout_method") or "TRANSFER")
            item.setdefault("direction", "CREDIT" if item.get("recipient_user_id") == user_id and item.get("user_id") != user_id else "DEBIT")
            unified.append(item)

    # 2. Bills & Utilities (Airtime, Data, Electricity)
    try:
        from app.api.v1.bills import AIRTIME_TRANSACTIONS
        for tx_id, b in AIRTIME_TRANSACTIONS.items():
            if b.get("user_id") == user_id:
                cat = (b.get("category") or "BILL").upper()
                op_name = b.get("operator_name") or b.get("disco_name") or b.get("operator") or cat
                target = b.get("meter_number") or b.get("phone_number") or ""
                unified.append({
                    "transfer_id": b.get("transaction_id") or tx_id,
                    "user_id": user_id,
                    "category": cat,
                    "direction": "DEBIT",
                    "source_currency": b.get("currency", "NGN"),
                    "source_amount": str(b.get("amount", "0.00")),
                    "destination_currency": b.get("currency", "NGN"),
                    "destination_amount": str(b.get("amount", "0.00")),
                    "recipient_name": f"{op_name} ({cat.title()})",
                    "recipient_account": target,
                    "plan_name": b.get("plan_name"),
                    "customer_name": b.get("customer_name"),
                    "token": b.get("token"),
                    "units": b.get("units"),
                    "state": "COMPLETED" if str(b.get("status", "")).upper() in ("SUCCESSFUL", "COMPLETED") else str(b.get("status", "COMPLETED")),
                    "estimated_fee": str(b.get("fee", "0.00")),
                    "rail": f"MerryPay Bills · {op_name}",
                    "created_at": b.get("created_at") or "",
                })
    except Exception:
        pass

    # 3. App-to-App (P2P) Transfers
    try:
        from app.api.v1.p2p import P2P_TRANSFERS
        for p in P2P_TRANSFERS:
            if p.get("sender_user_id") == user_id or p.get("recipient_user_id") == user_id:
                is_credit = p.get("recipient_user_id") == user_id and p.get("sender_user_id") != user_id
                unified.append({
                    "transfer_id": p.get("transfer_id") or f"p2p_{uuid.uuid4().hex[:8]}",
                    "user_id": user_id,
                    "category": "P2P",
                    "direction": "CREDIT" if is_credit else "DEBIT",
                    "source_currency": p.get("destination_currency") if is_credit else p.get("source_currency", "NGN"),
                    "source_amount": str(p.get("destination_amount") if is_credit else p.get("source_amount", "0.00")),
                    "destination_currency": p.get("destination_currency", "NGN"),
                    "destination_amount": str(p.get("destination_amount", "0.00")),
                    "recipient_name": p.get("sender_name", "MerryPay User") if is_credit else p.get("recipient_name", "MerryPay User"),
                    "state": p.get("state", "COMPLETED"),
                    "estimated_fee": str(p.get("fee", "0.00")),
                    "rail": "MerryPay Instant P2P",
                    "note": p.get("note"),
                    "created_at": p.get("created_at") or "",
                })
    except Exception:
        pass

    # Sort newest first
    unified.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return {
        "transfers": unified,
        "count": len(unified)
    }

@router.get("/{transfer_id}")
def get_transfer(transfer_id: str):
    """Retrieve details and status for a specific transfer by ID."""
    for tx in TRANSFERS_LIST:
        if tx["transfer_id"] == transfer_id:
            return tx
    raise HTTPException(status_code=404, detail="Transfer not found")

@router.get("/{transfer_id}/receipt")
def get_transfer_receipt(transfer_id: str):
    """Retrieve structured financial receipt payload for a transfer."""
    for tx in TRANSFERS_LIST:
        if tx["transfer_id"] == transfer_id:
            return ReceiptGenerator.generate_receipt_data(tx)
    raise HTTPException(status_code=404, detail="Transfer not found")

@router.get("/{transfer_id}/receipt/html", response_class=HTMLResponse)
def get_transfer_receipt_html(transfer_id: str):
    """Retrieve official printable HTML receipt for a transfer."""
    for tx in TRANSFERS_LIST:
        if tx["transfer_id"] == transfer_id:
            data = ReceiptGenerator.generate_receipt_data(tx)
            return ReceiptGenerator.generate_html_receipt(data)
    raise HTTPException(status_code=404, detail="Transfer not found")

@router.post("", status_code=status.HTTP_201_CREATED)
async def create_transfer(
    payload: CreateTransferRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_user: dict = Depends(get_current_user)
):
    """
    Idempotent transfer creation & bank/mobile-money payout execution endpoint.
    """
    if idempotency_key in IDEMPOTENCY_CACHE:
        return IDEMPOTENCY_CACHE[idempotency_key]

    try:
        amount = Decimal(payload.source_amount)
        if amount <= Decimal('0'):
            raise ValueError("Amount must be positive.")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid transfer amount: {str(e)}")

    user_id = current_user.get("user_id", "usr_demo_customer")
    src_curr = payload.source_currency.upper()
    payout_currency = (payload.destination_currency or src_curr).upper()

    # Calculate destination payout amount & zero-loss fee
    if src_curr == payout_currency:
        fee_dec = calculate_bank_transfer_fee(amount, src_curr)
        total_debit = amount + fee_dec
        destination_amount = f"{amount:.2f}"
        estimated_fee = f"{fee_dec:.2f}"
    else:
        fx_quote = FXEngine.generate_quote(src_curr, payout_currency, str(amount))
        destination_amount = fx_quote["destination_amount"]
        estimated_fee = fx_quote["fee"]
        total_debit = amount

    # Validate sender's wallet balance upfront WITHOUT mutating balance before payout succeeds
    wallets = WalletEngine.get_user_wallets(user_id)
    source_wallet = next((w for w in wallets if w["currency"] == src_curr), None)
    has_payout_account = bool(payload.account_details and str(payload.account_details.get("account_number") or "").strip())

    if has_payout_account:
        if not source_wallet:
            raise HTTPException(status_code=400, detail=f"You do not have an active {src_curr} wallet.")
        current_bal = Decimal(source_wallet["available_balance"])
        if current_bal < total_debit:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient {src_curr} wallet balance. Transfer + fee requires {src_curr} {total_debit:.2f} (available: {src_curr} {current_bal:.2f}).",
            )

    transfer_id = f"trf_{uuid.uuid4().hex[:12]}"
    from app.providers.payment import PaymentGatewayRouter
    payout_route = PaymentGatewayRouter.get_route(payout_currency)
    payout_gateway = PaymentGatewayRouter.select_gateway(payout_currency, payload.gateway)

    transfer_state = TransferState.PROCESSING
    disbursal_info = None
    debited = False
    norm_acc = ""
    norm_bank = ""
    institution_name = ""

    # Execute bank/mobile-money disbursement FIRST; debit wallet ONLY after provider accepts payout
    if has_payout_account and payload.account_details:
        from app.providers.banking import BankingEngine, normalize_ng_bank_and_account
        raw_acc = str(payload.account_details.get("account_number") or "").strip()
        raw_bank = str(payload.account_details.get("bank_code") or payload.account_details.get("institution") or "044").strip()
        institution_name = str(payload.account_details.get("institution") or raw_bank)
        norm_bank, norm_acc = normalize_ng_bank_and_account(raw_bank, raw_acc, payout_currency)
        if not norm_bank:
            norm_bank = raw_bank

        try:
            disbursal_info = await BankingEngine.disburse_payout(
                transfer_id=transfer_id,
                account_bank=norm_bank,
                account_number=norm_acc,
                amount=destination_amount,
                currency=payout_currency,
                recipient_name=payload.recipient_name,
                narration=payload.narration,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Bank payout service error ({exc}). Your wallet has not been debited.",
            )

        if not disbursal_info or disbursal_info.get("status") != "SUCCESS":
            err_msg = (disbursal_info or {}).get("message") or "Bank payout failed. Your wallet has not been debited."
            raise HTTPException(status_code=400, detail=err_msg)

        # Provider accepted the payout -> now atomically debit the sender's wallet
        latest_bal = Decimal(source_wallet["available_balance"])
        source_wallet["available_balance"] = f"{(latest_bal - total_debit):.2f}"
        debited = True

        disb_status = str(disbursal_info.get("disbursal_status") or "COMPLETED").upper()
        transfer_state = (
            TransferState.COMPLETED
            if disb_status in ("COMPLETED", "SUCCESS", "SUCCESSFUL")
            else TransferState.PAYOUT_PROCESSING
        )

    response_data = {
        "transfer_id": transfer_id,
        "user_id": user_id,
        "idempotency_key": idempotency_key,
        "source_currency": src_curr,
        "source_amount": f"{amount:.2f}",
        "total_debited": f"{total_debit:.2f}" if debited else "0.00",
        "debited": debited,
        "destination_currency": payout_currency,
        "destination_amount": destination_amount,
        "recipient_name": payload.recipient_name,
        "recipient_account": norm_acc or None,
        "bank_code": norm_bank or None,
        "bank_name": institution_name or None,
        "source_country": payload.source_country.upper(),
        "destination_country": payload.destination_country.upper(),
        "recipient_currency_mode": payload.recipient_currency_mode,
        "payout_method": payload.payout_method or "LOCAL_BANK",
        "payout_gateway": disbursal_info.get("gateway", payout_gateway) if disbursal_info else payout_gateway,
        "payout_gateway_reason": payout_route["reason"],
        "state": transfer_state,
        "estimated_fee": estimated_fee,
        "wallet_balance_after": source_wallet["available_balance"] if source_wallet else None,
        "disbursal": disbursal_info,
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    IDEMPOTENCY_CACHE[idempotency_key] = response_data
    TRANSFERS_LIST.insert(0, response_data)
    persist_transfers_db()
    if debited:
        persist_wallets_db()
    event_publisher.publish_event("TransferCreated", response_data)

    # Auto-save recipient to Saved Recipients (Beneficiaries)
    if norm_acc:
        try:
            from app.beneficiaries.store import BeneficiaryStore
            rail_type = "MOMO" if (payload.payout_method or "").upper() in ("MOMO", "MOBILE_MONEY") else "BANK"
            BeneficiaryStore.upsert_from_transfer(
                user_id=user_id,
                name=payload.recipient_name,
                country_iso=payload.destination_country,
                currency=payout_currency,
                account_details={
                    "account_number": norm_acc,
                    "bank_code": norm_bank,
                    "institution": institution_name or norm_bank or "Bank",
                    "type": rail_type,
                },
            )
        except Exception:
            pass

    # Dispatch notification alert
    NotificationService.dispatch(
        user_id=user_id,
        title="Transfer Dispatched",
        message=f"Transfer of {src_curr} {payload.source_amount} to {payload.recipient_name} is {transfer_state}.",
        notification_type="DEBIT_ALERT",
        data={"transfer_id": transfer_id, "amount": str(amount), "currency": src_curr}
    )

    return response_data

@router.post("/{transfer_id}/confirm")
def confirm_transfer(transfer_id: str):
    """Confirm and settle an in-flight transfer."""
    for tx in TRANSFERS_LIST:
        if tx["transfer_id"] == transfer_id:
            tx["state"] = TransferState.COMPLETED
            event_publisher.publish_event("TransferConfirmed", {"transfer_id": transfer_id, "state": "COMPLETED"})

            # Dispatch success notification alert
            NotificationService.dispatch(
                user_id="usr_demo",
                title="Transfer Disbursed Successfully",
                message=f"Transfer {transfer_id} to {tx.get('recipient_name', 'recipient')} has completed.",
                notification_type="TRANSFER_SUCCESS",
                data={"transfer_id": transfer_id, "receipt_url": f"/api/v1/transfers/{transfer_id}/receipt"}
            )

            return {"status": "SUCCESS", "transfer": tx}
    raise HTTPException(status_code=404, detail="Transfer not found")

@router.post("/{transfer_id}/recipient-currency")
def select_recipient_currency(transfer_id: str, payload: SelectRecipientCurrencyRequest):
    """Allow recipient to choose their preferred payout currency (local vs original sender currency)."""
    for tx in TRANSFERS_LIST:
        if tx["transfer_id"] == transfer_id:
            tx["selected_recipient_currency"] = payload.selected_currency.upper()
            tx["payout_method"] = payload.payout_method
            tx["state"] = TransferState.RECIPIENT_CURRENCY_SELECTED
            event_publisher.publish_event("RecipientCurrencySelected", {
                "transfer_id": transfer_id,
                "currency": payload.selected_currency
            })
            return {
                "status": "SUCCESS",
                "transfer_id": transfer_id,
                "selected_currency": payload.selected_currency.upper(),
                "state": TransferState.RECIPIENT_CURRENCY_SELECTED
            }
    raise HTTPException(status_code=404, detail="Transfer not found")

@router.post("/{transfer_id}/disburse")
async def disburse_transfer(transfer_id: str, payload: DisbursePayoutRequest):
    """Trigger automated real-time disbursal/payout via Flutterwave to recipient bank."""
    from app.providers.banking import BankingEngine
    for tx in TRANSFERS_LIST:
        if tx["transfer_id"] == transfer_id:
            disbursal = await BankingEngine.disburse_payout(
                transfer_id=transfer_id,
                account_bank=payload.account_bank,
                account_number=payload.account_number,
                amount=payload.amount,
                currency=payload.currency,
                recipient_name=payload.recipient_name,
                narration=payload.narration
            )
            tx["disbursal_status"] = disbursal.get("disbursal_status", "PROCESSING")
            tx["payout_reference"] = disbursal.get("reference")
            tx["provider_transfer_id"] = disbursal.get("provider_transfer_id")
            if disbursal.get("status") == "SUCCESS":
                tx["state"] = TransferState.COMPLETED

            NotificationService.dispatch(
                user_id="usr_demo",
                title="Bank Disbursal Initiated",
                message=f"Disbursal of {payload.currency.upper()} {payload.amount} to {payload.recipient_name} ({payload.account_number}) is underway.",
                notification_type="TRANSFER_SUCCESS",
                data={"transfer_id": transfer_id, "reference": disbursal.get("reference")}
            )
            return {"status": "SUCCESS", "transfer": tx, "disbursal": disbursal}
    raise HTTPException(status_code=404, detail="Transfer not found")


@router.post("/reconcile")
async def reconcile_my_transfers(current_user: dict = Depends(get_current_user)):
    """
    Verify all bank transfers for the authenticated user against Paystack / Flutterwave / Polaris
    and automatically refund any transfer whose payout was stuck (e.g. OTP hold), failed, reversed,
    or never sent to the recipient bank.
    """
    from app.providers.banking import BankingEngine

    user_id = current_user.get("user_id")
    refunded_items: List[Dict[str, Any]] = []
    completed_items: List[str] = []
    pending_items: List[str] = []

    for tx in TRANSFERS_LIST:
        if tx.get("user_id") != user_id or tx.get("refunded") is True:
            continue
        ver = await BankingEngine.verify_payout_status(tx)
        outcome = ver.get("outcome")
        if outcome == "FAILED_OR_UNSENT":
            wallet = refund_failed_transfer(tx, ver.get("reason") or "Bank payout did not complete")
            if wallet:
                refunded_items.append({
                    "transfer_id": tx.get("transfer_id"),
                    "refund_amount": tx.get("refund_amount"),
                    "currency": tx.get("source_currency"),
                    "reason": tx.get("refund_reason"),
                })
        elif outcome == "COMPLETED":
            if tx.get("state") != TransferState.COMPLETED:
                tx["state"] = TransferState.COMPLETED
                if isinstance(tx.get("disbursal"), dict):
                    tx["disbursal"]["disbursal_status"] = "COMPLETED"
                persist_transfers_db()
            completed_items.append(str(tx.get("transfer_id")))
        else:
            pending_items.append(str(tx.get("transfer_id")))

    return {
        "status": "SUCCESS",
        "refunded_count": len(refunded_items),
        "refunded": refunded_items,
        "completed_count": len(completed_items),
        "pending_count": len(pending_items),
        "wallets": WalletEngine.get_user_wallets(user_id),
    }


@router.post("/{transfer_id}/reconcile")
async def reconcile_single_transfer(transfer_id: str, current_user: dict = Depends(get_current_user)):
    """
    Verify a specific transfer live with the upstream payout gateway and refund the user's wallet
    immediately if the payout failed, reversed, timed out in OTP hold, or never left the gateway.
    """
    from app.providers.banking import BankingEngine

    user_id = current_user.get("user_id")
    roles = current_user.get("roles") or []
    is_admin = "ADMIN" in roles or "SUPER_ADMIN" in roles

    for tx in TRANSFERS_LIST:
        if tx.get("transfer_id") == transfer_id:
            if tx.get("user_id") != user_id and not is_admin:
                raise HTTPException(status_code=403, detail="Not authorized to reconcile this transfer.")

            if tx.get("refunded") is True or tx.get("state") == TransferState.REFUNDED:
                return {
                    "status": "REFUNDED",
                    "refunded": True,
                    "message": "This transfer has already been refunded to your wallet.",
                    "transfer": tx,
                    "wallets": WalletEngine.get_user_wallets(str(tx.get("user_id"))),
                }

            ver = await BankingEngine.verify_payout_status(tx)
            outcome = ver.get("outcome")
            if outcome == "FAILED_OR_UNSENT":
                wallet = refund_failed_transfer(tx, ver.get("reason") or "Bank payout did not complete")
                return {
                    "status": "REFUNDED",
                    "refunded": bool(wallet),
                    "message": f"Transfer was not delivered ({ver.get('gateway_status')}). Full amount + fee refunded to wallet.",
                    "transfer": tx,
                    "verification": ver,
                    "wallets": WalletEngine.get_user_wallets(str(tx.get("user_id"))),
                }
            if outcome == "COMPLETED":
                tx["state"] = TransferState.COMPLETED
                if isinstance(tx.get("disbursal"), dict):
                    tx["disbursal"]["disbursal_status"] = "COMPLETED"
                persist_transfers_db()
                return {
                    "status": "COMPLETED",
                    "refunded": False,
                    "message": "Gateway confirmed payout was delivered to recipient bank.",
                    "transfer": tx,
                    "verification": ver,
                }
            return {
                "status": "PENDING",
                "refunded": False,
                "message": "Transfer is currently queued with the banking network.",
                "transfer": tx,
                "verification": ver,
            }

    raise HTTPException(status_code=404, detail="Transfer not found")
