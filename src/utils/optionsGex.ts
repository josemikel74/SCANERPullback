import type {
  DealerConvention,
  OptionContractQuote,
  OptionsExpiryBucket,
  OptionsExpiryFilter,
  OptionsGammaCurvePoint,
  OptionsGexAnalysis,
  OptionsStrikeGexRow,
  OptionsUnderlying,
} from '../types/market';

export const CONTRACT_MULTIPLIER = 100;
export const DEFAULT_RISK_FREE_RATE = 0.0425;
export const DEFAULT_DIVIDEND_YIELD = 0.013;
export const MIN_TIME_TO_EXPIRY_YEARS = 1 / (365 * 6.5);
const INV_SQRT_2PI = 1 / Math.sqrt(2 * Math.PI);

export const EXPIRY_FILTER_MAX_DTE: Record<string, number> = {
  '0DTE': 0,
  '1D': 1,
  '2D': 2,
  '3D': 3,
  '4D': 4,
  '5D': 5,
  '1W': 7,
};

/**
 * Evalúa si un contrato entra en el horizonte temporal seleccionado (1D, 2D, 3D, 4D, 5D, 1W, 0DTE, Mensuales).
 */
export function matchesExpiryFilter(
  dteDays: number,
  bucket: OptionsExpiryBucket,
  expiryFilter: OptionsExpiryFilter
): boolean {
  if (expiryFilter === 'ALL') return true;
  if (expiryFilter === 'MONTHLY') return dteDays > 7;
  if (expiryFilter === 'WEEKLY') return bucket === 'WEEKLY' || (dteDays >= 2 && dteDays <= 7);
  const maxDte = EXPIRY_FILTER_MAX_DTE[expiryFilter];
  if (typeof maxDte === 'number') {
    return dteDays <= maxDte;
  }
  return bucket === expiryFilter;
}

/**
 * Clasifica un vencimiento en 0DTE (<=1 día), Semanal (2-7 días) o Mensual/Trimestral (>7 días).
 */
export function classifyExpiryBucket(dteDays: number): OptionsExpiryBucket {
  if (dteDays <= 1) return '0DTE';
  if (dteDays <= 7) return 'WEEKLY';
  return 'MONTHLY';
}

/**
 * Función de densidad normal estándar phi(x).
 */
export function standardNormalPdf(x: number): number {
  if (!Number.isFinite(x)) return 0;
  return INV_SQRT_2PI * Math.exp(-0.5 * x * x);
}

/**
 * Gamma Black-Scholes exacta con rendimiento por dividendo continuo q.
 * Devuelve 0 ante entradas inválidas para evitar NaN/Infinity.
 */
export function calculateBlackScholesGamma(
  spot: number,
  strike: number,
  timeToExpiryYears: number,
  impliedVol: number,
  riskFreeRate = DEFAULT_RISK_FREE_RATE,
  dividendYield = DEFAULT_DIVIDEND_YIELD
): number {
  if (
    !Number.isFinite(spot) ||
    !Number.isFinite(strike) ||
    !Number.isFinite(timeToExpiryYears) ||
    !Number.isFinite(impliedVol) ||
    spot <= 0 ||
    strike <= 0 ||
    impliedVol <= 0.001
  ) {
    return 0;
  }

  const t = Math.max(timeToExpiryYears, MIN_TIME_TO_EXPIRY_YEARS);
  const sqrtT = Math.sqrt(t);
  const volSqrtT = impliedVol * sqrtT;
  if (volSqrtT <= 1e-9) return 0;

  const d1 =
    (Math.log(spot / strike) +
      (riskFreeRate - dividendYield + 0.5 * impliedVol * impliedVol) * t) /
    volSqrtT;

  const gamma =
    (Math.exp(-dividendYield * t) * standardNormalPdf(d1)) /
    (spot * volSqrtT);

  return Number.isFinite(gamma) && gamma >= 0 ? gamma : 0;
}

/**
 * Fórmula institucional de GEX por contrato en dólares por cada 1% de movimiento del spot S:
 * GEX_K = Gamma_K * OpenInterest_K * 100 * S^2 * 0.01
 */
export function calculateContractGexDollars(
  gamma: number,
  openInterest: number,
  spot: number,
  multiplier = CONTRACT_MULTIPLIER
): number {
  if (
    !Number.isFinite(gamma) ||
    !Number.isFinite(openInterest) ||
    !Number.isFinite(spot) ||
    gamma <= 0 ||
    openInterest <= 0 ||
    spot <= 0
  ) {
    return 0;
  }
  return gamma * openInterest * multiplier * spot * spot * 0.01;
}

interface ValidatedContract {
  contract: OptionContractQuote;
  gamma: number;
  usedDirectGamma: boolean;
  timeYears: number;
  oi: number;
}

export interface ComputeGexOptions {
  expiryFilter?: OptionsExpiryFilter;
  convention?: DealerConvention;
  strikeWindowPct?: number;
}

/**
 * Calcula el perfil completo de Exposición a Gamma (GEX), Gamma Flip, Call Wall,
 * Put Wall y desglose 0DTE vs Mensuales sin inventar nunca datos faltantes.
 */
export function computeOptionsGexAnalysis(
  contracts: OptionContractQuote[],
  spotPrice: number,
  underlying: OptionsUnderlying,
  options: ComputeGexOptions = {}
): OptionsGexAnalysis {
  const expiryFilter: OptionsExpiryFilter = options.expiryFilter ?? 'ALL';
  const convention: DealerConvention =
    options.convention ?? 'STANDARD_LONG_CALL_SHORT_PUT';
  const strikeWindowPct = options.strikeWindowPct ?? 8;

  const callSign = convention === 'STANDARD_LONG_CALL_SHORT_PUT' ? 1 : -1;
  const putSign = convention === 'STANDARD_LONG_CALL_SHORT_PUT' ? -1 : 1;

  let zeroOrMissingOi = 0;
  let missingGammaAndIv = 0;
  let invalidStrikeOrPrice = 0;

  let dte0GrossGex = 0;
  let weeklyGrossGex = 0;
  let monthlyGrossGex = 0;

  const validatedAll: ValidatedContract[] = [];

  for (const c of contracts) {
    if (
      !Number.isFinite(c.strike) ||
      c.strike <= 0 ||
      !Number.isFinite(spotPrice) ||
      spotPrice <= 0
    ) {
      invalidStrikeOrPrice += 1;
      continue;
    }
    if (
      c.openInterest === null ||
      !Number.isFinite(c.openInterest) ||
      c.openInterest <= 0
    ) {
      zeroOrMissingOi += 1;
      continue;
    }

    const timeYears = Math.max(c.dteDays / 365, MIN_TIME_TO_EXPIRY_YEARS);
    let gammaVal = 0;
    let usedDirectGamma = false;

    if (c.gamma !== null && Number.isFinite(c.gamma) && c.gamma > 0) {
      gammaVal = c.gamma;
      usedDirectGamma = true;
    } else if (
      c.impliedVolatility !== null &&
      Number.isFinite(c.impliedVolatility) &&
      c.impliedVolatility > 0.001
    ) {
      gammaVal = calculateBlackScholesGamma(
        spotPrice,
        c.strike,
        timeYears,
        c.impliedVolatility
      );
      usedDirectGamma = false;
    }

    if (gammaVal <= 0 || !Number.isFinite(gammaVal)) {
      missingGammaAndIv += 1;
      continue;
    }

    const gross = calculateContractGexDollars(gammaVal, c.openInterest, spotPrice);
    if (c.bucket === '0DTE') dte0GrossGex += gross;
    else if (c.bucket === 'WEEKLY') weeklyGrossGex += gross;
    else monthlyGrossGex += gross;

    validatedAll.push({
      contract: c,
      gamma: gammaVal,
      usedDirectGamma,
      timeYears,
      oi: c.openInterest,
    });
  }

  const totalBucketGross = dte0GrossGex + weeklyGrossGex + monthlyGrossGex;
  const dte0SharePct =
    totalBucketGross > 0 ? (dte0GrossGex / totalBucketGross) * 100 : 0;
  const weeklySharePct =
    totalBucketGross > 0 ? (weeklyGrossGex / totalBucketGross) * 100 : 0;
  const monthlySharePct =
    totalBucketGross > 0 ? (monthlyGrossGex / totalBucketGross) * 100 : 0;

  const activeContracts = validatedAll.filter((item) =>
    matchesExpiryFilter(item.contract.dteDays, item.contract.bucket, expiryFilter)
  );

  interface StrikeAccumulator {
    strike: number;
    callGex: number;
    putGexAbs: number;
    callOi: number;
    putOi: number;
    callVolume: number;
    putVolume: number;
    callIvSum: number;
    callIvCount: number;
    putIvSum: number;
    putIvCount: number;
  }

  const strikeMap = new Map<number, StrikeAccumulator>();
  const expirationsSet = new Set<string>();
  let contractsWithDirectGamma = 0;
  let contractsWithBsGamma = 0;

  for (const item of activeContracts) {
    const c = item.contract;
    expirationsSet.add(c.expiration);
    if (item.usedDirectGamma) contractsWithDirectGamma += 1;
    else contractsWithBsGamma += 1;

    const gex = calculateContractGexDollars(item.gamma, item.oi, spotPrice);
    let acc = strikeMap.get(c.strike);
    if (!acc) {
      acc = {
        strike: c.strike,
        callGex: 0,
        putGexAbs: 0,
        callOi: 0,
        putOi: 0,
        callVolume: 0,
        putVolume: 0,
        callIvSum: 0,
        callIvCount: 0,
        putIvSum: 0,
        putIvCount: 0,
      };
      strikeMap.set(c.strike, acc);
    }

    const vol = c.volume !== null && Number.isFinite(c.volume) && c.volume > 0 ? c.volume : 0;
    const hasIv =
      c.impliedVolatility !== null &&
      Number.isFinite(c.impliedVolatility) &&
      c.impliedVolatility > 0;

    if (c.optionType === 'call') {
      acc.callGex += gex;
      acc.callOi += item.oi;
      acc.callVolume += vol;
      if (hasIv && c.impliedVolatility !== null) {
        acc.callIvSum += c.impliedVolatility;
        acc.callIvCount += 1;
      }
    } else {
      acc.putGexAbs += gex;
      acc.putOi += item.oi;
      acc.putVolume += vol;
      if (hasIv && c.impliedVolatility !== null) {
        acc.putIvSum += c.impliedVolatility;
        acc.putIvCount += 1;
      }
    }
  }

  const sortedAccumulators = Array.from(strikeMap.values()).sort(
    (a, b) => a.strike - b.strike
  );

  let callGexTotal = 0;
  let putGexAbsTotal = 0;
  let netGexTotal = 0;

  // Identificar Call Wall (preferencia strikes >= spot) y Put Wall (preferencia strikes <= spot)
  let callWall: number | null = null;
  let callWallGex = 0;
  let putWall: number | null = null;
  let putWallGexAbs = 0;

  const aboveSpotCalls = sortedAccumulators.filter(
    (r) => r.strike >= spotPrice && r.callGex > 0
  );
  const callCandidates =
    aboveSpotCalls.length > 0
      ? aboveSpotCalls
      : sortedAccumulators.filter((r) => r.callGex > 0);
  for (const cand of callCandidates) {
    if (cand.callGex > callWallGex) {
      callWallGex = cand.callGex;
      callWall = cand.strike;
    }
  }

  const belowSpotPuts = sortedAccumulators.filter(
    (r) => r.strike <= spotPrice && r.putGexAbs > 0
  );
  const putCandidates =
    belowSpotPuts.length > 0
      ? belowSpotPuts
      : sortedAccumulators.filter((r) => r.putGexAbs > 0);
  for (const cand of putCandidates) {
    if (cand.putGexAbs > putWallGexAbs) {
      putWallGexAbs = cand.putGexAbs;
      putWall = cand.strike;
    }
  }

  // Cálculo de Gamma Flip mediante revaluación Black-Scholes en rejilla [0.85*S .. 1.15*S]
  const ivContracts = activeContracts.filter(
    (item) =>
      item.contract.impliedVolatility !== null &&
      Number.isFinite(item.contract.impliedVolatility) &&
      item.contract.impliedVolatility > 0.001
  );

  let gammaFlip: number | null = null;
  let gammaFlipMethod: 'BS_REVALUATION' | 'CUMULATIVE_STRIKE' | 'NONE_IN_RANGE' =
    'NONE_IN_RANGE';
  let gammaCurve: OptionsGammaCurvePoint[] = [];

  if (
    spotPrice > 0 &&
    activeContracts.length > 0 &&
    ivContracts.length >= Math.max(1, Math.floor(activeContracts.length * 0.4))
  ) {
    const gridSteps = 60;
    const minS = spotPrice * 0.85;
    const maxS = spotPrice * 1.15;
    const step = (maxS - minS) / gridSteps;

    const gridPoints: Array<{ s: number; netGex: number }> = [];
    for (let idx = 0; idx <= gridSteps; idx++) {
      const sCand = minS + idx * step;
      let netAtCand = 0;
      for (const item of ivContracts) {
        const iv = item.contract.impliedVolatility as number;
        const g = calculateBlackScholesGamma(
          sCand,
          item.contract.strike,
          item.timeYears,
          iv
        );
        const gexVal = calculateContractGexDollars(g, item.oi, sCand);
        const sign = item.contract.optionType === 'call' ? callSign : putSign;
        netAtCand += gexVal * sign;
      }
      gridPoints.push({ s: sCand, netGex: netAtCand });
    }

    gammaCurve = gridPoints.map((p) => ({ spot: p.s, netGex: p.netGex }));

    const negToPosCrossings: number[] = [];
    const anyCrossings: number[] = [];
    for (let idx = 1; idx < gridPoints.length; idx++) {
      const p0 = gridPoints[idx - 1];
      const p1 = gridPoints[idx];
      if ((p0.netGex < 0 && p1.netGex >= 0) || (p0.netGex > 0 && p1.netGex <= 0)) {
        const denom = p1.netGex - p0.netGex;
        const t = Math.abs(denom) > 1e-12 ? -p0.netGex / denom : 0.5;
        const crossSpot = p0.s + t * (p1.s - p0.s);
        anyCrossings.push(crossSpot);
        if (p0.netGex < 0 && p1.netGex >= 0) {
          negToPosCrossings.push(crossSpot);
        }
      }
    }

    const chosenList =
      negToPosCrossings.length > 0 ? negToPosCrossings : anyCrossings;
    if (chosenList.length > 0) {
      gammaFlip = chosenList.reduce((best, curr) =>
        Math.abs(curr - spotPrice) < Math.abs(best - spotPrice) ? curr : best
      );
      gammaFlipMethod = 'BS_REVALUATION';
    }
  }

  // Fallback determinista si faltan IVs en toda la cadena: cruce en strikes acumulados ordenados
  if (sortedAccumulators.length >= 2 && (gammaFlip === null || gammaCurve.length === 0)) {
    const windowAcc = sortedAccumulators.filter(
      (r) => r.strike >= spotPrice * 0.85 && r.strike <= spotPrice * 1.15
    );
    const seq = windowAcc.length >= 2 ? windowAcc : sortedAccumulators;
    let runningNet = 0;
    const cumPoints: Array<{ strike: number; cumNet: number }> = [];
    for (const r of seq) {
      runningNet += r.callGex * callSign + r.putGexAbs * putSign;
      cumPoints.push({ strike: r.strike, cumNet: runningNet });
    }
    if (gammaCurve.length === 0) {
      gammaCurve = cumPoints.map((p) => ({ spot: p.strike, netGex: p.cumNet }));
    }
    if (gammaFlip === null) {
      const candidates: number[] = [];
      for (let i = 1; i < cumPoints.length; i++) {
        const a = cumPoints[i - 1];
        const b = cumPoints[i];
        if ((a.cumNet < 0 && b.cumNet >= 0) || (a.cumNet > 0 && b.cumNet <= 0)) {
          const denom = b.cumNet - a.cumNet;
          const frac = Math.abs(denom) > 1e-12 ? -a.cumNet / denom : 0.5;
          candidates.push(a.strike + frac * (b.strike - a.strike));
        }
      }
      if (candidates.length > 0) {
        gammaFlip = candidates.reduce((best, curr) =>
          Math.abs(curr - spotPrice) < Math.abs(best - spotPrice) ? curr : best
        );
        gammaFlipMethod = 'CUMULATIVE_STRIKE';
      }
    }
  }

  let closestSpotStrike: number | null = null;
  let minSpotDiff = Number.POSITIVE_INFINITY;
  let closestFlipStrike: number | null = null;
  let minFlipDiff = Number.POSITIVE_INFINITY;

  for (const r of sortedAccumulators) {
    const sDiff = Math.abs(r.strike - spotPrice);
    if (sDiff < minSpotDiff) {
      minSpotDiff = sDiff;
      closestSpotStrike = r.strike;
    }
    if (gammaFlip !== null) {
      const fDiff = Math.abs(r.strike - gammaFlip);
      if (fDiff < minFlipDiff) {
        minFlipDiff = fDiff;
        closestFlipStrike = r.strike;
      }
    }
  }

  const allStrikes: OptionsStrikeGexRow[] = sortedAccumulators.map((acc) => {
    const callGexSigned = acc.callGex * callSign;
    const putGexSigned = acc.putGexAbs * putSign;
    const netGex = callGexSigned + putGexSigned;

    callGexTotal += acc.callGex;
    putGexAbsTotal += acc.putGexAbs;
    netGexTotal += netGex;

    return {
      strike: acc.strike,
      callGex: acc.callGex,
      putGexAbs: acc.putGexAbs,
      callGexSigned,
      putGexSigned,
      netGex,
      callOi: acc.callOi,
      putOi: acc.putOi,
      totalOi: acc.callOi + acc.putOi,
      callVolume: acc.callVolume,
      putVolume: acc.putVolume,
      callIvAvg: acc.callIvCount > 0 ? acc.callIvSum / acc.callIvCount : null,
      putIvAvg: acc.putIvCount > 0 ? acc.putIvSum / acc.putIvCount : null,
      distanceFromSpotPct:
        spotPrice > 0 ? ((acc.strike - spotPrice) / spotPrice) * 100 : 0,
      isCallWall: callWall !== null && acc.strike === callWall,
      isPutWall: putWall !== null && acc.strike === putWall,
      isClosestToSpot:
        closestSpotStrike !== null && acc.strike === closestSpotStrike,
      isClosestToFlip:
        closestFlipStrike !== null && acc.strike === closestFlipStrike,
    };
  });

  const visibleStrikes = allStrikes.filter(
    (r) =>
      Math.abs(r.distanceFromSpotPct) <= strikeWindowPct ||
      r.isCallWall ||
      r.isPutWall ||
      r.isClosestToFlip
  );

  const grossTotal = callGexTotal + putGexAbsTotal;
  const gammaRegime =
    grossTotal <= 0
      ? 'NEUTRAL'
      : netGexTotal >= grossTotal * 0.015
        ? 'POSITIVE'
        : netGexTotal <= -grossTotal * 0.015
          ? 'NEGATIVE'
          : 'NEUTRAL';

  return {
    summary: {
      underlying,
      expiryFilter,
      convention,
      spotPrice,
      netGexTotal,
      callGexTotal,
      putGexAbsTotal,
      gammaRegime,
      gammaFlip,
      gammaFlipMethod,
      callWall,
      callWallGex,
      putWall,
      putWallGexAbs,
      dte0GrossGex,
      weeklyGrossGex,
      monthlyGrossGex,
      dte0SharePct,
      weeklySharePct,
      monthlySharePct,
      validContractsUsed: activeContracts.length,
      omittedContractsCount:
        zeroOrMissingOi + missingGammaAndIv + invalidStrikeOrPrice,
      omittedReasonCounts: {
        zeroOrMissingOi,
        missingGammaAndIv,
        invalidStrikeOrPrice,
      },
      contractsWithDirectGamma,
      contractsWithBsGamma,
      activeExpirationsCount: expirationsSet.size,
    },
    allStrikes,
    visibleStrikes,
    gammaCurve,
  };
}

/**
 * Formatea cifras monetarias grandes de GEX (ej. $412,5M, -$1,28B).
 */
export function formatGexCurrency(value: number, signed = true): string {
  if (!Number.isFinite(value)) return '—';
  const abs = Math.abs(value);
  const signPrefix = value < 0 ? '-' : signed && value > 0 ? '+' : '';
  if (abs >= 1_000_000_000) {
    return `${signPrefix}$${(abs / 1_000_000_000).toFixed(2).replace('.', ',')}B`;
  }
  if (abs >= 1_000_000) {
    return `${signPrefix}$${(abs / 1_000_000).toFixed(2).replace('.', ',')}M`;
  }
  if (abs >= 1_000) {
    return `${signPrefix}$${(abs / 1_000).toFixed(1).replace('.', ',')}K`;
  }
  return `${signPrefix}$${abs.toFixed(0)}`;
}

/**
 * Genera el script Python autocontenido y reproducible solicitado para Modo F.
 */
export function buildReproducibleGexPythonScript(
  underlying: OptionsUnderlying
): string {
  const cboeSymbol = underlying === 'SPX' ? '_SPX' : 'SPY';
  const yfSymbol = underlying === 'SPX' ? '^SPX' : 'SPY';
  return `"""
Agente Cuantitativo de Gamma Exposure (GEX) — ${underlying}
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

UNDERLYING = "${underlying}"
CBOE_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/${cboeSymbol}.json"
CBOE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.cboe.com",
    "Referer": "https://www.cboe.com/",
}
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
    pattern = re.compile(r"([A-Z0-9^]+?)(\\d{6})([CP])(\\d{8})$")
    allowed = {"SPX", "SPXW", "SPXO"} if UNDERLYING == "SPX" else {"SPY"}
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
            continue  # No inventar OI faltante
        dte = max(0, (exp_dt - today).days)
        if not gamma or gamma <= 0:
            if not iv or iv <= 0.001:
                continue
            gamma = bs_gamma(spot, strike, dte / 365.0, float(iv))
        # GEX_K = Gamma * OI * 100 * S^2 * 0.01 (Convención: Dealers largos Call (+), cortos Put (-))
        gex = float(gamma) * float(oi) * MULTIPLIER * (spot ** 2) * 0.01
        rows.append({
            "strike": strike,
            "type": opt_type,
            "oi": float(oi),
            "iv": float(iv) if iv else None,
            "dte": dte,
            "call_gex": gex if opt_type == "call" else 0.0,
            "put_gex": -gex if opt_type == "put" else 0.0,
        })
    return spot, ts, pd.DataFrame(rows)

def main():
    used_symbol = UNDERLYING
    try:
        spot, ts, df = fetch_cboe_chain()
        source = "Cboe Delayed Quotes (~15 min retraso, OI cierre anterior)"
    except Exception as exc:
        import yfinance as yf
        tkr = yf.Ticker("${yfSymbol}")
        exps = list(getattr(tkr, "options", []) or [])
        if not exps and UNDERLYING == "SPX":
            used_symbol = "SPY"
            tkr = yf.Ticker("SPY")
            exps = list(getattr(tkr, "options", []) or [])
        spot = float(tkr.fast_info["last_price"])
        ts = datetime.now(timezone.utc).isoformat()
        source = f"yfinance ({used_symbol}, respaldo tras: {exc})"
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
                    rows.append({
                        "strike": strike, "type": opt_type, "oi": float(oi), "iv": float(iv), "dte": dte,
                        "call_gex": gex if opt_type == "call" else 0.0,
                        "put_gex": -gex if opt_type == "put" else 0.0,
                    })
        df = pd.DataFrame(rows)

    grouped = df.groupby("strike", as_index=False).agg({"call_gex": "sum", "put_gex": "sum", "oi": "sum"})
    grouped["net_gex"] = grouped["call_gex"] + grouped["put_gex"]
    above = grouped[grouped["strike"] >= spot]
    below = grouped[grouped["strike"] <= spot]
    call_wall = above.loc[above["call_gex"].idxmax(), "strike"] if not above.empty else None
    put_wall = below.loc[below["put_gex"].idxmin(), "strike"] if not below.empty else None

    view = grouped[(grouped["strike"] >= spot * 0.92) & (grouped["strike"] <= spot * 1.08)]
    print(f"Subyacente: {UNDERLYING} | Spot: {spot:.2f} | Fuente: {source} | Timestamp: {ts}")
    print(f"GEX Neto Total: {grouped['net_gex'].sum():,.0f} $ | Call Wall: {call_wall} | Put Wall: {put_wall}")

    fig, ax = plt.subplots(figsize=(10, 7))
    colors = ["#059669" if v >= 0 else "#DC2626" for v in view["net_gex"]]
    ax.barh(view["strike"], view["net_gex"] / 1e6, color=colors, height=max(0.6, (view["strike"].max() - view["strike"].min()) / max(20, len(view)) * 0.7))
    ax.axhline(spot, color="#0F172A", linestyle="--", linewidth=1.5, label=f"Spot {spot:.2f}")
    if call_wall:
        ax.axhline(call_wall, color="#059669", linestyle=":", linewidth=1.4, label=f"Call Wall {call_wall:.0f}")
    if put_wall:
        ax.axhline(put_wall, color="#DC2626", linestyle=":", linewidth=1.4, label=f"Put Wall {put_wall:.0f}")
    ax.set_xlabel("GEX Neto ($ Millones por 1% Spot)")
    ax.set_ylabel("Strike")
    ax.set_title(f"Perfil de Gamma Exposure (GEX) — {UNDERLYING} · {ts}")
    ax.legend()
    ax.grid(alpha=0.25)
    plt.tight_layout()
    plt.show()

if __name__ == "__main__":
    main()
`;
}
