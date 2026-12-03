from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

CONTRACT_MULTIPLIER = 100
DEFAULT_RISK_FREE_RATE = 0.0425
DEFAULT_DIVIDEND_YIELD = 0.013
MIN_TIME_TO_EXPIRY_YEARS = 1.0 / (365.0 * 6.5)
INV_SQRT_2PI = 1.0 / math.sqrt(2.0 * math.pi)


EXPIRY_FILTER_MAX_DTE: Dict[str, int] = {
    "0DTE": 0,
    "1D": 1,
    "2D": 2,
    "3D": 3,
    "4D": 4,
    "5D": 5,
    "1W": 7,
}


@dataclass
class OptionsGammaCurvePoint:
    spot: float
    net_gex: float


@dataclass
class OptionsStrikeGexRow:
    strike: float
    call_gex: float
    put_gex_abs: float
    call_gex_signed: float
    put_gex_signed: float
    net_gex: float
    call_oi: int
    put_oi: int
    total_oi: int
    call_volume: int
    put_volume: int
    call_iv_avg: Optional[float]
    put_iv_avg: Optional[float]
    distance_from_spot_pct: float
    is_call_wall: bool
    is_put_wall: bool
    is_closest_to_spot: bool
    is_closest_to_flip: bool


@dataclass
class OptionsGexSummary:
    underlying: str
    expiry_filter: str
    convention: str
    spot_price: float
    net_gex_total: float
    call_gex_total: float
    put_gex_abs_total: float
    gamma_regime: str  # POSITIVE | NEGATIVE | NEUTRAL
    gamma_flip: Optional[float]
    gamma_flip_method: str  # BS_REVALUATION | CUMULATIVE_STRIKE | NONE_IN_RANGE
    call_wall: Optional[float]
    call_wall_gex: float
    put_wall: Optional[float]
    put_wall_gex_abs: float
    dte0_gross_gex: float
    weekly_gross_gex: float
    monthly_gross_gex: float
    dte0_share_pct: float
    weekly_share_pct: float
    monthly_share_pct: float
    valid_contracts_used: int
    omitted_contracts_count: int
    zero_or_missing_oi_count: int
    missing_gamma_and_iv_count: int
    invalid_strike_or_price_count: int
    contracts_with_direct_gamma: int
    contracts_with_bs_gamma: int
    active_expirations_count: int


@dataclass
class OptionsGexAnalysis:
    summary: OptionsGexSummary
    all_strikes: List[OptionsStrikeGexRow]
    visible_strikes: List[OptionsStrikeGexRow]
    gamma_curve: List[OptionsGammaCurvePoint]


def matches_expiry_filter(dte_days: int, bucket: str, expiry_filter: str) -> bool:
    if expiry_filter == "ALL":
        return True
    if expiry_filter == "MONTHLY":
        return dte_days > 7
    if expiry_filter == "WEEKLY":
        return bucket == "WEEKLY" or (2 <= dte_days <= 7)
    max_dte = EXPIRY_FILTER_MAX_DTE.get(expiry_filter)
    if max_dte is not None:
        return dte_days <= max_dte
    return bucket == expiry_filter


def classify_expiry_bucket(dte_days: int) -> str:
    if dte_days <= 1:
        return "0DTE"
    if dte_days <= 7:
        return "WEEKLY"
    return "MONTHLY"


def standard_normal_pdf(x: float) -> float:
    if not math.isfinite(x):
        return 0.0
    return INV_SQRT_2PI * math.exp(-0.5 * x * x)


def calculate_black_scholes_gamma(
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    implied_vol: float,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
) -> float:
    if (
        not math.isfinite(spot)
        or not math.isfinite(strike)
        or not math.isfinite(time_to_expiry_years)
        or not math.isfinite(implied_vol)
        or spot <= 0.0
        or strike <= 0.0
        or implied_vol <= 0.001
    ):
        return 0.0

    t = max(time_to_expiry_years, MIN_TIME_TO_EXPIRY_YEARS)
    sqrt_t = math.sqrt(t)
    vol_sqrt_t = implied_vol * sqrt_t
    if vol_sqrt_t <= 1e-9:
        return 0.0

    d1 = (
        math.log(spot / strike)
        + (risk_free_rate - dividend_yield + 0.5 * implied_vol * implied_vol) * t
    ) / vol_sqrt_t

    gamma = (math.exp(-dividend_yield * t) * standard_normal_pdf(d1)) / (spot * vol_sqrt_t)
    return gamma if math.isfinite(gamma) and gamma >= 0.0 else 0.0


def calculate_contract_gex_dollars(
    gamma: float,
    open_interest: float,
    spot: float,
    multiplier: int = CONTRACT_MULTIPLIER,
) -> float:
    if (
        not math.isfinite(gamma)
        or not math.isfinite(open_interest)
        or not math.isfinite(spot)
        or gamma <= 0.0
        or open_interest <= 0.0
        or spot <= 0.0
    ):
        return 0.0
    return gamma * open_interest * multiplier * spot * spot * 0.01


def compute_options_gex_analysis(
    contracts: List[Dict[str, Any]],
    spot_price: float,
    underlying: str,
    expiry_filter: str = "ALL",
    convention: str = "STANDARD_LONG_CALL_SHORT_PUT",
    strike_window_pct: float = 8.0,
) -> OptionsGexAnalysis:
    """
    Calcula el perfil completo de Exposición a Gamma (GEX), Gamma Flip, Call Wall,
    Put Wall y desglose 0DTE vs Mensuales con paridad matemática exacta respecto a TS.
    """
    call_sign = 1 if convention == "STANDARD_LONG_CALL_SHORT_PUT" else -1
    put_sign = -1 if convention == "STANDARD_LONG_CALL_SHORT_PUT" else 1

    zero_or_missing_oi = 0
    missing_gamma_and_iv = 0
    invalid_strike_or_price = 0

    dte0_gross_gex = 0.0
    weekly_gross_gex = 0.0
    monthly_gross_gex = 0.0

    validated_all: List[Dict[str, Any]] = []

    for c in contracts:
        strike_raw = c.get("strike")
        try:
            strike = float(strike_raw)
        except (TypeError, ValueError):
            strike = float("nan")

        if (
            not math.isfinite(strike)
            or strike <= 0.0
            or not math.isfinite(spot_price)
            or spot_price <= 0.0
        ):
            invalid_strike_or_price += 1
            continue

        oi_raw = c.get("open_interest")
        try:
            oi_val = float(oi_raw) if oi_raw is not None else float("nan")
        except (TypeError, ValueError):
            oi_val = float("nan")

        if not math.isfinite(oi_val) or oi_val <= 0.0:
            zero_or_missing_oi += 1
            continue

        dte_days = int(c.get("dte_days", 0) or 0)
        time_years = max(dte_days / 365.0, MIN_TIME_TO_EXPIRY_YEARS)

        gamma_raw = c.get("gamma")
        iv_raw = c.get("implied_volatility")
        try:
            gamma_cand = float(gamma_raw) if gamma_raw is not None else float("nan")
        except (TypeError, ValueError):
            gamma_cand = float("nan")
        try:
            iv_cand = float(iv_raw) if iv_raw is not None else float("nan")
        except (TypeError, ValueError):
            iv_cand = float("nan")

        gamma_val = 0.0
        used_direct_gamma = False
        if math.isfinite(gamma_cand) and gamma_cand > 0.0:
            gamma_val = gamma_cand
            used_direct_gamma = True
        elif math.isfinite(iv_cand) and iv_cand > 0.001:
            gamma_val = calculate_black_scholes_gamma(spot_price, strike, time_years, iv_cand)
            used_direct_gamma = False

        if not math.isfinite(gamma_val) or gamma_val <= 0.0:
            missing_gamma_and_iv += 1
            continue

        gross = calculate_contract_gex_dollars(gamma_val, oi_val, spot_price)
        bucket = str(c.get("bucket") or classify_expiry_bucket(dte_days))
        if bucket == "0DTE":
            dte0_gross_gex += gross
        elif bucket == "WEEKLY":
            weekly_gross_gex += gross
        else:
            monthly_gross_gex += gross

        validated_all.append(
            {
                "contract": c,
                "strike": strike,
                "oi": int(round(oi_val)),
                "gamma": gamma_val,
                "used_direct_gamma": used_direct_gamma,
                "time_years": time_years,
                "dte_days": dte_days,
                "iv": iv_cand if (math.isfinite(iv_cand) and iv_cand > 0.001) else None,
                "bucket": bucket,
            }
        )

    total_bucket_gross = dte0_gross_gex + weekly_gross_gex + monthly_gross_gex
    dte0_share_pct = (dte0_gross_gex / total_bucket_gross * 100.0) if total_bucket_gross > 0 else 0.0
    weekly_share_pct = (
        (weekly_gross_gex / total_bucket_gross * 100.0) if total_bucket_gross > 0 else 0.0
    )
    monthly_share_pct = (
        (monthly_gross_gex / total_bucket_gross * 100.0) if total_bucket_gross > 0 else 0.0
    )

    active_contracts = [
        item
        for item in validated_all
        if matches_expiry_filter(int(item["dte_days"]), str(item["bucket"]), expiry_filter)
    ]

    strike_map: Dict[float, Dict[str, Any]] = {}
    expirations_set = set()
    contracts_with_direct_gamma = 0
    contracts_with_bs_gamma = 0

    for item in active_contracts:
        c = item["contract"]
        strike = item["strike"]
        oi_int = item["oi"]
        exp_str = str(c.get("expiration", ""))
        if exp_str:
            expirations_set.add(exp_str)
        if item["used_direct_gamma"]:
            contracts_with_direct_gamma += 1
        else:
            contracts_with_bs_gamma += 1

        gex = calculate_contract_gex_dollars(item["gamma"], float(oi_int), spot_price)
        acc = strike_map.get(strike)
        if acc is None:
            acc = {
                "strike": strike,
                "call_gex": 0.0,
                "put_gex_abs": 0.0,
                "call_oi": 0,
                "put_oi": 0,
                "call_volume": 0,
                "put_volume": 0,
                "call_iv_sum": 0.0,
                "call_iv_count": 0,
                "put_iv_sum": 0.0,
                "put_iv_count": 0,
            }
            strike_map[strike] = acc

        vol_raw = c.get("volume")
        try:
            vol_int = int(vol_raw) if vol_raw is not None and math.isfinite(float(vol_raw)) and float(vol_raw) > 0 else 0
        except (TypeError, ValueError):
            vol_int = 0

        opt_type = str(c.get("option_type", "call"))
        iv_val = item["iv"]
        if opt_type == "call":
            acc["call_gex"] += gex
            acc["call_oi"] += oi_int
            acc["call_volume"] += vol_int
            if iv_val is not None:
                acc["call_iv_sum"] += iv_val
                acc["call_iv_count"] += 1
        else:
            acc["put_gex_abs"] += gex
            acc["put_oi"] += oi_int
            acc["put_volume"] += vol_int
            if iv_val is not None:
                acc["put_iv_sum"] += iv_val
                acc["put_iv_count"] += 1

    sorted_accs = sorted(strike_map.values(), key=lambda x: x["strike"])

    call_wall: Optional[float] = None
    call_wall_gex = 0.0
    put_wall: Optional[float] = None
    put_wall_gex_abs = 0.0

    above_calls = [r for r in sorted_accs if r["strike"] >= spot_price and r["call_gex"] > 0.0]
    call_cands = above_calls if above_calls else [r for r in sorted_accs if r["call_gex"] > 0.0]
    for cand in call_cands:
        if cand["call_gex"] > call_wall_gex:
            call_wall_gex = cand["call_gex"]
            call_wall = cand["strike"]

    below_puts = [r for r in sorted_accs if r["strike"] <= spot_price and r["put_gex_abs"] > 0.0]
    put_cands = below_puts if below_puts else [r for r in sorted_accs if r["put_gex_abs"] > 0.0]
    for cand in put_cands:
        if cand["put_gex_abs"] > put_wall_gex_abs:
            put_wall_gex_abs = cand["put_gex_abs"]
            put_wall = cand["strike"]

    iv_contracts = [item for item in active_contracts if item["iv"] is not None]
    gamma_flip: Optional[float] = None
    gamma_flip_method = "NONE_IN_RANGE"
    gamma_curve: List[OptionsGammaCurvePoint] = []

    if (
        spot_price > 0.0
        and active_contracts
        and len(iv_contracts) >= max(1, len(active_contracts) * 4 // 10)
    ):
        grid_steps = 60
        min_s = spot_price * 0.85
        max_s = spot_price * 1.15
        step = (max_s - min_s) / grid_steps
        grid_points: List[tuple[float, float]] = []

        for idx in range(grid_steps + 1):
            s_cand = min_s + idx * step
            net_at_cand = 0.0
            for item in iv_contracts:
                g = calculate_black_scholes_gamma(
                    s_cand,
                    item["strike"],
                    item["time_years"],
                    item["iv"],
                )
                gex_val = calculate_contract_gex_dollars(g, float(item["oi"]), s_cand)
                sign = call_sign if item["contract"].get("option_type") == "call" else put_sign
                net_at_cand += gex_val * sign
            grid_points.append((s_cand, net_at_cand))

        gamma_curve = [OptionsGammaCurvePoint(spot=p[0], net_gex=p[1]) for p in grid_points]

        neg_to_pos: List[float] = []
        any_cross: List[float] = []
        for idx in range(1, len(grid_points)):
            s0, g0 = grid_points[idx - 1]
            s1, g1 = grid_points[idx]
            if (g0 < 0.0 and g1 >= 0.0) or (g0 > 0.0 and g1 <= 0.0):
                denom = g1 - g0
                t = (-g0 / denom) if abs(denom) > 1e-12 else 0.5
                cross_s = s0 + t * (s1 - s0)
                any_cross.append(cross_s)
                if g0 < 0.0 and g1 >= 0.0:
                    neg_to_pos.append(cross_s)

        chosen = neg_to_pos if neg_to_pos else any_cross
        if chosen:
            gamma_flip = min(chosen, key=lambda val: abs(val - spot_price))
            gamma_flip_method = "BS_REVALUATION"

    if len(sorted_accs) >= 2 and (gamma_flip is None or not gamma_curve):
        window_acc = [
            r for r in sorted_accs if spot_price * 0.85 <= r["strike"] <= spot_price * 1.15
        ]
        seq = window_acc if len(window_acc) >= 2 else sorted_accs
        running_net = 0.0
        cum_points: List[tuple[float, float]] = []
        for r in seq:
            running_net += r["call_gex"] * call_sign + r["put_gex_abs"] * put_sign
            cum_points.append((r["strike"], running_net))

        if not gamma_curve:
            gamma_curve = [OptionsGammaCurvePoint(spot=p[0], net_gex=p[1]) for p in cum_points]

        if gamma_flip is None:
            cands: List[float] = []
            for idx in range(1, len(cum_points)):
                k0, c0 = cum_points[idx - 1]
                k1, c1 = cum_points[idx]
                if (c0 < 0.0 and c1 >= 0.0) or (c0 > 0.0 and c1 <= 0.0):
                    denom = c1 - c0
                    frac = (-c0 / denom) if abs(denom) > 1e-12 else 0.5
                    cands.append(k0 + frac * (k1 - k0))
            if cands:
                gamma_flip = min(cands, key=lambda val: abs(val - spot_price))
                gamma_flip_method = "CUMULATIVE_STRIKE"

    closest_spot_strike: Optional[float] = None
    min_spot_diff = float("inf")
    closest_flip_strike: Optional[float] = None
    min_flip_diff = float("inf")

    for r in sorted_accs:
        sd = abs(r["strike"] - spot_price)
        if sd < min_spot_diff:
            min_spot_diff = sd
            closest_spot_strike = r["strike"]
        if gamma_flip is not None:
            fd = abs(r["strike"] - gamma_flip)
            if fd < min_flip_diff:
                min_flip_diff = fd
                closest_flip_strike = r["strike"]

    call_gex_total = 0.0
    put_gex_abs_total = 0.0
    net_gex_total = 0.0
    all_strikes: List[OptionsStrikeGexRow] = []

    for acc in sorted_accs:
        c_signed = acc["call_gex"] * call_sign
        p_signed = acc["put_gex_abs"] * put_sign
        net_val = c_signed + p_signed
        call_gex_total += acc["call_gex"]
        put_gex_abs_total += acc["put_gex_abs"]
        net_gex_total += net_val

        dist_pct = ((acc["strike"] - spot_price) / spot_price * 100.0) if spot_price > 0 else 0.0
        row = OptionsStrikeGexRow(
            strike=acc["strike"],
            call_gex=acc["call_gex"],
            put_gex_abs=acc["put_gex_abs"],
            call_gex_signed=c_signed,
            put_gex_signed=p_signed,
            net_gex=net_val,
            call_oi=acc["call_oi"],
            put_oi=acc["put_oi"],
            total_oi=acc["call_oi"] + acc["put_oi"],
            call_volume=acc["call_volume"],
            put_volume=acc["put_volume"],
            call_iv_avg=(acc["call_iv_sum"] / acc["call_iv_count"]) if acc["call_iv_count"] > 0 else None,
            put_iv_avg=(acc["put_iv_sum"] / acc["put_iv_count"]) if acc["put_iv_count"] > 0 else None,
            distance_from_spot_pct=dist_pct,
            is_call_wall=(call_wall is not None and acc["strike"] == call_wall),
            is_put_wall=(put_wall is not None and acc["strike"] == put_wall),
            is_closest_to_spot=(closest_spot_strike is not None and acc["strike"] == closest_spot_strike),
            is_closest_to_flip=(closest_flip_strike is not None and acc["strike"] == closest_flip_strike),
        )
        all_strikes.append(row)

    visible_strikes = [
        r
        for r in all_strikes
        if abs(r.distance_from_spot_pct) <= strike_window_pct
        or r.is_call_wall
        or r.is_put_wall
        or r.is_closest_to_flip
    ]

    gross_total = call_gex_total + put_gex_abs_total
    if gross_total <= 0.0:
        gamma_regime = "NEUTRAL"
    elif net_gex_total >= gross_total * 0.015:
        gamma_regime = "POSITIVE"
    elif net_gex_total <= -gross_total * 0.015:
        gamma_regime = "NEGATIVE"
    else:
        gamma_regime = "NEUTRAL"

    summary = OptionsGexSummary(
        underlying=underlying,
        expiry_filter=expiry_filter,
        convention=convention,
        spot_price=spot_price,
        net_gex_total=net_gex_total,
        call_gex_total=call_gex_total,
        put_gex_abs_total=put_gex_abs_total,
        gamma_regime=gamma_regime,
        gamma_flip=gamma_flip,
        gamma_flip_method=gamma_flip_method,
        call_wall=call_wall,
        call_wall_gex=call_wall_gex,
        put_wall=put_wall,
        put_wall_gex_abs=put_wall_gex_abs,
        dte0_gross_gex=dte0_gross_gex,
        weekly_gross_gex=weekly_gross_gex,
        monthly_gross_gex=monthly_gross_gex,
        dte0_share_pct=dte0_share_pct,
        weekly_share_pct=weekly_share_pct,
        monthly_share_pct=monthly_share_pct,
        valid_contracts_used=len(active_contracts),
        omitted_contracts_count=zero_or_missing_oi + missing_gamma_and_iv + invalid_strike_or_price,
        zero_or_missing_oi_count=zero_or_missing_oi,
        missing_gamma_and_iv_count=missing_gamma_and_iv,
        invalid_strike_or_price_count=invalid_strike_or_price,
        contracts_with_direct_gamma=contracts_with_direct_gamma,
        contracts_with_bs_gamma=contracts_with_bs_gamma,
        active_expirations_count=len(expirations_set),
    )
    return OptionsGexAnalysis(
        summary=summary,
        all_strikes=all_strikes,
        visible_strikes=visible_strikes,
        gamma_curve=gamma_curve,
    )


def format_gex_currency(value: float, signed: bool = True) -> str:
    if not math.isfinite(value):
        return "—"
    abs_v = abs(value)
    sign_prefix = "-" if value < 0 else ("+" if signed and value > 0 else "")
    if abs_v >= 1_000_000_000:
        return f"{sign_prefix}${abs_v / 1_000_000_000:.2f}".replace(".", ",") + "B"
    if abs_v >= 1_000_000:
        return f"{sign_prefix}${abs_v / 1_000_000:.2f}".replace(".", ",") + "M"
    if abs_v >= 1_000:
        return f"{sign_prefix}${abs_v / 1_000:.1f}".replace(".", ",") + "K"
    return f"{sign_prefix}${abs_v:.0f}"


def build_reproducible_gex_python_script(underlying: str) -> str:
    cboe_symbol = "_SPX" if underlying == "SPX" else "SPY"
    yf_symbol = "^SPX" if underlying == "SPX" else "SPY"
    return f'''"""
Agente Cuantitativo de Gamma Exposure (GEX) — {underlying}
Script reproducible y autocontenido usando endpoints públicos gratuitos:
1) Cboe Delayed Quotes API (~15 min de retraso, incluye Gamma y Open Interest).
2) Respaldo automático con yfinance + cálculo de Gamma Black-Scholes desde IV.
Nota: El posicionamiento de dealers inferido por Open Interest es una estimación.
"""
import math
import re
from datetime import datetime, timezone
import requests
import pandas as pd
import matplotlib.pyplot as plt

UNDERLYING = "{underlying}"
CBOE_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/{cboe_symbol}.json"
CBOE_HEADERS = {{
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.cboe.com",
    "Referer": "https://www.cboe.com/",
}}
MULTIPLIER = 100
RISK_FREE_RATE = 0.0425
DIVIDEND_YIELD = 0.013

def bs_gamma(S: float, K: float, T: float, sigma: float) -> float:
    if S <= 0 or K <= 0 or sigma <= 0.001:
        return 0.0
    t = max(T, 1.0 / (365.0 * 6.5))
    d1 = (math.log(S / K) + (RISK_FREE_RATE - DIVIDEND_YIELD + 0.5 * sigma ** 2) * t) / (sigma * math.sqrt(t))
    phi = math.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    return (math.exp(-DIVIDEND_YIELD * t) * phi) / (S * sigma * math.sqrt(t))

def fetch_cboe_chain():
    resp = requests.get(CBOE_URL, headers=CBOE_HEADERS, timeout=18)
    resp.raise_for_status()
    payload = resp.json()["data"]
    spot = float(payload["current_price"])
    ts = payload.get("timestamp", datetime.now(timezone.utc).isoformat())
    rows = []
    today = datetime.now(timezone.utc).date()
    pattern = re.compile(r"([A-Z0-9^]+?)(\\d{{6}})([CP])(\\d{{8}})$")
    allowed = {{"SPX", "SPXW", "SPXO"}} if UNDERLYING == "SPX" else {{"SPY"}}
    for item in payload.get("options", []):
        m = pattern.search(item.get("option", ""))
        if not m or m.group(1) not in allowed:
            continue
        exp_dt = datetime.strptime(m.group(2), "%y%m%d").date()
        opt_type = "call" if m.group(3) == "C" else "put"
        strike = int(m.group(4)) / 1000.0
        oi = item.get("open_interest")
        gamma = item.get("gamma")
        iv = item.get("iv")
        if oi is None or oi <= 0:
            continue
        dte = max(0, (exp_dt - today).days)
        if not gamma or gamma <= 0:
            if not iv or iv <= 0.001:
                continue
            gamma = bs_gamma(spot, strike, dte / 365.0, float(iv))
        gex = float(gamma) * float(oi) * MULTIPLIER * (spot ** 2) * 0.01
        rows.append({{
            "strike": strike, "type": opt_type, "oi": float(oi), "iv": float(iv) if iv else None, "dte": dte,
            "call_gex": gex if opt_type == "call" else 0.0,
            "put_gex": -gex if opt_type == "put" else 0.0,
        }})
    return spot, ts, pd.DataFrame(rows)

def main():
    used_symbol = UNDERLYING
    try:
        spot, ts, df = fetch_cboe_chain()
        source = "Cboe Delayed Quotes (~15 min retraso, OI cierre anterior)"
    except Exception as exc:
        import yfinance as yf
        tkr = yf.Ticker("{yf_symbol}")
        exps = list(getattr(tkr, "options", []) or [])
        if not exps and UNDERLYING == "SPX":
            used_symbol = "SPY"
            tkr = yf.Ticker("SPY")
            exps = list(getattr(tkr, "options", []) or [])
        spot = float(tkr.fast_info["last_price"])
        ts = datetime.now(timezone.utc).isoformat()
        source = f"yfinance ({{used_symbol}}, respaldo tras: {{exc}})"
        rows = []
        today = datetime.now(timezone.utc).date()
        for exp in exps[:8]:
            dte = max(0, (datetime.strptime(exp, "%Y-%m-%d").date() - today).days)
            chain = tkr.option_chain(exp)
            for opt_type, sub in [("call", chain.calls), ("put", chain.puts)]:
                for _, r in sub.iterrows():
                    oi = r.get("openInterest")
                    iv = r.get("impliedVolatility")
                    strike = float(r.get("strike", 0))
                    if pd.isna(oi) or oi <= 0 or pd.isna(iv) or iv <= 0.001 or strike <= 0:
                        continue
                    gamma = bs_gamma(spot, strike, dte / 365.0, float(iv))
                    gex = gamma * float(oi) * MULTIPLIER * (spot ** 2) * 0.01
                    rows.append({{
                        "strike": strike, "type": opt_type, "oi": float(oi), "iv": float(iv), "dte": dte,
                        "call_gex": gex if opt_type == "call" else 0.0,
                        "put_gex": -gex if opt_type == "put" else 0.0,
                    }})
        df = pd.DataFrame(rows)

    grouped = df.groupby("strike", as_index=False).agg({{"call_gex": "sum", "put_gex": "sum", "oi": "sum"}})
    grouped["net_gex"] = grouped["call_gex"] + grouped["put_gex"]
    above = grouped[grouped["strike"] >= spot]
    below = grouped[grouped["strike"] <= spot]
    call_wall = above.loc[above["call_gex"].idxmax(), "strike"] if not above.empty else None
    put_wall = below.loc[below["put_gex"].idxmin(), "strike"] if not below.empty else None
    view = grouped[(grouped["strike"] >= spot * 0.92) & (grouped["strike"] <= spot * 1.08)]
    fig, ax = plt.subplots(figsize=(10, 7))
    colors = ["#059669" if v >= 0 else "#DC2626" for v in view["net_gex"]]
    ax.barh(view["strike"], view["net_gex"] / 1e6, color=colors)
    ax.axhline(spot, color="#0F172A", linestyle="--", linewidth=1.5, label=f"Spot {{spot:.2f}}")
    if call_wall:
        ax.axhline(call_wall, color="#059669", linestyle=":", linewidth=1.4, label=f"Call Wall {{call_wall:.0f}}")
    if put_wall:
        ax.axhline(put_wall, color="#DC2626", linestyle=":", linewidth=1.4, label=f"Put Wall {{put_wall:.0f}}")
    ax.set_xlabel("GEX Neto ($ Millones por 1% Spot)")
    ax.set_ylabel("Strike")
    ax.set_title(f"Perfil GEX — {{UNDERLYING}} · {{source}}")
    ax.legend()
    plt.tight_layout()
    plt.show()

if __name__ == "__main__":
    main()
'''
