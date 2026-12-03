from __future__ import annotations

import http.cookiejar
import json
import math
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests as _requests  # type: ignore
except ImportError:
    _requests = None

try:
    from curl_cffi import requests as _cffi_requests  # type: ignore
except ImportError:
    _cffi_requests = None

try:
    import yfinance as _yf  # type: ignore
except ImportError:
    _yf = None

from streamlit_core.options_gex import classify_expiry_bucket
from streamlit_core.yahoo_service import DEFAULT_HEADERS, fetch_yahoo_candles

CBOE_OPTIONS_URLS = (
    "https://cdn-api.cboe.com/api/global/delayed_quotes/options",
    "https://cdn.cboe.com/api/global/delayed_quotes/options",
)
YAHOO_OPTIONS_HOSTS = (
    "https://query1.finance.yahoo.com/v7/finance/options",
    "https://query2.finance.yahoo.com/v7/finance/options",
)
CBOE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.cboe.com",
    "Referer": "https://www.cboe.com/",
}
OCC_SYMBOL_REGEX = re.compile(r"^([A-Z0-9^._-]+?)(\d{6})([CP])(\d{8})$")
MAX_YAHOO_EXPIRATIONS = 8
STANDARD_OCC_ROOTS = {
    "SPX": {"SPX", "SPXW", "SPXO"},
    "SPY": {"SPY"},
}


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


def _parse_occ_symbol(symbol: str) -> Optional[Tuple[str, str, str, float]]:
    m = OCC_SYMBOL_REGEX.match(symbol.strip().upper())
    if not m:
        return None
    root = m.group(1)
    yymmdd = m.group(2)
    cp = m.group(3)
    strike_raw = int(m.group(4))
    if strike_raw <= 0:
        return None
    year = 2000 + int(yymmdd[:2])
    mm = yymmdd[2:4]
    dd = yymmdd[4:6]
    return root, f"{year}-{mm}-{dd}", ("call" if cp == "C" else "put"), strike_raw / 1000.0


def _fetch_cboe_json(cboe_symbol: str, timeout_sec: float = 18.0) -> Tuple[Dict[str, Any], str]:
    """
    Descarga JSON público de Cboe enviando Origin/Referer oficiales de cboe.com
    (necesarios en cdn-api.cboe.com para evitar HTTP 403) y usando curl_cffi/requests/urllib.
    """
    errors: List[str] = []

    for base_url in CBOE_OPTIONS_URLS:
        url = f"{base_url}/{cboe_symbol}.json"

        # 1. curl_cffi (instalado junto a yfinance>=0.2.50 en Streamlit Cloud): imita TLS de Chrome
        if _cffi_requests is not None:
            try:
                resp = _cffi_requests.get(
                    url,
                    headers=CBOE_HEADERS,
                    impersonate="chrome",
                    timeout=timeout_sec,
                )
                if resp.status_code == 200:
                    return resp.json(), f"curl_cffi ({base_url})"
                errors.append(f"cffi {base_url}: HTTP {resp.status_code}")
            except Exception as exc:
                errors.append(f"cffi {base_url}: {exc}")

        # 2. requests con cabeceras Cboe completas
        if _requests is not None:
            try:
                resp = _requests.get(url, headers=CBOE_HEADERS, timeout=timeout_sec)
                if resp.status_code == 200:
                    return resp.json(), f"requests ({base_url})"
                errors.append(f"requests {base_url}: HTTP {resp.status_code}")
            except Exception as exc:
                errors.append(f"requests {base_url}: {exc}")

        # 3. urllib estándar con cabeceras Cboe completas
        try:
            req = urllib.request.Request(url, headers=CBOE_HEADERS, method="GET")
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8")), f"urllib ({base_url})"
                errors.append(f"urllib {base_url}: HTTP {resp.status}")
        except Exception as exc:
            errors.append(f"urllib {base_url}: {exc}")

    raise RuntimeError(" | ".join(errors) if errors else "Sin respuesta de Cboe")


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
    transport_note: str,
) -> Dict[str, Any]:
    data = payload.get("data") or {}
    spot_price = float(data.get("current_price") or 0.0)
    raw_options = data.get("options") or []
    if not math.isfinite(spot_price) or spot_price <= 0.0 or not raw_options:
        raise RuntimeError(f"Cboe devolvió una cadena vacía o spot inválido para {underlying}")

    data_ts_iso = _parse_iso_or_fallback(data.get("timestamp") or payload.get("timestamp"))
    allowed_roots = STANDARD_OCC_ROOTS.get(underlying, {underlying})

    contracts: List[Dict[str, Any]] = []
    expirations_set = set()
    omitted_invalid = 0
    missing_oi_count = 0
    missing_greeks_count = 0

    for item in raw_options:
        sym = str(item.get("option") or "")
        occ = _parse_occ_symbol(sym)
        if occ is None or occ[0] not in allowed_roots:
            omitted_invalid += 1
            continue
        _root, expiration, opt_type, strike = occ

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
        missing_details.append(
            f"{omitted_invalid} contratos no estándar / ajustados (ej. raíces fuera de {sorted(allowed_roots)}) omitidos."
        )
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
        "proxy_for_underlying": None,
        "source_name": "CBOE_DELAYED",
        "source_label": f"Cboe Delayed Quotes API ({transport_note})",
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


def _fetch_yahoo_http_with_crumb(yf_symbol: str, underlying: str, counterpart_spot: Optional[float]) -> Dict[str, Any]:
    """
    Descarga la cadena pública /v7/finance/options obteniendo primero cookie + crumb
    desde fc.yahoo.com y /v1/test/getcrumb para evitar HTTP 401 Invalid Crumb.
    """
    encoded_sym = urllib.parse.quote(yf_symbol, safe="")

    def _get_json_and_crumb() -> Tuple[Dict[str, Any], Optional[str], Any]:
        if _requests is not None:
            sess = _requests.Session()
            sess.headers.update({"User-Agent": CBOE_HEADERS["User-Agent"]})
            sess.get("https://fc.yahoo.com", timeout=10)
            crumb_resp = sess.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=10)
            crumb = crumb_resp.text.strip() if crumb_resp.ok else ""
            if not crumb or "<" in crumb:
                raise RuntimeError(f"Crumb Yahoo inválido ({crumb_resp.status_code})")
            for host in YAHOO_OPTIONS_HOSTS:
                r = sess.get(f"{host}/{encoded_sym}?crumb={urllib.parse.quote(crumb)}", timeout=12)
                if r.ok:
                    return r.json(), crumb, sess
            raise RuntimeError("Yahoo v7 options no respondió 200 con crumb")

        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        opener.addheaders = [("User-Agent", CBOE_HEADERS["User-Agent"])]
        try:
            opener.open("https://fc.yahoo.com", timeout=10).read()
        except Exception:
            pass
        with opener.open("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=10) as cr:
            crumb = cr.read().decode("utf-8").strip()
        if not crumb or "<" in crumb:
            raise RuntimeError("Crumb Yahoo inválido")
        for host in YAHOO_OPTIONS_HOSTS:
            try:
                with opener.open(f"{host}/{encoded_sym}?crumb={urllib.parse.quote(crumb)}", timeout=12) as resp:
                    return json.loads(resp.read().decode("utf-8")), crumb, opener
            except Exception:
                continue
        raise RuntimeError("Yahoo v7 options no respondió 200 con urllib+crumb")

    first_payload, crumb, client = _get_json_and_crumb()
    res_list = (first_payload.get("optionChain") or {}).get("result") or []
    if not res_list:
        raise RuntimeError(f"Yahoo v7 sin resultados para {yf_symbol}")

    first_res = res_list[0]
    quote = first_res.get("quote") or {}
    spot_price = float(quote.get("regularMarketPrice") or 0.0)
    all_exp_ts = list(first_res.get("expirationDates") or [])[:MAX_YAHOO_EXPIRATIONS]
    option_buckets = list(first_res.get("options") or [])
    if not math.isfinite(spot_price) or spot_price <= 0.0 or not all_exp_ts:
        raise RuntimeError(f"Yahoo v7 no devolvió vencimientos ni spot válido para {yf_symbol}")

    reg_time = quote.get("regularMarketTime")
    data_ts_iso = (
        datetime.fromtimestamp(float(reg_time), tz=timezone.utc).isoformat()
        if isinstance(reg_time, (int, float)) and reg_time > 0
        else datetime.now(timezone.utc).isoformat()
    )

    loaded_ts = {b.get("expirationDate") for b in option_buckets if b.get("expirationDate")}
    skipped_exps: List[str] = []

    for exp_ts in all_exp_ts:
        if exp_ts in loaded_ts:
            continue
        fetched = False
        for host in YAHOO_OPTIONS_HOSTS:
            url = f"{host}/{encoded_sym}?date={int(exp_ts)}&crumb={urllib.parse.quote(str(crumb))}"
            try:
                if _requests is not None and isinstance(client, _requests.Session):
                    sub = client.get(url, timeout=10)
                    if sub.ok:
                        sub_res = ((sub.json().get("optionChain") or {}).get("result") or [])
                        if sub_res:
                            option_buckets.extend(sub_res[0].get("options") or [])
                            fetched = True
                            break
                else:
                    with client.open(url, timeout=10) as sub:
                        sub_json = json.loads(sub.read().decode("utf-8"))
                        sub_res = ((sub_json.get("optionChain") or {}).get("result") or [])
                        if sub_res:
                            option_buckets.extend(sub_res[0].get("options") or [])
                            fetched = True
                            break
            except Exception:
                continue
        if not fetched:
            skipped_exps.append(datetime.fromtimestamp(float(exp_ts), tz=timezone.utc).strftime("%Y-%m-%d"))

    contracts: List[Dict[str, Any]] = []
    expirations_set = set()
    missing_oi_count = 0
    missing_iv_count = 0

    for bucket in option_buckets:
        exp_ts = bucket.get("expirationDate")
        if not exp_ts:
            continue
        exp_str = datetime.fromtimestamp(float(exp_ts), tz=timezone.utc).strftime("%Y-%m-%d")
        dte_days = _compute_dte_days(exp_str, data_ts_iso)
        expirations_set.add(exp_str)

        for opt_type, items in (("call", bucket.get("calls") or []), ("put", bucket.get("puts") or [])):
            for item in items:
                strike_raw = item.get("strike")
                try:
                    strike = float(strike_raw)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(strike) or strike <= 0.0:
                    continue
                oi_raw = item.get("openInterest")
                iv_raw = item.get("impliedVolatility")
                vol_raw = item.get("volume")
                oi = float(oi_raw) if isinstance(oi_raw, (int, float)) and math.isfinite(float(oi_raw)) else None
                iv = float(iv_raw) if isinstance(iv_raw, (int, float)) and math.isfinite(float(iv_raw)) else None
                vol = float(vol_raw) if isinstance(vol_raw, (int, float)) and math.isfinite(float(vol_raw)) else None

                if oi is None or oi <= 0.0:
                    missing_oi_count += 1
                if iv is None or iv <= 0.001:
                    missing_iv_count += 1

                contracts.append(
                    {
                        "symbol": str(item.get("contractSymbol") or f"{underlying}_{exp_str}_{opt_type}_{strike}"),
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
                        "bid": float(item["bid"]) if isinstance(item.get("bid"), (int, float)) else None,
                        "ask": float(item["ask"]) if isinstance(item.get("ask"), (int, float)) else None,
                        "last_price": float(item["lastPrice"]) if isinstance(item.get("lastPrice"), (int, float)) else None,
                    }
                )

    if not contracts:
        raise RuntimeError(f"Yahoo v7 no devolvió contratos válidos para {yf_symbol}")

    counterpart_ticker = "SPY" if underlying == "SPX" else "^GSPC"
    spx_spy_ratio: Optional[float] = None
    if counterpart_spot is not None and counterpart_spot > 0.0 and spot_price > 0.0:
        spx_spy_ratio = (spot_price / counterpart_spot) if underlying == "SPX" else (counterpart_spot / spot_price)

    missing_details: List[str] = []
    if skipped_exps:
        missing_details.append(f"Vencimientos omitidos por rate-limit: {', '.join(skipped_exps)}.")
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
        "proxy_for_underlying": None,
        "source_name": "YAHOO_FINANCE",
        "source_label": f"Yahoo Finance Options v7 ({yf_symbol})",
        "spot_price": spot_price,
        "counterpart_ticker": counterpart_ticker,
        "counterpart_spot": counterpart_spot,
        "spx_spy_ratio": spx_spy_ratio,
        "data_timestamp_iso": data_ts_iso,
        "fetched_at_ms": int(time.time() * 1000),
        "latency_notice": "Datos con retraso estándar (~15 min) · Open Interest del cierre anterior (EOD).",
        "gamma_source_note": "Yahoo Finance no provee griegas directas: Gamma calculada vía Black-Scholes desde IV reportada (r=4,25%, q=1,30%).",
        "contracts": contracts,
        "expirations_available": sorted(expirations_set),
        "raw_contracts_count": len(contracts),
        "omitted_invalid_contracts": 0,
        "missing_details": missing_details,
    }


def _fetch_yfinance_fallback(
    yf_symbol: str,
    underlying: str,
    counterpart_spot: Optional[float],
) -> Dict[str, Any]:
    if _yf is None:
        raise RuntimeError("La librería yfinance no está instalada para el respaldo.")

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
        "proxy_for_underlying": None,
        "source_name": "YAHOO_FINANCE",
        "source_label": f"yfinance / Yahoo Finance Options ({yf_symbol})",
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
    Descarga la cadena pública real de opciones para SPX o SPY:
    1) Cboe Delayed Quotes API (con cabeceras Origin/Referer de cboe.com y curl_cffi/requests).
    2) Respaldo Yahoo Finance con sesión cookie+crumb (^SPX o SPY) e yfinance.
    3) Si se solicitó SPX pero solo responde SPY en respaldo, cambia explícitamente al proxy SPY
       informando el factor SPX/SPY sin mezclar strikes ni fabricar valores.
    """
    clean_underlying = "SPY" if str(underlying).upper() == "SPY" else "SPX"
    cboe_symbol = "_SPX" if clean_underlying == "SPX" else "SPY"
    counterpart_ticker = "SPY" if clean_underlying == "SPX" else "^GSPC"
    counterpart_spot = _fetch_counterpart_spot(counterpart_ticker)

    attempt_errors: List[str] = []

    # 1. Cboe Delayed Quotes (SPX o SPY directo)
    try:
        payload, transport_note = _fetch_cboe_json(cboe_symbol, timeout_sec=18.0)
        return _parse_cboe_payload(payload, clean_underlying, counterpart_spot, transport_note)
    except Exception as exc:
        attempt_errors.append(f"Cboe {clean_underlying}: {exc}")

    # 2. Yahoo Finance HTTP con crumb + yfinance para el símbolo principal
    yf_primary = "^SPX" if clean_underlying == "SPX" else "SPY"
    try:
        res = _fetch_yahoo_http_with_crumb(yf_primary, clean_underlying, counterpart_spot)
        res["missing_details"].insert(0, f"Cboe no respondió ({attempt_errors[-1]}). Se activó Yahoo Finance v7 ({yf_primary}).")
        return res
    except Exception as exc:
        attempt_errors.append(f"Yahoo v7 {yf_primary}: {exc}")

    try:
        res = _fetch_yfinance_fallback(yf_primary, clean_underlying, counterpart_spot)
        res["missing_details"].insert(0, f"Cboe no respondió; respaldo yfinance ({yf_primary}) activo.")
        return res
    except Exception as exc:
        attempt_errors.append(f"yfinance {yf_primary}: {exc}")

    # 3. Si SPX falló en Cboe y ^SPX falló en Yahoo, usar SPY explícitamente como proxy líquido de SPX
    if clean_underlying == "SPX":
        spx_ref_spot = _fetch_counterpart_spot("^GSPC")
        spy_chain: Optional[Dict[str, Any]] = None
        proxy_err: List[str] = []

        try:
            c_payload, c_note = _fetch_cboe_json("SPY", timeout_sec=18.0)
            spy_chain = _parse_cboe_payload(c_payload, "SPY", spx_ref_spot, c_note)
        except Exception as exc:
            proxy_err.append(f"Cboe SPY: {exc}")

        if spy_chain is None:
            try:
                spy_chain = _fetch_yahoo_http_with_crumb("SPY", "SPY", spx_ref_spot)
            except Exception as exc:
                proxy_err.append(f"Yahoo v7 SPY: {exc}")

        if spy_chain is None:
            try:
                spy_chain = _fetch_yfinance_fallback("SPY", "SPY", spx_ref_spot)
            except Exception as exc:
                proxy_err.append(f"yfinance SPY: {exc}")

        if spy_chain is not None:
            spy_chain["proxy_for_underlying"] = "SPX"
            spy_chain["source_label"] = f"{spy_chain['source_label']} · Proxy líquido SPY de SPX"
            spy_chain["missing_details"].insert(
                0,
                f"SPX directo no estuvo disponible ({' ; '.join(attempt_errors)}). "
                "Se activó el proxy líquido SPY sin mezclar strikes ni precios de SPX.",
            )
            return spy_chain
        attempt_errors.extend(proxy_err)

    raise RuntimeError(
        f"No se pudo obtener cadena pública real para {clean_underlying} (sin inventar datos). "
        + " | ".join(attempt_errors)
    )
