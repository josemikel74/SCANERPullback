import { useMemo, useState } from 'react';
import type { OptionsGexSummary, OptionsStrikeGexRow } from '../types/market';
import { formatGexCurrency } from '../utils/optionsGex';

interface OptionsGexChartProps {
  strikes: OptionsStrikeGexRow[];
  summary: OptionsGexSummary;
}

type ChartViewMode = 'NET' | 'SPLIT';

function formatStrike(strike: number, underlying: 'SPX' | 'SPY'): string {
  if (underlying === 'SPX') {
    return Number.isInteger(strike) ? strike.toFixed(0) : strike.toFixed(1);
  }
  return Number.isInteger(strike) ? strike.toFixed(0) : strike.toFixed(2);
}

export function OptionsGexChart({ strikes, summary }: OptionsGexChartProps) {
  const [viewMode, setViewMode] = useState<ChartViewMode>('NET');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  // Orden descendente (strikes altos arriba, bajos abajo) y muestreo si supera 48 filas para legibilidad
  const displayRows = useMemo(() => {
    const ordered = [...strikes].sort((a, b) => b.strike - a.strike);
    if (ordered.length <= 48) return ordered;

    const step = Math.ceil(ordered.length / 44);
    return ordered.filter(
      (r, i) =>
        i % step === 0 ||
        r.isCallWall ||
        r.isPutWall ||
        r.isClosestToSpot ||
        r.isClosestToFlip
    );
  }, [strikes]);

  const maxMagnitude = useMemo(() => {
    let m = 0;
    for (const r of displayRows) {
      if (viewMode === 'NET') {
        m = Math.max(m, Math.abs(r.netGex));
      } else {
        m = Math.max(m, Math.abs(r.callGexSigned), Math.abs(r.putGexSigned));
      }
    }
    return m > 0 ? m * 1.12 : 1;
  }, [displayRows, viewMode]);

  if (displayRows.length === 0) {
    return (
      <div className="border border-[#E2E8F0] rounded-xl bg-white p-6 text-center text-xs text-[#64748B]">
        No hay strikes con Open Interest y Gamma/IV válidos dentro del rango seleccionado para dibujar el perfil GEX.
      </div>
    );
  }

  const rowHeight = 14;
  const padTop = 28;
  const padBottom = 34;
  const padLeft = 72;
  const padRight = 140;
  const width = 920;
  const plotWidth = width - padLeft - padRight;
  const plotHeight = displayRows.length * rowHeight;
  const height = padTop + plotHeight + padBottom;
  const zeroX = padLeft + plotWidth / 2;

  const xForValue = (val: number) =>
    zeroX + (val / maxMagnitude) * (plotWidth / 2);

  // Interpolación lineal vertical en escala de strikes mostrados (orden descendente)
  const yForPriceLevel = (price: number): number | null => {
    if (displayRows.length === 0) return null;
    if (displayRows.length === 1) return padTop + rowHeight / 2;

    const topStrike = displayRows[0].strike;
    const bottomStrike = displayRows[displayRows.length - 1].strike;
    if (price > topStrike) return padTop + 2;
    if (price < bottomStrike) return padTop + plotHeight - 2;

    for (let i = 0; i < displayRows.length - 1; i++) {
      const sHigh = displayRows[i].strike;
      const sLow = displayRows[i + 1].strike;
      if (price <= sHigh && price >= sLow) {
        const yHigh = padTop + (i + 0.5) * rowHeight;
        const yLow = padTop + (i + 1.5) * rowHeight;
        const span = sHigh - sLow;
        if (span <= 1e-9) return yHigh;
        const frac = (sHigh - price) / span;
        return yHigh + frac * (yLow - yHigh);
      }
    }
    return null;
  };

  const spotY = yForPriceLevel(summary.spotPrice);
  const flipY =
    summary.gammaFlip !== null ? yForPriceLevel(summary.gammaFlip) : null;
  const callWallY =
    summary.callWall !== null ? yForPriceLevel(summary.callWall) : null;
  const putWallY =
    summary.putWall !== null ? yForPriceLevel(summary.putWall) : null;

  const activeIdx =
    hoverIdx !== null && hoverIdx >= 0 && hoverIdx < displayRows.length
      ? hoverIdx
      : displayRows.findIndex((r) => r.isClosestToSpot) >= 0
        ? displayRows.findIndex((r) => r.isClosestToSpot)
        : 0;
  const activeRow = displayRows[activeIdx];

  const xTicks = [-1, -0.5, 0, 0.5, 1].map((f) => ({
    val: f * maxMagnitude,
    x: xForValue(f * maxMagnitude),
  }));

  const referenceLevels = [
    spotY !== null
      ? {
          id: 'SPOT',
          y: spotY,
          color: '#0F172A',
          dash: '5 3',
          label: `Spot ${summary.spotPrice.toFixed(2)}`,
        }
      : null,
    flipY !== null && summary.gammaFlip !== null
      ? {
          id: 'FLIP',
          y: flipY,
          color: '#4338CA',
          dash: '3 3',
          label: `Flip ${summary.gammaFlip.toFixed(1)}`,
        }
      : null,
    callWallY !== null && summary.callWall !== null
      ? {
          id: 'CALL_WALL',
          y: callWallY,
          color: '#059669',
          dash: '2 2',
          label: `Call Wall ${formatStrike(summary.callWall, summary.underlying)}`,
        }
      : null,
    putWallY !== null && summary.putWall !== null
      ? {
          id: 'PUT_WALL',
          y: putWallY,
          color: '#DC2626',
          dash: '2 2',
          label: `Put Wall ${formatStrike(summary.putWall, summary.underlying)}`,
        }
      : null,
  ].filter((x): x is NonNullable<typeof x> => x !== null);

  return (
    <div className="border border-[#E2E8F0] rounded-xl bg-white p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
          <span className="font-semibold text-[#0F172A]">
            Perfil de Gamma por Strike ({summary.underlying})
          </span>
          {activeRow && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono tabular-nums text-[11px] text-[#475569]">
              <span>
                Strike{' '}
                <strong className="text-[#0F172A]">
                  {formatStrike(activeRow.strike, summary.underlying)}
                </strong>
              </span>
              <span className="text-[#059669]">
                Call {formatGexCurrency(activeRow.callGex, false)}
              </span>
              <span className="text-[#DC2626]">
                Put {formatGexCurrency(-activeRow.putGexAbs)}
              </span>
              <span
                className={
                  activeRow.netGex >= 0 ? 'text-[#059669] font-semibold' : 'text-[#DC2626] font-semibold'
                }
              >
                Neto {formatGexCurrency(activeRow.netGex)}
              </span>
              <span>
                OI C/P {activeRow.callOi.toLocaleString('es-ES')} /{' '}
                {activeRow.putOi.toLocaleString('es-ES')}
              </span>
            </div>
          )}
        </div>

        <div className="inline-flex items-center bg-[#F8FAFC] border border-[#E2E8F0] rounded-lg p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => setViewMode('NET')}
            className={`px-2.5 py-1 rounded-md font-semibold transition-colors whitespace-nowrap shrink-0 ${
              viewMode === 'NET'
                ? 'bg-white text-[#0F172A] shadow-xs border border-[#E2E8F0]'
                : 'text-[#64748B] hover:text-[#0F172A]'
            }`}
          >
            GEX Neto
          </button>
          <button
            type="button"
            onClick={() => setViewMode('SPLIT')}
            className={`px-2.5 py-1 rounded-md font-semibold transition-colors whitespace-nowrap shrink-0 ${
              viewMode === 'SPLIT'
                ? 'bg-white text-[#0F172A] shadow-xs border border-[#E2E8F0]'
                : 'text-[#64748B] hover:text-[#0F172A]'
            }`}
          >
            Calls vs Puts
          </button>
        </div>
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="w-full min-w-[640px] select-none"
          style={{ maxHeight: '540px' }}
          role="img"
          aria-label={`Gráfico horizontal de exposición a Gamma por strike para ${summary.underlying}`}
          onMouseLeave={() => setHoverIdx(null)}
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            if (rect.height <= 0) return;
            const svgY = ((e.clientY - rect.top) / rect.height) * height;
            const idx = Math.floor((svgY - padTop) / rowHeight);
            if (idx >= 0 && idx < displayRows.length) {
              setHoverIdx(idx);
            } else {
              setHoverIdx(null);
            }
          }}
        >
          {/* Título de eje superior */}
          <text
            x={padLeft - 6}
            y={16}
            textAnchor="end"
            fontSize="10"
            fontWeight="600"
            fill="#64748B"
          >
            Strike
          </text>
          <text
            x={zeroX}
            y={16}
            textAnchor="middle"
            fontSize="10"
            fontWeight="600"
            fill="#475569"
          >
            {viewMode === 'NET'
              ? 'GEX Neto ($ por 1% Spot)'
              : 'GEX Calls vs Puts ($ por 1% Spot)'}
          </text>

          {/* Rejilla vertical */}
          {xTicks.map((t, idx) => (
            <g key={idx}>
              <line
                x1={t.x}
                y1={padTop}
                x2={t.x}
                y2={padTop + plotHeight}
                stroke={t.val === 0 ? '#94A3B8' : '#F1F5F9'}
                strokeWidth={t.val === 0 ? '1.3' : '1'}
              />
              <text
                x={t.x}
                y={height - 10}
                textAnchor="middle"
                fontSize="9.5"
                fontFamily="JetBrains Mono, monospace"
                fill="#64748B"
              >
                {t.val === 0 ? '$0' : formatGexCurrency(t.val)}
              </text>
            </g>
          ))}

          {/* Filas y barras horizontales */}
          {displayRows.map((row, idx) => {
            const yCenter = padTop + (idx + 0.5) * rowHeight;
            const barH = Math.max(5, rowHeight * 0.62);
            const isHovered = hoverIdx === idx;
            const showStrikeTick =
              displayRows.length <= 28 ||
              idx % 2 === 0 ||
              row.isCallWall ||
              row.isPutWall ||
              row.isClosestToSpot ||
              row.isClosestToFlip;

            return (
              <g key={row.strike}>
                {isHovered && (
                  <rect
                    x={padLeft}
                    y={padTop + idx * rowHeight}
                    width={plotWidth}
                    height={rowHeight}
                    fill="#F1F5F9"
                  />
                )}

                {showStrikeTick && (
                  <text
                    x={padLeft - 8}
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

                {viewMode === 'NET' ? (
                  (() => {
                    const xEnd = xForValue(row.netGex);
                    const xStart = Math.min(zeroX, xEnd);
                    const barW = Math.max(1, Math.abs(xEnd - zeroX));
                    return (
                      <rect
                        x={xStart}
                        y={yCenter - barH / 2}
                        width={barW}
                        height={barH}
                        rx="1.5"
                        fill={
                          row.netGex >= 0
                            ? 'rgba(5, 150, 105, 0.82)'
                            : 'rgba(220, 38, 38, 0.82)'
                        }
                      />
                    );
                  })()
                ) : (
                  <>
                    {row.callGexSigned !== 0 &&
                      (() => {
                        const xEnd = xForValue(row.callGexSigned);
                        const xStart = Math.min(zeroX, xEnd);
                        const barW = Math.max(1, Math.abs(xEnd - zeroX));
                        return (
                          <rect
                            x={xStart}
                            y={yCenter - barH / 2}
                            width={barW}
                            height={barH}
                            rx="1.5"
                            fill="rgba(5, 150, 105, 0.72)"
                          />
                        );
                      })()}
                    {row.putGexSigned !== 0 &&
                      (() => {
                        const xEnd = xForValue(row.putGexSigned);
                        const xStart = Math.min(zeroX, xEnd);
                        const barW = Math.max(1, Math.abs(xEnd - zeroX));
                        return (
                          <rect
                            x={xStart}
                            y={yCenter - barH / 2}
                            width={barW}
                            height={barH}
                            rx="1.5"
                            fill="rgba(220, 38, 38, 0.72)"
                          />
                        );
                      })()}
                  </>
                )}
              </g>
            );
          })}

          {/* Líneas de referencia: Spot, Gamma Flip, Call Wall, Put Wall */}
          {referenceLevels.map((lvl, idx) => (
            <g key={lvl.id}>
              <line
                x1={padLeft}
                y1={lvl.y}
                x2={padLeft + plotWidth}
                y2={lvl.y}
                stroke={lvl.color}
                strokeWidth={lvl.id === 'SPOT' ? '1.8' : '1.4'}
                strokeDasharray={lvl.dash}
              />
              <text
                x={padLeft + plotWidth + 8}
                y={lvl.y + (idx % 2 === 0 ? 3 : 3.5)}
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
      </div>

      {/* Leyenda clara bajo el gráfico */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 pt-1 text-[11px] text-[#475569] border-t border-[#F1F5F9]">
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
      </div>
    </div>
  );
}
