import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Code2,
  Copy,
  Download,
  RefreshCw,
  Square,
} from 'lucide-react';
import type {
  DealerConvention,
  OptionsChainDataset,
  OptionsChartDesign,
  OptionsExpiryFilter,
  OptionsUnderlying,
} from '../types/market';
import {
  buildReproducibleGexPythonScript,
  computeOptionsGexAnalysis,
  formatGexCurrency,
} from '../utils/optionsGex';
import { OptionsGexChart } from './OptionsGexChart';

const EXPIRY_FILTER_OPTIONS: Array<{
  id: OptionsExpiryFilter;
  shortLabel: string;
  description: string;
}> = [
  { id: 'ALL', shortLabel: 'Todas', description: 'Todos los vencimientos disponibles' },
  { id: '0DTE', shortLabel: '0DTE', description: 'Solo mismo día (0 DTE)' },
  { id: '1D', shortLabel: '1D', description: 'Hasta 1 día (≤ 1 DTE)' },
  { id: '2D', shortLabel: '2D', description: 'Hasta 2 días (≤ 2 DTE)' },
  { id: '3D', shortLabel: '3D', description: 'Hasta 3 días (≤ 3 DTE)' },
  { id: '4D', shortLabel: '4D', description: 'Hasta 4 días (≤ 4 DTE)' },
  { id: '5D', shortLabel: '5D', description: 'Hasta 5 días (≤ 5 DTE)' },
  { id: '1W', shortLabel: '1W', description: '1 semana (≤ 7 DTE)' },
  { id: 'MONTHLY', shortLabel: 'Mensuales', description: 'Más de 1 semana (> 7 DTE)' },
];

interface OptionsAgentPanelProps {
  underlying: OptionsUnderlying;
  onUnderlyingChange: (u: OptionsUnderlying) => void;
  expiryFilter: OptionsExpiryFilter;
  onExpiryFilterChange: (f: OptionsExpiryFilter) => void;
  chartDesign?: OptionsChartDesign;
  onChartDesignChange?: (d: OptionsChartDesign) => void;
  convention: DealerConvention;
  onConventionChange: (c: DealerConvention) => void;
  strikeWindowPct: 5 | 8 | 12;
  onStrikeWindowPctChange: (pct: 5 | 8 | 12) => void;
  dataset: OptionsChainDataset | null;
  isLoading: boolean;
  errorMessage: string | null;
  onFetchChain: () => void;
  onStopFetch: () => void;
}

function formatPriceValue(val: number | null, decimals = 2): string {
  if (val === null || !Number.isFinite(val)) return '—';
  return val.toLocaleString('es-ES', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatTimestampEs(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('es-ES', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function OptionsAgentPanel({
  underlying,
  onUnderlyingChange,
  expiryFilter,
  onExpiryFilterChange,
  chartDesign,
  onChartDesignChange,
  convention,
  onConventionChange,
  strikeWindowPct,
  onStrikeWindowPctChange,
  dataset,
  isLoading,
  errorMessage,
  onFetchChain,
  onStopFetch,
}: OptionsAgentPanelProps) {
  const [showPythonScript, setShowPythonScript] = useState<boolean>(false);
  const [copiedScript, setCopiedScript] = useState<boolean>(false);

  const analysis = useMemo(() => {
    if (!dataset) return null;
    return computeOptionsGexAnalysis(
      dataset.contracts,
      dataset.spotPrice,
      dataset.underlying,
      {
        expiryFilter,
        convention,
        strikeWindowPct,
      }
    );
  }, [dataset, expiryFilter, convention, strikeWindowPct]);

  const pythonScript = useMemo(
    () => buildReproducibleGexPythonScript(underlying),
    [underlying]
  );

  const handleCopyPython = async () => {
    try {
      await navigator.clipboard.writeText(pythonScript);
      setCopiedScript(true);
      window.setTimeout(() => setCopiedScript(false), 2200);
    } catch {
      const textarea = document.createElement('textarea');
      textarea.value = pythonScript;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopiedScript(true);
      window.setTimeout(() => setCopiedScript(false), 2200);
    }
  };

  const handleDownloadPython = () => {
    const blob = new Blob([pythonScript], {
      type: 'text/x-python;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `generar_gex_${underlying.toLowerCase()}.py`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const handleExportGexCsv = () => {
    if (!analysis || analysis.visibleStrikes.length === 0) return;
    const fmt = (n: number | null, dec = 2) =>
      n !== null && Number.isFinite(n) ? n.toFixed(dec).replace('.', ',') : '';
    const headers = [
      'Subyacente',
      'Vencimientos',
      'Strike',
      'Distancia Spot %',
      'GEX Call ($)',
      'GEX Put ($)',
      'GEX Neto ($)',
      'OI Call',
      'OI Put',
      'Volumen Total',
      'Nivel Clave',
    ];
    const rows = analysis.visibleStrikes.map((r) => {
      const flags: string[] = [];
      if (r.isClosestToSpot) flags.push('SPOT');
      if (r.isClosestToFlip) flags.push('GAMMA FLIP');
      if (r.isCallWall) flags.push('CALL WALL');
      if (r.isPutWall) flags.push('PUT WALL');
      return [
        analysis.summary.underlying,
        analysis.summary.expiryFilter,
        fmt(r.strike, 2),
        fmt(r.distanceFromSpotPct, 2),
        fmt(r.callGexSigned, 0),
        fmt(r.putGexSigned, 0),
        fmt(r.netGex, 0),
        String(r.callOi),
        String(r.putOi),
        String(r.callVolume + r.putVolume),
        flags.join(' | '),
      ].join(';');
    });
    const csv = '\uFEFF' + [headers.join(';'), ...rows].join('\r\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `gex_${underlying.toLowerCase()}_${expiryFilter.toLowerCase()}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      {/* Cabecera y controles específicos del Agente de Opciones (Modo F) */}
      <section
        aria-label="Controles de Modo F Agente de Opciones GEX"
        className="bg-white border border-[#E2E8F0] rounded-xl p-5 space-y-4"
      >
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1">
            <h2 className="text-base font-bold text-[#0F172A]">
              Modo F · Agente Cuantitativo de Opciones y Gamma Exposure (GEX)
            </h2>
            <p className="text-xs text-[#475569] leading-relaxed">
              Posicionamiento estimado de <em>dealers</em> (market makers) en el S&amp;P 500 (
              <span className="font-mono font-semibold text-[#0F172A]">SPX</span> o su proxy líquido{' '}
              <span className="font-mono font-semibold text-[#0F172A]">SPY</span>) mediante fuentes públicas gratuitas
              (Cboe Delayed Quotes API / Yahoo Finance).
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {isLoading ? (
              <button
                type="button"
                onClick={onStopFetch}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-[#DC2626] hover:bg-[#B91C1C] rounded-lg transition-colors whitespace-nowrap shrink-0"
              >
                <Square className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
                <span>Detener</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={onFetchChain}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-[#0F172A] hover:bg-[#1E293B] rounded-lg transition-colors whitespace-nowrap shrink-0"
              >
                <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Actualizar Cadena {underlying}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setShowPythonScript((prev) => !prev)}
              className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg border transition-colors whitespace-nowrap shrink-0 ${
                showPythonScript
                  ? 'bg-[#EEF2FF] border-[#C7D2FE] text-[#3730A3]'
                  : 'bg-[#F8FAFC] border-[#E2E8F0] text-[#334155] hover:bg-white'
              }`}
            >
              <Code2 className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{showPythonScript ? 'Ocultar Script Python' : 'Script Python Reproducible'}</span>
            </button>
          </div>
        </div>

        <div className="border-t border-[#F1F5F9] pt-4 space-y-4 text-xs">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {/* Selector Subyacente */}
            <div className="space-y-1.5">
              <span className="block font-semibold text-[#475569]">Subyacente Analizado</span>
              <div className="inline-flex w-full p-1 bg-[#F8FAFC] border border-[#E2E8F0] rounded-lg">
                {(['SPX', 'SPY'] as const).map((u) => {
                  const active = underlying === u;
                  return (
                    <button
                      key={u}
                      type="button"
                      disabled={isLoading}
                      onClick={() => onUnderlyingChange(u)}
                      className={`flex-1 px-3 py-1.5 rounded-md font-mono font-semibold transition-colors whitespace-nowrap shrink-0 ${
                        active
                          ? 'bg-white text-[#0F172A] shadow-xs border border-[#E2E8F0]'
                          : 'text-[#64748B] hover:text-[#0F172A]'
                      }`}
                    >
                      {u === 'SPX' ? 'SPX (Índice)' : 'SPY (ETF Proxy)'}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Convención de Dealer */}
            <label className="space-y-1.5 block">
              <span className="block font-semibold text-[#475569]">
                Convención de Posicionamiento Dealer
              </span>
              <select
                value={convention}
                onChange={(e) => onConventionChange(e.target.value as DealerConvention)}
                className="w-full px-3 py-2 text-xs font-medium bg-[#F8FAFC] border border-[#E2E8F0] rounded-lg text-[#0F172A] focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-600"
              >
                <option value="STANDARD_LONG_CALL_SHORT_PUT">
                  Estándar: Long Call (+) / Short Put (-)
                </option>
                <option value="SHORT_CALL_LONG_PUT">
                  Inversa: Short Call (-) / Long Put (+)
                </option>
              </select>
            </label>

            {/* Rango alrededor del Spot */}
            <div className="space-y-1.5">
              <span className="block font-semibold text-[#475569]">Rango Strikes (± Spot)</span>
              <div className="inline-flex w-full p-1 bg-[#F8FAFC] border border-[#E2E8F0] rounded-lg">
                {([5, 8, 12] as const).map((pct) => {
                  const active = strikeWindowPct === pct;
                  return (
                    <button
                      key={pct}
                      type="button"
                      onClick={() => onStrikeWindowPctChange(pct)}
                      className={`flex-1 px-2.5 py-1.5 rounded-md font-mono font-semibold transition-colors whitespace-nowrap shrink-0 ${
                        active
                          ? 'bg-white text-[#0F172A] shadow-xs border border-[#E2E8F0]'
                          : 'text-[#64748B] hover:text-[#0F172A]'
                      }`}
                    >
                      ±{pct}%
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Selector temporal rápido: Todas · 0DTE · 1D · 2D · 3D · 4D · 5D · 1W · Mensuales */}
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-[#475569]">
                Horizonte de Tiempo / Vencimientos
              </span>
              <span className="text-[11px] font-mono tabular-nums text-[#64748B]">
                {EXPIRY_FILTER_OPTIONS.find((o) => o.id === expiryFilter)?.description}
                {analysis
                  ? ` · ${analysis.summary.validContractsUsed.toLocaleString('es-ES')} contratos (${analysis.summary.activeExpirationsCount} venc.)`
                  : ''}
              </span>
            </div>
            <div
              role="group"
              aria-label="Selector de horizonte temporal de opciones"
              className="flex flex-wrap items-center gap-1 p-1 bg-[#F8FAFC] border border-[#E2E8F0] rounded-lg"
            >
              {EXPIRY_FILTER_OPTIONS.map((opt) => {
                const active = expiryFilter === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    title={opt.description}
                    onClick={() => onExpiryFilterChange(opt.id)}
                    className={`px-3 py-1.5 rounded-md text-xs font-mono font-semibold transition-colors whitespace-nowrap shrink-0 ${
                      active
                        ? 'bg-[#0F172A] text-white shadow-xs'
                        : 'text-[#475569] hover:text-[#0F172A] hover:bg-white'
                    }`}
                  >
                    {opt.shortLabel}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      {/* Script Python Reproducible Autocontenido (opcionalmente desplegable) */}
      {showPythonScript && (
        <section
          aria-label="Script Python reproducible para GEX"
          className="bg-white border border-[#E2E8F0] rounded-xl p-5 space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[#0F172A]">
                Script Python Autocontenido y Reproducible ({underlying})
              </h3>
              <p className="text-xs text-[#64748B]">
                Usa Cboe Delayed Quotes API + respaldo <span className="font-mono">yfinance</span> y{' '}
                <span className="font-mono">matplotlib</span> sin claves privadas.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleCopyPython()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] text-[#0F172A] hover:bg-white whitespace-nowrap shrink-0"
              >
                <Copy className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{copiedScript ? 'Copiado' : 'Copiar Script'}</span>
              </button>
              <button
                type="button"
                onClick={handleDownloadPython}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-[#CBD5E1] bg-white text-[#0F172A] hover:bg-[#F8FAFC] whitespace-nowrap shrink-0"
              >
                <Download className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Descargar .py</span>
              </button>
            </div>
          </div>
          <pre className="bg-[#0F172A] text-[#E2E8F0] rounded-lg p-4 text-[11px] font-mono overflow-x-auto max-h-80 leading-relaxed">
            <code>{pythonScript}</code>
          </pre>
        </section>
      )}

      {/* Estado de carga */}
      {isLoading && (
        <section className="bg-white border border-[#E2E8F0] rounded-xl p-6 space-y-4">
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold text-[#0F172A]">
              Descargando cadena real de opciones de {underlying} desde Cboe / Yahoo Finance...
            </span>
            <span className="text-xs font-mono text-[#64748B]">Solicitando strikes y OI</span>
          </div>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            {Array.from({ length: 5 }).map((_, i) => (
              <div
                key={i}
                className="h-20 rounded-lg bg-[#F1F5F9] animate-pulse border border-[#E2E8F0]"
              />
            ))}
          </div>
          <div className="h-56 rounded-lg bg-[#F1F5F9] animate-pulse border border-[#E2E8F0]" />
        </section>
      )}

      {/* Estado de error honesto sin datos inventados */}
      {!isLoading && errorMessage && (
        <section className="bg-white border border-[#FECACA] rounded-xl p-6 space-y-3">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-[#DC2626] shrink-0 mt-0.5" aria-hidden="true" />
            <div className="space-y-1.5">
              <h3 className="text-sm font-bold text-[#991B1B]">
                No se pudo descargar la cadena pública de opciones para {underlying}
              </h3>
              <p className="text-xs text-[#7F1D1D] leading-relaxed">{errorMessage}</p>
              <p className="text-xs text-[#475569]">
                Por rigor cuantitativo, Modo F no inventa griegas ni Open Interest cuando los endpoints gratuitos fallan o limitan peticiones. Puedes reintentar o ejecutar el script Python reproducible en local.
              </p>
              <div className="pt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={onFetchChain}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-[#1D4ED8] hover:bg-[#1E40AF] rounded-lg whitespace-nowrap shrink-0"
                >
                  <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Reintentar descarga</span>
                </button>
                <button
                  type="button"
                  onClick={() => setShowPythonScript(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-[#0F172A] bg-[#F8FAFC] border border-[#E2E8F0] hover:bg-white rounded-lg whitespace-nowrap shrink-0"
                >
                  <Code2 className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Abrir Script Python</span>
                </button>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Estado vacío inicial */}
      {!isLoading && !errorMessage && !dataset && (
        <section className="bg-white border border-[#E2E8F0] rounded-xl p-8 text-center space-y-3">
          <h3 className="text-sm font-bold text-[#0F172A]">
            Agente de Opciones listo para analizar {underlying}
          </h3>
          <p className="text-xs text-[#64748B] max-w-xl mx-auto leading-relaxed">
            Pulsa el botón para descargar en tiempo real la cadena de opciones pública de{' '}
            <span className="font-mono font-semibold text-[#0F172A]">{underlying}</span> y
            calcular el perfil completo de GEX, Gamma Flip, Call Wall, Put Wall y el peso de los vencimientos 0DTE frente a los mensuales.
          </p>
          <button
            type="button"
            onClick={onFetchChain}
            className="inline-flex items-center gap-2 px-5 py-2.5 text-xs font-semibold text-white bg-[#1D4ED8] hover:bg-[#1E40AF] rounded-lg whitespace-nowrap shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            <span>Cargar Cadena Real {underlying}</span>
          </button>
        </section>
      )}

      {/* Contenido completo estructurado en 4 bloques estrictos */}
      {!isLoading && dataset && analysis && (
        <>
          {analysis.summary.validContractsUsed === 0 && (
            <section className="bg-[#FFFBEB] border border-[#FDE68A] rounded-xl px-5 py-4 flex flex-wrap items-center justify-between gap-3 text-xs text-[#92400E]">
              <div className="space-y-0.5">
                <strong className="block text-[#78350F]">
                  Sin vencimientos activos en el horizonte {expiryFilter}
                </strong>
                <span>
                  {dataset.expirationsAvailable.length > 0
                    ? `Próximo vencimiento disponible en la cadena real: ${dataset.expirationsAvailable[0]}. No se inventan contratos fuera de mercado.`
                    : 'No hay contratos válidos para este filtro temporal.'}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => onExpiryFilterChange('1W')}
                  className="px-3 py-1.5 rounded-lg bg-white border border-[#F59E0B] text-[#78350F] font-semibold hover:bg-[#FEF3C7] whitespace-nowrap shrink-0"
                >
                  Ver 1W (≤ 7 días)
                </button>
                <button
                  type="button"
                  onClick={() => onExpiryFilterChange('ALL')}
                  className="px-3 py-1.5 rounded-lg bg-[#0F172A] text-white font-semibold hover:bg-[#1E293B] whitespace-nowrap shrink-0"
                >
                  Ver Todas
                </button>
              </div>
            </section>
          )}

          {/* 1. RESUMEN EJECUTIVO Y RÉGIMEN DE GAMMA */}
          <section
            aria-label="1. Resumen ejecutivo y régimen de Gamma"
            className="bg-white border border-[#E2E8F0] rounded-xl p-5 space-y-4"
          >
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-2 border-b border-[#F1F5F9] pb-3">
              <div>
                <h3 className="text-sm font-bold text-[#0F172A]">
                  1. Resumen Ejecutivo y Régimen de Gamma ({analysis.summary.underlying})
                </h3>
                <p className="text-[11px] font-mono tabular-nums text-[#64748B] mt-0.5">
                  Subyacente: <strong className="text-[#0F172A]">{dataset.underlying}</strong> ·
                  Marca de tiempo: <strong className="text-[#0F172A]">{formatTimestampEs(dataset.dataTimestampIso)}</strong> ·
                  Fuente: <strong className="text-[#0F172A]">{dataset.sourceLabel}</strong> ({dataset.proxyUsed})
                </p>
              </div>
              <span
                className={`text-xs font-semibold font-mono px-2.5 py-1 rounded-md border self-start md:self-center ${
                  analysis.summary.gammaRegime === 'POSITIVE'
                    ? 'bg-[#ECFDF5] border-[#A7F3D0] text-[#059669]'
                    : analysis.summary.gammaRegime === 'NEGATIVE'
                      ? 'bg-[#FEF2F2] border-[#FECACA] text-[#DC2626]'
                      : 'bg-[#F8FAFC] border-[#E2E8F0] text-[#475569]'
                }`}
              >
                {analysis.summary.gammaRegime === 'POSITIVE'
                  ? 'Régimen: Gamma Neto Positivo (Amortiguación)'
                  : analysis.summary.gammaRegime === 'NEGATIVE'
                    ? 'Régimen: Gamma Neto Negativo (Mayor Volatilidad)'
                    : 'Régimen: Gamma Neto Neutral'}
              </span>
            </div>

            {/* Aviso de latencia y conversión SPX/SPY */}
            <div className="bg-[#FFFBEB] border border-[#FDE68A] rounded-lg px-3.5 py-2.5 text-xs text-[#92400E] space-y-1">
              <div>
                <strong>Frescura / Latencia:</strong> {dataset.latencyNotice}{' '}
                <span className="text-[#78350F]">{dataset.gammaSourceNote}</span>
              </div>
              {dataset.underlying === 'SPY' && (
                <div>
                  <strong>Conversión Proxy SPY → SPX:</strong>{' '}
                  {dataset.spxSpyRatio !== null && dataset.counterpartSpot !== null ? (
                    <span className="font-mono tabular-nums">
                      Factor observado SPX/SPY = {dataset.spxSpyRatio.toFixed(4)}× (SPX ref:{' '}
                      {formatPriceValue(dataset.counterpartSpot)} / SPY:{' '}
                      {formatPriceValue(dataset.spotPrice)}). No se mezclan contratos de ambos tickers.
                    </span>
                  ) : (
                    <span>
                      SPY cotiza aproximadamente a ~1/10 del S&amp;P 500 (SPX); la referencia paralela de ^GSPC no estuvo disponible en este instante y no se ha estimado manualmente.
                    </span>
                  )}
                </div>
              )}
              {dataset.underlying === 'SPX' && dataset.spxSpyRatio !== null && dataset.counterpartSpot !== null && (
                <div className="font-mono tabular-nums">
                  <strong>Referencia cruzada SPX / SPY:</strong> SPX {formatPriceValue(dataset.spotPrice)} vs SPY{' '}
                  {formatPriceValue(dataset.counterpartSpot)} (ratio {dataset.spxSpyRatio.toFixed(4)}×).
                </div>
              )}
            </div>

            {/* Grid de métricas clave */}
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 border border-[#E2E8F0] rounded-lg divide-y md:divide-y-0 md:divide-x divide-[#E2E8F0]">
              <div className="p-3.5 space-y-0.5">
                <span className="block text-[11px] font-medium text-[#64748B]">
                  Precio Spot ({analysis.summary.underlying})
                </span>
                <span className="block text-lg font-bold font-mono tabular-nums text-[#0F172A]">
                  ${formatPriceValue(analysis.summary.spotPrice)}
                </span>
              </div>

              <div className="p-3.5 space-y-0.5">
                <span className="block text-[11px] font-medium text-[#64748B]">
                  GEX Neto Total (por 1%)
                </span>
                <span
                  className={`block text-lg font-bold font-mono tabular-nums ${
                    analysis.summary.netGexTotal >= 0 ? 'text-[#059669]' : 'text-[#DC2626]'
                  }`}
                >
                  {formatGexCurrency(analysis.summary.netGexTotal)}
                </span>
              </div>

              <div className="p-3.5 space-y-0.5">
                <span className="block text-[11px] font-medium text-[#64748B]">
                  Gamma Flip
                </span>
                <span className="block text-lg font-bold font-mono tabular-nums text-[#4338CA]">
                  {analysis.summary.gammaFlip !== null
                    ? `$${formatPriceValue(analysis.summary.gammaFlip, 1)}`
                    : 'Fuera ±15%'}
                </span>
                <span className="block text-[10px] text-[#64748B]">
                  {analysis.summary.gammaFlipMethod === 'BS_REVALUATION'
                    ? 'Revaluación BS'
                    : analysis.summary.gammaFlipMethod === 'CUMULATIVE_STRIKE'
                      ? 'Cruce acumulado'
                      : 'Sin cruce en rango'}
                </span>
              </div>

              <div className="p-3.5 space-y-0.5">
                <span className="block text-[11px] font-medium text-[#64748B]">
                  Call Wall (Resistencia)
                </span>
                <span className="block text-lg font-bold font-mono tabular-nums text-[#059669]">
                  {analysis.summary.callWall !== null
                    ? `$${formatPriceValue(analysis.summary.callWall, analysis.summary.underlying === 'SPX' ? 0 : 2)}`
                    : '—'}
                </span>
                <span className="block text-[10px] font-mono tabular-nums text-[#64748B]">
                  {formatGexCurrency(analysis.summary.callWallGex, false)}
                </span>
              </div>

              <div className="p-3.5 space-y-0.5">
                <span className="block text-[11px] font-medium text-[#64748B]">
                  Put Wall (Soporte)
                </span>
                <span className="block text-lg font-bold font-mono tabular-nums text-[#DC2626]">
                  {analysis.summary.putWall !== null
                    ? `$${formatPriceValue(analysis.summary.putWall, analysis.summary.underlying === 'SPX' ? 0 : 2)}`
                    : '—'}
                </span>
                <span className="block text-[10px] font-mono tabular-nums text-[#64748B]">
                  {formatGexCurrency(-analysis.summary.putWallGexAbs)}
                </span>
              </div>

              <div className="p-3.5 space-y-0.5">
                <span className="block text-[11px] font-medium text-[#64748B]">
                  Peso 0DTE vs Mensual
                </span>
                <span className="block text-sm font-bold font-mono tabular-nums text-[#0F172A]">
                  0DTE {analysis.summary.dte0SharePct.toFixed(1)}% · Mens.{' '}
                  {analysis.summary.monthlySharePct.toFixed(1)}%
                </span>
                <span className="block text-[10px] font-mono tabular-nums text-[#64748B]">
                  Semanal {analysis.summary.weeklySharePct.toFixed(1)}% ({analysis.summary.activeExpirationsCount} venc.)
                </span>
              </div>
            </div>

            {/* Desglose honesto de contratos omitidos */}
            {(analysis.summary.omittedContractsCount > 0 || dataset.missingDetails.length > 0) && (
              <details className="border border-[#E2E8F0] rounded-lg bg-[#F8FAFC] px-3.5 py-2 text-xs text-[#475569]">
                <summary className="cursor-pointer font-semibold text-[#334155]">
                  Auditoría de datos gratuitos: {analysis.summary.validContractsUsed.toLocaleString('es-ES')} contratos válidos usados ·{' '}
                  {analysis.summary.omittedContractsCount.toLocaleString('es-ES')} omitidos sin inventar valores
                </summary>
                <ul className="mt-2 list-disc pl-5 space-y-1 text-[11px]">
                  <li>
                    Contratos con Gamma directo: <span className="font-mono">{analysis.summary.contractsWithDirectGamma}</span> ·
                    Contratos con Gamma Black-Scholes desde IV: <span className="font-mono">{analysis.summary.contractsWithBsGamma}</span>.
                  </li>
                  {dataset.missingDetails.map((msg, i) => (
                    <li key={i}>{msg}</li>
                  ))}
                </ul>
              </details>
            )}
          </section>

          {/* 2. TABLA DE DATOS POR STRIKE */}
          <section
            aria-label="2. Tabla de datos de GEX por strike"
            className="bg-white border border-[#E2E8F0] rounded-xl overflow-hidden"
          >
            <div className="px-5 py-3.5 border-b border-[#E2E8F0] flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-[#0F172A]">
                  2. Tabla de Datos · Strikes Relevantes alrededor del Spot (±{strikeWindowPct}%)
                </h3>
                <p className="text-[11px] text-[#64748B] font-mono tabular-nums">
                  Mostrando {analysis.visibleStrikes.length} strikes · GEX expresado en dólares por cada 1% de variación del spot
                </p>
              </div>
              <button
                type="button"
                onClick={handleExportGexCsv}
                disabled={analysis.visibleStrikes.length === 0}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] hover:bg-white text-[#0F172A] disabled:opacity-50 whitespace-nowrap shrink-0"
              >
                <Download className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Exportar Tabla GEX (CSV)</span>
              </button>
            </div>

            <div className="overflow-x-auto max-h-[420px]">
              <table className="w-full text-xs border-collapse">
                <thead className="bg-[#F8FAFC] text-[#475569] border-b border-[#E2E8F0] sticky top-0 z-10">
                  <tr>
                    <th className="text-left font-semibold px-4 py-2.5">Nivel</th>
                    <th className="text-right font-semibold px-3 py-2.5">Strike</th>
                    <th className="text-right font-semibold px-3 py-2.5">Dist. Spot</th>
                    <th className="text-right font-semibold px-3 py-2.5">GEX Call</th>
                    <th className="text-right font-semibold px-3 py-2.5">GEX Put</th>
                    <th className="text-right font-semibold px-3 py-2.5">GEX Neto</th>
                    <th className="text-right font-semibold px-3 py-2.5">OI Call</th>
                    <th className="text-right font-semibold px-3 py-2.5">OI Put</th>
                    <th className="text-right font-semibold px-4 py-2.5">Volumen</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {analysis.visibleStrikes.map((row) => {
                    const tags: string[] = [];
                    if (row.isClosestToSpot) tags.push('Spot');
                    if (row.isClosestToFlip) tags.push('Flip');
                    if (row.isCallWall) tags.push('Call Wall');
                    if (row.isPutWall) tags.push('Put Wall');

                    const rowHighlight = row.isClosestToSpot
                      ? 'bg-[#EFF6FF]/60'
                      : row.isCallWall
                        ? 'bg-[#ECFDF5]/50'
                        : row.isPutWall
                          ? 'bg-[#FEF2F2]/50'
                          : 'hover:bg-[#F8FAFC]';

                    return (
                      <tr key={row.strike} className={rowHighlight}>
                        <td className="px-4 py-2 font-medium text-[#334155] whitespace-nowrap">
                          {tags.length > 0 ? (
                            <span
                              className={`font-mono text-[11px] font-bold ${
                                row.isCallWall
                                  ? 'text-[#059669]'
                                  : row.isPutWall
                                    ? 'text-[#DC2626]'
                                    : row.isClosestToFlip
                                      ? 'text-[#4338CA]'
                                      : 'text-[#1D4ED8]'
                              }`}
                            >
                              {tags.join(' · ')}
                            </span>
                          ) : (
                            <span className="text-[#94A3B8]">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums font-semibold text-[#0F172A]">
                          {formatPriceValue(
                            row.strike,
                            analysis.summary.underlying === 'SPX' ? 0 : 2
                          )}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-[#64748B]">
                          {row.distanceFromSpotPct >= 0 ? '+' : ''}
                          {row.distanceFromSpotPct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-[#059669]">
                          {formatGexCurrency(row.callGexSigned)}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-[#DC2626]">
                          {formatGexCurrency(row.putGexSigned)}
                        </td>
                        <td
                          className={`px-3 py-2 text-right font-mono tabular-nums font-bold ${
                            row.netGex >= 0 ? 'text-[#059669]' : 'text-[#DC2626]'
                          }`}
                        >
                          {formatGexCurrency(row.netGex)}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-[#334155]">
                          {row.callOi.toLocaleString('es-ES')}
                        </td>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-[#334155]">
                          {row.putOi.toLocaleString('es-ES')}
                        </td>
                        <td className="px-4 py-2 text-right font-mono tabular-nums text-[#64748B]">
                          {(row.callVolume + row.putVolume).toLocaleString('es-ES')}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* 3. GRÁFICO DEL GAMMA DEL MERCADO */}
          <section aria-label="3. Gráfico del Gamma del mercado">
            <OptionsGexChart
              strikes={analysis.visibleStrikes}
              gammaCurve={analysis.gammaCurve}
              summary={analysis.summary}
              chartDesign={chartDesign}
              onChartDesignChange={onChartDesignChange}
            />
          </section>

          {/* 4. LECTURA OPERATIVA Y RIESGOS */}
          <section
            aria-label="4. Lectura operativa y riesgos"
            className="bg-white border border-[#E2E8F0] rounded-xl p-5 space-y-4"
          >
            <h3 className="text-sm font-bold text-[#0F172A]">
              4. Lectura Operativa y Riesgos (Separación Hecho · Supuesto · Interpretación)
            </h3>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs leading-relaxed">
              <div className="border border-[#E2E8F0] rounded-lg p-4 bg-[#F8FAFC] space-y-1.5">
                <span className="font-bold text-[#0F172A] block">
                  Hecho / Dato Observado
                </span>
                <p className="text-[#475569]">
                  Sobre{' '}
                  <span className="font-mono font-semibold text-[#0F172A]">
                    {analysis.summary.validContractsUsed.toLocaleString('es-ES')}
                  </span>{' '}
                  contratos reales de{' '}
                  <span className="font-mono font-semibold">{analysis.summary.underlying}</span>{' '}
                  ({formatTimestampEs(dataset.dataTimestampIso)}), el spot se sitúa en{' '}
                  <span className="font-mono font-semibold text-[#0F172A]">
                    ${formatPriceValue(analysis.summary.spotPrice)}
                  </span>
                  , la mayor concentración Call está en{' '}
                  <span className="font-mono font-semibold text-[#059669]">
                    {analysis.summary.callWall ?? '—'}
                  </span>{' '}
                  y la mayor concentración Put en{' '}
                  <span className="font-mono font-semibold text-[#DC2626]">
                    {analysis.summary.putWall ?? '—'}
                  </span>
                  . El segmento 0DTE aporta el{' '}
                  <span className="font-mono font-semibold">
                    {analysis.summary.dte0SharePct.toFixed(1)}%
                  </span>{' '}
                  del GEX bruto total frente al{' '}
                  <span className="font-mono font-semibold">
                    {analysis.summary.monthlySharePct.toFixed(1)}%
                  </span>{' '}
                  de vencimientos superiores a 7 días.
                </p>
              </div>

              <div className="border border-[#E2E8F0] rounded-lg p-4 bg-[#F8FAFC] space-y-1.5">
                <span className="font-bold text-[#0F172A] block">
                  Supuesto de Cálculo
                </span>
                <p className="text-[#475569]">
                  Se aplica{' '}
                  <span className="font-mono">
                    GEX_K = Γ_K × OI_K × 100 × S² × 0,01
                  </span>{' '}
                  bajo la convención{' '}
                  <span className="font-semibold text-[#0F172A]">
                    {convention === 'STANDARD_LONG_CALL_SHORT_PUT'
                      ? 'Dealers netos largos en Calls (+) y cortos en Puts (-)'
                      : 'Dealers netos cortos en Calls (-) y largos en Puts (+)'}
                  </span>
                  . El Open Interest refleja el cierre de la sesión anterior (EOD) y no permite distinguir de forma observada quién inició cada operación (cliente vs <em>dealer</em>).
                </p>
              </div>

              <div className="border border-[#E2E8F0] rounded-lg p-4 bg-[#F8FAFC] space-y-1.5">
                <span className="font-bold text-[#0F172A] block">
                  Interpretación Operativa y Riesgos
                </span>
                <p className="text-[#475569]">
                  {analysis.summary.gammaRegime === 'POSITIVE'
                    ? 'Con GEX Neto positivo, los flujos teóricos de cobertura delta de los dealers tienden a vender subidas y comprar caídas, comprimiendo la volatilidad realizada y favoreciendo rangos acotados entre Put Wall y Call Wall.'
                    : analysis.summary.gammaRegime === 'NEGATIVE'
                      ? 'Con GEX Neto negativo, la cobertura dinámica de dealers tiende a acompañar la dirección del precio (comprar subidas / vender caídas), aumentando el riesgo de expansión de rango y mayor volatilidad intradía.'
                      : 'Con GEX Neto cercano a la neutralidad, el equilibrio entre Calls y Puts reduce el sesgo direccional de cobertura hasta que el precio rompa el Gamma Flip o los muros principales.'}{' '}
                  <strong className="text-[#0F172A]">
                    Aviso: el posicionamiento inferido desde Open Interest es una estimación teórica de microestructura, no una señal financiera garantizada.
                  </strong>
                </p>
              </div>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
