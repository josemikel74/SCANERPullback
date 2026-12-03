# Monitor Pullback SMA — IBEX 35, DAX 40 y S&P 500

Aplicación financiera profesional en español para monitorizar acciones en tiempo real y detectar **pullbacks hacia las medias móviles simples SMA 50 y SMA 200** en los índices **IBEX 35**, **DAX 40**, **S&P 500**, el universo combinado **Europa (75)** y **Watchlists personalizadas**.

El repositorio es **100% dual-compatible**:
1. **Frontend Estático Profesional (Vite + React 19 + TypeScript + Tailwind CSS v4)** preparado para **GitHub Pages**, **Vercel** o **Netlify** (`base: './'`).
2. **Aplicación Python / Streamlit (`app.py`)** lista para **Streamlit Community Cloud** con descarga vectorizada mediante `yfinance` (`yf.download(..., threads=True)`), gráfico interactivo **Plotly** y respaldo automático contra `query1` / `query2`.

---

## Características Principales

- **Fuente Única de Verdad (`data/tickers.json`)**: Los **580 valores oficiales** (35 del IBEX 35 con `.MC`, 40 del DAX 40 con `.DE` y 505 del S&P 500) son compartidos exactamente entre TypeScript y Python, incluyendo soporte para **Europa (75)**.
- **Ventana WATCHLIST Interactiva en Pantalla Principal**: Sección permanente de seguimiento con persistencia en `localStorage`, sincronización en vivo con el caché multi-mercado (Precio, Var. %, Dist. SMA 50/200, MACD, RSI 14 y estado de pullback), **visor de gráfico OHLC en tiempo real con SMA 50/200, MACD (12, 26, 9), RSI (14) y ATR (14)** por cada acción de la lista (con carga individual bajo demanda), alta/baja instantánea con `★`, escaneo directo e importación/exportación JSON/TXT (incluyendo prefijos `BME:`/`XETR:`).
- **Gráfico Interactivo OHLC + SMA 50 / SMA 200 + MACD**: Visualizador SVG responsivo sin dependencias externas en React (y Plotly en Streamlit) con banda sombreada `±umbral%`, volumen inferior, panel **MACD (12, 26, 9)** y tooltip *crosshair* con **RSI (14)** y **MACD**.
- **Filtros Técnicos Avanzados (en memoria, sin peticiones extra)**:
  - **Golden Cross**: Filtra valores con `SMA 50 > SMA 200`.
  - **Cruce MACD (al alza)**: Filtra valores cuya línea `MACD (12, 26)` cruza al alza sobre su `Señal EMA (9)` (`MACD anterior ≤ Señal anterior` y `MACD actual > Señal actual`).
  - **MACD (12, 26, 9)** en tabla, detalle, gráfico y CSV (`MACD`, `Señal`, `Histograma` y estado de cruce).
  - **RSI (14)** suavizado de Wilder: Filtro rápido `< 55` o zona pullback `35–55`.
  - **ATR (14)** de Wilder y **Distancia Normalizada en ATR** `(Cierre - SMA) / ATR(14)`.
  - **Volumen Relativo mínimo** sobre media de 20 velas (`≥ 1,2x`, `≥ 1,5x`, `≥ 2,0x`).
- **Backtest Histórico Rápido**: Evalúa sobre la serie histórica descargada (`2y` diaria o `5y` semanal) los rebotes previos en SMA 50 y SMA 200, calculando tasa de acierto y retorno medio a `+5` y `+10` velas.
- **Séxtuple Estrategia en Tiempo Real (<10 ms)**:
  - **Modo A — Zona de Proximidad (`±%`)**: Tendencia alcista/neutra en SMA, precio previo por encima hace 5–15 velas y distancia porcentual dentro de `[-umbral%, +umbral%]`.
  - **Modo B — Toque y Rebote Estricto**: Mínimo de la vela actual o anterior `≤ SMA × 1.002` con cierre actual estrictamente superior a la media (`Close > SMA`).
  - **Modo C — Pullback + Cruce MACD (al alza)**: Combina señal de pullback en SMA 50/200 (Modo A o Modo B) con cruce alcista confirmado del MACD `(12, 26, 9)` en la vela actual.
  - **Modo D — Agente Estadístico y Probabilidades de Rebote al Alza (%)**: Monitoriza en tiempo real las **580 acciones** de toda la plataforma (o el mercado activo) y calcula probabilidades matemáticas expresadas en **%** para `+3`, `+5` y `+10` velas con 4 modelos seleccionables:
    1. **Compuesto Bayesiano (%)** (`45%` Bayes empírico + `25%` Reversión Z-Score + `30%` Soporte logístico).
    2. **Bayes Empírico Histórico (%)** (posterior `Beta(2,2)` sobre rebotes históricos similares).
    3. **Reversión Z-Score `Φ(-Z)` (%)** (CDF normal acumulada de retorno a la media de 20 velas).
    4. **Cota Conservadora Wilson 95% (%)** (límite inferior del intervalo de confianza al 95%).
  - **Modo E — Probabilidad MACD (%) (Punto 1 + Punto 2)**: Agente cuantitativo con acceso en tiempo real a las **580 acciones** de la plataforma:
    1. **Punto 1**: Enfoque probabilístico sobre cruces históricos `MACD (12, 26, 9)`.
    2. **Punto 2**: Distribución condicional de retornos tras **cruce alcista por debajo de cero (`MACD < 0`)** y **divergencia alcista** (media, mediana, cuantiles `Q25/Q75`, cota Wilson 95% y Profit Factor).
    3. **Punto 1 + 2**: Síntesis y cálculo de la **probabilidad empírica (%) de que el precio suba** en horizontes `+3`, `+5` y `+10` velas.
  - **Modo F — Agente de Opciones (Gamma Exposure · GEX SPX/SPY)**: Agente cuantitativo de derivados y microestructura de *dealers* conectado en vivo a fuentes públicas gratuitas (**Cboe Delayed Quotes API** con respaldo **Yahoo Finance / `yfinance`**):
    - Calcula `GEX_K = Γ_K × OI_K × 100 × S² × 0,01` sin inventar valores cuando faltan OI o griegas (auditoría explícita y marca de tiempo/latencia).
    - Identifica **Gamma Flip**, **Call Wall**, **Put Wall**, desglose **0DTE** vs semanales/mensuales, filtro temporal rápido (**0DTE, 1D, 2D, 3D, 4D, 5D, 1W, Mensuales**), **4 diseños elegibles del gráfico GEX** (Columnas Verticales, Curva & Gamma Flip, Calls vs Puts y Escalera Horizontal), separación **Hecho / Supuesto / Interpretación** y script Python autocontenido reproducible.
- **Control Anti-Errores, Caché TTL 5 min y Exportación**:
  - Cancelación instantánea con `AbortController`, descarga por lotes controlados (`6` tickers cada `300 ms` en navegador / `yf.download` vectorizado en Streamlit), micro-barras centradas en `0.00%`, enlaces directos a Yahoo Finance, **Exportar CSV** (Excel regional español UTF-8 BOM + `;`) y **Copiar Tickers** para TradingView.
- **Pipeline GitHub Actions (`.github/workflows/ci.yml`)**: Valida `tsc --noEmit`, `npm run build`, `py_compile`, paridad matemática y conteo de `data/tickers.json` en cada *push* o *pull request*.

---

## Estructura del Repositorio

```text
├── .github/workflows/
│   └── ci.yml                  # CI/CD: TypeScript, Vite, Python py_compile y SSOT
├── .streamlit/
│   └── config.toml             # Tema corporativo Modo Claro para Streamlit
├── data/
│   └── tickers.json            # Fuente Única de Verdad (35 IBEX + 40 DAX + 505 S&P 500)
├── app.py                      # Aplicación principal compatible con Streamlit Cloud
├── requirements.txt            # Dependencias Python (streamlit, pandas, requests, yfinance, plotly)
├── streamlit_core/
│   ├── __init__.py
│   ├── tickers_data.py           # Cargador SSOT desde data/tickers.json + Europa/Watchlist
│   ├── yahoo_service.py          # yf.download vectorizado + fallback query1/query2 y velas 4h
│   ├── indicators.py             # SMA 50/200, MACD(12,26,9), RSI(14), ATR(14), Modo D y Modo E
│   ├── options_gex.py            # Motor Black-Scholes Gamma, GEX, Gamma Flip, Call/Put Wall (Modo F)
│   └── options_service.py        # Conector público gratuito Cboe Delayed Quotes + respaldo yfinance
├── src/
│   ├── components/
│   │   ├── CandlestickChart.tsx     # Gráfico OHLC SVG interactivo + SMA 50/200 + panel MACD(12,26,9)
│   │   ├── MacdProbabilityPanel.tsx # Panel ejecutivo Modo E: distribución condicional y prob. MACD (%)
│   │   ├── MethodologyView.tsx
│   │   ├── OmittedTickersPanel.tsx
│   │   ├── OptionsAgentPanel.tsx    # Panel ejecutivo Modo F: Agente de Opciones GEX (4 bloques + script)
│   │   ├── OptionsGexChart.tsx      # 4 diseños elegibles de gráfico GEX (Columnas, Curva Flip, Bilateral y Escalera)
│   │   ├── ResultsTable.tsx         # Tabla ordenable, Watchlist, MACD, RSI, Prob. Rebote/MACD (%) y micro-barras
│   │   ├── ScannerControls.tsx      # Selectores de mercado, filtros técnicos y modos A–F
│   │   ├── StatisticalAgentPanel.tsx # Panel ejecutivo Modo D: monitorización global (580) y modelos en %
│   │   ├── StockDetailDrawer.tsx    # Auditoría matemática, MACD, gráfico OHLC, Backtest, Modo D y Modo E
│   │   ├── TopBar.tsx
│   │   ├── UniverseView.tsx
│   │   └── WatchlistPanel.tsx       # Ventana WATCHLIST permanente en pantalla principal
│   ├── data/tickersData.ts       # Cargador SSOT desde data/tickers.json
│   ├── services/
│   │   ├── marketCache.ts        # Caché Map `${mercado}_${temporalidad}` (TTL 5 min) + agregador global
│   │   ├── optionsService.ts     # Conector público Cboe Delayed Quotes + respaldo Yahoo v7
│   │   ├── watchlistService.ts   # Persistencia Watchlist en localStorage + JSON/TXT
│   │   └── yahooService.ts       # Conector Yahoo Finance con proxies CORS en cascada
│   ├── types/market.ts
│   ├── utils/
│   │   ├── indicators.ts         # Motor matemático TS (SMA, MACD, RSI 14, ATR 14, Modo D y Modo E)
│   │   └── optionsGex.ts         # Motor Black-Scholes Gamma, GEX, Gamma Flip, Call/Put Wall (Modo F)
│   └── App.tsx
├── package.json
├── tsconfig.json
└── vite.config.ts              # base: './' para subrutas GitHub Pages
```

---

## Instalación y Uso Local

### Opción 1: Frontend React + Vite + TypeScript

```bash
npm install
npm run dev
```

Compilación y verificación de tipos:

```bash
npm run lint
npm run build
```

### Opción 2: Aplicación Python + Streamlit

```bash
pip install -r requirements.txt
streamlit run app.py
```

---

## Despliegue para GitHub

- **GitHub Pages / Vercel / Netlify (Estático)**: Configurado con `base: './'` en `vite.config.ts`. Ejecuta `npm run build` y publica la carpeta `dist/`. No requiere claves API ni variables de entorno privadas.
- **Streamlit Community Cloud**: Selecciona el repositorio y apunta el archivo principal a `app.py` (las dependencias de `requirements.txt` se instalan automáticamente).
