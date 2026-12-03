/**
 * Definiciones estrictas de tipos para el sistema de monitorización de pullbacks SMA.
 * Diseñado para garantizar compatibilidad total con `tsc --noEmit` en pipelines CI/CD.
 */

export type MarketId = 'IBEX35' | 'DAX' | 'SP500' | 'EUROPE' | 'WATCHLIST';

export type Timeframe = '1h' | '4h' | '1d' | '1w';

export type StrategyMode =
  | 'PROXIMITY'
  | 'BOUNCE'
  | 'PULLBACK_MACD'
  | 'STATISTICAL_AGENT'
  | 'MACD_PROBABILITY'
  | 'OPTIONS_GEX';

export type StatModelOption = 'COMPOSITE' | 'EMPIRICAL' | 'ZSCORE' | 'WILSON_95';

export type StatHorizon = 3 | 5 | 10;

export type MacdProbMetricOption =
  | 'EMPIRICAL_JOINT'
  | 'RAW_EMPIRICAL'
  | 'BELOW_ZERO_CROSS'
  | 'DIVERGENCE';

export type MacdConditionFilter =
  | 'ALL'
  | 'JOINT_SIGNALS'
  | 'BELOW_ZERO_CROSS'
  | 'DIVERGENCE';

export type SmaFilter = 'ALL' | 'SMA50' | 'SMA200';

export type MatchedSma = 'SMA50' | 'SMA200' | 'BOTH';

export type TrendDirection = 'ALCISTA' | 'BAJISTA' | 'LATERAL';

export type ScanStatus = 'IDLE' | 'SCANNING' | 'STOPPED' | 'COMPLETED';

export type ActiveViewTab = 'SCANNER' | 'UNIVERSE' | 'METHODOLOGY';

export type RsiFilterMode = 'ALL' | 'UNDER_55' | 'ZONE_35_55';

export type MinVolumeFilter = 0 | 1.2 | 1.5 | 2.0;

export type MaxAtrDistanceFilter = 0 | 0.5 | 1.0 | 1.5;

export type SortColumn =
  | 'minSmaDistance'
  | 'bounceProbability'
  | 'macdEmpiricalProb'
  | 'ticker'
  | 'price'
  | 'changePct'
  | 'distanceSma50Pct'
  | 'distanceSma200Pct'
  | 'rsi14'
  | 'macd'
  | 'atrDistance'
  | 'volumeRatio';

export type SortDirection = 'asc' | 'desc';

export interface OmittedTickerItem {
  ticker: string;
  name: string;
  reasonType: 'NETWORK_ERROR' | 'INSUFFICIENT_HISTORY';
  reasonDetail: string;
  candlesAvailable?: number;
}

export interface TickerInfo {
  ticker: string;
  name: string;
  sector: string;
}

export interface MarketMetadata {
  id: MarketId;
  label: string;
  shortLabel: string;
  country: string;
  currency: 'EUR' | 'USD' | 'MIXED';
  currencySymbol: '€' | '$';
  suffix: string;
  totalExpected: number;
}

export interface OHLCVCandle {
  timestamp: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface SmaDiagnostics {
  smaCurrent: number | null;
  sma10Ago: number | null;
  /** Serie de SMA desde la vela actual (índice 0) hasta 15 velas atrás (índice 15) */
  smaLast16: Array<number | null>;
  slopePositiveOrFlat: boolean;
  wasAboveIn5To15: boolean;
  touchedRecently: boolean;
  closedStrictlyAbove: boolean;
  distancePct: number | null;
}

export interface BacktestSmaSummary {
  eventsCount: number;
  winRate5Pct: number | null;
  avgReturn5Pct: number | null;
  winRate10Pct: number | null;
  avgReturn10Pct: number | null;
}

export interface PullbackBacktestStats {
  evaluatedBars: number;
  sma50: BacktestSmaSummary;
  sma200: BacktestSmaSummary;
}

export interface StatisticalHorizonStats {
  horizonBars: StatHorizon;
  sampleSize: number;
  winsCount: number;
  empiricalWinRatePct: number | null;
  bayesianProbPct: number;
  wilsonLower95Pct: number;
  avgReturnPct: number | null;
}

export interface StatisticalBounceAnalysis {
  zScore20: number | null;
  zScoreReversionProbPct: number;
  supportConfirmationProbPct: number;
  volatility20Pct: number | null;
  horizon3: StatisticalHorizonStats;
  horizon5: StatisticalHorizonStats;
  horizon10: StatisticalHorizonStats;
  compositeProb3Pct: number;
  compositeProb5Pct: number;
  compositeProb10Pct: number;
  confidenceLabel: 'ALTA' | 'MEDIA' | 'MODERADA' | 'BAJA';
}

export interface MacdConditionalDistribution {
  sampleSize: number;
  winsCount: number;
  empiricalWinRatePct: number | null;
  bayesianProbPct: number;
  wilsonLower95Pct: number;
  meanReturnPct: number | null;
  medianReturnPct: number | null;
  p25ReturnPct: number | null;
  p75ReturnPct: number | null;
  profitFactor: number | null;
}

export interface MacdHorizonProbability {
  horizonBars: StatHorizon;
  allCrossDist: MacdConditionalDistribution;
  belowZeroCrossDist: MacdConditionalDistribution;
  divergenceDist: MacdConditionalDistribution;
  jointDist: MacdConditionalDistribution;
  empiricalUpProbPct: number;
  rawEmpiricalUpPct: number | null;
}

export interface MacdProbabilityAnalysis {
  isBelowZero: boolean;
  isCrossBelowZeroNow: boolean;
  recentCrossBelowZeroBars: number | null;
  hasBullishDivergenceNow: boolean;
  isPoint1Plus2Setup: boolean;
  macdNormalizedAtr: number | null;
  histogramAcceleration: boolean;
  activeRegimeLabel: string;
  horizon3: MacdHorizonProbability;
  horizon5: MacdHorizonProbability;
  horizon10: MacdHorizonProbability;
  confidenceLabel: 'ALTA' | 'MEDIA' | 'MODERADA' | 'BAJA';
}

export interface StockAnalysisResult {
  ticker: string;
  name: string;
  sector: string;
  market: MarketId;
  timeframe: Timeframe;
  currencySymbol: '€' | '$';
  price: number;
  previousClose: number;
  open: number;
  high: number;
  low: number;
  changePct: number;
  sma50: number | null;
  sma200: number | null;
  distanceSma50Pct: number | null;
  distanceSma200Pct: number | null;
  matchedSma: MatchedSma | null;
  isProximityMatch50: boolean;
  isProximityMatch200: boolean;
  isBounceMatch50: boolean;
  isBounceMatch200: boolean;
  isMacdPullbackMatch50: boolean;
  isMacdPullbackMatch200: boolean;
  diagnostics50: SmaDiagnostics;
  diagnostics200: SmaDiagnostics;
  rsi14: number | null;
  atr14: number | null;
  atrDistance50: number | null;
  atrDistance200: number | null;
  macdLine: number | null;
  macdSignal: number | null;
  macdHistogram: number | null;
  isMacdBullishCross: boolean;
  isMacdBullish: boolean;
  isGoldenCross: boolean;
  backtest: PullbackBacktestStats;
  statisticalBounce: StatisticalBounceAnalysis;
  macdProbability: MacdProbabilityAnalysis;
  candles: OHLCVCandle[];
  trend: TrendDirection;
  volumeRatio: number;
  candlesCount: number;
  validCandlesCount: number;
  signalSummary: string;
  lastUpdated: string;
  proxyUsed: string;
}

export interface ScanParameters {
  market: MarketId;
  timeframe: Timeframe;
  strategy: StrategyMode;
  proximityThresholdPct: number;
  smaFilter: SmaFilter;
}

export interface YahooChartResponse {
  ticker: string;
  timeframe: Timeframe;
  candles: OHLCVCandle[];
  regularMarketPrice: number;
  previousClose: number;
  currency: string;
  fetchedAt: number;
  proxyUsed: string;
}

export interface NetworkIncident {
  ticker: string;
  message: string;
  timestamp: string;
}

export interface BatchProgressUpdate {
  processed: number;
  total: number;
  incidents: number;
  latestResult?: YahooChartResponse;
  latestError?: NetworkIncident;
}

export interface MarketCacheEntry {
  key: string;
  market: MarketId;
  timeframe: Timeframe;
  responses: YahooChartResponse[];
  incidents: NetworkIncident[];
  cachedAt: number;
  expiresAt: number;
}

export interface SmaEvaluationOutput {
  validCandlesCount: number;
  sma50: number | null;
  sma200: number | null;
  distanceSma50Pct: number | null;
  distanceSma200Pct: number | null;
  proximityMatch50: boolean;
  proximityMatch200: boolean;
  bounceMatch50: boolean;
  bounceMatch200: boolean;
  macdPullbackMatch50: boolean;
  macdPullbackMatch200: boolean;
  diagnostics50: SmaDiagnostics;
  diagnostics200: SmaDiagnostics;
  rsi14: number | null;
  atr14: number | null;
  atrDistance50: number | null;
  atrDistance200: number | null;
  macdLine: number | null;
  macdSignal: number | null;
  macdHistogram: number | null;
  isMacdBullishCross: boolean;
  isMacdBullish: boolean;
  isGoldenCross: boolean;
  backtest: PullbackBacktestStats;
  statisticalBounce: StatisticalBounceAnalysis;
  macdProbability: MacdProbabilityAnalysis;
}

export type OptionsUnderlying = 'SPX' | 'SPY';

export type OptionsExpiryFilter =
  | 'ALL'
  | '0DTE'
  | '1D'
  | '2D'
  | '3D'
  | '4D'
  | '5D'
  | '1W'
  | 'WEEKLY'
  | 'MONTHLY';

export type OptionsChartDesign =
  | 'VERTICAL_BARS'
  | 'CUMULATIVE_CURVE'
  | 'MIRROR_PROFILE'
  | 'HORIZONTAL_LADDER';

export type OptionsExpiryBucket = '0DTE' | 'WEEKLY' | 'MONTHLY';

export type DealerConvention =
  | 'STANDARD_LONG_CALL_SHORT_PUT'
  | 'SHORT_CALL_LONG_PUT';

export interface OptionContractQuote {
  symbol: string;
  underlying: OptionsUnderlying;
  expiration: string; // YYYY-MM-DD
  dteDays: number;
  bucket: OptionsExpiryBucket;
  optionType: 'call' | 'put';
  strike: number;
  openInterest: number | null;
  volume: number | null;
  impliedVolatility: number | null; // decimal e.g. 0.185
  gamma: number | null;
  delta: number | null;
  bid: number | null;
  ask: number | null;
  lastPrice: number | null;
}

export interface OptionsChainDataset {
  underlying: OptionsUnderlying;
  sourceName: 'CBOE_DELAYED' | 'YAHOO_FINANCE';
  sourceLabel: string;
  spotPrice: number;
  counterpartTicker: 'SPY' | '^GSPC';
  counterpartSpot: number | null;
  spxSpyRatio: number | null;
  dataTimestampIso: string;
  fetchedAtMs: number;
  latencyNotice: string;
  gammaSourceNote: string;
  contracts: OptionContractQuote[];
  expirationsAvailable: string[];
  rawContractsCount: number;
  omittedInvalidContracts: number;
  missingDetails: string[];
  proxyUsed: string;
}

export interface OptionsStrikeGexRow {
  strike: number;
  callGex: number; // siempre >= 0 en magnitud financiera
  putGexAbs: number; // magnitud positiva >= 0
  callGexSigned: number; // según convención de dealer
  putGexSigned: number; // según convención de dealer
  netGex: number; // callGexSigned + putGexSigned
  callOi: number;
  putOi: number;
  totalOi: number;
  callVolume: number;
  putVolume: number;
  callIvAvg: number | null;
  putIvAvg: number | null;
  distanceFromSpotPct: number;
  isCallWall: boolean;
  isPutWall: boolean;
  isClosestToSpot: boolean;
  isClosestToFlip: boolean;
}

export interface OptionsGammaCurvePoint {
  spot: number;
  netGex: number;
}

export interface OptionsGexSummary {
  underlying: OptionsUnderlying;
  expiryFilter: OptionsExpiryFilter;
  convention: DealerConvention;
  spotPrice: number;
  netGexTotal: number;
  callGexTotal: number;
  putGexAbsTotal: number;
  gammaRegime: 'POSITIVE' | 'NEGATIVE' | 'NEUTRAL';
  gammaFlip: number | null;
  gammaFlipMethod: 'BS_REVALUATION' | 'CUMULATIVE_STRIKE' | 'NONE_IN_RANGE';
  callWall: number | null;
  callWallGex: number;
  putWall: number | null;
  putWallGexAbs: number;
  dte0GrossGex: number;
  weeklyGrossGex: number;
  monthlyGrossGex: number;
  dte0SharePct: number;
  weeklySharePct: number;
  monthlySharePct: number;
  validContractsUsed: number;
  omittedContractsCount: number;
  omittedReasonCounts: {
    zeroOrMissingOi: number;
    missingGammaAndIv: number;
    invalidStrikeOrPrice: number;
  };
  contractsWithDirectGamma: number;
  contractsWithBsGamma: number;
  activeExpirationsCount: number;
}

export interface OptionsGexAnalysis {
  summary: OptionsGexSummary;
  allStrikes: OptionsStrikeGexRow[];
  visibleStrikes: OptionsStrikeGexRow[];
  gammaCurve: OptionsGammaCurvePoint[];
}

