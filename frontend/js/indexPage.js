/**
 * Sectoral Indices Tab (/index):
 * Live NSE benchmark & sectoral index cards, multi-timeframe interactive chart
 * (5m, 15m, 2h, 4h, 1D) with EMAs, RSI(14) & Volume Profile, and RS rotation table.
 */

import { renderStockCharts } from "./chart.js?v=20261208c";
import { escapeHtml, formatPct } from "./formatters.js";

function trendBadgeClass(trend) {
  if (trend === "Bullish") return "badge-pass";
  if (trend === "Bearish") return "badge-trap";
  return "badge-warn";
}

function fmtIndexPrice(val) {
  return Number(val || 0).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export async function renderIndexPage(root, { apiFetch, showToast, chartToggles, onSetChartDestroy }) {
  const data = await apiFetch("/api/indices/sectoral");
  const indices = data.indices || [];

  if (!indices.length) {
    root.innerHTML = `
      <div class="card" style="padding:28px;color:var(--status-trap);">
        No live NSE sectoral index data available right now. Try refreshing in a few seconds.
      </div>
    `;
    return;
  }

  let selectedSym = indices.find((x) => !x.is_benchmark)?.symbol || indices[0].symbol;
  let activeTf = "1d";
  const chartCache = {};
  const localToggles = {
    ema20: chartToggles.ema20,
    ema50: chartToggles.ema50,
    ema200: chartToggles.ema200,
    levels: false,
    volumeProfile: chartToggles.volumeProfile !== false,
  };

  function cardsHtml() {
    return indices
      .map((idx) => {
        const chg = Number(idx.change_pct || 0);
        const ret20 = Number(idx.return_20d_pct || 0);
        const rs20 = Number(idx.rs_vs_nifty_20d || 0);
        const chgCls = chg >= 0 ? "val-pos" : "val-neg";
        const rsCls = rs20 >= 0 ? "val-pos" : "val-neg";
        const activeCls = idx.symbol === selectedSym ? "active" : "";
        return `
          <button type="button" class="index-card ${activeCls}" data-idx-sym="${escapeHtml(idx.symbol)}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;width:100%;">
              <span style="font-weight:700;font-size:13px;color:var(--text-primary);">${escapeHtml(idx.name)}</span>
              <span class="badge ${trendBadgeClass(idx.trend)}" style="font-size:10px;padding:2px 6px;">${escapeHtml(idx.trend)}</span>
            </div>
            <div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px;width:100%;margin-top:6px;">
              <span class="num" style="font-size:16px;font-weight:700;color:var(--text-primary);">${fmtIndexPrice(idx.close)}</span>
              <span class="num ${chgCls}" style="font-size:12px;font-weight:700;">${formatPct(chg)}</span>
            </div>
            <div class="num" style="display:flex;justify-content:space-between;gap:6px;width:100%;margin-top:6px;font-size:11px;color:var(--text-secondary);">
              <span>20D: <strong class="${ret20 >= 0 ? "val-pos" : "val-neg"}">${formatPct(ret20)}</strong></span>
              <span>${idx.is_benchmark ? "Benchmark" : `RS: <strong class="${rsCls}">${rs20 >= 0 ? "+" : ""}${rs20.toFixed(1)}%</strong>`}</span>
              <span>RSI: <strong>${Number(idx.rsi_14 || 0).toFixed(0)}</strong></span>
            </div>
          </button>
        `;
      })
      .join("");
  }

  function tableRowsHtml() {
    return indices
      .map((idx) => {
        const chg = Number(idx.change_pct || 0);
        const ret20 = Number(idx.return_20d_pct || 0);
        const rs20 = Number(idx.rs_vs_nifty_20d || 0);
        const vs20 = idx.close >= idx.ema20;
        const vs50 = idx.close >= idx.ema50;
        const activeStyle = idx.symbol === selectedSym ? "background:var(--accent-blue-bg);" : "";
        return `
          <tr class="idx-table-row" data-idx-sym="${escapeHtml(idx.symbol)}" style="cursor:pointer;${activeStyle}">
            <td>
              <strong>${escapeHtml(idx.name)}</strong>
              <span class="text-muted num" style="font-size:11px;margin-left:6px;">${escapeHtml(idx.symbol)}</span>
            </td>
            <td class="num" style="font-weight:700;">${fmtIndexPrice(idx.close)}</td>
            <td class="num ${chg >= 0 ? "val-pos" : "val-neg"}">${formatPct(chg)}</td>
            <td class="num ${ret20 >= 0 ? "val-pos" : "val-neg"}">${formatPct(ret20)}</td>
            <td class="num ${rs20 >= 0 ? "val-pos" : "val-neg"}">${idx.is_benchmark ? "&mdash;" : `${rs20 >= 0 ? "+" : ""}${rs20.toFixed(2)}%`}</td>
            <td class="num">${Number(idx.rsi_14 || 0).toFixed(1)}</td>
            <td><span class="badge ${vs20 ? "badge-pass" : "badge-trap"}">${vs20 ? "Above" : "Below"}</span></td>
            <td><span class="badge ${vs50 ? "badge-pass" : "badge-trap"}">${vs50 ? "Above" : "Below"}</span></td>
            <td class="num ${Number(idx.pct_from_52w_high) >= -3 ? "val-pos" : ""}">${formatPct(idx.pct_from_52w_high)}</td>
            <td><span class="badge ${trendBadgeClass(idx.trend)}">${escapeHtml(idx.trend)}</span></td>
          </tr>
        `;
      })
      .join("");
  }

  root.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:10px;margin-bottom:14px;">
      <div>
        <h1 class="page-title" style="margin:0;">NSE Sectoral Indices</h1>
        <p class="page-subtitle" style="margin-top:2px;">
          Live benchmark &amp; sectoral index charts sorted by 20-day Relative Strength vs Nifty 50 &middot; ${escapeHtml(data.synced_at_ist || "")}
        </p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" id="btn-idx-refresh">Refresh Indices</button>
    </div>

    <div class="index-grid" id="idx-cards-grid">${cardsHtml()}</div>

    <div class="card chart-card" style="margin-top:16px;">
      <div class="chart-toolbar">
        <div>
          <strong id="idx-chart-title" style="font-size:15px;">Loading chart...</strong>
          <span id="idx-chart-bars" style="font-size:12px;color:var(--text-muted);margin-left:8px;"></span>
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
          <div class="chart-toggles" id="idx-tf-group" aria-label="Index chart timeframe">
            <button type="button" class="toggle-chip" data-idx-tf="5m">5m</button>
            <button type="button" class="toggle-chip" data-idx-tf="15m">15m</button>
            <button type="button" class="toggle-chip" data-idx-tf="2h">2h</button>
            <button type="button" class="toggle-chip" data-idx-tf="4h">4h</button>
            <button type="button" class="toggle-chip active" data-idx-tf="1d">1D</button>
          </div>
          <div class="chart-toggles">
            <button type="button" class="toggle-chip ${localToggles.ema20 ? "active" : ""}" data-idx-toggle="ema20">20 EMA</button>
            <button type="button" class="toggle-chip ${localToggles.ema50 ? "active" : ""}" data-idx-toggle="ema50">50 EMA</button>
            <button type="button" class="toggle-chip ${localToggles.ema200 ? "active" : ""}" data-idx-toggle="ema200">200 EMA</button>
            <button type="button" class="toggle-chip ${localToggles.volumeProfile ? "active" : ""}" data-idx-toggle="volumeProfile">Volume Profile (H)</button>
          </div>
        </div>
      </div>
      <div id="idx-price-chart" class="chart-box"></div>
      <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-top:10px;text-transform:uppercase;">RSI (14) Momentum Oscillator</div>
      <div id="idx-rsi-chart" class="rsi-box"></div>
    </div>

    <div class="card" style="padding:16px;margin-top:16px;">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">
        <h2 style="margin:0;font-size:15px;font-weight:700;">Sector Rotation &amp; Relative Strength Matrix</h2>
        <span class="text-muted" style="font-size:12px;">Click any row to load its chart</span>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Index</th>
              <th>Close</th>
              <th>1D %</th>
              <th>20D %</th>
              <th>RS vs Nifty (20D)</th>
              <th>RSI(14)</th>
              <th>vs 20 EMA</th>
              <th>vs 50 EMA</th>
              <th>From 52W High</th>
              <th>Trend</th>
            </tr>
          </thead>
          <tbody id="idx-table-body">${tableRowsHtml()}</tbody>
        </table>
      </div>
    </div>
  `;

  function updateSelectionUI() {
    root.querySelectorAll(".index-card").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-idx-sym") === selectedSym);
    });
    root.querySelectorAll(".idx-table-row").forEach((el) => {
      el.style.background =
        el.getAttribute("data-idx-sym") === selectedSym ? "var(--accent-blue-bg)" : "";
    });
  }

  async function loadSelectedChart() {
    const meta = indices.find((x) => x.symbol === selectedSym) || indices[0];
    const titleEl = root.querySelector("#idx-chart-title");
    const barsEl = root.querySelector("#idx-chart-bars");
    const priceEl = root.querySelector("#idx-price-chart");
    const rsiEl = root.querySelector("#idx-rsi-chart");
    if (!priceEl || !rsiEl) return;

    const cacheKey = `${selectedSym}|${activeTf}`;
    if (!chartCache[cacheKey]) {
      if (barsEl) barsEl.textContent = "Loading...";
      try {
        const res = await apiFetch(
          `/api/indices/chart?symbol=${encodeURIComponent(selectedSym)}&timeframe=${encodeURIComponent(activeTf)}`
        );
        chartCache[cacheKey] = res.chart;
      } catch (err) {
        if (showToast) showToast(`Could not load ${meta.name} (${activeTf}): ${err.message}`);
        if (barsEl) barsEl.textContent = "Unavailable";
        return;
      }
    }

    const chartObj = chartCache[cacheKey];
    if (titleEl) {
      titleEl.textContent = `${meta.name} (${meta.symbol}) — ${chartObj.label || activeTf.toUpperCase()}`;
    }
    if (barsEl) {
      barsEl.textContent = `${(chartObj.candles || []).length} Bars`;
    }

    const destroyFn = renderStockCharts(priceEl, rsiEl, chartObj, null, localToggles);
    if (onSetChartDestroy) onSetChartDestroy(destroyFn);
  }

  function bindSelectors() {
    root.querySelectorAll("[data-idx-sym]").forEach((el) => {
      el.addEventListener("click", () => {
        const sym = el.getAttribute("data-idx-sym");
        if (!sym || sym === selectedSym) return;
        selectedSym = sym;
        updateSelectionUI();
        loadSelectedChart();
      });
    });
  }

  bindSelectors();

  root.querySelectorAll("[data-idx-tf]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tf = btn.getAttribute("data-idx-tf");
      if (!tf || tf === activeTf) return;
      activeTf = tf;
      root.querySelectorAll("[data-idx-tf]").forEach((b) => b.classList.toggle("active", b === btn));
      loadSelectedChart();
    });
  });

  root.querySelectorAll("[data-idx-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.getAttribute("data-idx-toggle");
      localToggles[k] = !localToggles[k];
      btn.classList.toggle("active", localToggles[k]);
      loadSelectedChart();
    });
  });

  root.querySelector("#btn-idx-refresh")?.addEventListener("click", async () => {
    const btn = root.querySelector("#btn-idx-refresh");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Refreshing...";
    }
    try {
      await apiFetch("/api/indices/sectoral?refresh=true");
      await renderIndexPage(root, { apiFetch, showToast, chartToggles, onSetChartDestroy });
    } catch (err) {
      if (showToast) showToast(`Refresh failed: ${err.message}`);
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Refresh Indices";
      }
    }
  });

  await loadSelectedChart();
}
