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
def list_transfers(current_user: dict = Depends(get_current_user)):
    """
    Unified chronological transaction history for the authenticated user:
    combines Bank/Cross-Border Transfers, Bills & Utilities (Airtime, Data, Electricity),
    and App-to-App (P2P) transfers.
    """
    user_id = current_user.get("user_id")
    unified: List[Dict[str, Any]] = []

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
                    "rail": f"SendMoni Bills · {op_name}",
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
                    "recipient_name": p.get("sender_name", "SendMoni User") if is_credit else p.get("recipient_name", "SendMoni User"),
                    "state": p.get("state", "COMPLETED"),
                    "estimated_fee": str(p.get("fee", "0.00")),
                    "rail": "SendMoni Instant P2P",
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

    # Check & debit sender's wallet when executing a real payout (account_details provided)
    # or whenever the wallet holds sufficient balance
    wallets = WalletEngine.get_user_wallets(user_id)
    source_wallet = next((w for w in wallets if w["currency"] == src_curr), None)
    debited = False
    if payload.account_details:
        if not source_wallet:
            raise HTTPException(status_code=400, detail=f"You do not have an active {src_curr} wallet.")
        current_bal = Decimal(source_wallet["available_balance"])
        if current_bal < total_debit:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient {src_curr} wallet balance. Transfer + fee requires {src_curr} {total_debit:.2f} (available: {src_curr} {current_bal:.2f}).",
            )
        source_wallet["available_balance"] = f"{(current_bal - total_debit):.2f}"
        debited = True
    elif source_wallet and Decimal(source_wallet["available_balance"]) >= total_debit:
        source_wallet["available_balance"] = f"{(Decimal(source_wallet['available_balance']) - total_debit):.2f}"
        debited = True

    transfer_id = f"trf_{uuid.uuid4().hex[:12]}"
    from app.providers.payment import PaymentGatewayRouter
    payout_route = PaymentGatewayRouter.get_route(payout_currency)
    payout_gateway = PaymentGatewayRouter.select_gateway(payout_currency, payload.gateway)

    transfer_state = TransferState.PROCESSING
    disbursal_info = None

    # If recipient bank/mobile-money account details are provided, disburse immediately
    if payload.account_details and payload.account_details.get("account_number"):
        from app.providers.banking import BankingEngine
        acc_num = str(payload.account_details.get("account_number"))
        bank_code = str(payload.account_details.get("bank_code") or payload.account_details.get("institution") or "044")
        disbursal_info = await BankingEngine.disburse_payout(
            transfer_id=transfer_id,
            account_bank=bank_code,
            account_number=acc_num,
            amount=destination_amount,
            currency=payout_currency,
            recipient_name=payload.recipient_name,
            narration=payload.narration
        )
        if disbursal_info.get("status") == "ERROR":
            # Roll back full wallet debit (amount + fee) on gateway failure
            if debited and source_wallet:
                source_wallet["available_balance"] = f"{(Decimal(source_wallet['available_balance']) + total_debit):.2f}"
            raise HTTPException(status_code=400, detail=disbursal_info.get("message", "Bank payout failed."))
        transfer_state = TransferState.COMPLETED

    response_data = {
        "transfer_id": transfer_id,
        "user_id": user_id,
        "idempotency_key": idempotency_key,
        "source_currency": src_curr,
        "source_amount": f"{amount:.2f}",
        "total_debited": f"{total_debit:.2f}",
        "destination_currency": payout_currency,
        "destination_amount": destination_amount,
        "recipient_name": payload.recipient_name,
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
    try:
        from app.beneficiaries.store import BeneficiaryStore
        rail_type = "MOMO" if (payload.payout_method or "").upper() in ("MOMO", "MOBILE_MONEY") else "BANK"
        BeneficiaryStore.upsert_from_transfer(
            user_id=user_id,
            name=payload.recipient_name,
            country_iso=payload.destination_country,
            currency=payout_currency,
            account_details={
                "account_number": payload.account_number or "",
                "bank_code": payload.bank_code or "",
                "institution": payload.bank_name or payload.bank_code or "Bank",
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
