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
        patch.object(settings, "POLARIS_ENABLED", True),
        patch.object(settings, "POLARIS_API_KEY", "test_api_key"),
        patch.object(settings, "POLARIS_SECRET_KEY", "test_secret_key"),
        patch.object(settings, "POLARIS_MOCK_MODE", "Live"),
        patch("app.providers.polaris.httpx.AsyncClient", return_value=mock_ctx),
    ):
        res = asyncio.run(
            BankingEngine.disburse_payout(
                transfer_id="tx_999",
                account_bank="999992",  # Paystack OPay code -> must map to NIBSS 100004 for Polaris
                account_number="08031234567",  # 11-digit phone -> must normalize to 10-digit OPay NUBAN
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
    assert sent_payload["transaction"]["details"]["destination_account"] == "8031234567"
    assert sent_payload["transaction"]["details"]["destination_bank_code"] == "100004"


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


def test_paystack_otp_hold_does_not_debit_wallet_and_stuck_transfer_auto_refunds():
    """
    1. When Paystack POST /transfer returns data.status == 'otp' (Transfer OTP enabled),
       create_transfer must reject the payout and NEVER deduct the sender's wallet.
    2. When an existing transfer was previously recorded in OTP/failed state, calling
       GET /api/v1/transfers or POST /api/v1/transfers/{id}/reconcile auto-refunds amount + fee.
    3. When Paystack sends a signed transfer.reversed webhook, the wallet is refunded once.
    """
    import hmac as hmac_mod
    import json as json_mod
    from app.api.v1.transfers import TRANSFERS_LIST

    rec_resp = MagicMock()
    rec_resp.status_code = 201
    rec_resp.json.return_value = {"status": True, "data": {"recipient_code": "RCP_opay_test"}}

    otp_tx_resp = MagicMock()
    otp_tx_resp.status_code = 200
    otp_tx_resp.json.return_value = {
        "status": True,
        "message": "Transfer requires OTP to continue",
        "data": {"status": "otp", "transfer_code": "TRF_otp_stuck_1"},
    }

    verify_otp_resp = MagicMock()
    verify_otp_resp.status_code = 200
    verify_otp_resp.json.return_value = {
        "status": True,
        "data": {"status": "otp", "transfer_code": "TRF_legacy_otp"},
    }

    mock_http_client = AsyncMock()
    mock_http_client.post.side_effect = [rec_resp, otp_tx_resp]
    mock_http_client.get.return_value = verify_otp_resp
    mock_ctx = AsyncMock()
    mock_ctx.__aenter__.return_value = mock_http_client

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            await ac.post("/api/v1/auth/register", json={
                "first_name": "Eric",
                "last_name": "Opay",
                "email": "eric.opay.test@example.com",
                "phone": "+2348039998877",
                "country_iso": "NG",
                "password": "SecurePassword2026!",
            })
            login_res = await ac.post("/api/v1/auth/login", json={
                "email": "eric.opay.test@example.com",
                "password": "SecurePassword2026!",
            })
            token = login_res.json()["access_token"]
            user_id = login_res.json()["user"]["user_id"]
            headers = {"Authorization": f"Bearer {token}"}

            await ac.post("/api/v1/wallets/fund", json={"currency": "NGN", "amount": "10000.00"}, headers=headers)

            # A. Paystack returns status='otp' -> HTTP 400 and wallet stays at 10,000.00
            bad_trf = await ac.post(
                "/api/v1/transfers",
                json={
                    "source_currency": "NGN",
                    "destination_currency": "NGN",
                    "source_amount": "5000.00",
                    "recipient_name": "ERIC OPAY",
                    "source_country": "NG",
                    "destination_country": "NG",
                    "payout_method": "LOCAL_BANK",
                    "account_details": {
                        "account_number": "08039998877",
                        "bank_code": "999992",
                        "institution": "OPay Digital Services",
                    },
                },
                headers={**headers, "Idempotency-Key": "idemp_opay_otp_block_1"},
            )
            assert bad_trf.status_code == 400
            assert "OTP" in bad_trf.json()["detail"]

            w_after = await ac.get("/api/v1/wallets", headers=headers)
            ngn_bal = next(w["available_balance"] for w in w_after.json()["wallets"] if w["currency"] == "NGN")
            assert ngn_bal == "10000.00"

            # B. Crash inside disburse_payout -> HTTP 502 and wallet STILL untouched at 10,000.00
            with patch("app.providers.banking.BankingEngine.disburse_payout", side_effect=RuntimeError("boom")):
                crash_trf = await ac.post(
                    "/api/v1/transfers",
                    json={
                        "source_currency": "NGN",
                        "destination_currency": "NGN",
                        "source_amount": "2000.00",
                        "recipient_name": "ERIC OPAY",
                        "source_country": "NG",
                        "destination_country": "NG",
                        "payout_method": "LOCAL_BANK",
                        "account_details": {"account_number": "8039998877", "bank_code": "999992"},
                    },
                    headers={**headers, "Idempotency-Key": "idemp_opay_crash_block_1"},
                )
                assert crash_trf.status_code == 502

            w_after_crash = await ac.get("/api/v1/wallets", headers=headers)
            ngn_bal_crash = next(w["available_balance"] for w in w_after_crash.json()["wallets"] if w["currency"] == "NGN")
            assert ngn_bal_crash == "10000.00"

            # C. Legacy stuck OTP transfer already deducted (e.g. 5000 + 25 fee = 5025) -> auto-refunds on GET /transfers
            wallets = WalletEngine.get_user_wallets(user_id)
            ngn_w = next(w for w in wallets if w["currency"] == "NGN")
            ngn_w["available_balance"] = "4975.00"
            TRANSFERS_LIST.insert(0, {
                "transfer_id": "trf_legacy_stuck_opay",
                "user_id": user_id,
                "source_currency": "NGN",
                "source_amount": "5000.00",
                "estimated_fee": "25.00",
                "total_debited": "5025.00",
                "debited": True,
                "destination_currency": "NGN",
                "destination_amount": "5000.00",
                "recipient_name": "ERIC OPAY",
                "state": "COMPLETED",
                "wallet_balance_after": "4975.00",
                "disbursal": {
                    "status": "SUCCESS",
                    "gateway": "PAYSTACK",
                    "disbursal_status": "OTP",
                    "provider_transfer_id": "TRF_legacy_otp",
                    "reference": "payout_trf_legacy_stuck_opay",
                },
                "created_at": "2026-12-27T13:00:00Z",
            })

            list_res = await ac.get("/api/v1/transfers", headers=headers)
            assert list_res.status_code == 200
            reconciled_tx = next(t for t in list_res.json()["transfers"] if t["transfer_id"] == "trf_legacy_stuck_opay")
            assert reconciled_tx["state"] == "REFUNDED"
            assert reconciled_tx["refund_amount"] == "5025.00"

            w_refunded = await ac.get("/api/v1/wallets", headers=headers)
            assert next(w["available_balance"] for w in w_refunded.json()["wallets"] if w["currency"] == "NGN") == "10000.00"

            # D. Signed Paystack transfer.reversed webhook refunds once (idempotent)
            ngn_w["available_balance"] = "6975.00"
            TRANSFERS_LIST.insert(0, {
                "transfer_id": "trf_nip_reversed_1",
                "user_id": user_id,
                "source_currency": "NGN",
                "source_amount": "3000.00",
                "estimated_fee": "25.00",
                "total_debited": "3025.00",
                "debited": True,
                "destination_currency": "NGN",
                "destination_amount": "3000.00",
                "recipient_name": "ERIC OPAY",
                "state": "PAYOUT_PROCESSING",
                "wallet_balance_after": "6975.00",
                "disbursal": {
                    "status": "SUCCESS",
                    "gateway": "PAYSTACK",
                    "disbursal_status": "PENDING",
                    "provider_transfer_id": "TRF_rev_1",
                    "reference": "payout_trf_nip_reversed_1",
                },
                "created_at": "2026-12-27T14:00:00Z",
            })
            wh_payload = {
                "event": "transfer.reversed",
                "data": {
                    "reference": "payout_trf_nip_reversed_1",
                    "transfer_code": "TRF_rev_1",
                    "reason": "NIBSS NIP destination timeout",
                },
            }
            raw_bytes = json_mod.dumps(wh_payload).encode("utf-8")
            sig = hmac_mod.new(b"sk_live_test_secret", raw_bytes, hashlib.sha512).hexdigest()
            wh_res = await ac.post(
                "/api/v1/webhooks/paystack",
                content=raw_bytes,
                headers={"Content-Type": "application/json", "x-paystack-signature": sig},
            )
            assert wh_res.status_code == 200
            w_after_wh = await ac.get("/api/v1/wallets", headers=headers)
            assert next(w["available_balance"] for w in w_after_wh.json()["wallets"] if w["currency"] == "NGN") == "10000.00"

    with (
        patch.object(settings, "POLARIS_ENABLED", False),
        patch.object(settings, "PAYSTACK_SECRET_KEY", "sk_live_test_secret"),
        patch.object(settings, "FLW_SECRET_KEY", ""),
        patch("app.providers.banking.httpx.AsyncClient", return_value=mock_ctx),
    ):
        asyncio.run(_run())
