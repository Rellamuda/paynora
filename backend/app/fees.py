"""
Centralized SendMoni Fee Schedule (Standard Nigerian Fintech Pricing — Zero-Loss Guaranteed).

Every fee tier is calibrated above Paystack & Flutterwave's published processing costs
(including 7.5% VAT and CBN EMTL stamp duty) so AVENTIQ TECHNOLOGIES LIMITED never
loses money on any deposit, withdrawal, bill payment, or FX conversion.
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any

TWO_DP = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(TWO_DP, rounding=ROUND_HALF_UP)


# 1. Outgoing Bank Transfer Fees (Sender pays amount + fee; recipient gets full amount)
def calculate_bank_transfer_fee(amount: Decimal, currency: str) -> Decimal:
    curr = (currency or "NGN").upper()
    if curr == "NGN":
        # Paystack/Flutterwave NIP cost (incl. VAT): <=5k: N10.75 | 5k-50k: N26.88 | >50k: N53.75
        if amount <= Decimal("5000"):
            return Decimal("25.00")
        if amount <= Decimal("50000"):
            return Decimal("35.00")
        return Decimal("65.00")
    # Other local/regional bank rails (GHS, KES, ZAR, USD, GBP, EUR)
    pct_fee = _q(amount * Decimal("0.005"))
    return max(Decimal("1.00"), min(pct_fee, Decimal("50.00")))


# 2. Bills & Utilities Fees (Nigeria & International Airtime)
ELECTRICITY_CONVENIENCE_FEE_NGN = Decimal("100.00")  # Covers DisCo convenience fee
TV_CONVENIENCE_FEE_NGN = Decimal("100.00")           # Cable TV (DStv/GOtv/StarTimes/Showmax) fee + 1.5% VTpass commission
EDUCATION_CONVENIENCE_FEE_NGN = Decimal("100.00")    # Exam PIN (WAEC/JAMB) fee + VTpass commission
INTL_AIRTIME_MARKUP_RATE = Decimal("0.015")          # 1.5% FX margin on top of VTpass 3%-5% wholesale commission
AIRTIME_FEE_NGN = Decimal("0.00")  # Earned via 1%-3% telco merchant commission
DATA_FEE_NGN = Decimal("0.00")     # Earned via 1%-3% telco merchant commission


# 3. Inbound Deposit Fees (Virtual Account NUBAN & Card/Bank Checkout)
def calculate_nuban_deposit_fee(gross_amount: Decimal, currency: str = "NGN", provider_fee: Decimal = Decimal("0")) -> Decimal:
    """
    Standard NUBAN inbound fee: 1.5% capped at N350 + N50 CBN EMTL on transfers >= N10,000.
    Uses max(standard_fee, provider_fee) so credited amount NEVER exceeds net gateway settlement.
    """
    curr = (currency or "NGN").upper()
    if curr != "NGN":
        std = _q(gross_amount * Decimal("0.015"))
        return max(std, _q(provider_fee))
    pct = min(_q(gross_amount * Decimal("0.015")), Decimal("350.00"))
    emtl = Decimal("50.00") if gross_amount >= Decimal("10000") else Decimal("0.00")
    std_total = _q(pct + emtl)
    return max(std_total, _q(provider_fee))


def calculate_checkout_gross_charge(desired_credit: Decimal, currency: str) -> Dict[str, Decimal]:
    """
    Calculates gross checkout charge so after Paystack (1.5% + N100 cap N2000) or
    Flutterwave (1.4% local / 3.8% international) deducts its fee, at least `desired_credit`
    is settled to the merchant account.
    """
    curr = (currency or "NGN").upper()
    if curr == "NGN":
        # Gross-up for 1.6% + N100 (for >= N2,500), fee capped at N2,050
        flat = Decimal("100.00") if desired_credit >= Decimal("2400") else Decimal("0.00")
        uncapped_gross = _q((desired_credit + flat) / (Decimal("1") - Decimal("0.016")))
        fee = uncapped_gross - desired_credit
        if fee > Decimal("2050.00"):
            fee = Decimal("2050.00")
        gross = _q(desired_credit + fee)
        return {"desired_credit": _q(desired_credit), "fee": _q(fee), "gross_charge": gross}

    if curr in ("GHS", "KES", "ZAR"):
        # Local African card/MoMo rails (~1.9% - 2.9% cost -> 3.0% gross-up)
        gross = _q(desired_credit / (Decimal("1") - Decimal("0.030")))
        fee = _q(gross - desired_credit)
        return {"desired_credit": _q(desired_credit), "fee": fee, "gross_charge": gross}

    # International card acquiring (USD, GBP, EUR, CAD, etc.: Flutterwave 3.8% -> 3.95% gross-up)
    gross = _q(desired_credit / (Decimal("1") - Decimal("0.0395")))
    fee = _q(gross - desired_credit)
    return {"desired_credit": _q(desired_credit), "fee": fee, "gross_charge": gross}


def calculate_net_checkout_credit(
    gross_paid: Decimal,
    currency: str,
    provider_fee: Decimal = Decimal("0"),
    expected_credit: Decimal | None = None,
) -> Decimal:
    """
    Determines exact wallet credit from a completed checkout payment, strictly capped at
    `gross_paid - actual_or_standard_gateway_fee` so SendMoni never credits unsettled funds.
    """
    curr = (currency or "NGN").upper()
    if provider_fee > Decimal("0"):
        min_fee = _q(provider_fee)
    elif curr == "NGN":
        flat = Decimal("100.00") if gross_paid >= Decimal("2500") else Decimal("0.00")
        min_fee = min(_q(gross_paid * Decimal("0.015") + flat), Decimal("2000.00"))
    elif curr in ("GHS", "KES", "ZAR"):
        min_fee = _q(gross_paid * Decimal("0.029"))
    else:
        min_fee = _q(gross_paid * Decimal("0.038"))

    max_safe_credit = max(Decimal("0.00"), _q(gross_paid - min_fee))
    if expected_credit is not None and expected_credit > Decimal("0"):
        return min(_q(expected_credit), max_safe_credit)
    return max_safe_credit


# 4. FX & P2P Spreads
FX_CONVERSION_SPREAD = Decimal("0.010")   # 1.0% FX spread on wallet swaps & cross-border payouts
P2P_FX_SPREAD = Decimal("0.005")          # 0.5% FX spread on cross-currency SendMoni P2P


def public_fee_schedule() -> Dict[str, Any]:
    return {
        "ngn_bank_transfer": {
            "up_to_5000": "25.00 NGN",
            "5001_to_50000": "35.00 NGN",
            "above_50000": "65.00 NGN",
        },
        "electricity_convenience_fee": "100.00 NGN",
        "airtime_and_data_fee": "0.00 NGN (commission-funded)",
        "nuban_deposit_fee": "1.5% (capped at 350 NGN) + 50 NGN CBN EMTL on >= 10,000 NGN",
        "card_checkout_fee": {
            "NGN": "1.6% + 100 NGN over 2,500 NGN (capped at 2,050 NGN)",
            "african_currencies": "3.0%",
            "international_fx_cards": "3.95%",
        },
        "fx_conversion_spread": "1.0%",
        "p2p_same_currency": "0.00 (Free)",
        "p2p_cross_currency_spread": "0.5%",
    }
