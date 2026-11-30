import { Activity, Globe, Play, Square, TrendingUp } from 'lucide-react';
import type {
  MacdConditionFilter,
  MacdProbMetricOption,
  ScanStatus,
  StatHorizon,
  StockAnalysisResult,
  Timeframe,
} from '../types/market';
import {
  getMacdHorizonProbability,
  getMacdProbabilityPct,
} from '../utils/indicators';

interface MacdProbabilityPanelProps {
  rows: StockAnalysisResult[];
  allMonitoredCount: number;
  totalPlatformCount: number;
  timeframe: Timeframe;
  scanStatus: ScanStatus;
  isGlobalScanning: boolean;
  globalProcessedCount: number;
  macdMetric: MacdProbMetricOption;
  onMacdMetricChange: (metric: MacdProbMetricOption) => void;
  macdHorizon: StatHorizon;
  onMacdHorizonChange: (horizon: StatHorizon) => void;
  macdCondition: MacdConditionFilter;
  onMacdConditionChange: (condition: MacdConditionFilter) => void;
  macdMinProb: number;
  onMacdMinProbChange: (minProb: number) => void;
  statGlobalScope: boolean;
  onToggleStatGlobalScope: (global: boolean) => void;
  onScanAllPlatform: () => void;
  onStopScan: () => void;
  onSelectStock: (stock: StockAnalysisResult) => void;
}

const METRIC_OPTIONS: {
  id: MacdProbMetricOption;
  label: string;
  shortDesc: string;
}[] = [
  {
    id: 'EMPIRICAL_JOINT',
    label: 'Síntesis Punto 1 + 2 (%)',
    shortDesc:
      'Probabilidad empírica Bayes Beta(2,2) combinando cruce MACD, cruce < 0 y divergencia alcista',
  },
  {
    id: 'RAW_EMPIRICAL',
    label: 'Prob. Empírica Pura (%)',
    shortDesc:
      'Frecuencia empírica histórica directa de cierre alcista tras el régimen MACD condicional activo',
  },
  {
    id: 'BELOW_ZERO_CROSS',
    label: 'Cruce Alcista < 0 (%)',
    shortDesc:
      'Distribución condicional histórica exclusiva de cruces alcistas MACD con MACD < 0',
  },
  {
    id: 'DIVERGENCE',
    label: 'Divergencia Alcista (%)',
    shortDesc:
      'Distribución condicional histórica de divergencias alcistas con mínimo MACD < 0',
  },
];

const HORIZON_OPTIONS: { id: StatHorizon; label: string }[] = [
  { id: 3, label: '+3 velas' },
  { id: 5, label: '+5 velas' },
  { id: 10, label: '+10 velas' },
];

const CONDITION_OPTIONS: { id: MacdConditionFilter; label: string }[] = [
  { id: 'ALL', label: 'Todas las acciones' },
  { id: 'JOINT_SIGNALS', label: 'Cruce < 0 y/o Divergencia' },
  { id: 'BELOW_ZERO_CROSS', label: 'Solo Cruce alcista < 0' },
  { id: 'DIVERGENCE', label: 'Solo Divergencia alcista' },
];

const MIN_PROB_OPTIONS: number[] = [0, 55, 60, 65, 70, 75];

export function MacdProbabilityPanel({
  rows,
  allMonitoredCount,
  totalPlatformCount,
  timeframe,
  scanStatus,
  isGlobalScanning,
  globalProcessedCount,
  macdMetric,
  onMacdMetricChange,
  macdHorizon,
  onMacdHorizonChange,
  macdCondition,
  onMacdConditionChange,
  macdMinProb,
  onMacdMinProbChange,
  statGlobalScope,
  onToggleStatGlobalScope,
  onScanAllPlatform,
  onStopScan,
  onSelectStock,
}: MacdProbabilityPanelProps) {
  const activeMetricMeta =
    METRIC_OPTIONS.find((m) => m.id === macdMetric) ?? METRIC_OPTIONS[0];

  const probs = rows.map((r) =>
    getMacdProbabilityPct(r.macdProbability, macdMetric, macdHorizon)
  );
  const avgProb =
    probs.length > 0 ? probs.reduce((a, b) => a + b, 0) / probs.length : null;
  const highProbCount = probs.filter((p) => p >= 65).length;

  const activeConditionCount = rows.filter(
    (r) =>
      r.macdProbability.isCrossBelowZeroNow ||
      r.macdProbability.recentCrossBelowZeroBars !== null ||
      r.macdProbability.hasBullishDivergenceNow
  ).length;

  const jointMeanReturns = rows
    .map((r) => {
      const h = getMacdHorizonProbability(r.macdProbability, macdHorizon);
      return h.jointDist.meanReturnPct ?? h.allCrossDist.meanReturnPct;
    })
    .filter((v): v is number => v !== null);
  const avgJointReturn =
    jointMeanReturns.length > 0
      ? jointMeanReturns.reduce((a, b) => a + b, 0) / jointMeanReturns.length
      : null;

  const topOpportunities = [...rows]
    .sort(
      (a, b) =>
        getMacdProbabilityPct(b.macdProbability, macdMetric, macdHorizon) -
        getMacdProbabilityPct(a.macdProbability, macdMetric, macdHorizon)
    )
    .slice(0, 5);

  const isScanning = scanStatus === 'SCANNING';

  return (
    <section
      aria-label="Modo E: Probabilidad MACD y Distribución Condicional"
      className="bg-white border border-[#99F6E4] rounded-xl overflow-hidden"
    >
      {/* Cabecera ejecutiva */}
      <div className="px-5 py-4 bg-[#F0FDFA]/80 border-b border-[#E2E8F0] flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Activity className="w-4 h-4 text-[#0F766E]" aria-hidden="true" />
            <h2 className="text-sm font-bold text-[#0F172A]">
              Modo E · Agente Cuantitativo de Probabilidad MACD (12, 26, 9)
            </h2>
            <span className="font-mono text-[11px] font-semibold text-[#0F766E] tabular-nums">
              {allMonitoredCount} / {totalPlatformCount} acciones monitorizadas ({timeframe})
            </span>
          </div>
          <p className="text-xs text-[#475569]">
            {activeMetricMeta.shortDesc} · Análisis empírico Punto 1 + Punto 2 en porcentaje (%).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          <button
            type="button"
            onClick={() => onToggleStatGlobalScope(!statGlobalScope)}
            className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg border transition-colors whitespace-nowrap shrink-0 ${
              statGlobalScope
                ? 'bg-white border-[#5EEAD4] text-[#0F766E]'
                : 'bg-[#F8FAFC] border-[#E2E8F0] text-[#475569] hover:text-[#0F172A]'
            }`}
          >
            <Globe className="w-3.5 h-3.5" aria-hidden="true" />
            <span>
              {statGlobalScope
                ? 'Alcance: Toda la plataforma en caché'
                : 'Alcance: Solo mercado activo'}
            </span>
          </button>

          {isScanning && isGlobalScanning ? (
            <button
              type="button"
              onClick={onStopScan}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-[#DC2626] hover:bg-[#B91C1C] rounded-lg transition-colors whitespace-nowrap shrink-0"
            >
              <Square className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
              <span className="font-mono tabular-nums">
                Detener ({globalProcessedCount}/{totalPlatformCount})
              </span>
            </button>
          ) : (
            <button
              type="button"
              disabled={isScanning}
              onClick={onScanAllPlatform}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-[#0F766E] hover:bg-[#115E59] disabled:opacity-50 rounded-lg transition-colors whitespace-nowrap shrink-0"
            >
              <Play className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
              <span>Analizar Toda la Plataforma ({totalPlatformCount})</span>
            </button>
          )}
        </div>
      </div>

      {/* Controles y KPIs del análisis condicional MACD */}
      <div className="px-5 py-3.5 border-b border-[#E2E8F0] bg-[#F8FAFC] flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-2 text-xs text-[#475569]">
            <span className="font-semibold text-[#0F172A] whitespace-nowrap">
              Métrica (%):
            </span>
            <select
              value={macdMetric}
              onChange={(e) =>
                onMacdMetricChange(e.target.value as MacdProbMetricOption)
              }
              aria-label="Métrica probabilística MACD en porcentaje"
              className="px-3 py-1.5 text-xs font-semibold bg-white border border-[#CBD5E1] rounded-lg text-[#0F172A] focus:outline-none focus:ring-2 focus:ring-teal-600"
            >
              {METRIC_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <div
            role="group"
            aria-label="Horizonte condicional MACD"
            className="inline-flex items-center p-1 bg-white border border-[#E2E8F0] rounded-lg"
          >
            {HORIZON_OPTIONS.map((h) => {
              const active = macdHorizon === h.id;
              return (
                <button
                  key={h.id}
                  type="button"
                  onClick={() => onMacdHorizonChange(h.id)}
                  className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-colors whitespace-nowrap shrink-0 ${
                    active
                      ? 'bg-[#F0FDFA] text-[#0F766E] border border-[#99F6E4]'
                      : 'text-[#64748B] hover:text-[#0F172A] border border-transparent'
                  }`}
                >
                  {h.label}
                </button>
              );
            })}
          </div>

          <label className="inline-flex items-center gap-2 text-xs text-[#475569]">
            <span className="font-semibold text-[#0F172A] whitespace-nowrap">
              Condición MACD:
            </span>
            <select
              value={macdCondition}
              onChange={(e) =>
                onMacdConditionChange(e.target.value as MacdConditionFilter)
              }
              aria-label="Filtrar por condición MACD"
              className="px-2.5 py-1.5 text-xs font-semibold bg-white border border-[#CBD5E1] rounded-lg text-[#0F172A] focus:outline-none focus:ring-2 focus:ring-teal-600"
            >
              {CONDITION_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label className="inline-flex items-center gap-2 text-xs text-[#475569]">
            <span className="font-semibold text-[#0F172A] whitespace-nowrap">
              Prob. mínima (%):
            </span>
            <select
              value={macdMinProb}
              onChange={(e) => onMacdMinProbChange(Number(e.target.value))}
              aria-label="Probabilidad empírica mínima MACD en porcentaje"
              className="px-2.5 py-1.5 text-xs font-mono font-semibold bg-white border border-[#CBD5E1] rounded-lg text-[#0F172A] focus:outline-none focus:ring-2 focus:ring-teal-600"
            >
              {MIN_PROB_OPTIONS.map((pct) => (
                <option key={pct} value={pct}>
                  {pct === 0 ? 'Todas (≥ 0%)' : `≥ ${pct}%`}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-5 text-xs font-mono tabular-nums">
          <div>
            <span className="text-[#64748B]">Prob. empírica media: </span>
            <span className="font-bold text-[#0F172A]">
              {avgProb !== null ? `${avgProb.toFixed(1)}%` : '—'}
            </span>
          </div>
          <div>
            <span className="text-[#64748B]">Con prob. ≥ 65%: </span>
            <span className="font-bold text-[#059669]">{highProbCount}</span>
          </div>
          <div>
            <span className="text-[#64748B]">Cruce &lt; 0 / Divergencia activas: </span>
            <span className="font-bold text-[#0F766E]">{activeConditionCount}</span>
          </div>
          <div>
            <span className="text-[#64748B]">Retorno medio Punto 1+2: </span>
            <span
              className={`font-bold ${
                (avgJointReturn ?? 0) >= 0 ? 'text-[#059669]' : 'text-[#DC2626]'
              }`}
            >
              {avgJointReturn !== null
                ? `${avgJointReturn >= 0 ? '+' : ''}${avgJointReturn.toFixed(2)}%`
                : '—'}
            </span>
          </div>
        </div>
      </div>

      {/* Top 5 oportunidades por probabilidad empírica MACD (%) */}
      {topOpportunities.length > 0 ? (
        <div className="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 bg-white">
          {topOpportunities.map((stock, idx) => {
            const mp = stock.macdProbability;
            const activePct = getMacdProbabilityPct(mp, macdMetric, macdHorizon);
            const h = getMacdHorizonProbability(mp, macdHorizon);
            const dist =
              h.jointDist.sampleSize > 0 ? h.jointDist : h.allCrossDist;

            return (
              <button
                key={stock.ticker}
                type="button"
                onClick={() => onSelectStock(stock)}
                className="text-left p-3.5 rounded-lg border border-[#E2E8F0] hover:border-[#5EEAD4] hover:bg-[#F8FAFC] transition-colors space-y-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-600"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <span className="block text-[10px] font-mono text-[#64748B]">
                      #{idx + 1} · {stock.market} · n={dist.sampleSize}
                    </span>
                    <span className="block font-mono text-xs font-bold text-[#0F172A] truncate">
                      {stock.ticker}
                    </span>
                    <span className="block text-[11px] text-[#64748B] truncate">
                      {stock.name}
                    </span>
                  </div>
                  <div className="text-right shrink-0">
                    <span className="inline-flex items-center gap-0.5 font-mono text-base font-bold text-[#0F766E] tabular-nums">
                      <TrendingUp className="w-3.5 h-3.5" aria-hidden="true" />
                      {activePct.toFixed(1)}%
                    </span>
                    <span className="block text-[10px] font-mono text-[#475569]">
                      Conf. {mp.confidenceLabel}
                    </span>
                  </div>
                </div>

                {/* Barra de probabilidad */}
                <div className="w-full h-1.5 bg-[#E2E8F0] rounded-full overflow-hidden">
                  <div
                    className="h-full bg-[#0F766E]"
                    style={{ width: `${Math.min(100, Math.max(4, activePct))}%` }}
                  />
                </div>

                <div className="text-[10px] font-semibold text-[#0F766E] truncate">
                  {mp.activeRegimeLabel}
                </div>

                <div className="grid grid-cols-2 gap-x-2 gap-y-0.5 text-[10px] font-mono tabular-nums text-[#475569]">
                  <span>
                    Media:{' '}
                    {dist.meanReturnPct !== null
                      ? `${dist.meanReturnPct >= 0 ? '+' : ''}${dist.meanReturnPct.toFixed(2)}%`
                      : '—'}
                  </span>
                  <span className="text-right">
                    Mediana:{' '}
                    {dist.medianReturnPct !== null
                      ? `${dist.medianReturnPct >= 0 ? '+' : ''}${dist.medianReturnPct.toFixed(2)}%`
                      : '—'}
                  </span>
                  <span>
                    P1+2: {h.empiricalUpProbPct.toFixed(1)}%
                  </span>
                  <span className="text-right">
                    PF:{' '}
                    {dist.profitFactor !== null
                      ? dist.profitFactor.toFixed(2)
                      : '—'}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      ) : (
        <div className="px-5 py-4 text-xs text-[#64748B]">
          No hay acciones evaluadas todavía o ninguna supera el filtro condicional / umbral de{' '}
          <span className="font-mono font-semibold text-[#0F172A]">
            {macdMinProb}%
          </span>
          . Pulsa{' '}
          <span className="font-semibold text-[#0F172A]">
            Analizar Toda la Plataforma ({totalPlatformCount})
          </span>{' '}
          o{' '}
          <span className="font-semibold text-[#0F172A]">Iniciar Escaneo</span>{' '}
          para construir las distribuciones condicionales MACD en tiempo real.
        </div>
      )}
    </section>
  );
}
