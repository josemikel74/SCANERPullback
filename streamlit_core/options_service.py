from __future__ import annotations

import json
import math
import re
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests as _requests  # type: ignore
except ImportError:
    _requests = None

try:
    import yfinance as _yf  # type: ignore
except ImportError:
    _yf = None

from streamlit_core.options_gex import classify_expiry_bucket
from streamlit_core.yahoo_service import DEFAULT_HEADERS, fetch_yahoo_candles

CBOE_OPTIONS_BASE = "https://cdn.cboe.com/api/global/delayed_quotes/options"
YAHOO_OPTIONS_BASE = "https://query1.finance.yahoo.com/v7/finance/options"
OCC_SYMBOL_REGEX = re.compile(r"^([A-Z0-9^._-]+?)(\d{6})([CP])(\d{8})$")
MAX_YAHOO_EXPIRATIONS = 8


def _parse_iso_or_fallback(raw: Optional[str]) -> str:
    if not raw:
        return datetime.now(timezone.utc).isoformat()
    text = str(raw).strip()
    for candidate in (text, text.replace(" ", "T")):
        try:
            dt = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return datetime.now(timezone.utc).isoformat()


def _compute_dte_days(expiration_iso_date: str, ref_iso_ts: str) -> int:
    try:
        exp_dt = datetime.strptime(expiration_iso_date, "%Y-%m-%d").date()
        ref_dt = datetime.strptime(ref_iso_ts[:10], "%Y-%m-%d").date()
        return max(0, (exp_dt - ref_dt).days)
    except ValueError:
        return 0


def _parse_occ_symbol(symbol: str) -> Optional[Tuple[str, str, float]]:
    m = OCC_SYMBOL_REGEX.match(symbol.strip().upper())
    if not m:
        return None
    yymmdd = m.group(2)
    cp = m.group(3)
    strike_raw = int(m.group(4))
    if strike_raw <= 0:
        return None
    year = 2000 + int(yymmdd[:2])
    mm = yymmdd[2:4]
    dd = yymmdd[4:6]
    return f"{year}-{mm}-{dd}", ("call" if cp == "C" else "put"), strike_raw / 1000.0


def _http_get_json(url: str, timeout_sec: float = 14.0) -> Dict[str, Any]:
    if _requests is not None:
        resp = _requests.get(url, headers=DEFAULT_HEADERS, timeout=timeout_sec)
        resp.raise_for_status()
        return resp.json()
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS, method="GET")
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_counterpart_spot(counterpart_ticker: str) -> Optional[float]:
    try:
        res = fetch_yahoo_candles(counterpart_ticker, "1d", timeout_sec=7.0)
        p = float(res.get("regular_market_price", 0.0))
        return p if math.isfinite(p) and p > 0.0 else None
    except Exception:
        return None


def _parse_cboe_payload(
    payload: Dict[str, Any],
    underlying: str,
    counterpart_spot: Optional[float],
) -> Dict[str, Any]:
    data = payload.get("data") or {}
    spot_price = float(data.get("current_price") or 0.0)
    raw_options = data.get("options") or []
    if not math.isfinite(spot_price) or spot_price <= 0.0 or not raw_options:
        raise RuntimeError(f"Cboe devolvió una cadena vacía o spot inválido para {underlying}")

    data_ts_iso = _parse_iso_or_fallback(data.get("timestamp") or payload.get("timestamp"))
    contracts: List[Dict[str, Any]] = []
    expirations_set = set()
    omitted_invalid = 0
    missing_oi_count = 0
    missing_greeks_count = 0

    for item in raw_options:
        sym = str(item.get("option") or "")
        occ = _parse_occ_symbol(sym)
        if occ is None:
            omitted_invalid += 1
            continue
        expiration, opt_type, strike = occ

        oi_raw = item.get("open_interest")
        oi = float(oi_raw) if isinstance(oi_raw, (int, float)) and math.isfinite(oi_raw) else None
        gamma_raw = item.get("gamma")
        gamma = float(gamma_raw) if isinstance(gamma_raw, (int, float)) and math.isfinite(gamma_raw) else None
        iv_raw = item.get("iv")
        iv = float(iv_raw) if isinstance(iv_raw, (int, float)) and math.isfinite(iv_raw) else None

        if oi is None or oi <= 0.0:
            missing_oi_count += 1
        if (gamma is None or gamma <= 0.0) and (iv is None or iv <= 0.001):
            missing_greeks_count += 1

        dte_days = _compute_dte_days(expiration, data_ts_iso)
        expirations_set.add(expiration)

        contracts.append(
            {
                "symbol": sym,
                "underlying": underlying,
                "expiration": expiration,
                "dte_days": dte_days,
                "bucket": classify_expiry_bucket(dte_days),
                "option_type": opt_type,
                "strike": strike,
                "open_interest": oi,
                "volume": float(item["volume"]) if isinstance(item.get("volume"), (int, float)) else None,
                "implied_volatility": iv,
                "gamma": gamma,
                "delta": float(item["delta"]) if isinstance(item.get("delta"), (int, float)) else None,
                "bid": float(item["bid"]) if isinstance(item.get("bid"), (int, float)) else None,
                "ask": float(item["ask"]) if isinstance(item.get("ask"), (int, float)) else None,
                "last_price": float(item["last_trade_price"])
                if isinstance(item.get("last_trade_price"), (int, float))
                else None,
            }
        )

    counterpart_ticker = "SPY" if underlying == "SPX" else "^GSPC"
    spx_spy_ratio: Optional[float] = None
    if counterpart_spot is not None and counterpart_spot > 0.0 and spot_price > 0.0:
        spx_spy_ratio = (spot_price / counterpart_spot) if underlying == "SPX" else (counterpart_spot / spot_price)

    missing_details: List[str] = []
    if omitted_invalid > 0:
        missing_details.append(f"{omitted_invalid} símbolos OCC no estándar omitidos.")
    if missing_oi_count > 0:
        missing_details.append(
            f"{missing_oi_count} contratos con Open Interest = 0 o nulo (excluidos del cálculo GEX sin inventar valores)."
        )
    if missing_greeks_count > 0:
        missing_details.append(
            f"{missing_greeks_count} contratos sin Gamma ni IV válida en la fuente gratuita."
        )

    return {
        "underlying": underlying,
        "source_name": "CBOE_DELAYED",
        "source_label": "Cboe Delayed Quotes API (pública)",
        "spot_price": spot_price,
        "counterpart_ticker": counterpart_ticker,
        "counterpart_spot": counterpart_spot,
        "spx_spy_ratio": spx_spy_ratio,
        "data_timestamp_iso": data_ts_iso,
        "fetched_at_ms": int(time.time() * 1000),
        "latency_notice": "Datos con retraso estándar (~15 min) · Open Interest oficial del cierre anterior (EOD).",
        "gamma_source_note": "Gamma e IV reportadas directamente por Cboe; contratos sin gamma se excluyen o usan BS si tienen IV.",
        "contracts": contracts,
        "expirations_available": sorted(expirations_set),
        "raw_contracts_count": len(raw_options),
        "omitted_invalid_contracts": omitted_invalid,
        "missing_details": missing_details,
    }


def _fetch_yfinance_fallback(
    underlying: str,
    counterpart_spot: Optional[float],
) -> Dict[str, Any]:
    if _yf is None:
        raise RuntimeError("La librería yfinance no está instalada para el respaldo.")

    yf_symbol = "^SPX" if underlying == "SPX" else "SPY"
    tkr = _yf.Ticker(yf_symbol)
    spot_price = 0.0
    try:
        spot_price = float(tkr.fast_info["last_price"])
    except Exception:
        spot_price = 0.0

    if not math.isfinite(spot_price) or spot_price <= 0.0:
        hist = tkr.history(period="5d", interval="1d", auto_adjust=False)
        if hist is not None and not getattr(hist, "empty", True):
            spot_price = float(hist["Close"].dropna().iloc[-1])

    if not math.isfinite(spot_price) or spot_price <= 0.0:
        raise RuntimeError(f"yfinance no devolvió precio spot válido para {yf_symbol}")

    all_exps = list(getattr(tkr, "options", []) or [])
    if not all_exps:
        raise RuntimeError(f"yfinance no devolvió vencimientos de opciones para {yf_symbol}")

    data_ts_iso = datetime.now(timezone.utc).isoformat()
    selected_exps = all_exps[:MAX_YAHOO_EXPIRATIONS]
    skipped_exps: List[str] = []

    contracts: List[Dict[str, Any]] = []
    expirations_set = set()
    missing_oi_count = 0
    missing_iv_count = 0

    for exp_str in selected_exps:
        try:
            chain = tkr.option_chain(exp_str)
        except Exception:
            skipped_exps.append(exp_str)
            continue

        dte_days = _compute_dte_days(exp_str, data_ts_iso)
        expirations_set.add(exp_str)

        for opt_type, df in (("call", chain.calls), ("put", chain.puts)):
            if df is None or getattr(df, "empty", True):
                continue
            for _, row in df.iterrows():
                strike_val = row.get("strike")
                try:
                    strike = float(strike_val)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(strike) or strike <= 0.0:
                    continue

                oi_raw = row.get("openInterest")
                iv_raw = row.get("impliedVolatility")
                vol_raw = row.get("volume")
                oi = float(oi_raw) if oi_raw is not None and math.isfinite(float(oi_raw)) else None
                iv = float(iv_raw) if iv_raw is not None and math.isfinite(float(iv_raw)) else None
                vol = float(vol_raw) if vol_raw is not None and math.isfinite(float(vol_raw)) else None

                if oi is None or oi <= 0.0:
                    missing_oi_count += 1
                if iv is None or iv <= 0.001:
                    missing_iv_count += 1

                contracts.append(
                    {
                        "symbol": str(row.get("contractSymbol") or f"{underlying}_{exp_str}_{opt_type}_{strike}"),
                        "underlying": underlying,
                        "expiration": exp_str,
                        "dte_days": dte_days,
                        "bucket": classify_expiry_bucket(dte_days),
                        "option_type": opt_type,
                        "strike": strike,
                        "open_interest": oi,
                        "volume": vol,
                        "implied_volatility": iv,
                        "gamma": None,
                        "delta": None,
                        "bid": float(row["bid"]) if row.get("bid") is not None and math.isfinite(float(row["bid"])) else None,
                        "ask": float(row["ask"]) if row.get("ask") is not None and math.isfinite(float(row["ask"])) else None,
                        "last_price": float(row["lastPrice"]) if row.get("lastPrice") is not None and math.isfinite(float(row["lastPrice"])) else None,
                    }
                )

    if not contracts:
        raise RuntimeError(f"yfinance no devolvió contratos válidos para {yf_symbol}")

    counterpart_ticker = "SPY" if underlying == "SPX" else "^GSPC"
    spx_spy_ratio: Optional[float] = None
    if counterpart_spot is not None and counterpart_spot > 0.0 and spot_price > 0.0:
        spx_spy_ratio = (spot_price / counterpart_spot) if underlying == "SPX" else (counterpart_spot / spot_price)

    missing_details: List[str] = []
    if skipped_exps:
        missing_details.append(f"Vencimientos omitidos por error/límite en yfinance: {', '.join(skipped_exps)}.")
    if len(all_exps) > MAX_YAHOO_EXPIRATIONS:
        missing_details.append(
            f"En respaldo yfinance se analizaron los {MAX_YAHOO_EXPIRATIONS} vencimientos más cercanos de {len(all_exps)} disponibles."
        )
    if missing_oi_count > 0:
        missing_details.append(
            f"{missing_oi_count} contratos con Open Interest = 0 o nulo (excluidos sin estimación artificial)."
        )
    if missing_iv_count > 0:
        missing_details.append(
            f"{missing_iv_count} contratos sin Volatilidad Implícita válida para calcular Gamma Black-Scholes."
        )

    return {
        "underlying": underlying,
        "source_name": "YAHOO_FINANCE",
        "source_label": "yfinance / Yahoo Finance Options (Respaldo público)",
        "spot_price": spot_price,
        "counterpart_ticker": counterpart_ticker,
        "counterpart_spot": counterpart_spot,
        "spx_spy_ratio": spx_spy_ratio,
        "data_timestamp_iso": data_ts_iso,
        "fetched_at_ms": int(time.time() * 1000),
        "latency_notice": "Datos con retraso estándar (~15 min) · Open Interest del cierre anterior (EOD).",
        "gamma_source_note": "yfinance no provee griegas directas: Gamma calculada vía Black-Scholes desde IV reportada (r=4,25%, q=1,30%).",
        "contracts": contracts,
        "expirations_available": sorted(expirations_set),
        "raw_contracts_count": len(contracts),
        "omitted_invalid_contracts": 0,
        "missing_details": missing_details,
    }


def fetch_public_options_chain(underlying: str) -> Dict[str, Any]:
    """
    Descarga la cadena pública real de opciones para SPX o SPY.
    Prioriza Cboe Delayed Quotes API y cae a yfinance si Cboe falla.
    Nunca fabrica datos sintéticos.
    """
    clean_underlying = "SPY" if str(underlying).upper() == "SPY" else "SPX"
    cboe_symbol = "_SPX" if clean_underlying == "SPX" else "SPY"
    cboe_url = f"{CBOE_OPTIONS_BASE}/{cboe_symbol}.json"
    counterpart_ticker = "SPY" if clean_underlying == "SPX" else "^GSPC"
    counterpart_spot = _fetch_counterpart_spot(counterpart_ticker)

    cboe_err = ""
    try:
        payload = _http_get_json(cboe_url, timeout_sec=15.0)
        return _parse_cboe_payload(payload, clean_underlying, counterpart_spot)
    except Exception as exc:
        cboe_err = str(exc)

    try:
        res = _fetch_yfinance_fallback(clean_underlying, counterpart_spot)
        res["missing_details"].insert(
            0,
            f"Cboe no respondió ({cboe_err}). Se utilizó respaldo yfinance.",
        )
        return res
    except Exception as yf_exc:
        raise RuntimeError(
            f"No se pudo obtener cadena pública real para {clean_underlying} (sin inventar datos). "
            f"Cboe: {cboe_err} | yfinance: {yf_exc}"
        ) from yf_exc
