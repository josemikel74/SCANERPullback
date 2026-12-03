import { useMemo, useState } from 'react';
import {
  Activity,
  AlignLeft,
  BarChart3,
  GitCompareArrows,
} from 'lucide-react';
import type {
  OptionsChartDesign,
  OptionsGammaCurvePoint,
  OptionsGexSummary,
  OptionsStrikeGexRow,
} from '../types/market';
import { formatGexCurrency } from '../utils/optionsGex';

interface OptionsGexChartProps {
  strikes: OptionsStrikeGexRow[];
  gammaCurve: OptionsGammaCurvePoint[];
  summary: OptionsGexSummary;
  chartDesign?: OptionsChartDesign;
  onChartDesignChange?: (design: OptionsChartDesign) => void;
}

const CHART_DESIGN_OPTIONS: Array<{
  id: OptionsChartDesign;
  label: string;
  hint: string;
  icon: typeof BarChart3;
}> = [
  {
    id: 'VERTICAL_BARS',
    label: 'Columnas (GEX Neto)',
    hint: 'Barras verticales por strike con niveles clave',
    icon: BarChart3,
  },
  {
    id: 'CUMULATIVE_CURVE',
    label: 'Curva & Gamma Flip',
    hint: 'Perfil continuo de exposición y cruce por cero',
    icon: Activity,
  },
  {
    id: 'MIRROR_PROFILE',
    label: 'Calls (+) vs Puts (-)',
    hint: 'Exposición bilateral + línea de GEX Neto',
    icon: GitCompareArrows,
  },
  {
    id: 'HORIZONTAL_LADDER',
    label: 'Escalera Horizontal',
    hint: 'Perfil escalonado por strike vertical',
    icon: AlignLeft,
  },
];

function formatStrike(strike: number, underlying: 'SPX' | 'SPY'): string {
  if (underlying === 'SPX') {
    return Number.isInteger(strike) ? strike.toFixed(0) : strike.toFixed(1);
  }
  return Number.isInteger(strike) ? strike.toFixed(0) : strike.toFixed(2);
}

interface PlacedMarker {
  id: 'SPOT' | 'FLIP' | 'CALL_WALL' | 'PUT_WALL';
  price: number;
  x: number;
  color: string;
  dash: string;
  label: string;
  lane: number;
}

function assignMarkerLanes(
  items: Omit<PlacedMarker, 'lane'>[],
  minSpacingPx = 116
): PlacedMarker[] {
  const sorted = [...items].sort((a, b) => a.x - b.x);
  const laneLastX = [-Infinity, -Infinity, -Infinity];
  return sorted.map((item) => {
    let chosenLane = 0;
    for (let lane = 0; lane < laneLastX.length; lane++) {
      if (item.x - laneLastX[lane] >= minSpacingPx) {
        chosenLane = lane;
        break;
      }
      if (lane === laneLastX.length - 1) {
        // Pick the lane with oldest lastX if all overlap
        chosenLane = laneLastX.reduce(
          (bestIdx, xVal, idx) => (xVal < laneLastX[bestIdx] ? idx : bestIdx),
          0
        );
      }
    }
    laneLastX[chosenLane] = item.x;
    return { ...item, lane: chosenLane };
  });
}

export function OptionsGexChart({
  strikes,
  gammaCurve,
  summary,
  chartDesign,
  onChartDesignChange,
}: OptionsGexChartProps) {
  const [internalDesign, setInternalDesign] =
    useState<OptionsChartDesign>('VERTICAL_BARS');
  const activeDesign = chartDesign ?? internalDesign;
  const setDesign = (next: OptionsChartDesign) => {
    if (onChartDesignChange) onChartDesignChange(next);
    else setInternalDesign(next);
  };

  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [hoverCurveIdx, setHoverCurveIdx] = useState<number | null>(null);

  // Orden ascendente (strikes bajos izquierda, altos derecha) para los diseños verticales/curvos
  const displayRowsAsc = useMemo(() => {
    const ordered = [...strikes].sort((a, b) => a.strike - b.strike);
    if (ordered.length <= 54) return ordered;
    const step = Math.ceil(ordered.length / 48);
    return ordered.filter(
      (r, i) =>
        i % step === 0 ||
        r.isCallWall ||
        r.isPutWall ||
        r.isClosestToSpot ||
        r.isClosestToFlip
    );
  }, [strikes]);

  // Orden descendente (strikes altos arriba, bajos abajo) para Escalera Horizontal
  const displayRowsDesc = useMemo(
    () => [...displayRowsAsc].reverse(),
    [displayRowsAsc]
  );

  // Dominio X continuo compartido para barras verticales, mirror y curva
  const strikeMin =
    displayRowsAsc.length > 0 ? displayRowsAsc[0].strike : summary.spotPrice * 0.92;
  const strikeMax =
    displayRowsAsc.length > 0
      ? displayRowsAsc[displayRowsAsc.length - 1].strike
      : summary.spotPrice * 1.08;
  const domainSpan = Math.max(1e-6, strikeMax - strikeMin);

  // Puntos filtrados de la curva Gamma Flip acotados a la ventana visible
  const visibleCurvePoints = useMemo(() => {
    if (gammaCurve.length === 0) return [];
    const margin = domainSpan * 0.04;
    const lo = strikeMin - margin;
    const hi = strikeMax + margin;
    const inside = gammaCurve.filter((p) => p.spot >= lo && p.spot <= hi);
    if (inside.length >= 4) return inside;
    return gammaCurve;
  }, [gammaCurve, strikeMin, strikeMax, domainSpan]);

  const maxAbsNet = useMemo(() => {
    let m = 0;
    for (const r of displayRowsAsc) {
      m = Math.max(m, Math.abs(r.netGex));
    }
    return m > 0 ? m * 1.14 : 1;
  }, [displayRowsAsc]);

  const maxAbsMirror = useMemo(() => {
    let m = 0;
    for (const r of displayRowsAsc) {
      m = Math.max(
        m,
        Math.abs(r.callGexSigned),
        Math.abs(r.putGexSigned),
        Math.abs(r.netGex)
      );
    }
    return m > 0 ? m * 1.14 : 1;
  }, [displayRowsAsc]);

  const maxAbsCurve = useMemo(() => {
    let m = 0;
    for (const p of visibleCurvePoints) {
      m = Math.max(m, Math.abs(p.netGex));
    }
    return m > 0 ? m * 1.16 : 1;
  }, [visibleCurvePoints]);

  if (displayRowsAsc.length === 0) {
    return (
      <div className="border border-[#E2E8F0] rounded-xl bg-white p-6 text-center text-xs text-[#64748B]">
        No hay strikes con Open Interest y Gamma/IV válidos dentro del horizonte temporal y rango seleccionados para dibujar el gráfico.
      </div>
    );
  }

  const activeBarIdx =
    hoverIdx !== null && hoverIdx >= 0 && hoverIdx < displayRowsAsc.length
      ? hoverIdx
      : displayRowsAsc.findIndex((r) => r.isClosestToSpot) >= 0
        ? displayRowsAsc.findIndex((r) => r.isClosestToSpot)
        : Math.floor(displayRowsAsc.length / 2);
  const activeStrikeRow = displayRowsAsc[activeBarIdx];

  const activeCurvePoint =
    visibleCurvePoints.length > 0
      ? visibleCurvePoints[
          hoverCurveIdx !== null &&
          hoverCurveIdx >= 0 &&
          hoverCurveIdx < visibleCurvePoints.length
            ? hoverCurveIdx
            : visibleCurvePoints.reduce(
                (bestIdx, p, idx) =>
                  Math.abs(p.spot - summary.spotPrice) <
                  Math.abs(visibleCurvePoints[bestIdx].spot - summary.spotPrice)
                    ? idx
                    : bestIdx,
                0
              )
        ]
      : null;

  // Coordenadas para los 3 gráficos de eje X = Strike/Precio
  const vWidth = 940;
  const vHeight = 410;
  const vPadTop = 64;
  const vPadBottom = 46;
  const vPadLeft = 74;
  const vPadRight = 28;
  const vPlotW = vWidth - vPadLeft - vPadRight;
  const vPlotH = vHeight - vPadTop - vPadBottom;
  const vZeroY = vPadTop + vPlotH / 2;

  const curveMinX =
    activeDesign === 'CUMULATIVE_CURVE' && visibleCurvePoints.length >= 2
      ? visibleCurvePoints[0].spot
      : strikeMin;
  const curveMaxX =
    activeDesign === 'CUMULATIVE_CURVE' && visibleCurvePoints.length >= 2
      ? visibleCurvePoints[visibleCurvePoints.length - 1].spot
      : strikeMax;
  const curveSpanX = Math.max(1e-6, curveMaxX - curveMinX);

  const xForPrice = (price: number): number => {
    if (activeDesign === 'CUMULATIVE_CURVE') {
      const clamped = Math.max(curveMinX, Math.min(curveMaxX, price));
      return vPadLeft + ((clamped - curveMinX) / curveSpanX) * vPlotW;
    }
    if (displayRowsAsc.length === 1) return vPadLeft + vPlotW / 2;
    const clamped = Math.max(strikeMin, Math.min(strikeMax, price));
    return vPadLeft + ((clamped - strikeMin) / domainSpan) * vPlotW;
  };

  const xForBarIdx = (idx: number): number => {
    if (displayRowsAsc.length === 1) return vPadLeft + vPlotW / 2;
    const slotW = vPlotW / displayRowsAsc.length;
    return vPadLeft + (idx + 0.5) * slotW;
  };

  // Interpolación lineal sobre posiciones de barra para niveles Spot/Flip/Walls en diseños discretos
  const xForStrikeLevel = (price: number): number => {
    if (activeDesign === 'CUMULATIVE_CURVE') return xForPrice(price);
    if (displayRowsAsc.length === 1) return xForBarIdx(0);
    if (price <= displayRowsAsc[0].strike) return xForBarIdx(0);
    if (price >= displayRowsAsc[displayRowsAsc.length - 1].strike) {
      return xForBarIdx(displayRowsAsc.length - 1);
    }
    for (let i = 0; i < displayRowsAsc.length - 1; i++) {
      const s0 = displayRowsAsc[i].strike;
      const s1 = displayRowsAsc[i + 1].strike;
      if (price >= s0 && price <= s1) {
        const frac = s1 - s0 > 1e-9 ? (price - s0) / (s1 - s0) : 0;
        return xForBarIdx(i) + frac * (xForBarIdx(i + 1) - xForBarIdx(i));
      }
    }
    return xForBarIdx(0);
  };

  const currentYMax =
    activeDesign === 'CUMULATIVE_CURVE'
      ? maxAbsCurve
      : activeDesign === 'MIRROR_PROFILE'
        ? maxAbsMirror
        : maxAbsNet;

  const yForGex = (val: number) =>
    vZeroY - (val / currentYMax) * (vPlotH / 2);

  const verticalMarkers = assignMarkerLanes(
    [
      {
        id: 'SPOT' as const,
        price: summary.spotPrice,
        x: xForStrikeLevel(summary.spotPrice),
        color: '#0F172A',
        dash: '5 3',
        label: `Spot ${formatStrike(summary.spotPrice, summary.underlying)}`,
      },
      summary.gammaFlip !== null
        ? {
            id: 'FLIP' as const,
            price: summary.gammaFlip,
            x: xForStrikeLevel(summary.gammaFlip),
            color: '#4338CA',
            dash: '3 3',
            label: `Flip ${summary.gammaFlip.toFixed(1)}`,
          }
        : null,
      summary.callWall !== null
        ? {
            id: 'CALL_WALL' as const,
            price: summary.callWall,
            x: xForStrikeLevel(summary.callWall),
            color: '#059669',
            dash: '2 2',
            label: `Call Wall ${formatStrike(summary.callWall, summary.underlying)}`,
          }
        : null,
      summary.putWall !== null
        ? {
            id: 'PUT_WALL' as const,
            price: summary.putWall,
            x: xForStrikeLevel(summary.putWall),
            color: '#DC2626',
            dash: '2 2',
            label: `Put Wall ${formatStrike(summary.putWall, summary.underlying)}`,
          }
        : null,
    ].filter((x): x is NonNullable<typeof x> => x !== null)
  );

  const yTicks = [1, 0.5, 0, -0.5, -1].map((f) => ({
    val: f * currentYMax,
    y: yForGex(f * currentYMax),
  }));

  // Construcción de polígonos positivos/negativos exactos para la curva
  const curveSegments = useMemo(() => {
    if (visibleCurvePoints.length < 2) {
      return { posAreas: [] as string[], negAreas: [] as string[], linePath: '' };
    }

    const pts = visibleCurvePoints.map((p) => ({
      x: vPadLeft + ((p.spot - curveMinX) / curveSpanX) * vPlotW,
      y: vZeroY - (p.netGex / currentYMax) * (vPlotH / 2),
      val: p.netGex,
    }));

    const linePath = pts
      .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
      .join(' ');

    // Subdividir en cruces exactos por val === 0
    const augmented: Array<{ x: number; y: number; val: number }> = [];
    for (let i = 0; i < pts.length; i++) {
      augmented.push(pts[i]);
      if (i < pts.length - 1) {
        const a = pts[i];
        const b = pts[i + 1];
        if ((a.val < 0 && b.val > 0) || (a.val > 0 && b.val < 0)) {
          const t = -a.val / (b.val - a.val);
          const cx = a.x + t * (b.x - a.x);
          augmented.push({ x: cx, y: vZeroY, val: 0 });
        }
      }
    }

    const posAreas: string[] = [];
    const negAreas: string[] = [];
    let currentRun: Array<{ x: number; y: number; sign: 'POS' | 'NEG' }> = [];

    const flushRun = () => {
      if (currentRun.length < 2) {
        currentRun = [];
        return;
      }
      const sign = currentRun[0].sign;
      const firstX = currentRun[0].x;
      const lastX = currentRun[currentRun.length - 1].x;
      const topCoords = currentRun
        .map((pt) => `${pt.x.toFixed(1)},${pt.y.toFixed(1)}`)
        .join(' ');
      const poly = `${firstX.toFixed(1)},${vZeroY.toFixed(1)} ${topCoords} ${lastX.toFixed(1)},${vZeroY.toFixed(1)}`;
      if (sign === 'POS') posAreas.push(poly);
      else negAreas.push(poly);
      currentRun = [];
    };

    for (let i = 0; i < augmented.length - 1; i++) {
      const a = augmented[i];
      const b = augmented[i + 1];
      const midVal = (a.val + b.val) / 2;
      const segSign: 'POS' | 'NEG' = midVal >= 0 ? 'POS' : 'NEG';

      if (currentRun.length === 0) {
        currentRun.push({ x: a.x, y: a.y, sign: segSign });
        currentRun.push({ x: b.x, y: b.y, sign: segSign });
      } else if (currentRun[0].sign === segSign) {
        currentRun.push({ x: b.x, y: b.y, sign: segSign });
      } else {
        flushRun();
        currentRun.push({ x: a.x, y: a.y, sign: segSign });
        currentRun.push({ x: b.x, y: b.y, sign: segSign });
      }
    }
    flushRun();

    return { posAreas, negAreas, linePath };
  }, [visibleCurvePoints, curveMinX, curveSpanX, vPadLeft, vPlotW, vZeroY, currentYMax, vPlotH]);

  // Dimensiones para Escalera Horizontal (Diseño 4)
  const hRowH = 15;
  const hPadTop = 28;
  const hPadBottom = 34;
  const hPadLeft = 72;
  const hPadRight = 158;
  const hWidth = 940;
  const hPlotW = hWidth - hPadLeft - hPadRight;
  const hPlotH = displayRowsDesc.length * hRowH;
  const hHeight = hPadTop + hPlotH + hPadBottom;
  const hZeroX = hPadLeft + hPlotW / 2;
  const hXForVal = (val: number) => hZeroX + (val / maxAbsNet) * (hPlotW / 2);

  const hYForPrice = (price: number): number | null => {
    if (displayRowsDesc.length === 0) return null;
    if (displayRowsDesc.length === 1) return hPadTop + hRowH / 2;
    const topS = displayRowsDesc[0].strike;
    const botS = displayRowsDesc[displayRowsDesc.length - 1].strike;
    if (price > topS) return hPadTop + 2;
    if (price < botS) return hPadTop + hPlotH - 2;
    for (let i = 0; i < displayRowsDesc.length - 1; i++) {
      const sHi = displayRowsDesc[i].strike;
      const sLo = displayRowsDesc[i + 1].strike;
      if (price <= sHi && price >= sLo) {
        const yHi = hPadTop + (i + 0.5) * hRowH;
        const yLo = hPadTop + (i + 1.5) * hRowH;
        const span = sHi - sLo;
        return span <= 1e-9 ? yHi : yHi + ((sHi - price) / span) * (yLo - yHi);
      }
    }
    return null;
  };

  // Separación anti-solapamiento de etiquetas en Escalera Horizontal
  const hLevels = useMemo(() => {
    if (activeDesign !== 'HORIZONTAL_LADDER') return [];
    const raw = [
      {
        id: 'SPOT',
        y: hYForPrice(summary.spotPrice),
        color: '#0F172A',
        dash: '5 3',
        label: `Spot ${summary.spotPrice.toFixed(2)}`,
      },
      summary.gammaFlip !== null
        ? {
            id: 'FLIP',
            y: hYForPrice(summary.gammaFlip),
            color: '#4338CA',
            dash: '3 3',
            label: `Flip ${summary.gammaFlip.toFixed(1)}`,
          }
        : null,
      summary.callWall !== null
        ? {
            id: 'CALL_WALL',
            y: hYForPrice(summary.callWall),
            color: '#059669',
            dash: '2 2',
            label: `Call Wall ${formatStrike(summary.callWall, summary.underlying)}`,
          }
        : null,
      summary.putWall !== null
        ? {
            id: 'PUT_WALL',
            y: hYForPrice(summary.putWall),
            color: '#DC2626',
            dash: '2 2',
            label: `Put Wall ${formatStrike(summary.putWall, summary.underlying)}`,
          }
        : null,
    ].filter((x): x is { id: string; y: number; color: string; dash: string; label: string } => x !== null && x.y !== null);

    const sorted = [...raw].sort((a, b) => a.y - b.y);
    let lastLabelY = -Infinity;
    return sorted.map((item) => {
      const labelY = Math.max(item.y, lastLabelY + 13);
      lastLabelY = labelY;
      return { ...item, labelY };
    });
  }, [activeDesign, summary, displayRowsDesc]);

  const activeOptionMeta = CHART_DESIGN_OPTIONS.find((o) => o.id === activeDesign);

  return (
    <div className="border border-[#E2E8F0] rounded-xl bg-white p-5 space-y-4">
      {/* Cabecera con selector de 4 diseños elegibles */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3 border-b border-[#F1F5F9] pb-3.5">
        <div className="space-y-0.5">
          <h3 className="text-sm font-bold text-[#0F172A]">
            3. Gráfico del Gamma del Mercado ({summary.underlying} · {summary.expiryFilter})
          </h3>
          <p className="text-[11px] text-[#64748B]">
            {activeOptionMeta?.hint}
          </p>
        </div>

        <div
          role="group"
          aria-label="Opciones de diseño del gráfico de Gamma"
          className="flex flex-wrap items-center gap-1 p-1 bg-[#F8FAFC] border border-[#E2E8F0] rounded-lg"
        >
          {CHART_DESIGN_OPTIONS.map((opt) => {
            const Icon = opt.icon;
            const active = activeDesign === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => {
                  setDesign(opt.id);
                  setHoverIdx(null);
                  setHoverCurveIdx(null);
                }}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-[11px] font-semibold transition-colors whitespace-nowrap shrink-0 ${
                  active
                    ? 'bg-white text-[#0F172A] shadow-xs border border-[#E2E8F0]'
                    : 'text-[#64748B] hover:text-[#0F172A]'
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                <span>{opt.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Cinta de lectura interactiva bajo el cursor */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-[#F8FAFC] border border-[#E2E8F0] text-[11px] font-mono tabular-nums">
        {activeDesign === 'CUMULATIVE_CURVE' && activeCurvePoint ? (
          <>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="text-[#475569]">
                Nivel Spot Simulado:{' '}
                <strong className="text-[#0F172A]">
                  ${activeCurvePoint.spot.toFixed(summary.underlying === 'SPX' ? 1 : 2)}
                </strong>
              </span>
              <span
                className={
                  activeCurvePoint.netGex >= 0
                    ? 'text-[#059669] font-bold'
                    : 'text-[#DC2626] font-bold'
                }
              >
                GEX Neto Esperado: {formatGexCurrency(activeCurvePoint.netGex)}
              </span>
              <span className="text-[#64748B]">
                Método:{' '}
                {summary.gammaFlipMethod === 'BS_REVALUATION'
                  ? 'Revaluación Black-Scholes en rejilla'
                  : 'Acumulado por strike'}
              </span>
            </div>
            <span className="text-[#4338CA] font-semibold">
              Gamma Flip:{' '}
              {summary.gammaFlip !== null
                ? `$${summary.gammaFlip.toFixed(1)}`
                : 'Fuera ±15%'}
            </span>
          </>
        ) : activeStrikeRow ? (
          <>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="text-[#475569]">
                Strike:{' '}
                <strong className="text-[#0F172A]">
                  {formatStrike(activeStrikeRow.strike, summary.underlying)}
                </strong>{' '}
                <span className="text-[#64748B]">
                  ({activeStrikeRow.distanceFromSpotPct >= 0 ? '+' : ''}
                  {activeStrikeRow.distanceFromSpotPct.toFixed(2)}%)
                </span>
              </span>
              <span className="text-[#059669]">
                Call: {formatGexCurrency(activeStrikeRow.callGexSigned)}
              </span>
              <span className="text-[#DC2626]">
                Put: {formatGexCurrency(activeStrikeRow.putGexSigned)}
              </span>
              <span
                className={
                  activeStrikeRow.netGex >= 0
                    ? 'text-[#059669] font-bold'
                    : 'text-[#DC2626] font-bold'
                }
              >
                Neto: {formatGexCurrency(activeStrikeRow.netGex)}
              </span>
            </div>
            <span className="text-[#475569]">
              OI C/P: {activeStrikeRow.callOi.toLocaleString('es-ES')} /{' '}
              {activeStrikeRow.putOi.toLocaleString('es-ES')}
            </span>
          </>
        ) : null}
      </div>

      {/* Área SVG del diseño elegido */}
      <div className="w-full overflow-x-auto">
        {activeDesign === 'HORIZONTAL_LADDER' ? (
          <svg
            viewBox={`0 0 ${hWidth} ${hHeight}`}
            className="w-full min-w-[660px] select-none"
            style={{ maxHeight: '560px' }}
            role="img"
            aria-label={`Escalera horizontal de exposición a Gamma para ${summary.underlying}`}
            onMouseLeave={() => setHoverIdx(null)}
            onMouseMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              if (rect.height <= 0) return;
              const svgY = ((e.clientY - rect.top) / rect.height) * hHeight;
              const descIdx = Math.floor((svgY - hPadTop) / hRowH);
              if (descIdx >= 0 && descIdx < displayRowsDesc.length) {
                setHoverIdx(displayRowsDesc.length - 1 - descIdx);
              } else {
                setHoverIdx(null);
              }
            }}
          >
            <text
              x={hPadLeft - 6}
              y={16}
              textAnchor="end"
              fontSize="10"
              fontWeight="600"
              fill="#64748B"
            >
              Strike
            </text>
            <text
              x={hZeroX}
              y={16}
              textAnchor="middle"
              fontSize="10"
              fontWeight="600"
              fill="#475569"
            >
              Escalera Horizontal · GEX Neto ($ por 1% Spot)
            </text>

            {[-1, -0.5, 0, 0.5, 1].map((f, idx) => {
              const x = hXForVal(f * maxAbsNet);
              return (
                <g key={idx}>
                  <line
                    x1={x}
                    y1={hPadTop}
                    x2={x}
                    y2={hPadTop + hPlotH}
                    stroke={f === 0 ? '#94A3B8' : '#F1F5F9'}
                    strokeWidth={f === 0 ? '1.3' : '1'}
                  />
                  <text
                    x={x}
                    y={hHeight - 10}
                    textAnchor="middle"
                    fontSize="9.5"
                    fontFamily="JetBrains Mono, monospace"
                    fill="#64748B"
                  >
                    {f === 0 ? '$0' : formatGexCurrency(f * maxAbsNet)}
                  </text>
                </g>
              );
            })}

            {displayRowsDesc.map((row, descIdx) => {
              const yCenter = hPadTop + (descIdx + 0.5) * hRowH;
              const barH = Math.max(6, hRowH * 0.64);
              const ascIdx = displayRowsDesc.length - 1 - descIdx;
              const isHovered = hoverIdx === ascIdx;
              const showStrike =
                displayRowsDesc.length <= 28 ||
                descIdx % 2 === 0 ||
                row.isCallWall ||
                row.isPutWall ||
                row.isClosestToSpot ||
                row.isClosestToFlip;
              const xEnd = hXForVal(row.netGex);
              const xStart = Math.min(hZeroX, xEnd);
              const barW = Math.max(1.5, Math.abs(xEnd - hZeroX));

              return (
                <g key={row.strike}>
                  {isHovered && (
                    <rect
                      x={hPadLeft}
                      y={hPadTop + descIdx * hRowH}
                      width={hPlotW}
                      height={hRowH}
                      fill="#F1F5F9"
                    />
                  )}
                  {showStrike && (
                    <text
                      x={hPadLeft - 8}
                      y={yCenter + 3.5}
                      textAnchor="end"
                      fontSize="9.5"
                      fontFamily="JetBrains Mono, monospace"
                      fontWeight={
                        row.isClosestToSpot || row.isCallWall || row.isPutWall
                          ? '700'
                          : '400'
                      }
                      fill={
                        row.isCallWall
                          ? '#059669'
                          : row.isPutWall
                            ? '#DC2626'
                            : row.isClosestToSpot
                              ? '#0F172A'
                              : '#64748B'
                      }
                    >
                      {formatStrike(row.strike, summary.underlying)}
                    </text>
                  )}
                  <rect
                    x={xStart}
                    y={yCenter - barH / 2}
                    width={barW}
                    height={barH}
                    rx="1.5"
                    fill={
                      row.netGex >= 0
                        ? 'rgba(5, 150, 105, 0.84)'
                        : 'rgba(220, 38, 38, 0.84)'
                    }
                  />
                </g>
              );
            })}

            {hLevels.map((lvl) => (
              <g key={lvl.id}>
                <line
                  x1={hPadLeft}
                  y1={lvl.y}
                  x2={hPadLeft + hPlotW}
                  y2={lvl.y}
                  stroke={lvl.color}
                  strokeWidth={lvl.id === 'SPOT' ? '1.8' : '1.3'}
                  strokeDasharray={lvl.dash}
                />
                {Math.abs(lvl.labelY - lvl.y) > 2 && (
                  <line
                    x1={hPadLeft + hPlotW}
                    y1={lvl.y}
                    x2={hPadLeft + hPlotW + 6}
                    y2={lvl.labelY}
                    stroke={lvl.color}
                    strokeWidth="0.9"
                  />
                )}
                <text
                  x={hPadLeft + hPlotW + 8}
                  y={lvl.labelY + 3.5}
                  fontSize="10"
                  fontWeight="700"
                  fontFamily="JetBrains Mono, monospace"
                  fill={lvl.color}
                >
                  {lvl.label}
                </text>
              </g>
            ))}
          </svg>
        ) : (
          <svg
            viewBox={`0 0 ${vWidth} ${vHeight}`}
            className="w-full min-w-[660px] select-none"
            role="img"
            aria-label={`Gráfico de Gamma Exposure (${activeOptionMeta?.label}) para ${summary.underlying}`}
            onMouseLeave={() => {
              setHoverIdx(null);
              setHoverCurveIdx(null);
            }}
            onMouseMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              if (rect.width <= 0) return;
              const svgX = ((e.clientX - rect.left) / rect.width) * vWidth;
              if (svgX < vPadLeft || svgX > vPadLeft + vPlotW) {
                setHoverIdx(null);
                setHoverCurveIdx(null);
                return;
              }
              if (activeDesign === 'CUMULATIVE_CURVE' && visibleCurvePoints.length > 0) {
                const ratio = (svgX - vPadLeft) / vPlotW;
                const targetPrice = curveMinX + ratio * curveSpanX;
                let best = 0;
                for (let i = 1; i < visibleCurvePoints.length; i++) {
                  if (
                    Math.abs(visibleCurvePoints[i].spot - targetPrice) <
                    Math.abs(visibleCurvePoints[best].spot - targetPrice)
                  ) {
                    best = i;
                  }
                }
                setHoverCurveIdx(best);
              } else {
                const slotW = vPlotW / displayRowsAsc.length;
                const idx = Math.min(
                  displayRowsAsc.length - 1,
                  Math.max(0, Math.floor((svgX - vPadLeft) / slotW))
                );
                setHoverIdx(idx);
              }
            }}
          >
            {/* Rejilla horizontal GEX */}
            {yTicks.map((t, i) => (
              <g key={i}>
                <line
                  x1={vPadLeft}
                  y1={t.y}
                  x2={vPadLeft + vPlotW}
                  y2={t.y}
                  stroke={t.val === 0 ? '#64748B' : '#F1F5F9'}
                  strokeWidth={t.val === 0 ? '1.4' : '1'}
                />
                <text
                  x={vPadLeft - 8}
                  y={t.y + 3.5}
                  textAnchor="end"
                  fontSize="9.5"
                  fontFamily="JetBrains Mono, monospace"
                  fill={t.val === 0 ? '#0F172A' : '#64748B'}
                  fontWeight={t.val === 0 ? '700' : '400'}
                >
                  {t.val === 0 ? '$0' : formatGexCurrency(t.val)}
                </text>
              </g>
            ))}

            {/* Contenido específico del diseño */}
            {activeDesign === 'VERTICAL_BARS' &&
              (() => {
                const slotW = vPlotW / displayRowsAsc.length;
                const barW = Math.max(3, Math.min(26, slotW * 0.7));
                return displayRowsAsc.map((row, idx) => {
                  const cx = xForBarIdx(idx);
                  const yVal = yForGex(row.netGex);
                  const topY = Math.min(vZeroY, yVal);
                  const h = Math.max(1.5, Math.abs(vZeroY - yVal));
                  const isHov = hoverIdx === idx;
                  const fillColor =
                    row.netGex >= 0
                      ? isHov
                        ? '#047857'
                        : 'rgba(5, 150, 105, 0.84)'
                      : isHov
                        ? '#B91C1C'
                        : 'rgba(220, 38, 38, 0.84)';
                  return (
                    <g key={row.strike}>
                      {isHov && (
                        <rect
                          x={cx - slotW / 2}
                          y={vPadTop}
                          width={slotW}
                          height={vPlotH}
                          fill="#F1F5F9"
                        />
                      )}
                      <rect
                        x={cx - barW / 2}
                        y={topY}
                        width={barW}
                        height={h}
                        rx="1.5"
                        fill={fillColor}
                      />
                    </g>
                  );
                });
              })()}

            {activeDesign === 'MIRROR_PROFILE' &&
              (() => {
                const slotW = vPlotW / displayRowsAsc.length;
                const barW = Math.max(3, Math.min(22, slotW * 0.68));
                const netPts = displayRowsAsc
                  .map((r, idx) => `${xForBarIdx(idx).toFixed(1)},${yForGex(r.netGex).toFixed(1)}`)
                  .join(' ');
                return (
                  <>
                    {displayRowsAsc.map((row, idx) => {
                      const cx = xForBarIdx(idx);
                      const isHov = hoverIdx === idx;
                      const yCall = yForGex(row.callGexSigned);
                      const hCall = Math.max(0, Math.abs(vZeroY - yCall));
                      const yPut = yForGex(row.putGexSigned);
                      const hPut = Math.max(0, Math.abs(vZeroY - yPut));
                      return (
                        <g key={row.strike}>
                          {isHov && (
                            <rect
                              x={cx - slotW / 2}
                              y={vPadTop}
                              width={slotW}
                              height={vPlotH}
                              fill="#F1F5F9"
                            />
                          )}
                          {row.callGexSigned !== 0 && (
                            <rect
                              x={cx - barW / 2}
                              y={Math.min(vZeroY, yCall)}
                              width={barW}
                              height={Math.max(1.2, hCall)}
                              rx="1.5"
                              fill="rgba(5, 150, 105, 0.72)"
                            />
                          )}
                          {row.putGexSigned !== 0 && (
                            <rect
                              x={cx - barW / 2}
                              y={Math.min(vZeroY, yPut)}
                              width={barW}
                              height={Math.max(1.2, hPut)}
                              rx="1.5"
                              fill="rgba(220, 38, 38, 0.72)"
                            />
                          )}
                        </g>
                      );
                    })}
                    {displayRowsAsc.length >= 2 && (
                      <polyline
                        fill="none"
                        stroke="#0F172A"
                        strokeWidth="1.9"
                        points={netPts}
                      />
                    )}
                    {displayRowsAsc.map((row, idx) => (
                      <circle
                        key={`nd-${row.strike}`}
                        cx={xForBarIdx(idx)}
                        cy={yForGex(row.netGex)}
                        r={hoverIdx === idx ? 4 : 2.3}
                        fill="#0F172A"
                        stroke="#FFFFFF"
                        strokeWidth="1"
                      />
                    ))}
                  </>
                );
              })()}

            {activeDesign === 'CUMULATIVE_CURVE' && (
              <>
                {curveSegments.posAreas.map((poly, idx) => (
                  <polygon
                    key={`pos-${idx}`}
                    points={poly}
                    fill="rgba(5, 150, 105, 0.22)"
                  />
                ))}
                {curveSegments.negAreas.map((poly, idx) => (
                  <polygon
                    key={`neg-${idx}`}
                    points={poly}
                    fill="rgba(220, 38, 38, 0.20)"
                  />
                ))}
                {curveSegments.linePath && (
                  <path
                    d={curveSegments.linePath}
                    fill="none"
                    stroke="#1E293B"
                    strokeWidth="2.2"
                  />
                )}
                {summary.gammaFlip !== null &&
                  summary.gammaFlip >= curveMinX &&
                  summary.gammaFlip <= curveMaxX && (
                    <circle
                      cx={xForPrice(summary.gammaFlip)}
                      cy={vZeroY}
                      r="5.5"
                      fill="#4338CA"
                      stroke="#FFFFFF"
                      strokeWidth="2"
                    />
                  )}
                {activeCurvePoint && hoverCurveIdx !== null && (
                  <g>
                    <line
                      x1={xForPrice(activeCurvePoint.spot)}
                      y1={vPadTop}
                      x2={xForPrice(activeCurvePoint.spot)}
                      y2={vPadTop + vPlotH}
                      stroke="#94A3B8"
                      strokeDasharray="3 3"
                    />
                    <circle
                      cx={xForPrice(activeCurvePoint.spot)}
                      cy={yForGex(activeCurvePoint.netGex)}
                      r="4.5"
                      fill={activeCurvePoint.netGex >= 0 ? '#059669' : '#DC2626'}
                      stroke="#FFFFFF"
                      strokeWidth="1.5"
                    />
                  </g>
                )}
              </>
            )}

            {/* Marcadores verticales de referencia sin solapamientos */}
            {verticalMarkers.map((m) => {
              const badgeY = 10 + m.lane * 17;
              const badgeW = Math.max(72, m.label.length * 6.3 + 12);
              const clampedBoxX = Math.max(
                vPadLeft,
                Math.min(vPadLeft + vPlotW - badgeW, m.x - badgeW / 2)
              );
              return (
                <g key={m.id}>
                  <line
                    x1={m.x}
                    y1={badgeY + 14}
                    x2={m.x}
                    y2={vPadTop + vPlotH}
                    stroke={m.color}
                    strokeWidth={m.id === 'SPOT' ? '1.8' : '1.3'}
                    strokeDasharray={m.dash}
                  />
                  <rect
                    x={clampedBoxX}
                    y={badgeY}
                    width={badgeW}
                    height={15}
                    rx="4"
                    fill="#FFFFFF"
                    stroke={m.color}
                    strokeWidth="1"
                  />
                  <text
                    x={clampedBoxX + badgeW / 2}
                    y={badgeY + 10.5}
                    textAnchor="middle"
                    fontSize="9.5"
                    fontWeight="700"
                    fontFamily="JetBrains Mono, monospace"
                    fill={m.color}
                  >
                    {m.label}
                  </text>
                </g>
              );
            })}

            {/* Ticks de Strikes en eje X */}
            {activeDesign === 'CUMULATIVE_CURVE'
              ? [0, 0.2, 0.4, 0.6, 0.8, 1].map((frac, idx) => {
                  const sVal = curveMinX + frac * curveSpanX;
                  const x = vPadLeft + frac * vPlotW;
                  return (
                    <g key={idx}>
                      <line
                        x1={x}
                        y1={vPadTop + vPlotH}
                        x2={x}
                        y2={vPadTop + vPlotH + 4}
                        stroke="#94A3B8"
                      />
                      <text
                        x={x}
                        y={vPadTop + vPlotH + 17}
                        textAnchor="middle"
                        fontSize="9.5"
                        fontFamily="JetBrains Mono, monospace"
                        fill="#64748B"
                      >
                        {formatStrike(sVal, summary.underlying)}
                      </text>
                    </g>
                  );
                })
              : (() => {
                  const maxLabels = 10;
                  const step = Math.max(
                    1,
                    Math.ceil(displayRowsAsc.length / maxLabels)
                  );
                  return displayRowsAsc.map((row, idx) => {
                    const isKey =
                      idx % step === 0 ||
                      row.isClosestToSpot ||
                      row.isCallWall ||
                      row.isPutWall;
                    if (!isKey && displayRowsAsc.length > 12) return null;
                    const x = xForBarIdx(idx);
                    return (
                      <g key={`xt-${row.strike}`}>
                        <line
                          x1={x}
                          y1={vPadTop + vPlotH}
                          x2={x}
                          y2={vPadTop + vPlotH + 4}
                          stroke="#94A3B8"
                        />
                        <text
                          x={x}
                          y={vPadTop + vPlotH + 17}
                          textAnchor="middle"
                          fontSize="9.5"
                          fontFamily="JetBrains Mono, monospace"
                          fontWeight={
                            row.isClosestToSpot || row.isCallWall || row.isPutWall
                              ? '700'
                              : '400'
                          }
                          fill={
                            row.isCallWall
                              ? '#059669'
                              : row.isPutWall
                                ? '#DC2626'
                                : row.isClosestToSpot
                                  ? '#0F172A'
                                  : '#64748B'
                          }
                        >
                          {formatStrike(row.strike, summary.underlying)}
                        </text>
                      </g>
                    );
                  });
                })()}

            <text
              x={vPadLeft + vPlotW / 2}
              y={vHeight - 6}
              textAnchor="middle"
              fontSize="10"
              fontWeight="600"
              fill="#64748B"
            >
              {activeDesign === 'CUMULATIVE_CURVE'
                ? `Nivel de Precio Subyacente (${summary.underlying})`
                : `Strike (${summary.underlying})`}
            </text>
          </svg>
        )}
      </div>

      {/* Leyenda clara bajo el gráfico */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 pt-2 text-[11px] text-[#475569] border-t border-[#F1F5F9]">
        <span className="inline-flex items-center gap-1.5">
          <span className="w-3 h-0.5 bg-[#0F172A] inline-block" />
          Spot actual
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-3 h-0.5 bg-[#4338CA] inline-block" />
          Gamma Flip
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-xs bg-[#059669]/80 inline-block" />
          Call Wall / Gamma Positivo
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2.5 h-2.5 rounded-xs bg-[#DC2626]/80 inline-block" />
          Put Wall / Gamma Negativo
        </span>
        {activeDesign === 'MIRROR_PROFILE' && (
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-[#0F172A] border-t border-b border-[#0F172A] inline-block" />
            Línea GEX Neto por strike
          </span>
        )}
      </div>
    </div>
  );
}
