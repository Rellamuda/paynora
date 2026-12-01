from decimal import Decimal
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
import uuid
from app.fees import FX_CONVERSION_SPREAD

FX_QUOTES: Dict[str, Dict[str, Any]] = {}

# Reference mid-market rates relative to major corridors
MOCK_RATES = {
    ("NGN", "GBP"): Decimal("0.00052"),
    ("GBP", "NGN"): Decimal("1923.07"),
    ("USD", "NGN"): Decimal("1538.46"),
    ("NGN", "USD"): Decimal("0.00065"),
    ("EUR", "NGN"): Decimal("1666.67"),
    ("NGN", "EUR"): Decimal("0.00060"),
    ("CAD", "NGN"): Decimal("1120.50"),
    ("NGN", "CAD"): Decimal("0.00089"),
    ("AED", "NGN"): Decimal("418.90"),
    ("NGN", "AED"): Decimal("0.00238"),
    ("GHS", "NGN"): Decimal("98.50"),
    ("NGN", "GHS"): Decimal("0.01015"),
    ("ZAR", "NGN"): Decimal("85.20"),
    ("NGN", "ZAR"): Decimal("0.01173"),
    ("KES", "NGN"): Decimal("11.90"),
    ("NGN", "KES"): Decimal("0.08403"),
    ("GBP", "USD"): Decimal("1.28"),
    ("USD", "GBP"): Decimal("0.78125"),
    ("EUR", "USD"): Decimal("1.08"),
    ("USD", "EUR"): Decimal("0.9259"),
}

class FXEngine:
    @staticmethod
    def generate_quote(
        source_currency: str,
        destination_currency: str,
        source_amount: str
    ) -> Dict[str, Any]:
        src = source_currency.upper()
        dst = destination_currency.upper()
        amount = Decimal(source_amount)

        if src == dst:
            rate = Decimal("1.0000")
            fee = Decimal("0.00")
        else:
            rate_key = (src, dst)
            if rate_key in MOCK_RATES:
                rate = MOCK_RATES[rate_key]
            elif (src, "USD") in MOCK_RATES and ("USD", dst) in MOCK_RATES:
                rate = (MOCK_RATES[(src, "USD")] * MOCK_RATES[("USD", dst)]).quantize(Decimal("0.000001"))
            elif (src, "NGN") in MOCK_RATES and ("NGN", dst) in MOCK_RATES:
                rate = (MOCK_RATES[(src, "NGN")] * MOCK_RATES[("NGN", dst)]).quantize(Decimal("0.000001"))
            else:
                rate = Decimal("1.0000")
            # Standard 1.0% FX spread fee
            fee = (amount * FX_CONVERSION_SPREAD).quantize(Decimal("0.01"))

        net_amount = amount - fee
        destination_amount = (net_amount * rate).quantize(Decimal("0.01"))

        quote_id = f"fxq_{uuid.uuid4().hex[:12]}"
        expires_at = (datetime.utcnow() + timedelta(minutes=10)).isoformat() + "Z"

        quote = {
            "quote_id": quote_id,
            "source_currency": src,
            "destination_currency": dst,
            "source_amount": str(amount),
            "fee": str(fee),
            "exchange_rate": str(rate),
            "destination_amount": str(destination_amount),
            "expires_at": expires_at,
            "is_locked": True
        }
        FX_QUOTES[quote_id] = quote
        return quote

    @staticmethod
    def get_quote(quote_id: str) -> Optional[Dict[str, Any]]:
        return FX_QUOTES.get(quote_id)
