from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import List
from app.api.v1.auth import get_current_user
from app.wallets.models import WalletEngine

router = APIRouter(prefix="/wallets", tags=["Double Currency Wallets"])

class ActivateWalletPayload(BaseModel):
    currency: str

class FundWalletPayload(BaseModel):
    currency: str
    amount: str

class ConvertWalletPayload(BaseModel):
    from_currency: str
    to_currency: str
    from_amount: str
    to_amount: str

@router.get("")
def list_wallets(current_user: dict = Depends(get_current_user)):
    """Retrieve double-currency digital wallets (Local Currency + USD) for authenticated customer."""
    user_id = current_user["user_id"]
    wallets = WalletEngine.get_user_wallets(user_id)
    return {
        "user_id": user_id,
        "count": len(wallets),
        "wallets": wallets
    }

@router.post("", status_code=status.HTTP_201_CREATED)
def activate_wallet(
    payload: ActivateWalletPayload,
    current_user: dict = Depends(get_current_user)
):
    """Activate a new wallet for a supported currency."""
    user_id = current_user["user_id"]
    wallet = WalletEngine.activate_currency_wallet(user_id, payload.currency)
    return wallet

class InitializeDepositPayload(BaseModel):
    currency: str
    amount: str
    gateway: str | None = None
    callback_url: str | None = None

class VerifyDepositPayload(BaseModel):
    reference: str
    gateway: str
    currency: str

class ProvisionVirtualAccountPayload(BaseModel):
    provider: str = "POLARIS"  # POLARIS | PAYSTACK | FLUTTERWAVE
    preferred_bank: str = "polaris-vulte"  # polaris-vulte | titan-paystack | wema-bank
    bvn: str | None = None

@router.get("/virtual-account")
async def get_my_virtual_account(current_user: dict = Depends(get_current_user)):
    """Return the user's assigned real Nigerian bank account number (NUBAN), auto-provisioning via Polaris Bank (T+0) with Paystack failover."""
    from app.providers.virtual_accounts import get_user_virtual_account, provision_virtual_account
    from app.auth.store import persist_users_db

    va = get_user_virtual_account(current_user["user_id"])
    if not va and (current_user.get("country_iso") or "NG").upper() == "NG":
        try:
            res = await provision_virtual_account(
                user=current_user,
                preferred_provider="POLARIS",
                preferred_bank="polaris-vulte",
            )
            if res.get("status") == "SUCCESS" and res.get("account_number"):
                current_user["account_number"] = res["account_number"]
                current_user["bank_name"] = res.get("bank_name")
                current_user["virtual_account_assigned"] = True
                current_user["virtual_account_provider"] = res.get("provider")
                persist_users_db()
                va = res
        except Exception:
            pass

    if not va:
        return {"assigned": False, "message": "No Dedicated Virtual Account provisioned yet."}
    return va

@router.post("/virtual-account")
async def create_my_virtual_account(
    payload: ProvisionVirtualAccountPayload,
    current_user: dict = Depends(get_current_user)
):
    """Provision a real 10-digit Nigerian NUBAN via Polaris Bank (Vulte T+0), Paystack (Titan / Wema), or Flutterwave."""
    from app.providers.virtual_accounts import provision_virtual_account
    from app.auth.store import persist_users_db

    res = await provision_virtual_account(
        user=current_user,
        preferred_provider=payload.provider,
        preferred_bank=payload.preferred_bank,
        bvn=payload.bvn,
    )
    if res.get("status") != "SUCCESS":
        raise HTTPException(status_code=400, detail=res.get("message", "Could not create Dedicated Virtual Account."))
    if res.get("account_number"):
        current_user["account_number"] = res["account_number"]
        current_user["bank_name"] = res.get("bank_name")
        current_user["virtual_account_assigned"] = True
        current_user["virtual_account_provider"] = res.get("provider")
        persist_users_db()
    return res

@router.get("/fee-schedule")
def get_fee_schedule():
    """Return MerryPay's transparent zero-loss Nigerian & cross-border fee schedule."""
    from app.fees import public_fee_schedule
    return public_fee_schedule()

@router.get("/gateway-routing")
def gateway_routing_table():
    """Smart gateway routing table: recommended/supported gateway and limits per currency."""
    from app.providers.payment import PaymentGatewayRouter
    return {"routes": PaymentGatewayRouter.routing_table()}

@router.get("/gateway-routing/{currency}")
def gateway_route_for_currency(currency: str):
    """Recommended gateway and limits for a single currency."""
    from app.providers.payment import PaymentGatewayRouter
    return PaymentGatewayRouter.get_route(currency)

@router.post("/deposit/initialize")
async def initialize_deposit(
    payload: InitializeDepositPayload,
    current_user: dict = Depends(get_current_user)
):
    """
    Initiates payment session through Smart Dual Gateway Engine (Paystack / Flutterwave).
    """
    from app.providers.payment import PaymentGatewayRouter
    email = current_user.get("email", "customer@merrypay.com")
    user_id = current_user["user_id"]
    
    result = await PaymentGatewayRouter.initialize_deposit(
        email=email,
        amount=payload.amount,
        currency=payload.currency,
        user_id=user_id,
        gateway=payload.gateway,
        callback_url=payload.callback_url
    )
    return result

@router.post("/deposit/verify")
async def verify_deposit(
    payload: VerifyDepositPayload,
    current_user: dict = Depends(get_current_user)
):
    """
    Verifies gateway transaction status and credits wallet once (idempotent with webhooks).
    """
    from app.providers.payment import PaymentGatewayRouter
    from app.api.v1.webhooks import PROCESSED_WEBHOOKS
    user_id = current_user["user_id"]
    dedup_key = f"{payload.gateway.lower()}_{payload.reference}"

    if dedup_key in PROCESSED_WEBHOOKS:
        wallets = WalletEngine.get_user_wallets(user_id)
        wallet = next((w for w in wallets if w["currency"] == payload.currency.upper()), None)
        return {
            "status": "SUCCESS",
            "message": "Deposit already confirmed and credited to wallet",
            "wallet": wallet,
        }

    verification = await PaymentGatewayRouter.verify_transaction(
        reference=payload.reference,
        gateway=payload.gateway
    )
    if verification.get("verified"):
        PROCESSED_WEBHOOKS[dedup_key] = {"status": "PROCESSED", "credited_user_id": user_id}
        wallet = WalletEngine.fund_wallet(user_id, payload.currency, verification.get("amount", "0"))
        return {
            "status": "SUCCESS",
            "message": "Deposit confirmed and credited to wallet",
            "wallet": wallet,
            "verification": verification
        }
    return {
        "status": "PENDING_OR_FAILED",
        "message": "Payment could not be verified as completed",
        "verification": verification
    }

@router.post("/fund")
def fund_wallet(
    payload: FundWalletPayload,
    current_user: dict = Depends(get_current_user)
):
    """Deposit / Fund wallet with simulated local or international rail."""
    user_id = current_user["user_id"]
    try:
        wallet = WalletEngine.fund_wallet(user_id, payload.currency, payload.amount)
        return {"status": "SUCCESS", "wallet": wallet}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/convert")
def convert_wallet_currency(
    payload: ConvertWalletPayload,
    current_user: dict = Depends(get_current_user)
):
    """Instant multi-currency exchange between user wallets using server-enforced FX quote & 1.0% spread."""
    from app.fx.engine import FXEngine
    user_id = current_user["user_id"]
    try:
        quote = FXEngine.generate_quote(
            payload.from_currency,
            payload.to_currency,
            payload.from_amount,
        )
        result = WalletEngine.convert_wallet_currency(
            user_id,
            payload.from_currency,
            payload.to_currency,
            payload.from_amount,
            quote["destination_amount"],
        )
        return {
            "status": "CONVERTED",
            "fee": quote["fee"],
            "exchange_rate": quote["exchange_rate"],
            "destination_amount": quote["destination_amount"],
            **result,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
