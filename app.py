from __future__ import annotations

import importlib
import inspect
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

try:
    import plotly.graph_objects as go  # type: ignore
    from plotly.subplots import make_subplots  # type: ignore
except ImportError:
    go = None
    make_subplots = None

import streamlit_core.indicators as _indicators_mod

if (
    "macd_pullback_match_50"
    not in getattr(getattr(_indicators_mod, "SmaEvaluation", None), "__dataclass_fields__", {})
    or "statistical_bounce"
    not in getattr(getattr(_indicators_mod, "SmaEvaluation", None), "__dataclass_fields__", {})
    or "macd_probability"
    not in getattr(getattr(_indicators_mod, "SmaEvaluation", None), "__dataclass_fields__", {})
):
    _indicators_mod = importlib.reload(_indicators_mod)

SMA_LONG_PERIOD = _indicators_mod.SMA_LONG_PERIOD
SMA_SHORT_PERIOD = _indicators_mod.SMA_SHORT_PERIOD
calculate_macd_series = _indicators_mod.calculate_macd_series
calculate_sma_series = _indicators_mod.calculate_sma_series
evaluate_pullback_signals = _indicators_mod.evaluate_pullback_signals
sanitize_candles = _indicators_mod.sanitize_candles
empty_statistical_bounce = _indicators_mod.empty_statistical_bounce
get_statistical_horizon_stats = _indicators_mod.get_statistical_horizon_stats
get_statistical_probability_pct = _indicators_mod.get_statistical_probability_pct
empty_macd_probability = _indicators_mod.empty_macd_probability
get_macd_horizon_probability = _indicators_mod.get_macd_horizon_probability
get_macd_probability_pct = _indicators_mod.get_macd_probability_pct
matches_macd_condition_filter = _indicators_mod.matches_macd_condition_filter

from streamlit_core.tickers_data import (
    ALL_MASTER_TICKERS,
    DAX_40_TICKERS,
    EUROPE_TICKERS,
    IBEX_35_TICKERS,
    MARKETS_METADATA,
    SP500_TICKERS,
    get_tickers_by_market,
    infer_currency_symbol,
    resolve_ticker_info,
)
from streamlit_core.yahoo_service import fetch_market_batch

import streamlit_core.options_gex as _options_gex_mod
import streamlit_core.options_service as _options_service_mod

if (
    "compute_options_gex_analysis" not in dir(_options_gex_mod)
    or "EXPIRY_FILTER_MAX_DTE" not in dir(_options_gex_mod)
    or "matches_expiry_filter" not in dir(_options_gex_mod)
):
    _options_gex_mod = importlib.reload(_options_gex_mod)
if (
    "fetch_public_options_chain" not in dir(_options_service_mod)
    or "CBOE_HEADERS" not in dir(_options_service_mod)
    or "STANDARD_OCC_ROOTS" not in dir(_options_service_mod)
):
    _options_service_mod = importlib.reload(_options_service_mod)

compute_options_gex_analysis = _options_gex_mod.compute_options_gex_analysis
format_gex_currency = _options_gex_mod.format_gex_currency
build_reproducible_gex_python_script = _options_gex_mod.build_reproducible_gex_python_script
fetch_public_options_chain = _options_service_mod.fetch_public_options_chain

CACHE_TTL_SECONDS = 300  # 5 minutos
DEFAULT_WATCHLIST = ["ITX.MC", "SAN.MC", "IBE.MC", "SAP.DE", "SIE.DE", "AAPL", "MSFT", "NVDA"]

st.set_page_config(
    page_title="Monitor Pullback SMA — IBEX 35, DAX 40 y S&P 500",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Estilos corporativos SaaS Modo Claro y tipografía tabular
st.markdown(
    """
    <style>
      .stApp {
        background-color: #F8FAFC;
        color: #0F172A;
      }
      div[data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 14px 16px;
        font-variant-numeric: tabular-nums;
      }
      div[data-testid="stMetricValue"] {
        font-variant-numeric: tabular-nums;
      }
      .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2rem;
        max-width: 1440px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


def normalize_watchlist_tokens(raw_tokens: List[str]) -> List[str]:
    seen = set()
    clean: List[str] = []
    for raw in raw_tokens:
        t = raw.strip().upper().strip('"')
        if not t:
            continue
        if t.startswith("BME:"):
            t = f"{t[4:]}.MC"
        elif t.startswith("XETR:"):
            t = f"{t[5:]}.DE"
        elif ":" in t:
            t = t.split(":", 1)[1].strip()
        if re.match(r"^[A-Z0-9.-]{1,16}$", t) and t not in seen:
            seen.add(t)
            clean.append(t)
    return clean


def parse_watchlist_text(raw_text: str) -> List[str]:
    trimmed = raw_text.strip()
    if not trimmed:
        return []
    if trimmed.startswith("[") or trimmed.startswith("{"):
        try:
            data = json.loads(trimmed)
            if isinstance(data, list):
                return normalize_watchlist_tokens([str(x) for x in data])
            if isinstance(data, dict) and isinstance(data.get("tickers"), list):
                return normalize_watchlist_tokens([str(x) for x in data["tickers"]])
        except Exception:
            pass
    tokens = re.split(r"[\s,;]+", trimmed)
    return normalize_watchlist_tokens(tokens)


def format_tradingview_symbol(ticker: str) -> str:
    if ticker.endswith(".MC"):
        return f"BME:{ticker[:-3]}"
    if ticker.endswith(".DE"):
        return f"XETR:{ticker[:-3]}"
    return ticker.replace("-", ".")


def build_centered_microbar(distance_pct: Optional[float], threshold_pct: float) -> str:
    """Construye una micro-barra visual simétrica centrada en 0.00%."""
    if distance_pct is None:
        return "—"
    scale_max = max(5.0, abs(threshold_pct) * 2.0)
    slots = 5
    filled = min(slots, max(1, round((abs(distance_pct) / scale_max) * slots)))
    if distance_pct >= 0:
        left = "░" * slots
        right = ("█" * filled) + ("░" * (slots - filled))
    else:
        left = ("░" * (slots - filled)) + ("█" * filled)
        right = "░" * slots
    return f"{left}│{right}"


def init_session_state() -> None:
    if "market_cache" not in st.session_state:
        st.session_state.market_cache = {}
    if "stop_requested" not in st.session_state:
        st.session_state.stop_requested = False
    if "last_scan_status" not in st.session_state:
        st.session_state.last_scan_status = "IDLE"
    if "watchlist_tickers" not in st.session_state:
        st.session_state.watchlist_tickers = list(DEFAULT_WATCHLIST)
    if "watchlist_live_cache" not in st.session_state:
        st.session_state.watchlist_live_cache = {}


def get_valid_cache_entry(market_id: str, timeframe: str) -> Optional[Dict[str, Any]]:
    key = f"{market_id}_{timeframe}"
    entry = st.session_state.market_cache.get(key)
    if not entry:
        return None
    if time.time() > entry["expires_at"]:
        del st.session_state.market_cache[key]
        return None
    return entry


def set_cache_entry(
    market_id: str,
    timeframe: str,
    responses: List[Dict[str, Any]],
    incidents: List[Dict[str, str]],
) -> None:
    key = f"{market_id}_{timeframe}"
    now = time.time()
    st.session_state.market_cache[key] = {
        "key": key,
        "market": market_id,
        "timeframe": timeframe,
        "responses": responses,
        "incidents": incidents,
        "cached_at": now,
        "expires_at": now + CACHE_TTL_SECONDS,
    }


def get_cached_responses_for_watchlist(
    tickers: List[str], preferred_timeframe: str
) -> Dict[str, tuple[Dict[str, Any], str]]:
    """Busca en todo el caché vigente las series más recientes para cada ticker de la Watchlist."""
    if not tickers:
        return {}
    wanted = {t.upper() for t in tickers}
    now = time.time()
    valid_entries: List[Dict[str, Any]] = []
    for key in list(st.session_state.market_cache.keys()):
        entry = st.session_state.market_cache[key]
        if now > entry["expires_at"]:
            del st.session_state.market_cache[key]
        else:
            valid_entries.append(entry)

    valid_entries.sort(
        key=lambda e: (1 if e["timeframe"] == preferred_timeframe else 0, e["cached_at"]),
        reverse=True,
    )

    found: Dict[str, tuple[Dict[str, Any], str]] = {}

    # Priorizar respuestas obtenidas específicamente en tiempo real desde el visor del Watchlist
    live_entries: List[Dict[str, Any]] = []
    live_cache = st.session_state.get("watchlist_live_cache")
    if isinstance(live_cache, dict):
        for k in list(live_cache.keys()):
            entry = live_cache[k]
            if not isinstance(entry, dict) or "expires_at" not in entry or now > entry["expires_at"]:
                del live_cache[k]
            else:
                live_entries.append(entry)

    live_entries.sort(
        key=lambda e: (1 if e["timeframe"] == preferred_timeframe else 0, e["cached_at"]),
        reverse=True,
    )
    for entry in live_entries:
        res = entry["response"]
        upper = res["ticker"].upper()
        if upper in wanted and upper not in found:
            found[upper] = (res, "WATCHLIST")

    for entry in valid_entries:
        for res in entry["responses"]:
            upper = res["ticker"].upper()
            if upper in wanted and upper not in found:
                found[upper] = (res, entry["market"])
    return found


def infer_origin_market(ticker: str, fallback: str = "SP500") -> str:
    upper = ticker.upper()
    if any(t["ticker"].upper() == upper for t in IBEX_35_TICKERS):
        return "IBEX35"
    if any(t["ticker"].upper() == upper for t in DAX_40_TICKERS):
        return "DAX"
    if any(t["ticker"].upper() == upper for t in SP500_TICKERS):
        return "SP500"
    return fallback


def get_all_cached_platform_responses(
    preferred_timeframe: str,
) -> Dict[str, tuple[Dict[str, Any], str]]:
    """Agrega todas las respuestas vigentes de toda la plataforma en caché."""
    now = time.time()
    valid_entries: List[Dict[str, Any]] = []
    for key in list(st.session_state.market_cache.keys()):
        entry = st.session_state.market_cache[key]
        if now > entry["expires_at"]:
            del st.session_state.market_cache[key]
        else:
            valid_entries.append(entry)

    valid_entries.sort(
        key=lambda e: (1 if e["timeframe"] == preferred_timeframe else 0, e["cached_at"]),
        reverse=True,
    )

    merged: Dict[str, tuple[Dict[str, Any], str]] = {}
    for entry in valid_entries:
        for res in entry["responses"]:
            upper = res["ticker"].upper()
            if upper not in merged:
                orig_mkt = infer_origin_market(res["ticker"], entry["market"])
                merged[upper] = (res, orig_mkt)

    live_cache = st.session_state.get("watchlist_live_cache")
    if isinstance(live_cache, dict):
        live_entries: List[Dict[str, Any]] = []
        for k in list(live_cache.keys()):
            entry = live_cache[k]
            if not isinstance(entry, dict) or "expires_at" not in entry or now > entry["expires_at"]:
                del live_cache[k]
            else:
                live_entries.append(entry)
        live_entries.sort(
            key=lambda e: (1 if e["timeframe"] == preferred_timeframe else 0, e["cached_at"]),
            reverse=True,
        )
        for entry in live_entries:
            res = entry["response"]
            upper = res["ticker"].upper()
            if entry.get("timeframe") == preferred_timeframe or upper not in merged:
                merged[upper] = (res, infer_origin_market(res["ticker"], "WATCHLIST"))

    return merged


def cache_platform_global_results(
    results: List[Dict[str, Any]],
    incidents: List[Dict[str, str]],
    timeframe: str,
) -> None:
    """Distribuye los resultados del escaneo global (580 acciones) en los cachés por índice."""
    ibex_set = {t["ticker"].upper() for t in IBEX_35_TICKERS}
    dax_set = {t["ticker"].upper() for t in DAX_40_TICKERS}
    sp_set = {t["ticker"].upper() for t in SP500_TICKERS}

    ibex_res: List[Dict[str, Any]] = []
    dax_res: List[Dict[str, Any]] = []
    sp_res: List[Dict[str, Any]] = []
    for r in results:
        u = r["ticker"].upper()
        if u in ibex_set:
            ibex_res.append(r)
        elif u in dax_set:
            dax_res.append(r)
        elif u in sp_set:
            sp_res.append(r)

    ibex_inc = [i for i in incidents if i["ticker"].upper() in ibex_set]
    dax_inc = [i for i in incidents if i["ticker"].upper() in dax_set]
    sp_inc = [i for i in incidents if i["ticker"].upper() in sp_set]

    set_cache_entry("IBEX35", timeframe, ibex_res, ibex_inc)
    set_cache_entry("DAX", timeframe, dax_res, dax_inc)
    set_cache_entry("SP500", timeframe, sp_res, sp_inc)
    set_cache_entry("EUROPE", timeframe, ibex_res + dax_res, ibex_inc + dax_inc)


def evaluate_cached_market(
    responses: List[Dict[str, Any]],
    ticker_info_map: Dict[str, Dict[str, str]],
    market_id: str,
    proximity_threshold_pct: float,
) -> tuple[List[Dict[str, Any]], float]:
    t0 = time.perf_counter()
    rows: List[Dict[str, Any]] = []
    fallback_symbol = str(MARKETS_METADATA[market_id]["currencySymbol"])

    for res in responses:
        ticker = res["ticker"]
        info = ticker_info_map.get(ticker) or ticker_info_map.get(ticker.upper())
        if not info:
            continue

        valid_candles = sanitize_candles(res["candles"])
        if not valid_candles:
            continue

        last_c = valid_candles[-1]
        prev_c = valid_candles[-2] if len(valid_candles) >= 2 else last_c
        price = last_c.close
        prev_close = res.get("previous_close") or prev_c.close
        change_pct = ((price - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0

        eval_out = evaluate_pullback_signals(
            res["candles"],
            proximity_threshold_pct=proximity_threshold_pct,
            short_period=SMA_SHORT_PERIOD,
            long_period=SMA_LONG_PERIOD,
        )

        recent_vols = [c.volume for c in valid_candles[-21:-1] if c.volume > 0]
        avg_vol = sum(recent_vols) / len(recent_vols) if recent_vols else 0.0
        vol_ratio = (last_c.volume / avg_vol) if (avg_vol > 0 and last_c.volume > 0) else 1.0
        symbol = infer_currency_symbol(ticker, fallback_symbol)

        prox_50 = bool(getattr(eval_out, "proximity_match_50", False))
        prox_200 = bool(getattr(eval_out, "proximity_match_200", False))
        bounce_50 = bool(getattr(eval_out, "bounce_match_50", False))
        bounce_200 = bool(getattr(eval_out, "bounce_match_200", False))
        is_macd_cross = bool(getattr(eval_out, "is_macd_bullish_cross", False))
        macd_pb_50 = bool(
            getattr(
                eval_out,
                "macd_pullback_match_50",
                (prox_50 or bounce_50) and is_macd_cross,
            )
        )
        macd_pb_200 = bool(
            getattr(
                eval_out,
                "macd_pullback_match_200",
                (prox_200 or bounce_200) and is_macd_cross,
            )
        )

        stat_bounce = getattr(eval_out, "statistical_bounce", None)
        if stat_bounce is None:
            stat_bounce = empty_statistical_bounce()

        macd_prob = getattr(eval_out, "macd_probability", None)
        if macd_prob is None:
            macd_prob = empty_macd_probability()

        rows.append(
            {
                "ticker": ticker,
                "yahoo_url": f"https://finance.yahoo.com/quote/{ticker}",
                "name": info["name"],
                "sector": info["sector"],
                "market_id": market_id,
                "currency": symbol,
                "price": price,
                "open": last_c.open,
                "high": last_c.high,
                "low": last_c.low,
                "change_pct": change_pct,
                "sma_50": getattr(eval_out, "sma_50", None),
                "sma_200": getattr(eval_out, "sma_200", None),
                "dist_50": getattr(eval_out, "distance_sma_50_pct", None),
                "dist_200": getattr(eval_out, "distance_sma_200_pct", None),
                "prox_50": prox_50,
                "prox_200": prox_200,
                "bounce_50": bounce_50,
                "bounce_200": bounce_200,
                "macd_pullback_50": macd_pb_50,
                "macd_pullback_200": macd_pb_200,
                "diag_50": eval_out.diagnostics_50,
                "diag_200": eval_out.diagnostics_200,
                "rsi_14": getattr(eval_out, "rsi_14", None),
                "atr_14": getattr(eval_out, "atr_14", None),
                "atr_dist_50": getattr(eval_out, "atr_distance_50", None),
                "atr_dist_200": getattr(eval_out, "atr_distance_200", None),
                "macd_line": getattr(eval_out, "macd_line", None),
                "macd_signal": getattr(eval_out, "macd_signal", None),
                "macd_histogram": getattr(eval_out, "macd_histogram", None),
                "is_macd_bullish_cross": is_macd_cross,
                "is_macd_bullish": bool(getattr(eval_out, "is_macd_bullish", False)),
                "is_golden_cross": bool(getattr(eval_out, "is_golden_cross", False)),
                "backtest": eval_out.backtest,
                "stat_bounce": stat_bounce,
                "macd_prob": macd_prob,
                "candles": valid_candles,
                "volume_ratio": vol_ratio,
                "valid_candles": getattr(eval_out, "valid_candles_count", len(valid_candles)),
                "raw_candles": len(res["candles"]),
            }
        )

    elapsed_ms = max(0.1, round((time.perf_counter() - t0) * 1000.0, 2))
    return rows, elapsed_ms


def get_min_atr_dist(row: Dict[str, Any], sma_filter_label: str) -> Optional[float]:
    d50 = row["atr_dist_50"]
    d200 = row["atr_dist_200"]
    if sma_filter_label == "SMA 50":
        return d50
    if sma_filter_label == "SMA 200":
        return d200
    if d50 is not None and d200 is not None:
        return d50 if abs(d50) <= abs(d200) else d200
    return d50 if d50 is not None else d200


def get_strategy_mode(label: str) -> str:
    if label.startswith("Modo A"):
        return "PROXIMITY"
    if label.startswith("Modo B"):
        return "BOUNCE"
    if label.startswith("Modo C"):
        return "PULLBACK_MACD"
    if label.startswith("Modo D"):
        return "STATISTICAL_AGENT"
    if label.startswith("Modo F"):
        return "OPTIONS_GEX"
    return "MACD_PROBABILITY"


def get_strategy_matches(row: Dict[str, Any], strategy_mode: str) -> tuple[bool, bool]:
    if strategy_mode == "PROXIMITY":
        return bool(row["prox_50"]), bool(row["prox_200"])
    if strategy_mode == "BOUNCE":
        return bool(row["bounce_50"]), bool(row["bounce_200"])
    if strategy_mode == "STATISTICAL_AGENT":
        sb = row.get("stat_bounce") or empty_statistical_bounce()
        has_prob = sb.composite_prob_5_pct >= 55.0
        return has_prob and bool(row["prox_50"] or row["bounce_50"]), has_prob and bool(
            row["prox_200"] or row["bounce_200"]
        )
    if strategy_mode == "MACD_PROBABILITY":
        mp = row.get("macd_prob") or empty_macd_probability()
        has_prob = mp.horizon_5.empirical_up_prob_pct >= 55.0
        return has_prob and bool(row["prox_50"] or row["bounce_50"]), has_prob and bool(
            row["prox_200"] or row["bounce_200"]
        )
    return bool(row["macd_pullback_50"]), bool(row["macd_pullback_200"])


STAT_MODEL_OPTIONS = {
    "COMPOSITE": {
        "label": "Compuesto Bayesiano (%)",
        "desc": "45% Bayes empírico + 25% Z-Score + 30% soporte técnico",
    },
    "EMPIRICAL": {
        "label": "Bayes Empírico Histórico (%)",
        "desc": "Posterior Beta(2,2) de rebotes históricos similares",
    },
    "ZSCORE": {
        "label": "Reversión Z-Score Φ(-Z) (%)",
        "desc": "Probabilidad normal acumulada de retorno a la media de 20 velas",
    },
    "WILSON_95": {
        "label": "Cota Conservadora Wilson 95% (%)",
        "desc": "Límite inferior del intervalo de confianza al 95% ajustado por n",
    },
}

MACD_PROB_METRIC_OPTIONS = {
    "EMPIRICAL_JOINT": {
        "label": "Síntesis Punto 1 + 2 (%)",
        "desc": "Probabilidad empírica Bayes Beta(2,2) combinando cruce MACD, cruce < 0 y divergencia alcista",
    },
    "RAW_EMPIRICAL": {
        "label": "Prob. Empírica Pura (%)",
        "desc": "Frecuencia empírica histórica directa de cierre alcista tras el régimen MACD condicional activo",
    },
    "BELOW_ZERO_CROSS": {
        "label": "Cruce Alcista < 0 (%)",
        "desc": "Distribución condicional histórica exclusiva de cruces alcistas MACD con MACD < 0",
    },
    "DIVERGENCE": {
        "label": "Divergencia Alcista (%)",
        "desc": "Distribución condicional histórica de divergencias alcistas con mínimo MACD < 0",
    },
}

MACD_CONDITION_OPTIONS = {
    "ALL": "Todas las acciones",
    "JOINT_SIGNALS": "Cruce < 0 y/o Divergencia",
    "BELOW_ZERO_CROSS": "Solo Cruce alcista < 0",
    "DIVERGENCE": "Solo Divergencia alcista",
}


def build_excel_es_csv(
    rows: List[Dict[str, Any]],
    market_id: str,
    timeframe: str,
    stat_model: str = "COMPOSITE",
    stat_horizon: int = 5,
    macd_metric: str = "EMPIRICAL_JOINT",
    macd_horizon: int = 5,
) -> bytes:
    def fmt_es(val: Optional[float]) -> str:
        if val is None:
            return ""
        return f"{val:.2f}".replace(".", ",")

    headers = [
        "Ticker",
        "Nombre",
        "Sector",
        "Mercado",
        "Temporalidad",
        "Precio",
        "Variacion %",
        "SMA 50",
        "Dist. SMA 50 %",
        "SMA 200",
        "Dist. SMA 200 %",
        "RSI 14",
        "MACD (12,26,9)",
        "MACD Senal",
        "MACD Histograma",
        "Cruce MACD",
        "ATR 14",
        "Golden Cross",
        "Volumen Relativo",
        "Prob. Rebote (%)",
        "Bayes Empirico (%)",
        "Wilson 95% (%)",
        "Reversion Z-Score (%)",
        "Z-Score (20)",
        "Retorno Esperado (%)",
        "Confianza Estadistica",
        "Prob. MACD (%)",
        "Emp. Pura MACD (%)",
        "Regimen MACD",
        "Velas Validas",
        "Media Objetivo",
    ]
    lines = [";".join(headers)]
    for r in rows:
        macd_status = (
            "CRUCE AL ALZA"
            if r["is_macd_bullish_cross"]
            else ("ALCISTA" if r["is_macd_bullish"] else "BAJISTA")
        )
        sb = r.get("stat_bounce") or empty_statistical_bounce()
        h_stats = get_statistical_horizon_stats(sb, stat_horizon)
        prob_active = get_statistical_probability_pct(sb, stat_model, stat_horizon)
        mp = r.get("macd_prob") or empty_macd_probability()
        mp_h = get_macd_horizon_probability(mp, macd_horizon)
        mp_prob = get_macd_probability_pct(mp, macd_metric, macd_horizon)
        lines.append(
            ";".join(
                [
                    r["ticker"],
                    f'"{r["name"].replace(chr(34), chr(34)*2)}"',
                    f'"{r["sector"]}"',
                    str(r.get("market_id") or market_id),
                    timeframe,
                    fmt_es(r["price"]),
                    fmt_es(r["change_pct"]),
                    fmt_es(r["sma_50"]),
                    fmt_es(r["dist_50"]),
                    fmt_es(r["sma_200"]),
                    fmt_es(r["dist_200"]),
                    fmt_es(r["rsi_14"]),
                    fmt_es(r["macd_line"]),
                    fmt_es(r["macd_signal"]),
                    fmt_es(r["macd_histogram"]),
                    macd_status,
                    fmt_es(r["atr_14"]),
                    "SI" if r["is_golden_cross"] else "NO",
                    fmt_es(r["volume_ratio"]),
                    fmt_es(prob_active),
                    fmt_es(h_stats.bayesian_prob_pct),
                    fmt_es(h_stats.wilson_lower_95_pct),
                    fmt_es(sb.z_score_reversion_prob_pct),
                    fmt_es(sb.z_score_20),
                    fmt_es(h_stats.avg_return_pct),
                    sb.confidence_label,
                    fmt_es(mp_prob),
                    fmt_es(mp_h.raw_empirical_up_pct),
                    f'"{mp.active_regime_label}"',
                    str(r["valid_candles"]),
                    r["media_badge"],
                ]
            )
        )
    content = "\ufeff" + "\r\n".join(lines)
    return content.encode("utf-8")


def render_ohlc_chart(
    target: Dict[str, Any],
    threshold_pct: float,
    chart_key: Optional[str] = None,
) -> None:
    candles = target["candles"]
    if len(candles) < 2:
        st.caption("No hay suficientes velas válidas para el gráfico.")
        return

    closes = [c.close for c in candles]
    sma50_all = calculate_sma_series(closes, SMA_SHORT_PERIOD)
    sma200_all = calculate_sma_series(closes, SMA_LONG_PERIOD)
    macd_all, sig_all, hist_all = calculate_macd_series(closes)

    tail = min(100, len(candles))
    sl_candles = candles[-tail:]
    sl_sma50 = sma50_all[-tail:]
    sl_sma200 = sma200_all[-tail:]
    sl_macd = macd_all[-tail:]
    sl_sig = sig_all[-tail:]
    sl_hist = hist_all[-tail:]
    dates = [
        datetime.fromtimestamp(c.timestamp / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        for c in sl_candles
    ]

    if go is not None and make_subplots is not None:
        fig = make_subplots(
            rows=2,
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.06,
            row_heights=[0.72, 0.28],
        )
        fig.add_trace(
            go.Candlestick(
                x=dates,
                open=[c.open for c in sl_candles],
                high=[c.high for c in sl_candles],
                low=[c.low for c in sl_candles],
                close=[c.close for c in sl_candles],
                name=target["ticker"],
                increasing_line_color="#10B981",
                decreasing_line_color="#EF4444",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=sl_sma50,
                mode="lines",
                name="SMA 50",
                line=dict(color="#1D4ED8", width=1.8),
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=sl_sma200,
                mode="lines",
                name="SMA 200",
                line=dict(color="#4338CA", width=1.8),
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Bar(
                x=dates,
                y=sl_hist,
                name="Histograma MACD",
                marker_color=[
                    "rgba(16, 185, 129, 0.5)" if (v is not None and v >= 0) else "rgba(239, 68, 68, 0.5)"
                    for v in sl_hist
                ],
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=sl_macd,
                mode="lines",
                name="MACD (12,26)",
                line=dict(color="#0F766E", width=1.6),
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=sl_sig,
                mode="lines",
                name="Señal (9)",
                line=dict(color="#F59E0B", width=1.4),
            ),
            row=2,
            col=1,
        )
        fig.update_layout(
            height=480,
            margin=dict(l=10, r=10, t=24, b=10),
            xaxis_rangeslider_visible=False,
            template="plotly_white",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        if chart_key and "key" in inspect.signature(st.plotly_chart).parameters:
            st.plotly_chart(fig, use_container_width=True, key=chart_key)
        else:
            st.plotly_chart(fig, use_container_width=True)
    else:
        chart_df = pd.DataFrame(
            {
                "Fecha": dates,
                "Cierre": [c.close for c in sl_candles],
                "SMA 50": sl_sma50,
                "SMA 200": sl_sma200,
            }
        ).set_index("Fecha")
        st.line_chart(chart_df)


def render_options_gex_panel() -> None:
    """Renderiza el flujo completo de 4 bloques del Modo F: Agente de Opciones (GEX SPX/SPY)."""
    if "options_chain_cache" not in st.session_state:
        st.session_state.options_chain_cache = {}
    if "options_last_errors" not in st.session_state:
        st.session_state.options_last_errors = {}

    with st.container(border=True):
        st.markdown("#### Modo F · Agente Cuantitativo de Opciones y Gamma Exposure (GEX)")
        st.caption(
            "Posicionamiento estimado de dealers (market makers) en el índice S&P 500 (**SPX** o su proxy líquido **SPY**) "
            "mediante fuentes públicas gratuitas (Cboe Delayed Quotes API con respaldo Yahoo Finance / yfinance)."
        )

        oc1, oc2, oc3, oc4 = st.columns([1.1, 1.6, 0.9, 1.1])
        with oc1:
            underlying = st.selectbox(
                "Subyacente",
                options=["SPX", "SPY"],
                format_func=lambda x: "SPX (Índice)" if x == "SPX" else "SPY (ETF Proxy)",
                key="options_underlying_select",
            )
        with oc2:
            convention = st.selectbox(
                "Convención Dealer",
                options=["STANDARD_LONG_CALL_SHORT_PUT", "SHORT_CALL_LONG_PUT"],
                format_func=lambda x: (
                    "Estándar: Long Call (+) / Short Put (-)"
                    if x == "STANDARD_LONG_CALL_SHORT_PUT"
                    else "Inversa: Short Call (-) / Long Put (+)"
                ),
                key="options_convention_select",
            )
        with oc3:
            strike_window = st.selectbox(
                "Rango ±Spot",
                options=[5.0, 8.0, 12.0],
                index=1,
                format_func=lambda x: f"±{int(x)}%",
                key="options_window_select",
            )
        with oc4:
            st.write("")
            fetch_clicked = st.button(
                f"Actualizar {underlying}",
                type="primary",
                use_container_width=True,
                key="options_fetch_btn",
            )

        expiry_labels = {
            "ALL": "Todas",
            "0DTE": "0DTE",
            "1D": "1D",
            "2D": "2D",
            "3D": "3D",
            "4D": "4D",
            "5D": "5D",
            "1W": "1W",
            "MONTHLY": "Mensuales (>7D)",
        }
        expiry_filter = st.radio(
            "Horizonte de Tiempo / Vencimientos",
            options=["ALL", "0DTE", "1D", "2D", "3D", "4D", "5D", "1W", "MONTHLY"],
            format_func=lambda x: expiry_labels[x],
            horizontal=True,
            key="options_expiry_select",
        )

    cached_entry = st.session_state.options_chain_cache.get(underlying)
    is_cache_fresh = (
        cached_entry is not None
        and (time.time() * 1000.0 - float(cached_entry.get("fetched_at_ms", 0))) < CACHE_TTL_SECONDS * 1000.0
    )
    last_err = st.session_state.options_last_errors.get(underlying)

    if fetch_clicked or (not is_cache_fresh and last_err is None):
        with st.spinner(f"Consultando cadena pública gratuita de {underlying} (Cboe / Yahoo Finance)..."):
            try:
                dataset = fetch_public_options_chain(underlying)
                st.session_state.options_chain_cache[underlying] = dataset
                st.session_state.options_last_errors.pop(underlying, None)
                cached_entry = dataset
                last_err = None
            except Exception as exc:
                last_err = str(exc)
                st.session_state.options_last_errors[underlying] = last_err

    if last_err and not cached_entry:
        st.error(
            f"No se pudo descargar la cadena pública real de {underlying}: {last_err}. "
            "No se inventan valores sintéticos de OI ni griegas."
        )
    elif cached_entry is not None:
        effective_underlying = str(cached_entry.get("underlying") or underlying)
        analysis = compute_options_gex_analysis(
            cached_entry["contracts"],
            float(cached_entry["spot_price"]),
            effective_underlying,
            expiry_filter=expiry_filter,
            convention=convention,
            strike_window_pct=float(strike_window),
        )
        summary = analysis.summary
        if summary.valid_contracts_used == 0:
            exps_avail = cached_entry.get("expirations_available") or []
            next_exp = exps_avail[0] if exps_avail else "N/D"
            st.info(
                f"Sin vencimientos activos en el horizonte `{expiry_filter}`. "
                f"Próximo vencimiento real disponible en la cadena: `{next_exp}`. "
                "No se inventan contratos fuera de mercado; selecciona `1W` o `Todas` para inspeccionarlo."
            )

        # 1. RESUMEN EJECUTIVO Y RÉGIMEN DE GAMMA
        st.markdown("##### 1. Resumen Ejecutivo y Régimen de Gamma")
        regime_label = (
            "Gamma Neto Positivo (Amortiguación / Mean Reversion)"
            if summary.gamma_regime == "POSITIVE"
            else (
                "Gamma Neto Negativo (Mayor Volatilidad / Tendencia)"
                if summary.gamma_regime == "NEGATIVE"
                else "Gamma Neto Neutral"
            )
        )
        proxy_note = ""
        if cached_entry.get("proxy_for_underlying"):
            proxy_note = f" (Proxy líquido de {cached_entry['proxy_for_underlying']})"
        st.caption(
            f"Subyacente: **{effective_underlying}{proxy_note}** · "
            f"Marca de tiempo: **{cached_entry['data_timestamp_iso']}** · "
            f"Fuente: **{cached_entry['source_label']}** · "
            f"Régimen: **{regime_label}**"
        )

        ratio_note = ""
        if cached_entry.get("spx_spy_ratio") and cached_entry.get("counterpart_spot"):
            ratio_note = (
                f" | Conversión observada SPX/SPY = `{cached_entry['spx_spy_ratio']:.4f}×` "
                f"({cached_entry['counterpart_ticker']}: `{cached_entry['counterpart_spot']:.2f}`)"
            )
        st.warning(
            f"**Frescura / Latencia:** {cached_entry['latency_notice']} "
            f"{cached_entry['gamma_source_note']}{ratio_note}"
        )

        om1, om2, om3, om4, om5, om6 = st.columns(6)
        om1.metric(f"Spot {summary.underlying}", f"${summary.spotPrice if hasattr(summary, 'spotPrice') else summary.spot_price:,.2f}")
        om2.metric("GEX Neto Total (1%)", format_gex_currency(summary.net_gex_total))
        om3.metric(
            "Gamma Flip",
            f"${summary.gamma_flip:,.1f}" if summary.gamma_flip is not None else "Fuera ±15%",
        )
        om4.metric(
            "Call Wall",
            f"${summary.call_wall:,.0f}" if summary.call_wall is not None else "—",
        )
        om5.metric(
            "Put Wall",
            f"${summary.put_wall:,.0f}" if summary.put_wall is not None else "—",
        )
        om6.metric(
            "Peso 0DTE vs Mens.",
            f"{summary.dte0_share_pct:.1f}% / {summary.monthly_share_pct:.1f}%",
        )

        if summary.omitted_contracts_count > 0 or cached_entry.get("missing_details"):
            with st.expander(
                f"Auditoría de datos gratuitos: {summary.valid_contracts_used} contratos usados · "
                f"{summary.omitted_contracts_count} omitidos sin inventar valores"
            ):
                st.write(
                    f"- Gamma directa: `{summary.contracts_with_direct_gamma}` contratos · "
                    f"Gamma Black-Scholes desde IV: `{summary.contracts_with_bs_gamma}` contratos."
                )
                for msg in cached_entry.get("missing_details", []):
                    st.write(f"- {msg}")

        # 2. TABLA DE DATOS
        st.markdown(f"##### 2. Tabla de Datos · Strikes alrededor del Spot (±{int(strike_window)}%)")
        table_records = []
        for r in analysis.visible_strikes:
            flags = []
            if r.is_closest_to_spot:
                flags.append("Spot")
            if r.is_closest_to_flip:
                flags.append("Flip")
            if r.is_call_wall:
                flags.append("Call Wall")
            if r.is_put_wall:
                flags.append("Put Wall")
            table_records.append(
                {
                    "Nivel": " · ".join(flags) if flags else "—",
                    "Strike": round(r.strike, 2),
                    "Dist. Spot %": round(r.distance_from_spot_pct, 2),
                    "GEX Call ($)": round(r.call_gex_signed, 0),
                    "GEX Put ($)": round(r.put_gex_signed, 0),
                    "GEX Neto ($)": round(r.net_gex, 0),
                    "OI Call": r.call_oi,
                    "OI Put": r.put_oi,
                    "Volumen": r.call_volume + r.put_volume,
                }
            )
        if table_records:
            st.dataframe(
                pd.DataFrame(table_records),
                use_container_width=True,
                hide_index=True,
                height=340,
            )
        else:
            st.info("Sin strikes válidos dentro de la ventana seleccionada.")

        # 3. GRÁFICO DEL GAMMA DEL MERCADO (4 DISEÑOS ELEGIBLES)
        st.markdown("##### 3. Gráfico del Gamma del Mercado (GEX por Strike)")
        chart_design_labels = {
            "VERTICAL_BARS": "Columnas Verticales (GEX Neto)",
            "CUMULATIVE_CURVE": "Curva & Gamma Flip (Área)",
            "MIRROR_PROFILE": "Calls (+) vs Puts (-)",
            "HORIZONTAL_LADDER": "Escalera Horizontal",
        }
        chart_design = st.radio(
            "Diseño del Gráfico GEX",
            options=["VERTICAL_BARS", "CUMULATIVE_CURVE", "MIRROR_PROFILE", "HORIZONTAL_LADDER"],
            format_func=lambda x: chart_design_labels[x],
            horizontal=True,
            key="options_chart_mode_radio",
        )
        if analysis.visible_strikes and go is not None:
            fig = go.Figure()
            strikes_x = [r.strike for r in analysis.visible_strikes]

            if chart_design == "HORIZONTAL_LADDER":
                net_vals = [r.net_gex / 1e6 for r in analysis.visible_strikes]
                colors = ["#059669" if v >= 0 else "#DC2626" for v in net_vals]
                fig.add_trace(
                    go.Bar(
                        y=strikes_x,
                        x=net_vals,
                        orientation="h",
                        marker_color=colors,
                        name="GEX Neto ($M)",
                    )
                )
                fig.add_hline(
                    y=summary.spot_price,
                    line_dash="dash",
                    line_color="#0F172A",
                    annotation_text=f"Spot {summary.spot_price:.2f}",
                    annotation_position="top right",
                )
                if summary.gamma_flip is not None:
                    fig.add_hline(
                        y=summary.gamma_flip,
                        line_dash="dot",
                        line_color="#4338CA",
                        annotation_text=f"Gamma Flip {summary.gamma_flip:.1f}",
                        annotation_position="bottom right",
                    )
                if summary.call_wall is not None:
                    fig.add_hline(
                        y=summary.call_wall,
                        line_dash="dot",
                        line_color="#059669",
                        annotation_text=f"Call Wall {summary.call_wall:.0f}",
                        annotation_position="top left",
                    )
                if summary.put_wall is not None:
                    fig.add_hline(
                        y=summary.put_wall,
                        line_dash="dot",
                        line_color="#DC2626",
                        annotation_text=f"Put Wall {summary.put_wall:.0f}",
                        annotation_position="bottom left",
                    )
                fig.update_layout(
                    height=520,
                    template="plotly_white",
                    xaxis_title="GEX Neto ($ Millones por 1% Spot)",
                    yaxis_title=f"Strike ({summary.underlying})",
                    margin=dict(l=16, r=24, t=28, b=16),
                )
            else:
                if chart_design == "VERTICAL_BARS":
                    net_vals = [r.net_gex / 1e6 for r in analysis.visible_strikes]
                    colors = ["#059669" if v >= 0 else "#DC2626" for v in net_vals]
                    fig.add_trace(
                        go.Bar(
                            x=strikes_x,
                            y=net_vals,
                            marker_color=colors,
                            name="GEX Neto ($M)",
                        )
                    )
                elif chart_design == "MIRROR_PROFILE":
                    fig.add_trace(
                        go.Bar(
                            x=strikes_x,
                            y=[r.call_gex_signed / 1e6 for r in analysis.visible_strikes],
                            marker_color="rgba(5, 150, 105, 0.72)",
                            name="Call GEX ($M)",
                        )
                    )
                    fig.add_trace(
                        go.Bar(
                            x=strikes_x,
                            y=[r.put_gex_signed / 1e6 for r in analysis.visible_strikes],
                            marker_color="rgba(220, 38, 38, 0.72)",
                            name="Put GEX ($M)",
                        )
                    )
                    fig.add_trace(
                        go.Scatter(
                            x=strikes_x,
                            y=[r.net_gex / 1e6 for r in analysis.visible_strikes],
                            mode="lines+markers",
                            line=dict(color="#0F172A", width=2),
                            marker=dict(size=4, color="#0F172A"),
                            name="GEX Neto ($M)",
                        )
                    )
                    fig.update_layout(barmode="overlay")
                else:
                    # CUMULATIVE_CURVE
                    s_min = min(strikes_x)
                    s_max = max(strikes_x)
                    margin_s = max(1e-6, (s_max - s_min) * 0.04)
                    curve_pts = [
                        p
                        for p in (analysis.gamma_curve or [])
                        if (s_min - margin_s) <= p.spot <= (s_max + margin_s)
                    ]
                    if len(curve_pts) < 4:
                        curve_pts = list(analysis.gamma_curve or [])
                    if curve_pts:
                        cx = [p.spot for p in curve_pts]
                        cy = [p.net_gex / 1e6 for p in curve_pts]
                        cy_pos = [max(0.0, v) for v in cy]
                        cy_neg = [min(0.0, v) for v in cy]
                        fig.add_trace(
                            go.Scatter(
                                x=cx,
                                y=cy_pos,
                                mode="lines",
                                line=dict(width=0),
                                fill="tozeroy",
                                fillcolor="rgba(5, 150, 105, 0.20)",
                                name="Zona Gamma (+)",
                                hoverinfo="skip",
                            )
                        )
                        fig.add_trace(
                            go.Scatter(
                                x=cx,
                                y=cy_neg,
                                mode="lines",
                                line=dict(width=0),
                                fill="tozeroy",
                                fillcolor="rgba(220, 38, 38, 0.20)",
                                name="Zona Gamma (-)",
                                hoverinfo="skip",
                            )
                        )
                        fig.add_trace(
                            go.Scatter(
                                x=cx,
                                y=cy,
                                mode="lines",
                                line=dict(color="#1E293B", width=2.4),
                                name="Perfil Curvo GEX ($M)",
                            )
                        )
                        if summary.gamma_flip is not None:
                            fig.add_trace(
                                go.Scatter(
                                    x=[summary.gamma_flip],
                                    y=[0.0],
                                    mode="markers",
                                    marker=dict(
                                        size=10,
                                        color="#4338CA",
                                        line=dict(color="#FFFFFF", width=2),
                                    ),
                                    name=f"Cruce Gamma Flip ({summary.gamma_flip:.1f})",
                                )
                            )

                fig.add_hline(y=0.0, line_color="#64748B", line_width=1.2)
                fig.add_vline(
                    x=summary.spot_price,
                    line_dash="dash",
                    line_color="#0F172A",
                    annotation_text=f"Spot {summary.spot_price:.2f}",
                    annotation_position="top right",
                )
                if summary.gamma_flip is not None:
                    fig.add_vline(
                        x=summary.gamma_flip,
                        line_dash="dot",
                        line_color="#4338CA",
                        annotation_text=f"Flip {summary.gamma_flip:.1f}",
                        annotation_position="top left",
                    )
                if summary.call_wall is not None:
                    fig.add_vline(
                        x=summary.call_wall,
                        line_dash="dot",
                        line_color="#059669",
                        annotation_text=f"Call Wall {summary.call_wall:.0f}",
                        annotation_position="bottom right",
                    )
                if summary.put_wall is not None:
                    fig.add_vline(
                        x=summary.put_wall,
                        line_dash="dot",
                        line_color="#DC2626",
                        annotation_text=f"Put Wall {summary.put_wall:.0f}",
                        annotation_position="bottom left",
                    )

                fig.update_layout(
                    height=470,
                    template="plotly_white",
                    xaxis_title=f"Strike / Nivel Subyacente ({summary.underlying})",
                    yaxis_title="GEX ($ Millones por 1% Spot)",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                    margin=dict(l=16, r=24, t=42, b=16),
                )

            st.plotly_chart(fig, use_container_width=True, key="options_gex_plotly")
        elif analysis.visible_strikes:
            st.bar_chart(
                pd.DataFrame(
                    {
                        "Strike": [r.strike for r in analysis.visible_strikes],
                        "GEX Neto ($M)": [r.net_gex / 1e6 for r in analysis.visible_strikes],
                    }
                ).set_index("Strike")
            )

        # 4. LECTURA OPERATIVA Y RIESGOS
        st.markdown("##### 4. Lectura Operativa y Riesgos")
        rcol1, rcol2, rcol3 = st.columns(3)
        with rcol1:
            st.markdown("**Hecho / Dato Observado**")
            st.write(
                f"Contratos válidos: `{summary.valid_contracts_used}` ({summary.underlying}). "
                f"Spot: `${summary.spot_price:,.2f}` | Call Wall: `{summary.call_wall}` | Put Wall: `{summary.put_wall}`. "
                f"Peso 0DTE: `{summary.dte0_share_pct:.1f}%` frente a `{summary.monthly_share_pct:.1f}%` (>7 DTE)."
            )
        with rcol2:
            st.markdown("**Supuesto de Cálculo**")
            conv_txt = (
                "Dealers netos largos en Calls (+) y cortos en Puts (-)"
                if convention == "STANDARD_LONG_CALL_SHORT_PUT"
                else "Dealers netos cortos en Calls (-) y largos en Puts (+)"
            )
            st.write(
                f"Fórmula `GEX_K = Γ_K × OI_K × 100 × S² × 0.01` bajo convención: *{conv_txt}*. "
                "El Open Interest proviene del cierre anterior (EOD) sin visibilidad directa del agresor de cada orden."
            )
        with rcol3:
            st.markdown("**Interpretación Operativa y Riesgos**")
            interp = (
                "Gamma neto positivo suele amortiguar oscilaciones mediante flujos contrarios de cobertura entre Put Wall y Call Wall."
                if summary.gamma_regime == "POSITIVE"
                else (
                    "Gamma neto negativo tiende a amplificar movimientos direccionales y volatilidad realizada si persisten rupturas."
                    if summary.gamma_regime == "NEGATIVE"
                    else "Gamma neto equilibrado hasta ruptura clara del Gamma Flip o de los muros."
                )
            )
            st.write(
                f"{interp} **Aviso:** el posicionamiento inferido por Open Interest es una estimación teórica y no una señal financiera garantizada."
            )

    script_code = build_reproducible_gex_python_script(underlying)
    with st.expander(f"Script Python autocontenido y reproducible ({underlying})"):
        st.download_button(
            label=f"Descargar generar_gex_{underlying.lower()}.py",
            data=script_code,
            file_name=f"generar_gex_{underlying.lower()}.py",
            mime="text/x-python",
            key="download_gex_py_btn",
        )
        st.code(script_code, language="python")


def main() -> None:
    init_session_state()

    st.title("Monitor Pullback SMA — IBEX 35, DAX 40 y S&P 500")
    st.caption(
        "Sistema profesional en tiempo real para detectar pullbacks a SMA 50 y SMA 200 · "
        "RSI(14), ATR(14), Golden Cross, Backtest rápido y Watchlist"
    )

    tab_scanner, tab_universe, tab_methodology = st.tabs(
        ["Escáner Pullback", "Universo de Índices", "Metodología SMA"]
    )

    with tab_scanner:
        col_m, col_tf, col_strat, col_sma = st.columns([1.5, 1.0, 1.8, 1.1])

        with col_m:
            market_options = ["IBEX35", "DAX", "SP500", "EUROPE", "WATCHLIST"]
            market_labels = {
                "IBEX35": f"IBEX 35 ({len(IBEX_35_TICKERS)})",
                "DAX": f"DAX 40 ({len(DAX_40_TICKERS)})",
                "SP500": f"S&P 500 ({len(SP500_TICKERS)})",
                "EUROPE": f"Europa ({len(EUROPE_TICKERS)})",
                "WATCHLIST": f"★ Watchlist ({len(st.session_state.watchlist_tickers)})",
            }
            market_id = st.selectbox(
                "Mercado / Índice",
                options=market_options,
                format_func=lambda m: market_labels[m],
                key="selected_market",
            )

        with col_tf:
            timeframe = st.selectbox(
                "Temporalidad",
                options=["1d", "1w", "4h", "1h"],
                index=0,
                key="selected_timeframe",
            )

        with col_strat:
            strategy_label = st.radio(
                "Estrategia de Pullback",
                options=[
                    "Modo A: Zona de Proximidad",
                    "Modo B: Toque y Rebote Estricto",
                    "Modo C: Pullback + Cruce MACD",
                    "Modo D: Agente Estadístico",
                    "Modo E: Probabilidad MACD",
                    "Modo F: Agente de Opciones",
                ],
                horizontal=True,
                key="selected_strategy",
            )
            strategy_mode = get_strategy_mode(strategy_label)

        with col_sma:
            sma_filter_label = st.selectbox(
                "Filtro de Media",
                options=["Todas", "SMA 50", "SMA 200"],
                key="selected_sma_filter",
            )

        # Ventana WATCHLIST permanente en la pantalla principal (Seguimiento)
        with st.expander(
            f"★ WATCHLIST — Seguimiento de Acciones ({len(st.session_state.watchlist_tickers)} guardadas)",
            expanded=True,
        ):
            wl_col1, wl_col2, wl_col3 = st.columns([2.2, 1.0, 1.0])
            with wl_col1:
                wl_add_input = st.text_input(
                    "Añadir tickers a Watchlist (ej. ITX.MC, SAP.DE, AAPL, BME:SAN)",
                    value="",
                    placeholder="Introduce uno o varios tickers separados por coma...",
                    key="wl_quick_add_input",
                )
            with wl_col2:
                st.write("")
                if st.button("Añadir a Watchlist", use_container_width=True, key="wl_quick_add_btn"):
                    parsed_add = parse_watchlist_text(wl_add_input)
                    if parsed_add:
                        merged = normalize_watchlist_tokens(
                            st.session_state.watchlist_tickers + parsed_add
                        )
                        st.session_state.watchlist_tickers = merged
                        for k in list(st.session_state.market_cache.keys()):
                            if k.startswith("WATCHLIST_"):
                                del st.session_state.market_cache[k]
                        st.rerun()
            with wl_col3:
                st.write("")
                scan_wl_clicked = st.button(
                    f"Escanear Watchlist ({timeframe})",
                    disabled=len(st.session_state.watchlist_tickers) == 0,
                    use_container_width=True,
                    key="wl_scan_direct_btn",
                )

            if scan_wl_clicked and st.session_state.watchlist_tickers:
                wl_universe = get_tickers_by_market("WATCHLIST", st.session_state.watchlist_tickers)
                wl_progress = st.progress(0, text=f"Analizando 0 de {len(wl_universe)} acciones de Watchlist...")
                wl_batch = fetch_market_batch(
                    [t["ticker"] for t in wl_universe],
                    timeframe=timeframe,
                    on_progress=lambda p, tot, _inc: wl_progress.progress(
                        int((p / max(1, tot)) * 100),
                        text=f"Analizando Watchlist: {p} de {tot}...",
                    ),
                )
                set_cache_entry("WATCHLIST", timeframe, wl_batch["results"], wl_batch["incidents"])
                wl_progress.empty()
                st.rerun()

            wl_cached_map = get_cached_responses_for_watchlist(
                st.session_state.watchlist_tickers, timeframe
            )
            wl_threshold_val = float(st.session_state.get("proximity_threshold", 1.5))

            if not st.session_state.watchlist_tickers:
                st.info("Tu Watchlist está vacía. Añade tickers arriba o desde el detalle de cualquier valor.")
                if st.button("Restaurar selección inicial (8 valores)", key="wl_restore_defaults_btn"):
                    st.session_state.watchlist_tickers = list(DEFAULT_WATCHLIST)
                    st.rerun()
            else:
                wl_universe_info = {
                    t["ticker"]: t
                    for t in get_tickers_by_market("WATCHLIST", st.session_state.watchlist_tickers)
                }
                wl_table_rows: List[Dict[str, Any]] = []
                wl_eval_by_ticker: Dict[str, Dict[str, Any]] = {}
                for wl_t in st.session_state.watchlist_tickers:
                    u_info = wl_universe_info.get(
                        wl_t, {"ticker": wl_t, "name": wl_t, "sector": "Personalizado"}
                    )
                    cached_pair = wl_cached_map.get(wl_t.upper())
                    if cached_pair:
                        res_obj, res_mkt = cached_pair
                        eval_rows, _ = evaluate_cached_market(
                            [res_obj],
                            {wl_t: u_info},
                            res_mkt,
                            wl_threshold_val,
                        )
                        if eval_rows:
                            er = eval_rows[0]
                            wl_eval_by_ticker[wl_t.upper()] = er
                            m50, m200 = get_strategy_matches(er, strategy_mode)
                            if strategy_mode == "STATISTICAL_AGENT":
                                sb_wl = er["stat_bounce"]
                                wl_stat_model = str(st.session_state.get("stat_model_select", "COMPOSITE"))
                                wl_stat_horizon = int(st.session_state.get("stat_horizon_select", 5))
                                wl_prob = get_statistical_probability_pct(sb_wl, wl_stat_model, wl_stat_horizon)
                                sig_lbl = f"Prob. {wl_prob:.1f}% ({sb_wl.confidence_label})"
                            elif strategy_mode == "MACD_PROBABILITY":
                                mp_wl = er.get("macd_prob") or empty_macd_probability()
                                wl_macd_metric = str(st.session_state.get("macd_metric_select", "EMPIRICAL_JOINT"))
                                wl_macd_horizon = int(st.session_state.get("macd_horizon_select", 5))
                                wl_macd_prob = get_macd_probability_pct(mp_wl, wl_macd_metric, wl_macd_horizon)
                                sig_lbl = f"MACD {wl_macd_prob:.1f}% · {mp_wl.active_regime_label}"
                            elif strategy_mode == "PULLBACK_MACD":
                                sig_lbl = (
                                    "Confluencia + MACD ↑"
                                    if (m50 and m200)
                                    else ("SMA 50 + MACD ↑" if m50 else ("SMA 200 + MACD ↑" if m200 else "Sin señal"))
                                )
                            else:
                                sig_lbl = (
                                    "Confluencia 50+200"
                                    if (m50 and m200)
                                    else ("SMA 50" if m50 else ("SMA 200" if m200 else "Sin señal"))
                                )
                            macd_lbl = (
                                f"{er['macd_line']:+.2f} ({'Cruce ↑' if er['is_macd_bullish_cross'] else ('Alcista' if er['is_macd_bullish'] else 'Bajista')})"
                                if er["macd_line"] is not None
                                else "—"
                            )
                            wl_table_rows.append(
                                {
                                    "Ticker": wl_t,
                                    "Compañía": u_info["name"],
                                    "Sector": u_info["sector"],
                                    "Precio": f"{er['price']:.2f}",
                                    "Var. %": f"{er['change_pct']:+.2f}%",
                                    "Dist. SMA 50": f"{er['dist_50']:+.2f}%" if er["dist_50"] is not None else "—",
                                    "Dist. SMA 200": f"{er['dist_200']:+.2f}%" if er["dist_200"] is not None else "—",
                                    "MACD": macd_lbl,
                                    "RSI 14": f"{er['rsi_14']:.1f}" if er["rsi_14"] is not None else "—",
                                    "Seguimiento": sig_lbl,
                                }
                            )
                            continue
                    wl_table_rows.append(
                        {
                            "Ticker": wl_t,
                            "Compañía": u_info["name"],
                            "Sector": u_info["sector"],
                            "Precio": "—",
                            "Var. %": "—",
                            "Dist. SMA 50": "—",
                            "Dist. SMA 200": "—",
                            "MACD": "—",
                            "RSI 14": "—",
                            "Seguimiento": "Sin escanear",
                        }
                    )

                st.dataframe(pd.DataFrame(wl_table_rows), use_container_width=True, hide_index=True)

                st.markdown("##### Visor Interactivo Watchlist — Gráfico en Tiempo Real e Indicadores")
                if (
                    "wl_chart_ticker_select" in st.session_state
                    and st.session_state["wl_chart_ticker_select"] not in st.session_state.watchlist_tickers
                ):
                    del st.session_state["wl_chart_ticker_select"]
                if (
                    "wl_remove_select" in st.session_state
                    and st.session_state["wl_remove_select"] not in st.session_state.watchlist_tickers
                ):
                    del st.session_state["wl_remove_select"]

                wl_v1, wl_v2 = st.columns([2.2, 1.2])
                with wl_v1:
                    wl_selected = st.selectbox(
                        "Acción de la Watchlist a visualizar",
                        options=st.session_state.watchlist_tickers,
                        format_func=lambda t: f"{t} — {wl_universe_info.get(t, {}).get('name', t)}",
                        key="wl_chart_ticker_select",
                    )
                with wl_v2:
                    st.write("")
                    wl_fetch_single = st.button(
                        f"Cargar / Actualizar gráfico ({timeframe})",
                        use_container_width=True,
                        key="wl_load_chart_btn",
                    )

                if wl_fetch_single and wl_selected:
                    single_batch = fetch_market_batch([wl_selected], timeframe=timeframe)
                    if single_batch["results"]:
                        now_ts = time.time()
                        st.session_state.watchlist_live_cache[f"{wl_selected.upper()}_{timeframe}"] = {
                            "response": single_batch["results"][0],
                            "market": "WATCHLIST",
                            "timeframe": timeframe,
                            "cached_at": now_ts,
                            "expires_at": now_ts + CACHE_TTL_SECONDS,
                        }
                        st.rerun()
                    elif single_batch["incidents"]:
                        st.warning(f"No se pudo descargar {wl_selected}: {single_batch['incidents'][0]['message']}")

                wl_target = wl_eval_by_ticker.get(wl_selected.upper()) if wl_selected else None
                if wl_target:
                    wm1, wm2, wm3, wm4, wm5, wm6 = st.columns(6)
                    wm1.metric(
                        f"Precio ({wl_target['currency']})",
                        f"{wl_target['price']:.2f}",
                        f"{wl_target['change_pct']:+.2f}%",
                    )
                    wm2.metric(
                        "SMA 50",
                        f"{wl_target['sma_50']:.2f}" if wl_target["sma_50"] is not None else "—",
                        f"{wl_target['dist_50']:+.2f}%" if wl_target["dist_50"] is not None else None,
                    )
                    wm3.metric(
                        "SMA 200",
                        f"{wl_target['sma_200']:.2f}" if wl_target["sma_200"] is not None else "—",
                        f"{wl_target['dist_200']:+.2f}%" if wl_target["dist_200"] is not None else None,
                    )
                    wm4.metric(
                        "MACD (12,26,9)",
                        f"{wl_target['macd_line']:+.2f}" if wl_target["macd_line"] is not None else "—",
                        (
                            f"Señal {wl_target['macd_signal']:+.2f} · "
                            f"{'Cruce ↑' if wl_target['is_macd_bullish_cross'] else ('Alcista' if wl_target['is_macd_bullish'] else 'Bajista')}"
                        )
                        if wl_target["macd_signal"] is not None
                        else None,
                    )
                    wm5.metric(
                        "RSI (14)",
                        f"{wl_target['rsi_14']:.1f}" if wl_target["rsi_14"] is not None else "—",
                        (
                            f"ATR {wl_target['atr_14']:.2f} · Vol {wl_target['volume_ratio']:.2f}x"
                            if wl_target["atr_14"] is not None
                            else f"Vol {wl_target['volume_ratio']:.2f}x"
                        ),
                    )
                    wm50, wm200 = get_strategy_matches(wl_target, strategy_mode)
                    if strategy_mode == "STATISTICAL_AGENT":
                        sb_w = wl_target["stat_bounce"]
                        w_stat_model = str(st.session_state.get("stat_model_select", "COMPOSITE"))
                        w_stat_horizon = int(st.session_state.get("stat_horizon_select", 5))
                        w_prob = get_statistical_probability_pct(sb_w, w_stat_model, w_stat_horizon)
                        wm6.metric(
                            f"Prob. Rebote (+{w_stat_horizon}v)",
                            f"{w_prob:.1f}%",
                            f"Confianza {sb_w.confidence_label} · Z {sb_w.z_score_20:+.2f}"
                            if sb_w.z_score_20 is not None
                            else f"Confianza {sb_w.confidence_label}",
                        )
                    elif strategy_mode == "MACD_PROBABILITY":
                        mp_w = wl_target.get("macd_prob") or empty_macd_probability()
                        w_macd_metric = str(st.session_state.get("macd_metric_select", "EMPIRICAL_JOINT"))
                        w_macd_horizon = int(st.session_state.get("macd_horizon_select", 5))
                        w_macd_prob = get_macd_probability_pct(mp_w, w_macd_metric, w_macd_horizon)
                        wm6.metric(
                            f"Prob. MACD (+{w_macd_horizon}v)",
                            f"{w_macd_prob:.1f}%",
                            f"{mp_w.active_regime_label} · Conf. {mp_w.confidence_label}",
                        )
                    else:
                        if strategy_mode == "PULLBACK_MACD":
                            w_sig = (
                                "Confluencia + MACD ↑"
                                if (wm50 and wm200)
                                else ("SMA 50 + MACD ↑" if wm50 else ("SMA 200 + MACD ↑" if wm200 else "Sin señal"))
                            )
                        else:
                            w_sig = (
                                "Confluencia 50+200"
                                if (wm50 and wm200)
                                else ("SMA 50" if wm50 else ("SMA 200" if wm200 else "Sin señal"))
                            )
                        wm6.metric(
                            "Señal Pullback",
                            w_sig,
                            "Golden Cross" if wl_target["is_golden_cross"] else "SMA 50 ≤ 200",
                        )

                    render_ohlc_chart(
                        wl_target,
                        wl_threshold_val,
                        chart_key=f"wl_live_chart_{wl_target['ticker']}_{timeframe}",
                    )
                else:
                    st.info(
                        f"Aún no hay datos descargados para **{wl_selected}** en temporalidad **{timeframe}**. "
                        "Pulsa **Cargar / Actualizar gráfico** o **Escanear Watchlist**."
                    )

                wl_m1, wl_m2, wl_m3, wl_m4 = st.columns([1.8, 1.0, 1.0, 0.8])
                with wl_m1:
                    to_remove = st.selectbox(
                        "Quitar acción de Watchlist",
                        options=st.session_state.watchlist_tickers,
                        key="wl_remove_select",
                    )
                with wl_m2:
                    st.write("")
                    if st.button("Quitar seleccionada", use_container_width=True, key="wl_remove_btn"):
                        st.session_state.watchlist_tickers = [
                            t for t in st.session_state.watchlist_tickers if t != to_remove
                        ]
                        st.rerun()
                with wl_m3:
                    st.write("")
                    st.download_button(
                        "Exportar Watchlist JSON",
                        data=json.dumps(
                            {"name": "PullbackMonitor Watchlist", "tickers": st.session_state.watchlist_tickers},
                            indent=2,
                        ).encode("utf-8"),
                        file_name="watchlist_pullbacks.json",
                        mime="application/json",
                        use_container_width=True,
                    )
                with wl_m4:
                    st.write("")
                    if st.button("Vaciar", use_container_width=True, key="wl_clear_all_btn"):
                        st.session_state.watchlist_tickers = []
                        st.rerun()

                uploaded = st.file_uploader(
                    "Importar Watchlist (JSON / TXT / CSV)",
                    type=["json", "txt", "csv"],
                    key="wl_file_upload",
                )
                if uploaded is not None:
                    upload_sig = f"{uploaded.name}:{uploaded.size}"
                    if st.session_state.get("last_wl_upload_sig") != upload_sig:
                        imported = parse_watchlist_text(
                            uploaded.read().decode("utf-8", errors="ignore")
                        )
                        st.session_state.last_wl_upload_sig = upload_sig
                        if imported:
                            st.session_state.watchlist_tickers = imported
                            for k in list(st.session_state.market_cache.keys()):
                                if k.startswith("WATCHLIST_"):
                                    del st.session_state.market_cache[k]
                            st.rerun()

        # Segunda fila de controles
        c_thresh, c_search, c_sector, c_all, c_btn_start, c_btn_stop = st.columns(
            [1.0, 1.4, 1.2, 1.1, 1.0, 0.8]
        )

        with c_thresh:
            proximity_threshold = st.number_input(
                "Rango ±%",
                min_value=0.1,
                max_value=10.0,
                value=1.5,
                step=0.1,
                disabled=(strategy_mode == "BOUNCE"),
                key="proximity_threshold",
            )

        universe = get_tickers_by_market(market_id, st.session_state.watchlist_tickers)
        ticker_info_map = {t["ticker"]: t for t in universe}
        sectors = sorted({t["sector"] for t in universe})

        with c_search:
            search_query = st.text_input(
                "Buscar ticker o empresa",
                placeholder="Ej. ITX, SAP, AAPL...",
                key="search_query",
            )

        with c_sector:
            selected_sector = st.selectbox(
                "Sector",
                options=["Todos los sectores"] + sectors,
                key="selected_sector",
            )

        with c_all:
            st.write("")
            show_all = st.checkbox("Mostrar todo el índice", value=False, key="show_all")

        with c_btn_start:
            st.write("")
            start_clicked = st.button(
                "Iniciar Escaneo",
                type="primary",
                disabled=len(universe) == 0,
                use_container_width=True,
            )

        with c_btn_stop:
            st.write("")
            stop_clicked = st.button("Detener", use_container_width=True)

        # Tercera fila: Filtros Técnicos Avanzados
        f_gc, f_macd, f_vol, f_rsi, f_atr = st.columns([1.1, 1.1, 1.1, 1.2, 1.1])
        with f_gc:
            st.write("")
            only_golden_cross = st.checkbox("Golden Cross (SMA 50 > 200)", value=False, key="only_gc")
        with f_macd:
            st.write("")
            only_macd_cross = st.checkbox("Cruce MACD (al alza)", value=False, key="only_macd_cross")
        with f_vol:
            min_vol_label = st.selectbox(
                "Volumen Rel. Mínimo",
                options=["Cualquiera", "≥ 1,2x", "≥ 1,5x", "≥ 2,0x"],
                key="min_vol_filter",
            )
            min_vol_map = {"Cualquiera": 0.0, "≥ 1,2x": 1.2, "≥ 1,5x": 1.5, "≥ 2,0x": 2.0}
            min_vol_val = min_vol_map[min_vol_label]
        with f_rsi:
            rsi_filter_label = st.selectbox(
                "Filtro RSI (14)",
                options=["Todos", "RSI < 55 (No sobrecompra)", "RSI 35-55 (Zona pullback)"],
                key="rsi_filter",
            )
        with f_atr:
            atr_filter_label = st.selectbox(
                "Distancia Máx. ATR",
                options=["Todas", "≤ 0,5 ATR", "≤ 1,0 ATR", "≤ 1,5 ATR"],
                key="atr_filter",
            )
            atr_filter_map = {"Todas": 0.0, "≤ 0,5 ATR": 0.5, "≤ 1,0 ATR": 1.0, "≤ 1,5 ATR": 1.5}
            max_atr_val = atr_filter_map[atr_filter_label]

        stat_model = str(st.session_state.get("stat_model_select", "COMPOSITE"))
        stat_horizon = int(st.session_state.get("stat_horizon_select", 5))
        stat_min_prob = float(st.session_state.get("stat_min_prob_select", 60))
        stat_global_scope = bool(st.session_state.get("stat_global_scope_cb", True))

        macd_metric = str(st.session_state.get("macd_metric_select", "EMPIRICAL_JOINT"))
        macd_horizon = int(st.session_state.get("macd_horizon_select", 5))
        macd_condition = str(st.session_state.get("macd_condition_select", "ALL"))
        macd_min_prob = float(st.session_state.get("macd_min_prob_select", 55))

        if strategy_mode == "STATISTICAL_AGENT":
            with st.container(border=True):
                st.markdown("#### Modo D · Agente Estadístico y Probabilidades de Rebote al Alza (%)")
                st.caption(
                    "Motor matemático bayesiano (posterior Beta(2,2), reversión normal Z-Score Φ(-Z), "
                    "confirmación logística de soporte y cota inferior Wilson 95%) expresado en porcentaje."
                )
                sa_c1, sa_c2, sa_c3, sa_c4, sa_c5 = st.columns([1.6, 1.0, 1.0, 1.2, 1.3])
                with sa_c1:
                    stat_model = st.selectbox(
                        "Modelo probabilístico (%)",
                        options=list(STAT_MODEL_OPTIONS.keys()),
                        format_func=lambda k: STAT_MODEL_OPTIONS[k]["label"],
                        key="stat_model_select",
                    )
                with sa_c2:
                    stat_horizon = st.selectbox(
                        "Horizonte",
                        options=[3, 5, 10],
                        index=1,
                        format_func=lambda h: f"+{h} velas",
                        key="stat_horizon_select",
                    )
                with sa_c3:
                    stat_min_prob = float(
                        st.selectbox(
                            "Prob. mínima (%)",
                            options=[0, 55, 60, 65, 70, 75],
                            index=2,
                            format_func=lambda p: "Todas (≥ 0%)" if p == 0 else f"≥ {p}%",
                            key="stat_min_prob_select",
                        )
                    )
                with sa_c4:
                    st.write("")
                    stat_global_scope = st.checkbox(
                        "Toda la plataforma en caché",
                        value=True,
                        key="stat_global_scope_cb",
                    )
                with sa_c5:
                    st.write("")
                    scan_all_clicked = st.button(
                        f"Monitorizar Todas ({len(ALL_MASTER_TICKERS)})",
                        type="primary",
                        use_container_width=True,
                        key="stat_scan_all_btn",
                    )

                st.caption(f"Criterio activo: {STAT_MODEL_OPTIONS[stat_model]['desc']}")

                if scan_all_clicked:
                    st.session_state.stop_requested = False
                    st.session_state.last_scan_status = "SCANNING"
                    g_prog = st.progress(
                        0,
                        text=f"Monitorizando 0 de {len(ALL_MASTER_TICKERS)} acciones de la plataforma...",
                    )
                    g_status = st.empty()

                    def _on_g_progress(processed: int, total: int, incidents_count: int) -> None:
                        pct = int((processed / max(1, total)) * 100)
                        g_prog.progress(
                            pct,
                            text=f"Agente Estadístico: analizando {processed} de {total} acciones...",
                        )
                        if incidents_count > 0:
                            g_status.caption(f"Incidencias de red detectadas: {incidents_count}")

                    g_batch = fetch_market_batch(
                        [t["ticker"] for t in ALL_MASTER_TICKERS],
                        timeframe=timeframe,
                        on_progress=_on_g_progress,
                        should_stop=lambda: bool(st.session_state.stop_requested),
                    )
                    cache_platform_global_results(
                        g_batch["results"],
                        g_batch["incidents"],
                        timeframe,
                    )
                    st.session_state.last_scan_status = (
                        "STOPPED" if g_batch["aborted"] else "COMPLETED"
                    )
                    g_prog.empty()
                    g_status.empty()
                    st.rerun()

        elif strategy_mode == "MACD_PROBABILITY":
            with st.container(border=True):
                st.markdown("#### Modo E · Agente Cuantitativo de Probabilidad MACD (12, 26, 9)")
                st.caption(
                    "Punto 1: enfoque probabilístico sobre MACD · Punto 2: distribución condicional con cruce alcista < 0 "
                    "y divergencia alcista · Punto 1 + 2: probabilidad empírica (%) de subida."
                )
                me_c1, me_c2, me_c3, me_c4, me_c5, me_c6 = st.columns([1.5, 0.9, 1.3, 0.9, 1.1, 1.3])
                with me_c1:
                    macd_metric = st.selectbox(
                        "Métrica MACD (%)",
                        options=list(MACD_PROB_METRIC_OPTIONS.keys()),
                        format_func=lambda k: MACD_PROB_METRIC_OPTIONS[k]["label"],
                        key="macd_metric_select",
                    )
                with me_c2:
                    macd_horizon = st.selectbox(
                        "Horizonte MACD",
                        options=[3, 5, 10],
                        index=1,
                        format_func=lambda h: f"+{h} velas",
                        key="macd_horizon_select",
                    )
                with me_c3:
                    macd_condition = st.selectbox(
                        "Condición MACD",
                        options=list(MACD_CONDITION_OPTIONS.keys()),
                        format_func=lambda k: MACD_CONDITION_OPTIONS[k],
                        key="macd_condition_select",
                    )
                with me_c4:
                    macd_min_prob = float(
                        st.selectbox(
                            "Prob. mínima (%)",
                            options=[0, 55, 60, 65, 70, 75],
                            index=1,
                            format_func=lambda p: "Todas (≥ 0%)" if p == 0 else f"≥ {p}%",
                            key="macd_min_prob_select",
                        )
                    )
                with me_c5:
                    st.write("")
                    stat_global_scope = st.checkbox(
                        "Toda la plataforma en caché",
                        value=True,
                        key="stat_global_scope_cb",
                    )
                with me_c6:
                    st.write("")
                    macd_scan_all_clicked = st.button(
                        f"Analizar Plataforma ({len(ALL_MASTER_TICKERS)})",
                        type="primary",
                        use_container_width=True,
                        key="macd_scan_all_btn",
                    )

                st.caption(f"Criterio activo: {MACD_PROB_METRIC_OPTIONS[macd_metric]['desc']}")

                if macd_scan_all_clicked:
                    st.session_state.stop_requested = False
                    st.session_state.last_scan_status = "SCANNING"
                    m_prog = st.progress(
                        0,
                        text=f"Analizando 0 de {len(ALL_MASTER_TICKERS)} acciones en tiempo real...",
                    )
                    m_status = st.empty()

                    def _on_m_progress(processed: int, total: int, incidents_count: int) -> None:
                        pct = int((processed / max(1, total)) * 100)
                        m_prog.progress(
                            pct,
                            text=f"Probabilidad MACD: analizando {processed} de {total} acciones...",
                        )
                        if incidents_count > 0:
                            m_status.caption(f"Incidencias de red detectadas: {incidents_count}")

                    m_batch = fetch_market_batch(
                        [t["ticker"] for t in ALL_MASTER_TICKERS],
                        timeframe=timeframe,
                        on_progress=_on_m_progress,
                        should_stop=lambda: bool(st.session_state.stop_requested),
                    )
                    cache_platform_global_results(
                        m_batch["results"],
                        m_batch["incidents"],
                        timeframe,
                    )
                    st.session_state.last_scan_status = (
                        "STOPPED" if m_batch["aborted"] else "COMPLETED"
                    )
                    m_prog.empty()
                    m_status.empty()
                    st.rerun()

        if stop_clicked:
            st.session_state.stop_requested = True
            st.session_state.last_scan_status = "STOPPED"

        if start_clicked and universe:
            st.session_state.stop_requested = False
            st.session_state.last_scan_status = "SCANNING"
            progress_bar = st.progress(0, text=f"Analizando 0 de {len(universe)} acciones...")
            status_placeholder = st.empty()

            def _on_progress(processed: int, total: int, incidents_count: int) -> None:
                pct = int((processed / max(1, total)) * 100)
                progress_bar.progress(
                    pct,
                    text=f"Analizando {processed} de {total} acciones...",
                )
                if incidents_count > 0:
                    status_placeholder.caption(f"Incidencias de red detectadas: {incidents_count}")

            batch_res = fetch_market_batch(
                [t["ticker"] for t in universe],
                timeframe=timeframe,
                on_progress=_on_progress,
                should_stop=lambda: bool(st.session_state.stop_requested),
            )

            set_cache_entry(
                market_id,
                timeframe,
                batch_res["results"],
                batch_res["incidents"],
            )
            st.session_state.last_scan_status = "STOPPED" if batch_res["aborted"] else "COMPLETED"
            progress_bar.empty()
            status_placeholder.empty()

        if strategy_mode == "OPTIONS_GEX":
            render_options_gex_panel()

        cache_entry = (
            None
            if strategy_mode == "OPTIONS_GEX"
            else get_valid_cache_entry(market_id, timeframe)
        )
        is_global_platform_mode = (
            strategy_mode in ("STATISTICAL_AGENT", "MACD_PROBABILITY")
            and stat_global_scope
        )
        platform_merged_map = (
            get_all_cached_platform_responses(timeframe)
            if is_global_platform_mode
            else {}
        )

        if not cache_entry and not platform_merged_map:
            if strategy_mode == "OPTIONS_GEX":
                pass
            elif strategy_mode == "STATISTICAL_AGENT":
                st.info(
                    f"Agente Estadístico listo en temporalidad **{timeframe}**. Pulsa "
                    f"**Monitorizar Todas ({len(ALL_MASTER_TICKERS)})** arriba o **Iniciar Escaneo** "
                    "para calcular probabilidades de rebote al alza (%) en tiempo real."
                )
            elif strategy_mode == "MACD_PROBABILITY":
                st.info(
                    f"Agente Cuantitativo MACD listo en temporalidad **{timeframe}**. Pulsa "
                    f"**Analizar Plataforma ({len(ALL_MASTER_TICKERS)})** arriba o **Iniciar Escaneo** "
                    "para construir la distribución condicional de retorno y probabilidad empírica (%)."
                )
            else:
                st.info(
                    f"Listo para escanear **{MARKETS_METADATA[market_id]['label']}** en temporalidad "
                    f"**{timeframe}**. Pulsa **Iniciar Escaneo** para descargar las series OHLC reales de Yahoo Finance."
                )
        else:
            if is_global_platform_mode and platform_merged_map:
                t_global_start = time.perf_counter()
                all_rows = []
                for _ticker_u, (res_obj, orig_mkt) in platform_merged_map.items():
                    info = resolve_ticker_info(res_obj["ticker"])
                    eval_r, _ = evaluate_cached_market(
                        [res_obj],
                        {res_obj["ticker"]: info},
                        orig_mkt,
                        float(proximity_threshold),
                    )
                    all_rows.extend(eval_r)
                recalc_ms = max(0.1, round((time.perf_counter() - t_global_start) * 1000.0, 2))
                scope_total_universe = len(ALL_MASTER_TICKERS)
                cache_label = f"Plataforma Global ({len(all_rows)} acciones · {timeframe})"
            else:
                all_rows, recalc_ms = evaluate_cached_market(
                    cache_entry["responses"],
                    ticker_info_map,
                    market_id,
                    float(proximity_threshold),
                )
                scope_total_universe = len(universe)
                cache_label = f"{cache_entry['key']}"

            total_analyzed = len(all_rows)
            sma_50_hits = 0
            sma_200_hits = 0
            total_pullbacks = 0

            for r in all_rows:
                if strategy_mode == "STATISTICAL_AGENT":
                    if r["prox_50"] or r["bounce_50"]:
                        sma_50_hits += 1
                    if r["prox_200"] or r["bounce_200"]:
                        sma_200_hits += 1
                    p_val = get_statistical_probability_pct(
                        r["stat_bounce"], stat_model, stat_horizon
                    )
                    if p_val >= stat_min_prob:
                        total_pullbacks += 1
                elif strategy_mode == "MACD_PROBABILITY":
                    if r["prox_50"] or r["bounce_50"]:
                        sma_50_hits += 1
                    if r["prox_200"] or r["bounce_200"]:
                        sma_200_hits += 1
                    mp_item = r.get("macd_prob") or empty_macd_probability()
                    mp_val = get_macd_probability_pct(
                        mp_item, macd_metric, macd_horizon
                    )
                    if matches_macd_condition_filter(mp_item, macd_condition) and mp_val >= macd_min_prob:
                        total_pullbacks += 1
                else:
                    m50, m200 = get_strategy_matches(r, strategy_mode)
                    if m50:
                        sma_50_hits += 1
                    if m200:
                        sma_200_hits += 1

                    if (
                        (sma_filter_label == "Todas" and (m50 or m200))
                        or (sma_filter_label == "SMA 50" and m50)
                        or (sma_filter_label == "SMA 200" and m200)
                    ):
                        total_pullbacks += 1

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Total Analizados", f"{total_analyzed} / {scope_total_universe}")
            k2.metric(
                f"Prob. Rebote ≥ {int(stat_min_prob)}%"
                if strategy_mode == "STATISTICAL_AGENT"
                else (
                    f"Prob. MACD ≥ {int(macd_min_prob)}%"
                    if strategy_mode == "MACD_PROBABILITY"
                    else "Pullbacks Detectados"
                ),
                str(total_pullbacks),
            )
            k3.metric("En SMA 50", str(sma_50_hits))
            k4.metric("En SMA 200", str(sma_200_hits))

            q = search_query.strip().lower()
            filtered_rows: List[Dict[str, Any]] = []

            for r in all_rows:
                if selected_sector != "Todos los sectores" and r["sector"] != selected_sector:
                    continue
                if q and q not in r["ticker"].lower() and q not in r["name"].lower():
                    continue
                if only_golden_cross and not r["is_golden_cross"]:
                    continue
                if only_macd_cross and not r["is_macd_bullish_cross"]:
                    continue
                if min_vol_val > 0 and r["volume_ratio"] < min_vol_val:
                    continue
                if rsi_filter_label.startswith("RSI < 55"):
                    if r["rsi_14"] is None or r["rsi_14"] >= 55:
                        continue
                elif rsi_filter_label.startswith("RSI 35-55"):
                    if r["rsi_14"] is None or r["rsi_14"] < 35 or r["rsi_14"] > 55:
                        continue

                atr_dist = get_min_atr_dist(r, sma_filter_label)
                if max_atr_val > 0:
                    if atr_dist is None or abs(atr_dist) > max_atr_val:
                        continue

                sb = r["stat_bounce"]
                stat_prob = get_statistical_probability_pct(sb, stat_model, stat_horizon)
                h_stats = get_statistical_horizon_stats(sb, stat_horizon)

                mp = r.get("macd_prob") or empty_macd_probability()
                macd_prob_val = get_macd_probability_pct(mp, macd_metric, macd_horizon)
                macd_h_obj = get_macd_horizon_probability(mp, macd_horizon)

                if strategy_mode == "STATISTICAL_AGENT":
                    if sma_filter_label == "SMA 50" and r["sma_50"] is None:
                        continue
                    if sma_filter_label == "SMA 200" and r["sma_200"] is None:
                        continue
                    if not show_all and stat_prob < stat_min_prob:
                        continue
                    media_badge = f"Prob. {stat_prob:.1f}% ({sb.confidence_label})"
                    m50 = r["prox_50"] or r["bounce_50"]
                    m200 = r["prox_200"] or r["bounce_200"]
                elif strategy_mode == "MACD_PROBABILITY":
                    if sma_filter_label == "SMA 50" and r["sma_50"] is None:
                        continue
                    if sma_filter_label == "SMA 200" and r["sma_200"] is None:
                        continue
                    if not matches_macd_condition_filter(mp, macd_condition):
                        continue
                    if not show_all and macd_prob_val < macd_min_prob:
                        continue
                    media_badge = f"MACD {macd_prob_val:.1f}% · {mp.active_regime_label}"
                else:
                    m50, m200 = get_strategy_matches(r, strategy_mode)

                    if not show_all:
                        if sma_filter_label == "SMA 50" and not m50:
                            continue
                        if sma_filter_label == "SMA 200" and not m200:
                            continue
                        if sma_filter_label == "Todas" and not (m50 or m200):
                            continue

                    if m50 and m200:
                        media_badge = (
                            "Confluencia + MACD ↑"
                            if strategy_mode == "PULLBACK_MACD"
                            else "Confluencia 50 + 200"
                        )
                    elif m50:
                        media_badge = (
                            "SMA 50 + MACD ↑" if strategy_mode == "PULLBACK_MACD" else "SMA 50"
                        )
                    elif m200:
                        media_badge = (
                            "SMA 200 + MACD ↑" if strategy_mode == "PULLBACK_MACD" else "SMA 200"
                        )
                    else:
                        media_badge = "Sin señal"

                d50_abs = abs(r["dist_50"]) if r["dist_50"] is not None else 1e9
                d200_abs = abs(r["dist_200"]) if r["dist_200"] is not None else 1e9
                if sma_filter_label == "SMA 50":
                    min_dist = d50_abs
                elif sma_filter_label == "SMA 200":
                    min_dist = d200_abs
                else:
                    min_dist = min(d50_abs, d200_abs)

                enriched = dict(r)
                enriched["media_badge"] = media_badge
                enriched["min_dist"] = min_dist
                enriched["display_atr_dist"] = atr_dist
                enriched["stat_prob"] = stat_prob
                enriched["stat_h_stats"] = h_stats
                enriched["macd_prob_val"] = macd_prob_val
                enriched["macd_h_obj"] = macd_h_obj
                filtered_rows.append(enriched)

            if strategy_mode == "STATISTICAL_AGENT":
                filtered_rows.sort(key=lambda item: (-item["stat_prob"], item["min_dist"]))
            elif strategy_mode == "MACD_PROBABILITY":
                filtered_rows.sort(key=lambda item: (-item["macd_prob_val"], item["min_dist"]))
            else:
                filtered_rows.sort(key=lambda item: item["min_dist"])

            if strategy_mode == "STATISTICAL_AGENT" and filtered_rows:
                avg_prob = sum(x["stat_prob"] for x in filtered_rows) / len(filtered_rows)
                high_prob_n = sum(1 for x in filtered_rows if x["stat_prob"] >= 65.0)
                exp_rets = [
                    x["stat_h_stats"].avg_return_pct
                    for x in filtered_rows
                    if x["stat_h_stats"].avg_return_pct is not None
                ]
                avg_exp_ret = (sum(exp_rets) / len(exp_rets)) if exp_rets else None

                sk1, sk2, sk3 = st.columns(3)
                sk1.metric(
                    f"Prob. Media ({STAT_MODEL_OPTIONS[stat_model]['label'].split(' ')[0]})",
                    f"{avg_prob:.1f}%",
                    f"Horizonte +{stat_horizon} velas",
                )
                sk2.metric("Acciones con Prob. ≥ 65%", str(high_prob_n))
                sk3.metric(
                    f"Retorno Medio Hist. (+{stat_horizon}v)",
                    f"{avg_exp_ret:+.2f}%" if avg_exp_ret is not None else "—",
                    "Muestra condicional histórica",
                )

                top5 = filtered_rows[:5]
                st.markdown(f"**Top {len(top5)} Oportunidades Estadísticas de Rebote al Alza (%)**")
                top_cols = st.columns(len(top5))
                for idx_top, top_item in enumerate(top5):
                    top_sb = top_item["stat_bounce"]
                    top_h = top_item["stat_h_stats"]
                    with top_cols[idx_top]:
                        st.metric(
                            f"{top_item['ticker']} · {top_item['name'][:18]}",
                            f"{top_item['stat_prob']:.1f}%",
                            f"Bayes {top_h.bayesian_prob_pct:.0f}% · Z {top_sb.z_score_reversion_prob_pct:.0f}% · {top_sb.confidence_label}",
                        )

            elif strategy_mode == "MACD_PROBABILITY" and filtered_rows:
                avg_m_prob = sum(x["macd_prob_val"] for x in filtered_rows) / len(filtered_rows)
                high_m_n = sum(1 for x in filtered_rows if x["macd_prob_val"] >= 65.0)
                active_cond_n = sum(
                    1
                    for x in filtered_rows
                    if (x.get("macd_prob") or empty_macd_probability()).is_cross_below_zero_now
                    or (x.get("macd_prob") or empty_macd_probability()).recent_cross_below_zero_bars is not None
                    or (x.get("macd_prob") or empty_macd_probability()).has_bullish_divergence_now
                )
                joint_rets = [
                    x["macd_h_obj"].joint_dist.mean_return_pct
                    for x in filtered_rows
                    if x["macd_h_obj"].joint_dist.mean_return_pct is not None
                ]
                avg_joint_ret = (sum(joint_rets) / len(joint_rets)) if joint_rets else None

                mk1, mk2, mk3, mk4 = st.columns(4)
                mk1.metric(
                    f"Prob. Empírica Media (+{macd_horizon}v)",
                    f"{avg_m_prob:.1f}%",
                    MACD_PROB_METRIC_OPTIONS[macd_metric]["label"],
                )
                mk2.metric("Con Prob. MACD ≥ 65%", str(high_m_n))
                mk3.metric("Cruce < 0 / Divergencia activas", str(active_cond_n))
                mk4.metric(
                    f"Retorno Medio Punto 1+2 (+{macd_horizon}v)",
                    f"{avg_joint_ret:+.2f}%" if avg_joint_ret is not None else "—",
                )

                top5_m = filtered_rows[:5]
                st.markdown(f"**Top {len(top5_m)} Oportunidades por Probabilidad Empírica MACD (%)**")
                top_m_cols = st.columns(len(top5_m))
                for idx_m, top_m in enumerate(top5_m):
                    mp_top = top_m.get("macd_prob") or empty_macd_probability()
                    mh_top = top_m["macd_h_obj"]
                    dist_top = (
                        mh_top.joint_dist
                        if mh_top.joint_dist.sample_size > 0
                        else mh_top.all_cross_dist
                    )
                    ret_txt = (
                        f"{dist_top.mean_return_pct:+.2f}%"
                        if dist_top.mean_return_pct is not None
                        else "—"
                    )
                    with top_m_cols[idx_m]:
                        st.metric(
                            f"{top_m['ticker']} · {top_m['name'][:18]}",
                            f"{top_m['macd_prob_val']:.1f}%",
                            f"{mp_top.active_regime_label} · Ret {ret_txt} (n={dist_top.sample_size})",
                        )

            st.caption(
                f"Caché activo `{cache_label}` (TTL 5 min) · "
                f"Recálculo en memoria: **{recalc_ms:.2f} ms** · "
                f"Mostrando **{len(filtered_rows)}** valores"
            )

            if not filtered_rows:
                st.warning(
                    "Ningún valor coincide con los filtros actuales. Prueba ampliando el rango ±%, "
                    "relajando RSI/Volumen/ATR, reduciendo la Prob. mínima o activando «Mostrar todo el índice»."
                )
            else:
                df_display = pd.DataFrame(
                    [
                        {
                            "Yahoo": r["yahoo_url"],
                            "Ticker": r["ticker"],
                            "Compañía": r["name"],
                            "Sector": r["sector"],
                            "Precio": r["price"],
                            "Var. %": r["change_pct"],
                            "SMA 50": r["sma_50"],
                            "Dist. SMA 50": (
                                f"{r['dist_50']:+.2f}%" if r["dist_50"] is not None else "—"
                            ),
                            "Banda 50": build_centered_microbar(r["dist_50"], float(proximity_threshold)),
                            "SMA 200": r["sma_200"],
                            "Dist. SMA 200": (
                                f"{r['dist_200']:+.2f}%" if r["dist_200"] is not None else "—"
                            ),
                            "Banda 200": build_centered_microbar(r["dist_200"], float(proximity_threshold)),
                            "RSI 14": r["rsi_14"],
                            "MACD": r["macd_line"],
                            "Cruce MACD": (
                                "Cruce ↑"
                                if r["is_macd_bullish_cross"]
                                else ("Alcista" if r["is_macd_bullish"] else "Bajista")
                            )
                            if r["macd_line"] is not None
                            else "—",
                            "Dist. ATR": (
                                f"{r['display_atr_dist']:+.2f}" if r["display_atr_dist"] is not None else "—"
                            ),
                            "Prob. Rebote (%)": r["stat_prob"],
                            "Prob. MACD (%)": r["macd_prob_val"],
                            "Emp. Pura (%)": (
                                r["macd_h_obj"].raw_empirical_up_pct
                                if r["macd_h_obj"].raw_empirical_up_pct is not None
                                else r["macd_h_obj"].empirical_up_prob_pct
                            ),
                            "Cruce < 0 (%)": r["macd_h_obj"].below_zero_cross_dist.bayesian_prob_pct,
                            "Divergencia (%)": r["macd_h_obj"].divergence_dist.bayesian_prob_pct,
                            "Retorno MACD (%)": (
                                r["macd_h_obj"].joint_dist.mean_return_pct
                                if r["macd_h_obj"].joint_dist.sample_size > 0
                                else r["macd_h_obj"].all_cross_dist.mean_return_pct
                            ),
                            "Media Objetivo": r["media_badge"],
                            "Vol. Rel.": r["volume_ratio"],
                        }
                        for r in filtered_rows
                    ]
                )

                def _color_dist(val: Any) -> str:
                    if not isinstance(val, str) or not val.endswith("%"):
                        return ""
                    try:
                        num = float(val.replace("%", ""))
                    except ValueError:
                        return ""
                    if abs(num) <= float(proximity_threshold):
                        return "color: #059669; font-weight: 600;" if num >= 0 else "color: #D97706; font-weight: 600;"
                    return ""

                def _color_macd_cross(val: Any) -> str:
                    if val == "Cruce ↑":
                        return "color: #059669; font-weight: 700;"
                    if val == "Alcista":
                        return "color: #1D4ED8; font-weight: 600;"
                    return "color: #64748B;"

                def _color_prob(val: Any) -> str:
                    if pd.isna(val):
                        return "color: #64748B;"
                    if float(val) >= 65.0:
                        return "color: #059669; font-weight: 700;"
                    if float(val) >= 55.0:
                        return "color: #4338CA; font-weight: 600;"
                    return "color: #64748B;"

                def _color_media(val: Any) -> str:
                    if isinstance(val, str) and val.startswith("MACD "):
                        return "background-color: #F0FDFA; color: #0F766E; font-weight: 600;"
                    if isinstance(val, str) and val.startswith("Prob."):
                        return "background-color: #EEF2FF; color: #3730A3; font-weight: 600;"
                    if isinstance(val, str) and val.startswith("Confluencia"):
                        return "background-color: #FEF3C7; color: #B45309; font-weight: 600;"
                    if isinstance(val, str) and val.startswith("SMA 50"):
                        return "background-color: #EFF6FF; color: #1D4ED8; font-weight: 600;"
                    if isinstance(val, str) and val.startswith("SMA 200"):
                        return "background-color: #EEF2FF; color: #4338CA; font-weight: 600;"
                    return "color: #64748B;"

                styled_df = (
                    df_display.style.format(
                        {
                            "Precio": "{:.2f}",
                            "Var. %": "{:+.2f}%",
                            "SMA 50": lambda x: f"{x:.2f}" if pd.notna(x) else "—",
                            "SMA 200": lambda x: f"{x:.2f}" if pd.notna(x) else "—",
                            "RSI 14": lambda x: f"{x:.1f}" if pd.notna(x) else "—",
                            "MACD": lambda x: f"{x:+.2f}" if pd.notna(x) else "—",
                            "Prob. Rebote (%)": "{:.1f}%",
                            "Prob. MACD (%)": "{:.1f}%",
                            "Emp. Pura (%)": "{:.1f}%",
                            "Cruce < 0 (%)": "{:.1f}%",
                            "Divergencia (%)": "{:.1f}%",
                            "Retorno MACD (%)": lambda x: f"{x:+.2f}%" if pd.notna(x) else "—",
                            "Vol. Rel.": "{:.2f}x",
                        }
                    )
                    .map(_color_dist, subset=["Dist. SMA 50", "Dist. SMA 200"])
                    .map(_color_macd_cross, subset=["Cruce MACD"])
                    .map(_color_prob, subset=["Prob. Rebote (%)", "Prob. MACD (%)"])
                    .map(_color_media, subset=["Media Objetivo"])
                )

                st.dataframe(
                    styled_df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Yahoo": st.column_config.LinkColumn(
                            "Gráfico",
                            help="Abrir gráfico en Yahoo Finance",
                            display_text="Yahoo ↗",
                        ),
                    },
                )

                # Exportación: CSV Excel ES y Copiar Tickers TradingView
                exp_col1, exp_col2 = st.columns([1, 2])
                with exp_col1:
                    csv_bytes = build_excel_es_csv(
                        filtered_rows,
                        market_id,
                        timeframe,
                        stat_model=stat_model,
                        stat_horizon=stat_horizon,
                        macd_metric=macd_metric,
                        macd_horizon=macd_horizon,
                    )
                    st.download_button(
                        label="Exportar CSV (Excel en español)",
                        data=csv_bytes,
                        file_name=f"pullbacks_{market_id.lower()}_{timeframe}.csv",
                        mime="text/csv",
                        use_container_width=True,
                    )
                with exp_col2:
                    tv_tickers = ",".join(format_tradingview_symbol(r["ticker"]) for r in filtered_rows)
                    with st.expander(f"Copiar Tickers para TradingView ({len(filtered_rows)})"):
                        st.code(tv_tickers, language=None)

                # Auditoría matemática, Gráfico OHLC interactivo y Backtest rápido por valor
                with st.expander("Gráfico OHLC, Auditoría Matemática y Backtest Histórico", expanded=True):
                    selected_t = st.selectbox(
                        "Selecciona un ticker para inspeccionar gráfico, fórmulas y backtest",
                        options=[r["ticker"] for r in filtered_rows],
                    )
                    target = next(r for r in filtered_rows if r["ticker"] == selected_t)

                    wl_action_col1, wl_action_col2 = st.columns([3, 1])
                    with wl_action_col1:
                        rsi_txt = f"{target['rsi_14']:.1f}" if target["rsi_14"] is not None else "—"
                        macd_txt = (
                            f"{target['macd_line']:+.2f} / Señal {target['macd_signal']:+.2f} "
                            f"({'Cruce ↑' if target['is_macd_bullish_cross'] else ('Alcista' if target['is_macd_bullish'] else 'Bajista')})"
                            if target["macd_line"] is not None and target["macd_signal"] is not None
                            else "—"
                        )
                        atr_txt = f"{target['atr_14']:.2f}" if target["atr_14"] is not None else "—"
                        gc_txt = "Sí (SMA 50 > 200)" if target["is_golden_cross"] else "No"
                        st.write(
                            f"**{target['ticker']} — {target['name']}** | Velas válidas: `{target['valid_candles']}` | "
                            f"RSI(14): `{rsi_txt}` · MACD: `{macd_txt}` · ATR(14): `{atr_txt}` · Golden Cross: `{gc_txt}`"
                        )
                    with wl_action_col2:
                        in_wl = target["ticker"] in st.session_state.watchlist_tickers
                        if st.button(
                            "★ Quitar de Watchlist" if in_wl else "☆ Añadir a Watchlist",
                            key=f"wl_btn_{target['ticker']}",
                            use_container_width=True,
                        ):
                            if in_wl:
                                st.session_state.watchlist_tickers = [
                                    t for t in st.session_state.watchlist_tickers if t != target["ticker"]
                                ]
                            else:
                                st.session_state.watchlist_tickers = st.session_state.watchlist_tickers + [target["ticker"]]
                            st.rerun()

                    render_ohlc_chart(
                        target,
                        float(proximity_threshold),
                        chart_key=f"main_audit_chart_{target['ticker']}_{timeframe}",
                    )

                    # Modo D: Análisis Estadístico y Probabilidad de Rebote al Alza (%)
                    tsb = target["stat_bounce"]
                    st.markdown(
                        f"**Modo D · Agente Estadístico — Probabilidad de Rebote al Alza (%)** · "
                        f"Confianza: `{tsb.confidence_label}`"
                    )
                    st_c1, st_c2, st_c3, st_c4 = st.columns(4)
                    st_c1.metric(
                        "Z-Score (20 velas)",
                        f"{tsb.z_score_20:+.2f}σ" if tsb.z_score_20 is not None else "—",
                    )
                    st_c2.metric("Reversión Φ(-Z)", f"{tsb.z_score_reversion_prob_pct:.1f}%")
                    st_c3.metric("Soporte Logístico", f"{tsb.support_confirmation_prob_pct:.1f}%")
                    st_c4.metric(
                        "Volatilidad 20v",
                        f"{tsb.volatility_20_pct:.2f}%" if tsb.volatility_20_pct is not None else "—",
                    )
                    h_cols = st.columns(3)
                    for idx_h, (h_bars, h_obj, comp_p) in enumerate(
                        [
                            (3, tsb.horizon_3, tsb.composite_prob_3_pct),
                            (5, tsb.horizon_5, tsb.composite_prob_5_pct),
                            (10, tsb.horizon_10, tsb.composite_prob_10_pct),
                        ]
                    ):
                        with h_cols[idx_h]:
                            emp_s = (
                                f"{h_obj.empirical_win_rate_pct:.1f}%"
                                if h_obj.empirical_win_rate_pct is not None
                                else "—"
                            )
                            ret_s = (
                                f"{h_obj.avg_return_pct:+.2f}%"
                                if h_obj.avg_return_pct is not None
                                else "—"
                            )
                            st.caption(
                                f"**+{h_bars} velas** · Compuesta: `{comp_p:.1f}%` · "
                                f"Bayes: `{h_obj.bayesian_prob_pct:.1f}%` · Empírica: `{emp_s}` · "
                                f"Wilson 95%: `{h_obj.wilson_lower_95_pct:.1f}%` · Retorno: `{ret_s}` (n={h_obj.sample_size})"
                            )

                    # Modo E: Enfoque Probabilístico MACD (Punto 1 + Punto 2)
                    tmp = target.get("macd_prob") or empty_macd_probability()
                    mh5 = tmp.horizon_5
                    st.markdown(
                        f"**Modo E · Probabilidad MACD (Punto 1 + Punto 2 · +5 velas)** · "
                        f"Régimen: `{tmp.active_regime_label}` · Confianza: `{tmp.confidence_label}`"
                    )
                    mp_c1, mp_c2, mp_c3, mp_c4 = st.columns(4)
                    mp_c1.metric(
                        "Punto 1 · Cruce MACD",
                        f"{mh5.all_cross_dist.bayesian_prob_pct:.1f}%",
                        f"n={mh5.all_cross_dist.sample_size} · Med {mh5.all_cross_dist.mean_return_pct:+.2f}%"
                        if mh5.all_cross_dist.mean_return_pct is not None
                        else f"n={mh5.all_cross_dist.sample_size}",
                    )
                    mp_c2.metric(
                        "Punto 2A · Cruce < 0",
                        f"{mh5.below_zero_cross_dist.bayesian_prob_pct:.1f}%",
                        f"n={mh5.below_zero_cross_dist.sample_size} · Med {mh5.below_zero_cross_dist.mean_return_pct:+.2f}%"
                        if mh5.below_zero_cross_dist.mean_return_pct is not None
                        else f"n={mh5.below_zero_cross_dist.sample_size}",
                    )
                    mp_c3.metric(
                        "Punto 2B · Divergencia",
                        f"{mh5.divergence_dist.bayesian_prob_pct:.1f}%",
                        f"n={mh5.divergence_dist.sample_size} · Med {mh5.divergence_dist.mean_return_pct:+.2f}%"
                        if mh5.divergence_dist.mean_return_pct is not None
                        else f"n={mh5.divergence_dist.sample_size}",
                    )
                    mp_c4.metric(
                        "Punto 1+2 · Prob. Empírica",
                        f"{mh5.empirical_up_prob_pct:.1f}%",
                        f"n={mh5.joint_dist.sample_size} · PF {mh5.joint_dist.profit_factor:.2f}"
                        if mh5.joint_dist.profit_factor is not None
                        else f"n={mh5.joint_dist.sample_size}",
                    )
                    mh_cols = st.columns(3)
                    for idx_mh, (mh_bars, mh_obj) in enumerate(
                        [(3, tmp.horizon_3), (5, tmp.horizon_5), (10, tmp.horizon_10)]
                    ):
                        with mh_cols[idx_mh]:
                            m_raw = (
                                f"{mh_obj.raw_empirical_up_pct:.1f}%"
                                if mh_obj.raw_empirical_up_pct is not None
                                else "—"
                            )
                            m_med = (
                                f"{mh_obj.joint_dist.median_return_pct:+.2f}%"
                                if mh_obj.joint_dist.median_return_pct is not None
                                else "—"
                            )
                            st.caption(
                                f"**+{mh_bars} velas** · Síntesis P1+2: `{mh_obj.empirical_up_prob_pct:.1f}%` · "
                                f"Emp. Pura: `{m_raw}` · Mediana P1+2: `{m_med}` (n={mh_obj.joint_dist.sample_size})"
                            )

                    d50, d200 = target["diag_50"], target["diag_200"]
                    bt = target["backtest"]
                    col_d1, col_d2 = st.columns(2)
                    with col_d1:
                        st.markdown("**Verificación SMA 50 & Backtest**")
                        if d50.sma_current is None:
                            st.caption("Velas insuficientes (< 50).")
                        else:
                            st.write(f"- SMA actual: `{d50.sma_current:.2f}` vs hace 10 velas: `{d50.sma_10_ago:.2f}` (Pendiente OK: `{d50.slope_positive_or_flat}`)")
                            st.write(f"- Precio > SMA hace 5-15 velas: `{d50.was_above_in_5_to_15}` | Toque: `{d50.touched_recently}` | Rebote: `{d50.closed_strictly_above}`")
                            if bt.sma_50.events_count > 0:
                                st.write(
                                    f"- **Backtest ({bt.sma_50.events_count} rebotes)**: "
                                    f"+5v Acierto `{bt.sma_50.win_rate_5_pct:.0f}%` (Media `{bt.sma_50.avg_return_5_pct:+.2f}%`) · "
                                    f"+10v Acierto `{bt.sma_50.win_rate_10_pct:.0f}%` (Media `{bt.sma_50.avg_return_10_pct:+.2f}%`)"
                                )
                    with col_d2:
                        st.markdown("**Verificación SMA 200 & Backtest**")
                        if d200.sma_current is None:
                            st.caption("Velas insuficientes (< 200).")
                        else:
                            st.write(f"- SMA actual: `{d200.sma_current:.2f}` vs hace 10 velas: `{d200.sma_10_ago:.2f}` (Pendiente OK: `{d200.slope_positive_or_flat}`)")
                            st.write(f"- Precio > SMA hace 5-15 velas: `{d200.was_above_in_5_to_15}` | Toque: `{d200.touched_recently}` | Rebote: `{d200.closed_strictly_above}`")
                            if bt.sma_200.events_count > 0:
                                st.write(
                                    f"- **Backtest ({bt.sma_200.events_count} rebotes)**: "
                                    f"+5v Acierto `{bt.sma_200.win_rate_5_pct:.0f}%` (Media `{bt.sma_200.avg_return_5_pct:+.2f}%`) · "
                                    f"+10v Acierto `{bt.sma_200.win_rate_10_pct:.0f}%` (Media `{bt.sma_200.avg_return_10_pct:+.2f}%`)"
                                )

            # Panel desplegable discreto con tickers omitidos
            omitted_items: List[Dict[str, str]] = []
            for inc in (cache_entry["incidents"] if cache_entry else []):
                info = ticker_info_map.get(inc["ticker"])
                omitted_items.append(
                    {
                        "Ticker": inc["ticker"],
                        "Compañía": info["name"] if info else inc["ticker"],
                        "Motivo": "Error de red",
                        "Detalle": inc["message"],
                    }
                )
            for r in all_rows:
                if r["valid_candles"] < SMA_LONG_PERIOD:
                    omitted_items.append(
                        {
                            "Ticker": r["ticker"],
                            "Compañía": r["name"],
                            "Motivo": "Historial insuficiente",
                            "Detalle": f"{r['valid_candles']} velas válidas (< 200 requeridas para SMA 200)",
                        }
                    )

            if omitted_items:
                with st.expander(f"Tickers omitidos o con historial parcial ({len(omitted_items)})"):
                    st.dataframe(pd.DataFrame(omitted_items), use_container_width=True, hide_index=True)

    with tab_universe:
        st.subheader("Universo Maestro Completo (580 valores sin recortes)")
        u_market = st.selectbox(
            "Índice a inspeccionar",
            options=["IBEX35", "DAX", "SP500", "EUROPE"],
            format_func=lambda m: str(MARKETS_METADATA[m]["label"]),
            key="universe_market",
        )
        u_list = get_tickers_by_market(u_market)
        u_query = st.text_input("Filtrar universo por ticker o nombre", key="universe_search").strip().lower()
        u_filtered = [
            x for x in u_list if not u_query or u_query in x["ticker"].lower() or u_query in x["name"].lower()
        ]
        st.caption(f"Mostrando {len(u_filtered)} de {len(u_list)} valores")
        st.dataframe(pd.DataFrame(u_filtered), use_container_width=True, hide_index=True)

    with tab_methodology:
        st.subheader("Metodología de Pullbacks sobre SMA 50 y SMA 200")
        st.markdown(
            """
            - **Modo A — Zona de Proximidad (±%)**: Exige pendiente alcista o neutra (`SMA actual >= SMA hace 10 velas`),
              cotización previa sobre la media hace 5–15 velas y distancia porcentual dentro de `[-umbral%, +umbral%]`.
            - **Modo B — Toque y Rebote Estricto**: Exige toque o perforación leve en el mínimo de la vela actual o anterior
              (`Low <= SMA * 1.002`) viniendo de cotizar por encima hace 5–15 velas, con cierre actual estrictamente superior (`Close > SMA`).
            - **Modo C — Pullback + Cruce MACD (al alza)**: Combina la señal de pullback en SMA 50/200 (Modo A o Modo B)
              con un cruce alcista confirmado del MACD `(12, 26, 9)` (`MACD anterior ≤ Señal anterior` y `MACD actual > Señal actual`).
            - **Modo D — Agente Estadístico y Probabilidades de Rebote al Alza (%)**: Monitoriza en tiempo real las **580 acciones**
              de toda la plataforma y calcula mediante **Bayes Empírico Beta(2,2)**, **Reversión Normal Z-Score `Φ(-Z)`**,
              **Confirmación Logística de Soporte** y **Cota Conservadora Wilson 95%** la probabilidad de rebote alcista expresada en **%**
              para horizontes de `+3`, `+5` y `+10` velas.
            - **Modo E — Probabilidad MACD (%) (Punto 1 + Punto 2)**: Construye la distribución condicional de retornos de cruces
              **MACD (12, 26, 9)** por debajo de cero y divergencias alcistas (media, mediana, cuantiles Q25/Q75 y Profit Factor) y
              calcula la probabilidad empírica (%) de que el precio suba a `+3`, `+5` y `+10` velas sobre las 580 acciones.
            - **Modo F — Agente de Opciones (GEX SPX/SPY)**: Calcula el perfil de Exposición a Gamma (`GEX_K = Γ_K × OI_K × 100 × S² × 0.01`)
              sobre cadenas reales públicas (Cboe Delayed Quotes API / respaldo `yfinance`), identificando **Gamma Flip**, **Call Wall**,
              **Put Wall**, horizontes temporales seleccionables (**0DTE, 1D, 2D, 3D, 4D, 5D, 1W y Mensuales**), **4 diseños elegibles de gráfico GEX**
              (Columnas Verticales, Curva & Gamma Flip, Calls vs Puts y Escalera Horizontal) y script Python autocontenido reproducible.
            - **Visor Interactivo Watchlist**: Permite seleccionar cualquier acción de tu lista de seguimiento para visualizar
              su gráfico OHLC en tiempo real con SMA 50/200, MACD (12, 26, 9), RSI (14) y ATR (14).
            - **Filtros Técnicos Avanzados**: Golden Cross (`SMA 50 > SMA 200`), Cruce MACD al alza, RSI(14) de Wilder,
              distancia normalizada en ATR(14) y volumen relativo mínimo sobre media de 20 velas.
            - **Backtest Rápido Histórico**: Mide sobre la serie descargada la tasa de acierto y retorno medio a +5 y +10 velas tras cada rebote Modo B.
            - **Fuente Única de Verdad (`data/tickers.json`)**: Los 580 tickers oficiales son compartidos entre TypeScript y Python, validados por GitHub Actions CI.
            """
        )


if __name__ == "__main__":
    main()
