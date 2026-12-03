import type {
  OptionContractQuote,
  OptionsChainDataset,
  OptionsUnderlying,
} from '../types/market';
import { classifyExpiryBucket } from '../utils/optionsGex';
import { PUBLIC_CORS_PROXIES, fetchYahooCandles, type CorsProxyProvider } from './yahooService';

const CBOE_OPTIONS_BASE = 'https://cdn-api.cboe.com/api/global/delayed_quotes/options';
const YAHOO_OPTIONS_BASE = 'https://query1.finance.yahoo.com/v7/finance/options';
const OPTIONS_TIMEOUT_MS = 16000;
const MAX_YAHOO_EXPIRATIONS = 8;

const STANDARD_OCC_ROOTS: Record<OptionsUnderlying, Set<string>> = {
  SPX: new Set(['SPX', 'SPXW', 'SPXO']),
  SPY: new Set(['SPY']),
};

const OCC_SYMBOL_REGEX = /^([A-Z0-9^._-]+?)(\d{6})([CP])(\d{8})$/;

interface RawCboeOptionItem {
  option?: string;
  bid?: number | null;
  ask?: number | null;
  iv?: number | null;
  open_interest?: number | null;
  volume?: number | null;
  delta?: number | null;
  gamma?: number | null;
  last_trade_price?: number | null;
}

interface RawCboePayload {
  timestamp?: string;
  data?: {
    symbol?: string;
    current_price?: number;
    timestamp?: string;
    options?: RawCboeOptionItem[];
  };
}

interface RawYahooOptionContract {
  contractSymbol?: string;
  strike?: number;
  lastPrice?: number;
  bid?: number;
  ask?: number;
  volume?: number;
  openInterest?: number;
  impliedVolatility?: number;
  expiration?: number;
}

interface RawYahooOptionsPayload {
  optionChain?: {
    result?: Array<{
      underlyingSymbol?: string;
      expirationDates?: number[];
      quote?: {
        regularMarketPrice?: number;
        regularMarketTime?: number;
      };
      options?: Array<{
        expirationDate?: number;
        calls?: RawYahooOptionContract[];
        puts?: RawYahooOptionContract[];
      }>;
    }>;
    error?: {
      code?: string;
      description?: string;
    } | null;
  };
}

function parseIsoOrFallback(raw: string | undefined): string {
  if (!raw) return new Date().toISOString();
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T');
  const d = new Date(normalized.endsWith('Z') ? normalized : `${normalized}Z`);
  if (!Number.isNaN(d.getTime())) {
    return d.toISOString();
  }
  const direct = new Date(raw);
  return !Number.isNaN(direct.getTime()) ? direct.toISOString() : new Date().toISOString();
}

function computeDteDays(expirationIsoDate: string, refIsoTimestamp: string): number {
  const expMs = Date.parse(`${expirationIsoDate}T16:00:00Z`);
  const refDayStr = refIsoTimestamp.slice(0, 10);
  const refMs = Date.parse(`${refDayStr}T16:00:00Z`);
  if (!Number.isFinite(expMs) || !Number.isFinite(refMs)) return 0;
  return Math.max(0, Math.round((expMs - refMs) / 86_400_000));
}

function parseOccSymbol(symbol: string): {
  root: string;
  expiration: string;
  optionType: 'call' | 'put';
  strike: number;
} | null {
  const clean = symbol.trim().toUpperCase();
  const match = OCC_SYMBOL_REGEX.exec(clean);
  if (!match) return null;
  const root = match[1];
  const yymmdd = match[2];
  const cp = match[3];
  const strikeRaw = Number.parseInt(match[4], 10);
  if (!Number.isFinite(strikeRaw) || strikeRaw <= 0) return null;

  const yy = Number.parseInt(yymmdd.slice(0, 2), 10);
  const mm = yymmdd.slice(2, 4);
  const dd = yymmdd.slice(4, 6);
  const year = 2000 + yy;
  return {
    root,
    expiration: `${year}-${mm}-${dd}`,
    optionType: cp === 'C' ? 'call' : 'put',
    strike: strikeRaw / 1000,
  };
}

async function fetchJsonWithCorsCascade<T>(
  targetUrl: string,
  options: {
    devProxyPrefix?: { origin: string; prefix: string };
    timeoutMs?: number;
    signal?: AbortSignal;
    validate: (parsed: unknown) => parsed is T;
  }
): Promise<{ data: T; proxyUsed: string }> {
  const timeoutMs = options.timeoutMs ?? OPTIONS_TIMEOUT_MS;
  const providers: CorsProxyProvider[] = [];

  if (typeof window !== 'undefined' && import.meta.env?.DEV && options.devProxyPrefix) {
    const { origin, prefix } = options.devProxyPrefix;
    providers.push({
      name: `vite-dev(${prefix})`,
      buildUrl: (u) => u.replace(origin, prefix),
    });
  } else if (typeof window === 'undefined') {
    providers.push({ name: 'direct-node', buildUrl: (u) => u });
  }

  // En navegador intentamos directo primero (Cboe CDN suele permitir CORS) y luego proxies gratuitos
  if (typeof window !== 'undefined') {
    providers.push({ name: 'direct-browser', buildUrl: (u) => u });
  }
  providers.push(...PUBLIC_CORS_PROXIES);

  const errors: string[] = [];

  for (const provider of providers) {
    if (options.signal?.aborted) {
      throw new DOMException('Operación cancelada por el usuario.', 'AbortError');
    }

    const requestUrl = provider.buildUrl(targetUrl);
    const localController = new AbortController();
    let timedOut = false;

    const timer = setTimeout(() => {
      timedOut = true;
      localController.abort();
    }, timeoutMs);

    const onExtAbort = () => localController.abort();
    options.signal?.addEventListener('abort', onExtAbort, { once: true });

    try {
      const resp = await fetch(requestUrl, {
        method: 'GET',
        headers: { Accept: 'application/json' },
        signal: localController.signal,
      });

      if (!resp.ok) {
        errors.push(`${provider.name}: HTTP ${resp.status}`);
        continue;
      }

      const text = await resp.text();
      let rawJson: unknown;
      try {
        rawJson = JSON.parse(text);
      } catch {
        errors.push(`${provider.name}: JSON inválido`);
        continue;
      }

      let candidate: unknown = rawJson;
      if (
        rawJson &&
        typeof rawJson === 'object' &&
        'contents' in rawJson &&
        typeof (rawJson as { contents: unknown }).contents === 'string'
      ) {
        try {
          candidate = JSON.parse((rawJson as { contents: string }).contents);
        } catch {
          errors.push(`${provider.name}: contents JSON inválido`);
          continue;
        }
      }

      if (!options.validate(candidate)) {
        errors.push(`${provider.name}: estructura de cadena inesperada`);
        continue;
      }

      return { data: candidate, proxyUsed: provider.name };
    } catch (err: unknown) {
      if (options.signal?.aborted) {
        throw new DOMException('Operación cancelada por el usuario.', 'AbortError');
      }
      if (timedOut) {
        errors.push(`${provider.name}: timeout (${timeoutMs}ms)`);
      } else {
        errors.push(`${provider.name}: ${err instanceof Error ? err.message : 'Error red'}`);
      }
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener('abort', onExtAbort);
    }
  }

  throw new Error(`Sin respuesta válida de APIs públicas (${errors.join(' | ')})`);
}

function isValidCboePayload(v: unknown): v is RawCboePayload {
  if (!v || typeof v !== 'object') return false;
  const obj = v as RawCboePayload;
  return Boolean(
    obj.data &&
      typeof obj.data.current_price === 'number' &&
      Array.isArray(obj.data.options) &&
      obj.data.options.length > 0
  );
}

function isValidYahooOptionsPayload(v: unknown): v is RawYahooOptionsPayload {
  if (!v || typeof v !== 'object') return false;
  const obj = v as RawYahooOptionsPayload;
  return Boolean(obj.optionChain?.result && obj.optionChain.result.length > 0);
}

async function fetchCounterpartSpot(
  counterpartTicker: 'SPY' | '^GSPC',
  signal?: AbortSignal
): Promise<number | null> {
  try {
    const res = await fetchYahooCandles(counterpartTicker, '1d', {
      timeoutMs: 6500,
      signal,
    });
    return Number.isFinite(res.regularMarketPrice) && res.regularMarketPrice > 0
      ? res.regularMarketPrice
      : null;
  } catch {
    return null;
  }
}

function parseCboeChain(
  payload: RawCboePayload,
  underlying: OptionsUnderlying,
  proxyUsed: string,
  counterpartSpot: number | null
): OptionsChainDataset {
  const data = payload.data!;
  const spotPrice = Number(data.current_price);
  const dataTimestampIso = parseIsoOrFallback(data.timestamp ?? payload.timestamp);
  const rawOptions = data.options ?? [];

  const contracts: OptionContractQuote[] = [];
  const expirationsSet = new Set<string>();
  let omittedInvalid = 0;
  let missingOiCount = 0;
  let missingGreeksCount = 0;

  const allowedRoots = STANDARD_OCC_ROOTS[underlying];
  for (const item of rawOptions) {
    const occ = item.option ? parseOccSymbol(item.option) : null;
    if (!occ || !allowedRoots.has(occ.root)) {
      omittedInvalid += 1;
      continue;
    }

    const oi =
      typeof item.open_interest === 'number' && Number.isFinite(item.open_interest)
        ? item.open_interest
        : null;
    const gamma =
      typeof item.gamma === 'number' && Number.isFinite(item.gamma) ? item.gamma : null;
    const iv = typeof item.iv === 'number' && Number.isFinite(item.iv) ? item.iv : null;

    if (oi === null || oi <= 0) missingOiCount += 1;
    if ((gamma === null || gamma <= 0) && (iv === null || iv <= 0.001)) {
      missingGreeksCount += 1;
    }

    const dteDays = computeDteDays(occ.expiration, dataTimestampIso);
    expirationsSet.add(occ.expiration);

    contracts.push({
      symbol: item.option!,
      underlying,
      expiration: occ.expiration,
      dteDays,
      bucket: classifyExpiryBucket(dteDays),
      optionType: occ.optionType,
      strike: occ.strike,
      openInterest: oi,
      volume:
        typeof item.volume === 'number' && Number.isFinite(item.volume)
          ? item.volume
          : null,
      impliedVolatility: iv,
      gamma,
      delta:
        typeof item.delta === 'number' && Number.isFinite(item.delta)
          ? item.delta
          : null,
      bid:
        typeof item.bid === 'number' && Number.isFinite(item.bid) ? item.bid : null,
      ask:
        typeof item.ask === 'number' && Number.isFinite(item.ask) ? item.ask : null,
      lastPrice:
        typeof item.last_trade_price === 'number' &&
        Number.isFinite(item.last_trade_price)
          ? item.last_trade_price
          : null,
    });
  }

  const counterpartTicker = underlying === 'SPX' ? 'SPY' : '^GSPC';
  let spxSpyRatio: number | null = null;
  if (counterpartSpot !== null && counterpartSpot > 0 && spotPrice > 0) {
    spxSpyRatio =
      underlying === 'SPX' ? spotPrice / counterpartSpot : counterpartSpot / spotPrice;
  }

  const missingDetails: string[] = [];
  if (omittedInvalid > 0) {
    missingDetails.push(`${omittedInvalid} símbolos OCC no estándar omitidos.`);
  }
  if (missingOiCount > 0) {
    missingDetails.push(
      `${missingOiCount} contratos reportados con Open Interest = 0 o nulo (excluidos del GEX sin inventar valores).`
    );
  }
  if (missingGreeksCount > 0) {
    missingDetails.push(
      `${missingGreeksCount} contratos sin Gamma ni IV válida en la fuente gratuita.`
    );
  }

  return {
    underlying,
    sourceName: 'CBOE_DELAYED',
    sourceLabel: 'Cboe Delayed Quotes API (pública)',
    spotPrice,
    counterpartTicker,
    counterpartSpot,
    spxSpyRatio,
    dataTimestampIso,
    fetchedAtMs: Date.now(),
    latencyNotice:
      'Datos con retraso estándar (~15 min) · Open Interest oficial del cierre anterior (EOD).',
    gammaSourceNote:
      'Gamma e IV reportadas directamente por Cboe; contratos sin gamma se excluyen o usan BS si tienen IV.',
    contracts,
    expirationsAvailable: Array.from(expirationsSet).sort(),
    rawContractsCount: rawOptions.length,
    omittedInvalidContracts: omittedInvalid,
    missingDetails,
    proxyUsed,
  };
}

async function fetchYahooFallbackChain(
  underlying: OptionsUnderlying,
  counterpartSpot: number | null,
  signal?: AbortSignal
): Promise<OptionsChainDataset> {
  const yfSymbol = underlying === 'SPX' ? '^SPX' : 'SPY';
  const baseUrl = `${YAHOO_OPTIONS_BASE}/${encodeURIComponent(yfSymbol)}`;

  const firstAttempt = await fetchJsonWithCorsCascade<RawYahooOptionsPayload>(baseUrl, {
    devProxyPrefix: { origin: 'https://query1.finance.yahoo.com', prefix: '/yf-proxy' },
    signal,
    validate: isValidYahooOptionsPayload,
  });

  const firstRes = firstAttempt.data.optionChain!.result![0];
  const spotPrice = Number(firstRes.quote?.regularMarketPrice ?? 0);
  if (!Number.isFinite(spotPrice) || spotPrice <= 0) {
    throw new Error(`Yahoo Finance no devolvió precio spot válido para ${yfSymbol}`);
  }

  const regTimeSec = firstRes.quote?.regularMarketTime;
  const dataTimestampIso =
    typeof regTimeSec === 'number' && regTimeSec > 0
      ? new Date(regTimeSec * 1000).toISOString()
      : new Date().toISOString();

  const allExpTimestamps = (firstRes.expirationDates ?? []).slice(0, MAX_YAHOO_EXPIRATIONS);
  const optionBuckets = [...(firstRes.options ?? [])];
  const skippedExpirations: string[] = [];

  const loadedExpSet = new Set(
    optionBuckets
      .map((b) => b.expirationDate)
      .filter((x): x is number => typeof x === 'number')
  );

  const extraTimestamps = allExpTimestamps.filter((ts) => !loadedExpSet.has(ts));

  // Cargar vencimientos próximos adicionales en lotes pequeños para obtener 0DTE + semanales + mensuales
  for (const expTs of extraTimestamps) {
    if (signal?.aborted) break;
    try {
      const subUrl = `${baseUrl}?date=${expTs}`;
      const sub = await fetchJsonWithCorsCascade<RawYahooOptionsPayload>(subUrl, {
        devProxyPrefix: {
          origin: 'https://query1.finance.yahoo.com',
          prefix: '/yf-proxy',
        },
        timeoutMs: 9000,
        signal,
        validate: isValidYahooOptionsPayload,
      });
      const subOpts = sub.data.optionChain?.result?.[0]?.options ?? [];
      optionBuckets.push(...subOpts);
    } catch {
      const isoDate = new Date(expTs * 1000).toISOString().slice(0, 10);
      skippedExpirations.push(isoDate);
    }
  }

  const contracts: OptionContractQuote[] = [];
  const expirationsSet = new Set<string>();
  let rawCount = 0;
  let missingOiCount = 0;
  let missingIvCount = 0;

  for (const bucket of optionBuckets) {
    const expSec = bucket.expirationDate;
    if (!expSec) continue;
    const expiration = new Date(expSec * 1000).toISOString().slice(0, 10);
    const dteDays = computeDteDays(expiration, dataTimestampIso);
    expirationsSet.add(expiration);

    const pushGroup = (
      list: RawYahooOptionContract[] | undefined,
      optionType: 'call' | 'put'
    ) => {
      if (!list) return;
      for (const item of list) {
        rawCount += 1;
        const strike =
          typeof item.strike === 'number' && Number.isFinite(item.strike)
            ? item.strike
            : 0;
        if (strike <= 0) continue;
        const oi =
          typeof item.openInterest === 'number' && Number.isFinite(item.openInterest)
            ? item.openInterest
            : null;
        const iv =
          typeof item.impliedVolatility === 'number' &&
          Number.isFinite(item.impliedVolatility)
            ? item.impliedVolatility
            : null;
        if (oi === null || oi <= 0) missingOiCount += 1;
        if (iv === null || iv <= 0.001) missingIvCount += 1;

        contracts.push({
          symbol: item.contractSymbol ?? `${underlying}_${expiration}_${optionType}_${strike}`,
          underlying,
          expiration,
          dteDays,
          bucket: classifyExpiryBucket(dteDays),
          optionType,
          strike,
          openInterest: oi,
          volume:
            typeof item.volume === 'number' && Number.isFinite(item.volume)
              ? item.volume
              : null,
          impliedVolatility: iv,
          gamma: null, // Yahoo Finance v7 no entrega griegas directas -> cálculo BS explícito
          delta: null,
          bid:
            typeof item.bid === 'number' && Number.isFinite(item.bid) ? item.bid : null,
          ask:
            typeof item.ask === 'number' && Number.isFinite(item.ask) ? item.ask : null,
          lastPrice:
            typeof item.lastPrice === 'number' && Number.isFinite(item.lastPrice)
              ? item.lastPrice
              : null,
        });
      }
    };

    pushGroup(bucket.calls, 'call');
    pushGroup(bucket.puts, 'put');
  }

  const counterpartTicker = underlying === 'SPX' ? 'SPY' : '^GSPC';
  let spxSpyRatio: number | null = null;
  if (counterpartSpot !== null && counterpartSpot > 0 && spotPrice > 0) {
    spxSpyRatio =
      underlying === 'SPX' ? spotPrice / counterpartSpot : counterpartSpot / spotPrice;
  }

  const missingDetails: string[] = [];
  if (skippedExpirations.length > 0) {
    missingDetails.push(
      `Vencimientos no descargados por límite de tasa / red: ${skippedExpirations.join(', ')}.`
    );
  }
  if ((firstRes.expirationDates?.length ?? 0) > MAX_YAHOO_EXPIRATIONS) {
    missingDetails.push(
      `En respaldo Yahoo Finance se analizaron los ${MAX_YAHOO_EXPIRATIONS} vencimientos más cercanos de ${firstRes.expirationDates!.length} disponibles para evitar bloqueo por rate-limit.`
    );
  }
  if (missingOiCount > 0) {
    missingDetails.push(
      `${missingOiCount} contratos con Open Interest = 0 o ausente (excluidos sin estimación artificial).`
    );
  }
  if (missingIvCount > 0) {
    missingDetails.push(
      `${missingIvCount} contratos sin Volatilidad Implícita válida para calcular Gamma Black-Scholes.`
    );
  }

  return {
    underlying,
    sourceName: 'YAHOO_FINANCE',
    sourceLabel: 'Yahoo Finance Options v7 (Respaldo público)',
    spotPrice,
    counterpartTicker,
    counterpartSpot,
    spxSpyRatio,
    dataTimestampIso,
    fetchedAtMs: Date.now(),
    latencyNotice:
      'Datos con retraso estándar (~15 min) · Open Interest del cierre anterior (EOD).',
    gammaSourceNote:
      'Yahoo Finance no provee griegas directas: Gamma calculada analíticamente vía Black-Scholes desde la IV reportada (r=4,25%, q=1,30%).',
    contracts,
    expirationsAvailable: Array.from(expirationsSet).sort(),
    rawContractsCount: rawCount,
    omittedInvalidContracts: 0,
    missingDetails,
    proxyUsed: firstAttempt.proxyUsed,
  };
}

/**
 * Descarga en tiempo real la cadena pública de opciones para SPX o SPY.
 * Prioriza Cboe Delayed Quotes API (con Gamma e OI reales) y usa Yahoo Finance como respaldo.
 * Nunca inventa cadenas ni valores sintéticos en caso de fallo.
 */
export async function fetchPublicOptionsChain(
  underlying: OptionsUnderlying,
  signal?: AbortSignal
): Promise<OptionsChainDataset> {
  const cboeSymbol = underlying === 'SPX' ? '_SPX' : 'SPY';
  const cboeUrl = `${CBOE_OPTIONS_BASE}/${cboeSymbol}.json`;
  const counterpartTicker: 'SPY' | '^GSPC' =
    underlying === 'SPX' ? 'SPY' : '^GSPC';

  const counterpartPromise = fetchCounterpartSpot(counterpartTicker, signal);

  let cboeErrorMessage = '';
  try {
    const cboeAttempt = await fetchJsonWithCorsCascade<RawCboePayload>(cboeUrl, {
      devProxyPrefix: { origin: 'https://cdn-api.cboe.com', prefix: '/cboe-proxy' },
      signal,
      validate: isValidCboePayload,
    });
    const counterpartSpot = await counterpartPromise;
    return parseCboeChain(
      cboeAttempt.data,
      underlying,
      cboeAttempt.proxyUsed,
      counterpartSpot
    );
  } catch (err: unknown) {
    if (
      signal?.aborted ||
      (err instanceof DOMException && err.name === 'AbortError')
    ) {
      throw err;
    }
    cboeErrorMessage = err instanceof Error ? err.message : 'Error consultando Cboe';
  }

  try {
    const counterpartSpot = await counterpartPromise;
    const yfChain = await fetchYahooFallbackChain(
      underlying,
      counterpartSpot,
      signal
    );
    yfChain.missingDetails.unshift(
      `Fuente primaria Cboe no disponible en este momento (${cboeErrorMessage}). Se activó respaldo Yahoo Finance.`
    );
    return yfChain;
  } catch (yfErr: unknown) {
    if (
      signal?.aborted ||
      (yfErr instanceof DOMException && yfErr.name === 'AbortError')
    ) {
      throw yfErr;
    }
    const yfMsg =
      yfErr instanceof Error ? yfErr.message : 'Error consultando Yahoo Finance';
    throw new Error(
      `No se pudieron obtener cadenas reales de opciones para ${underlying} (ni inventamos datos). Cboe: ${cboeErrorMessage} · Respaldo Yahoo: ${yfMsg}`
    );
  }
}
