import asyncio
import hashlib
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.config import settings
from app.main import app
from app.providers.banking import BankingEngine
from app.providers.polaris import PolarisVulteClient
from app.providers.virtual_accounts import VIRTUAL_ACCOUNTS_DB
from app.wallets.models import WalletEngine


def test_polaris_signature_computation_and_verification():
    ref = "req_123456"
    secret = "polaris_test_secret"
    expected = hashlib.md5(f"{ref};{secret}".encode("utf-8")).hexdigest()

    assert PolarisVulteClient.compute_signature(ref, secret) == expected

    with patch.object(settings, "POLARIS_SECRET_KEY", secret):
        assert PolarisVulteClient.verify_webhook_signature(ref, expected) is True
        assert PolarisVulteClient.verify_webhook_signature(ref, expected.upper()) is True
        assert PolarisVulteClient.verify_webhook_signature(ref, "bad_signature") is False
        assert PolarisVulteClient.verify_webhook_signature(ref, None) is False


def test_polaris_open_virtual_account_payload_and_response():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "status": "Successful",
        "message": "Account opened successfully",
        "data": {
            "transaction_ref": "sm_polaris_va_usr_1",
            "provider_response": {
                "account_number": "3012345678",
                "account_name": "SendMoni / Ada Obi",
                "bank_name": "Polaris Bank",
                "bank_code": "076",
                "reference": "POL-VA-001",
            },
        },
    }

    mock_http_client = AsyncMock()
    mock_http_client.post.return_value = mock_resp
    mock_ctx = AsyncMock()
    mock_ctx.__aenter__.return_value = mock_http_client

    with (
        patch.object(settings, "POLARIS_API_KEY", "test_api_key"),
        patch.object(settings, "POLARIS_SECRET_KEY", "test_secret_key"),
        patch.object(settings, "POLARIS_MOCK_MODE", "Live"),
        patch("app.providers.polaris.httpx.AsyncClient", return_value=mock_ctx),
    ):
        res = asyncio.run(
            PolarisVulteClient.open_virtual_account(
                user={
                    "user_id": "usr_polaris_va_test",
                    "first_name": "Ada",
                    "last_name": "Obi",
                    "email": "ada@example.com",
                    "phone": "08012345678",
                },
                bvn="22233344455",
            )
        )

    assert res["status"] == "SUCCESS"
    assert res["provider"] == "POLARIS"
    assert res["account_number"] == "3012345678"
    assert res["bank_name"] == "Polaris Bank"
    assert res["settlement"] == "T+0"

    call_kwargs = mock_http_client.post.call_args.kwargs
    sent_payload = call_kwargs["json"]
    sent_headers = call_kwargs["headers"]
    assert sent_payload["request_type"] == "open_account"
    assert sent_payload["auth"]["auth_provider"] == "PolarisVirtual"
    assert sent_payload["transaction"]["customer"]["mobile_no"] == "2348012345678"
    assert sent_payload["transaction"]["details"]["bvn"] == "22233344455"
    assert sent_headers["Authorization"] == "Bearer test_api_key"
    assert sent_headers["Signature"] == PolarisVulteClient.compute_signature(
        sent_payload["request_ref"], "test_secret_key"
    )


def test_polaris_disburse_and_primary_ngn_routing():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "status": "Successful",
        "message": "Disbursement completed",
        "data": {
            "transaction_ref": "payout_tx_999",
            "provider_response": {"reference": "POL-DISB-999"},
        },
    }

    mock_http_client = AsyncMock()
    mock_http_client.post.return_value = mock_resp
    mock_ctx = AsyncMock()
    mock_ctx.__aenter__.return_value = mock_http_client

    with (
        patch.object(settings, "POLARIS_API_KEY", "test_api_key"),
        patch.object(settings, "POLARIS_SECRET_KEY", "test_secret_key"),
        patch.object(settings, "POLARIS_MOCK_MODE", "Live"),
        patch("app.providers.polaris.httpx.AsyncClient", return_value=mock_ctx),
    ):
        res = asyncio.run(
            BankingEngine.disburse_payout(
                transfer_id="tx_999",
                account_bank="058",
                account_number="0123456789",
                amount="15000.00",
                currency="NGN",
                recipient_name="Chidi Amadi",
                narration="Test T+0 payout",
            )
        )

    assert res["status"] == "SUCCESS"
    assert res["gateway"] == "POLARIS"
    assert res["disbursal_status"] == "COMPLETED"
    assert res["provider_transfer_id"] == "POL-DISB-999"

    sent_payload = mock_http_client.post.call_args.kwargs["json"]
    assert sent_payload["request_type"] == "disburse"
    assert sent_payload["auth"]["auth_provider"] == "Polaris"
    assert sent_payload["transaction"]["amount"] == 1500000
    assert sent_payload["transaction"]["details"]["destination_account"] == "0123456789"
    assert sent_payload["transaction"]["details"]["destination_bank_code"] == "058"


def test_polaris_webhook_signature_and_idempotent_wallet_credit():
    user_id = "usr_polaris_wh_test"
    nuban = "3098765432"
    WalletEngine.activate_currency_wallet(user_id, "NGN")
    before_wallets = WalletEngine.get_user_wallets(user_id)
    before_bal = Decimal(next(w["available_balance"] for w in before_wallets if w["currency"] == "NGN"))

    VIRTUAL_ACCOUNTS_DB[user_id] = {
        "user_id": user_id,
        "provider": "POLARIS",
        "bank_name": "Polaris Bank",
        "account_number": nuban,
        "currency": "NGN",
    }

    secret = "polaris_wh_secret"
    req_ref = "pol_wh_ref_001"
    valid_sig = PolarisVulteClient.compute_signature(req_ref, secret)
    body = {
        "request_ref": req_ref,
        "request_type": "transaction_notification",
        "status": "Successful",
        "details": {
            "transaction_ref": "pol_tx_credit_001",
            "transaction_type": "credit",
            "account_number": nuban,
            "amount": 500000,  # 5,000.00 NGN in kobo
            "currency": "NGN",
            "status": "Successful",
        },
    }

    async def _exercise_webhook():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            # 1. Bad signature must be rejected
            bad_resp = await ac.post("/api/v1/webhooks/polaris", json=body, headers={"Signature": "wrong"})
            assert bad_resp.status_code == 400

            # 2. Valid signature credits wallet once
            ok_resp = await ac.post("/api/v1/webhooks/polaris", json=body, headers={"Signature": valid_sig})
            assert ok_resp.status_code == 200
            assert ok_resp.json()["credited_user_id"] == user_id

            after_wallets = WalletEngine.get_user_wallets(user_id)
            after_bal = Decimal(next(w["available_balance"] for w in after_wallets if w["currency"] == "NGN"))
            assert after_bal > before_bal

            # 3. Duplicate webhook is acknowledged without double-crediting
            dup_resp = await ac.post("/api/v1/webhooks/polaris", json=body, headers={"Signature": valid_sig})
            assert dup_resp.status_code == 200
            assert dup_resp.json()["status"] == "ALREADY_PROCESSED"

            after_dup_wallets = WalletEngine.get_user_wallets(user_id)
            after_dup_bal = Decimal(next(w["available_balance"] for w in after_dup_wallets if w["currency"] == "NGN"))
            assert after_dup_bal == after_bal

    with patch.object(settings, "POLARIS_SECRET_KEY", secret):
        asyncio.run(_exercise_webhook())
