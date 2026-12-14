/**
 * Gemini Swing Setup — Light-Theme SPA Controller
 */

import { renderStockCharts } from "./chart.js?v=20261214c";
import { openExecutionModal } from "./executionModal.js";
import { badgeClassForStatus, escapeHtml, formatINR, formatPct, scoreColor } from "./formatters.js";
import { renderIndexPage } from "./indexPage.js?v=20261214c";
import { renderMlLab } from "./mlLab.js";
import { bindPositionCalculator } from "./positionCalc.js";
import { openRegimeHmmModal } from "./regimeModal.js?v=20261214d";
import { renderSmcPage } from "./smcPage.js?v=20261214f";
import { openVixDetailsModal } from "./vixModal.js?v=20261208";

const appState = {
  regime: null,
  filters: {
    strategy: "All",
    age: "All",
    confirmation: "All",
    sector: "All",
    min_score: 0,
    min_delivery: 0,
    sort_by: "quality_score",
    search: "",
  },
  viewMode: "table", // table | cards
  trapFilters: {
    trap_type: "All",
    sector: "All",
    search: "",
  },
  portfolioTab: "all", // all | entered | watching | closed
  chartDestroy: null,
  chartTimeframe: "1d",
  chartToggles: {
    ema20: true,
    ema50: true,
    ema200: true,
    levels: true,
    volumeProfile: true,
  },
};

function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => toast.classList.remove("show"), 3200);
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json();
}

export function navigateTo(path) {
  if (window.location.pathname !== path) {
    window.history.pushState({}, "", path);
  }
  renderRoute();
}

function updateActiveNav(pathname) {
  document.querySelectorAll(".nav-link").forEach((el) => {
    const target = el.getAttribute("data-route");
    const isMatch =
      target === "/"
        ? pathname === "/" || pathname.startsWith("/stock/")
        : pathname.startsWith(target);
    el.classList.toggle("active", isMatch);
  });
}

async function refreshHeaderRegime() {
  try {
    const data = await apiFetch("/api/market-regime");
    appState.regime = data;

    const pill = document.getElementById("regime-pill");
    const cls = data.regime.toLowerCase();
    pill.className = `regime-pill ${cls}`;
    const sign = data.nifty_change_pct >= 0 ? "+" : "";
    const hmmHint = data.hmm_regime ? ` (HMM: ${escapeHtml(data.hmm_regime)})` : "";
    pill.innerHTML = `
      <span class="regime-dot"></span>
      <button type="button" class="vix-trigger-btn" id="btn-regime-hmm" title="Click for Markov-Switching GARCH / HMM regime probabilities &amp; transition matrix">${escapeHtml(data.regime)}${hmmHint}</button>
      <span style="color:var(--border-strong);">|</span>
      <span class="num">NIFTY ${Number(data.nifty_close).toLocaleString("en-IN")} (${sign}${Number(data.nifty_change_pct).toFixed(2)}%)</span>
      <span style="color:var(--border-strong);">|</span>
      <button type="button" class="vix-trigger-btn num" id="btn-vix-details" title="Click for India VIX calculation, values used &amp; regime logic">VIX ${Number(data.india_vix).toFixed(2)}</button>
    `;
    document.getElementById("btn-regime-hmm")?.addEventListener("click", () => {
      openRegimeHmmModal({ apiFetch, showToast });
    });
    document.getElementById("btn-vix-details")?.addEventListener("click", () => {
      openVixDetailsModal({ apiFetch, showToast });
    });

    const modeEl = document.getElementById("data-mode-pill");
    modeEl.className = "mode-pill live";
    modeEl.textContent = data.data_mode || "Live NSE EOD";

    document.getElementById("sync-timestamp").textContent = data.synced_at_ist;
    document.getElementById("nav-trap-count").textContent = String(data.trap_count);
    return data;
  } catch (err) {
    console.error("Failed to fetch market regime:", err);
    return null;
  }
}

async function quickAddWatchlist(item) {
  try {
    await apiFetch("/api/watchlist", {
      method: "POST",
      body: JSON.stringify(item),
    });
    // Mirror summary to localStorage fallback
    try {
      const cached = JSON.parse(localStorage.getItem("gemini_swing_watchlist") || "[]");
      const next = [item, ...cached.filter((x) => x.symbol !== item.symbol)];
      localStorage.setItem("gemini_swing_watchlist", JSON.stringify(next));
    } catch (_) {}
    showToast(`${item.symbol} saved to Watchlist`);
  } catch (err) {
    showToast(`Could not save ${item.symbol}: ${err.message}`);
  }
}

async function executeTradeToPortfolio(payload) {
  try {
    await apiFetch("/api/portfolio/execute", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast(`${payload.symbol} executed (${payload.quantity} shares) & added to My Portfolio`);
  } catch (err) {
    showToast(`Execution failed for ${payload.symbol}: ${err.message}`);
  }
}

function launchExecutionReview(setup) {
  openExecutionModal({
    setup,
    apiFetch,
    showToast,
    onExecuted: () => {
      if (window.location.pathname === "/watchlist") {
        renderRoute();
      }
    },
    onWatchlisted: () => {},
    onInspectChart: (sym) => navigateTo(`/stock/${sym}`),
  });
}

/* ==================== PAGE 1: QUALIFIED SETUPS DASHBOARD ==================== */
async function renderDashboard(root) {
  const regime = appState.regime || (await refreshHeaderRegime());
  const params = new URLSearchParams({
    strategy: appState.filters.strategy,
    age: appState.filters.age,
    confirmation: appState.filters.confirmation,
    sector: appState.filters.sector,
    min_score: String(appState.filters.min_score),
    min_delivery: String(appState.filters.min_delivery),
    sort_by: appState.filters.sort_by,
    search: appState.filters.search,
  });

  const data = await apiFetch(`/api/setups/qualified?${params.toString()}`);

  const sectorOptions = ["All", ...(data.sectors || [])]
    .map(
      (s) =>
        `<option value="${escapeHtml(s)}" ${appState.filters.sector === s ? "selected" : ""}>${escapeHtml(s)}</option>`
    )
    .join("");

  root.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Qualified Swing &amp; Momentum Setups</h1>
        <p class="page-subtitle">
          Strict 1–3 session recency window filtered through the 7-Gate Anti-Trap Engine &middot; ${escapeHtml(regime ? regime.regime_notes : "")}
        </p>
      </div>
      <div class="segmented" aria-label="View toggle">
        <button class="seg-btn ${appState.viewMode === "table" ? "active" : ""}" id="btn-view-table">Table View</button>
        <button class="seg-btn ${appState.viewMode === "cards" ? "active" : ""}" id="btn-view-cards">Card View</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="card kpi-card">
        <div class="kpi-label">Qualified Setups</div>
        <div class="kpi-value num">${regime ? regime.qualified_count : data.count}</div>
        <div class="kpi-sub">
          <span class="pos-text num">${regime ? regime.high_conviction_count : 0}</span> High Conviction &middot;
          <span style="color:var(--accent-primary);font-weight:600;" class="num">${regime ? regime.watch_count : 0}</span> Watch
        </div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Fresh Today (T0)</div>
        <div class="kpi-value num" style="color:var(--accent-primary);">${regime ? regime.fresh_t0_count : 0}</div>
        <div class="kpi-sub">Triggered on latest NSE daily close</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Confirmed Follow-Through</div>
        <div class="kpi-value num" style="color:var(--status-pass);">${regime ? regime.confirmed_follow_through_count : 0}</div>
        <div class="kpi-sub">T+1 / T+2 / T+3 holding above pivot</div>
      </div>
      <div class="card kpi-card clickable" id="kpi-traps-link" title="Open Trap & Fakeout Radar">
        <div class="kpi-label">Fakeouts &amp; Traps Blocked</div>
        <div class="kpi-value num" style="color:var(--status-trap);">${regime ? regime.trap_count : 0}</div>
        <div class="kpi-sub" style="color:var(--status-trap);font-weight:600;">View rejected stocks in Trap Radar &rarr;</div>
      </div>
    </div>

    <div class="filter-bar">
      <div class="filter-group">
        <label class="filter-label" for="f-strategy">Strategy</label>
        <select id="f-strategy" class="select-ctrl">
          <option value="All" ${appState.filters.strategy === "All" ? "selected" : ""}>All Strategies</option>
          <option value="VCP_BREAKOUT" ${appState.filters.strategy === "VCP_BREAKOUT" ? "selected" : ""}>VCP Breakout</option>
          <option value="EMA_PULLBACK" ${appState.filters.strategy === "EMA_PULLBACK" ? "selected" : ""}>EMA Pullback</option>
          <option value="RS_MOMENTUM" ${appState.filters.strategy === "RS_MOMENTUM" ? "selected" : ""}>RS Momentum</option>
          <option value="SMC_FIB_HPZ" ${appState.filters.strategy === "SMC_FIB_HPZ" ? "selected" : ""}>SMC + Fib HPZ</option>
        </select>
      </div>

      <div class="filter-group">
        <label class="filter-label" for="f-age">Signal Age</label>
        <select id="f-age" class="select-ctrl">
          <option value="All" ${appState.filters.age === "All" ? "selected" : ""}>All (T0–T+3)</option>
          <option value="T0" ${appState.filters.age === "T0" ? "selected" : ""}>T0 (Fresh Today)</option>
          <option value="T+1" ${appState.filters.age === "T+1" ? "selected" : ""}>T+1 (1d Hold)</option>
          <option value="T+2/T+3" ${appState.filters.age === "T+2/T+3" ? "selected" : ""}>T+2 / T+3 (Retest)</option>
        </select>
      </div>

      <div class="filter-group">
        <label class="filter-label" for="f-confirm">Confirmation</label>
        <select id="f-confirm" class="select-ctrl">
          <option value="All" ${appState.filters.confirmation === "All" ? "selected" : ""}>All Status</option>
          <option value="Confirmed" ${appState.filters.confirmation === "Confirmed" ? "selected" : ""}>Confirmed</option>
          <option value="Pending Day-1" ${appState.filters.confirmation === "Pending Day-1" ? "selected" : ""}>Pending Day-1</option>
        </select>
      </div>

      <div class="filter-group">
        <label class="filter-label" for="f-sector">Sector</label>
        <select id="f-sector" class="select-ctrl">${sectorOptions}</select>
      </div>

      <div class="filter-group">
        <label class="filter-label" for="f-score">Min Score: <span class="num" id="f-score-val">${appState.filters.min_score}</span></label>
        <input id="f-score" type="range" min="0" max="90" step="5" value="${appState.filters.min_score}" style="width:120px;accent-color:var(--accent-primary);">
      </div>

      <div class="filter-group">
        <label class="filter-label">High Delivery</label>
        <button id="f-deliv-toggle" class="btn btn-secondary btn-sm ${appState.filters.min_delivery >= 45 ? "badge-blue" : ""}" style="height:33px;">
          ${appState.filters.min_delivery >= 45 ? "Delivery >= 45% (ON)" : "Delivery >= 45%"}
        </button>
      </div>

      <div class="filter-group" style="margin-left:auto;">
        <label class="filter-label" for="f-sort">Sort By</label>
        <select id="f-sort" class="select-ctrl">
          <option value="quality_score" ${appState.filters.sort_by === "quality_score" ? "selected" : ""}>Quality Score</option>
          <option value="volume_ratio" ${appState.filters.sort_by === "volume_ratio" ? "selected" : ""}>Volume Surge</option>
          <option value="delivery_pct" ${appState.filters.sort_by === "delivery_pct" ? "selected" : ""}>Delivery %</option>
          <option value="rs_vs_nifty_20d" ${appState.filters.sort_by === "rs_vs_nifty_20d" ? "selected" : ""}>RS vs Nifty</option>
          <option value="signal_age_days" ${appState.filters.sort_by === "signal_age_days" ? "selected" : ""}>Signal Freshness</option>
        </select>
      </div>
    </div>

    <div id="qualified-results-container"></div>
  `;

  root.querySelector("#kpi-traps-link").addEventListener("click", () => navigateTo("/traps"));
  root.querySelector("#btn-view-table").addEventListener("click", () => {
    appState.viewMode = "table";
    renderDashboard(root);
  });
  root.querySelector("#btn-view-cards").addEventListener("click", () => {
    appState.viewMode = "cards";
    renderDashboard(root);
  });

  ["f-strategy", "f-age", "f-confirm", "f-sector", "f-sort"].forEach((id) => {
    root.querySelector(`#${id}`).addEventListener("change", (e) => {
      const map = {
        "f-strategy": "strategy",
        "f-age": "age",
        "f-confirm": "confirmation",
        "f-sector": "sector",
        "f-sort": "sort_by",
      };
      appState.filters[map[id]] = e.target.value;
      renderDashboard(root);
    });
  });

  const scoreSlider = root.querySelector("#f-score");
  scoreSlider.addEventListener("input", (e) => {
    root.querySelector("#f-score-val").textContent = e.target.value;
  });
  scoreSlider.addEventListener("change", (e) => {
    appState.filters.min_score = Number(e.target.value);
    renderDashboard(root);
  });

  root.querySelector("#f-deliv-toggle").addEventListener("click", () => {
    appState.filters.min_delivery = appState.filters.min_delivery >= 45 ? 0 : 45;
    renderDashboard(root);
  });

  const resultsEl = root.querySelector("#qualified-results-container");
  if (!data.items.length) {
    const trapCnt = regime ? regime.trap_count : 0;
    const scannedCnt = regime ? regime.total_scanned : 0;
    resultsEl.innerHTML = `
      <div class="card" style="padding:28px;text-align:center;color:var(--text-secondary);">
        <h3 style="margin:0 0 8px;color:var(--text-primary);font-size:16px;">No Qualified Setups Passed All 7 Anti-Trap Gates</h3>
        <p style="margin:0 auto 14px;max-width:640px;font-size:13px;">
          Scanned <strong>${scannedCnt} live NSE stocks</strong> (${escapeHtml(regime ? regime.regime : "Live")} regime):
          <strong>${trapCnt}</strong> breakout attempts were blocked by the Anti-Trap Engine
          (e.g., low volume, low delivery, upper-wick rejection, or overhead resistance), or hidden by active filters.
        </p>
        <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;">
          <button class="btn btn-primary" id="empty-traps-btn">View ${trapCnt} Blocked Setups in Trap Radar</button>
          <button class="btn btn-secondary" id="empty-reset-filters-btn">Reset Dashboard Filters</button>
        </div>
      </div>
    `;
    resultsEl.querySelector("#empty-traps-btn").addEventListener("click", () => navigateTo("/traps"));
    resultsEl.querySelector("#empty-reset-filters-btn").addEventListener("click", () => {
      appState.filters = {
        strategy: "All",
        age: "All",
        confirmation: "All",
        sector: "All",
        min_score: 0,
        min_delivery: 0,
        sort_by: "quality_score",
        search: "",
      };
      renderDashboard(root);
    });
    return;
  }

  if (appState.viewMode === "table") {
    resultsEl.innerHTML = `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Stock</th>
              <th>Setup Type</th>
              <th>Age</th>
              <th>Close &amp; % Chg</th>
              <th>Volume</th>
              <th>Delivery %</th>
              <th>RS vs Nifty</th>
              <th>Quality Score</th>
              <th>Entry / SL / T1</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            ${data.items.map(renderQualifiedRow).join("")}
          </tbody>
        </table>
      </div>
    `;
  } else {
    resultsEl.innerHTML = `
      <div class="setup-cards-grid">
        ${data.items.map(renderQualifiedCard).join("")}
      </div>
    `;
  }

  resultsEl.querySelectorAll("[data-inspect]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      navigateTo(`/stock/${btn.getAttribute("data-inspect")}`);
    });
  });
  resultsEl.querySelectorAll("[data-select-exec]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sym = btn.getAttribute("data-select-exec");
      const found = data.items.find((it) => it.symbol === sym);
      if (found) launchExecutionReview(found);
    });
  });
  resultsEl.querySelectorAll("[data-watch]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sym = btn.getAttribute("data-watch");
      const found = data.items.find((it) => it.symbol === sym);
      if (found) {
        const rev = found.execution_review || {};
        quickAddWatchlist({
          symbol: found.symbol,
          name: found.name,
          sector: found.sector,
          strategy_label: found.strategy_label,
          strategy_logic: rev.strategy_logic || "",
          selection_reason: (rev.reasons || []).join(" | "),
          validity_snapshot: rev.validity_label || "",
          status: "watching",
          entry_price: found.pivot,
          stop_loss: found.stop_loss,
          target_1: found.target_1,
          target_2: found.target_2,
          notes: `${found.strategy_label} (${found.age_badge}) | Score ${found.quality_score}`,
        });
      }
    });
  });
}

function renderQualifiedRow(it) {
  const chgClass = it.change_pct >= 0 ? "pos-text" : "neg-text";
  const ageCls = it.signal_age_days === 0 ? "badge-blue" : "badge-pass";
  const confCls = badgeClassForStatus(it.confirmation_status);
  const fillCol = scoreColor(it.quality_score);
  const eventTag = it.event_risk?.has_risk
    ? `<span class="badge badge-warn" title="${escapeHtml(it.event_risk.event_title)}">Event in ${it.event_risk.days_away}d</span>`
    : "";

  return `
    <tr>
      <td>
        <div class="ticker-cell">
          <div style="display:flex;align-items:center;gap:6px;">
            <a href="/stock/${escapeHtml(it.symbol)}" class="ticker-symbol" data-inspect="${escapeHtml(it.symbol)}">${escapeHtml(it.symbol)}</a>
            ${eventTag}
          </div>
          <div class="ticker-meta">${escapeHtml(it.sector)} &middot; ${escapeHtml(it.name)}</div>
        </div>
      </td>
      <td>
        <div style="font-weight:600;">${escapeHtml(it.strategy_label)}</div>
        <span class="badge ${confCls}" style="margin-top:3px;">${escapeHtml(it.confirmation_status)}</span>
      </td>
      <td>
        <span class="badge ${ageCls} num">${escapeHtml(it.age_badge)}</span>
        <div class="ticker-meta" style="margin-top:3px;">${escapeHtml(it.age_status)}</div>
      </td>
      <td class="num">
        <div style="font-weight:700;">${formatINR(it.close)}</div>
        <div class="${chgClass}" style="font-size:12px;">${formatPct(it.change_pct)}</div>
      </td>
      <td class="num">
        <span style="font-weight:700;">${Number(it.volume_ratio).toFixed(2)}x</span>
        <div class="ticker-meta">20-DMA</div>
      </td>
      <td class="num">
        <span style="font-weight:700;color:${it.delivery_pct >= 45 ? "var(--status-pass)" : "var(--text-primary)"};">${Number(it.delivery_pct).toFixed(1)}%</span>
        <div class="ticker-meta">${Number(it.delivery_ratio).toFixed(2)}x avg</div>
      </td>
      <td class="num">
        <span class="${it.rs_vs_nifty_20d >= 0 ? "pos-text" : "neg-text"}">${formatPct(it.rs_vs_nifty_20d)}</span>
        <div class="ticker-meta">60D: ${formatPct(it.rs_vs_nifty_60d)}</div>
      </td>
      <td>
        <div class="score-bar-wrap">
          <div class="score-track">
            <div class="score-fill" style="width:${Math.min(100, it.quality_score)}%;background:${fillCol};"></div>
          </div>
          <span class="num" style="font-weight:700;color:${fillCol};">${Number(it.quality_score).toFixed(0)}</span>
        </div>
        <span class="badge ${badgeClassForStatus(it.classification)}" style="margin-top:4px;">${escapeHtml(it.classification)}</span>
        ${it.ml_prediction ? `<div class="ticker-meta num" style="margin-top:3px;color:var(--accent-primary);font-weight:600;">ML Win ${Number(it.ml_prediction.ml_win_prob).toFixed(0)}% (${it.ml_prediction.ml_expected_r >= 0 ? "+" : ""}${Number(it.ml_prediction.ml_expected_r).toFixed(2)}R)</div>` : ""}
      </td>
      <td class="num" style="font-size:12px;line-height:1.45;">
        <div>Entry: <strong>${formatINR(it.entry_zone_low)}</strong>–${formatINR(it.entry_zone_high)}</div>
        <div style="color:var(--status-trap);">SL: ${formatINR(it.stop_loss)} (-${Number(it.risk_pct).toFixed(1)}%)</div>
        <div style="color:var(--status-pass);">T1: ${formatINR(it.target_1)} (+${Number(it.target_1_pct).toFixed(1)}%)</div>
      </td>
      <td>
        <div style="display:flex;flex-direction:column;gap:5px;">
          <button class="btn btn-primary btn-sm" data-select-exec="${escapeHtml(it.symbol)}">Select for Execution</button>
          <div style="display:flex;gap:5px;">
            <button class="btn btn-secondary btn-sm" style="flex:1;" data-inspect="${escapeHtml(it.symbol)}">Chart</button>
            <button class="btn btn-secondary btn-sm" data-watch="${escapeHtml(it.symbol)}">+ Watch</button>
          </div>
        </div>
      </td>
    </tr>
  `;
}

function renderQualifiedCard(it) {
  const fillCol = scoreColor(it.quality_score);
  return `
    <div class="card setup-card">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
        <div>
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="ticker-symbol">${escapeHtml(it.symbol)}</span>
            <span class="badge ${it.signal_age_days === 0 ? "badge-blue" : "badge-pass"} num">${escapeHtml(it.age_badge)}</span>
          </div>
          <div class="ticker-meta">${escapeHtml(it.sector)} &middot; ${escapeHtml(it.strategy_label)}</div>
        </div>
        <div style="text-align:right;">
          <div class="num" style="font-weight:700;font-size:15px;">${formatINR(it.close)}</div>
          <div class="num ${it.change_pct >= 0 ? "pos-text" : "neg-text"}" style="font-size:12px;">${formatPct(it.change_pct)}</div>
        </div>
      </div>

      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <span class="badge ${badgeClassForStatus(it.classification)}">${escapeHtml(it.classification)} (${Number(it.quality_score).toFixed(0)}/100)</span>
        ${it.ml_prediction ? `<span class="badge badge-blue num">ML Win ${Number(it.ml_prediction.ml_win_prob).toFixed(0)}%</span>` : ""}
        <span class="badge ${badgeClassForStatus(it.confirmation_status)}">${escapeHtml(it.confirmation_status)}</span>
      </div>

      <div class="setup-card-metrics num">
        <div>
          <div class="metric-mini-label">Volume</div>
          <div class="metric-mini-val">${Number(it.volume_ratio).toFixed(2)}x</div>
        </div>
        <div>
          <div class="metric-mini-label">Delivery</div>
          <div class="metric-mini-val">${Number(it.delivery_pct).toFixed(1)}%</div>
        </div>
        <div>
          <div class="metric-mini-label">RS (20D)</div>
          <div class="metric-mini-val" style="color:var(--status-pass);">${formatPct(it.rs_vs_nifty_20d)}</div>
        </div>
        <div>
          <div class="metric-mini-label">Pivot</div>
          <div class="metric-mini-val">${formatINR(it.pivot)}</div>
        </div>
        <div>
          <div class="metric-mini-label">Stop-Loss</div>
          <div class="metric-mini-val" style="color:var(--status-trap);">${formatINR(it.stop_loss)}</div>
        </div>
        <div>
          <div class="metric-mini-label">Target 1</div>
          <div class="metric-mini-val" style="color:var(--status-pass);">${formatINR(it.target_1)}</div>
        </div>
      </div>

      <div style="height:5px;background:var(--bg-subtle);border-radius:999px;overflow:hidden;">
        <div style="height:100%;width:${Math.min(100, it.quality_score)}%;background:${fillCol};"></div>
      </div>

      <div style="display:flex;flex-direction:column;gap:6px;">
        <button class="btn btn-primary btn-sm" style="width:100%;" data-select-exec="${escapeHtml(it.symbol)}">Select for Execution</button>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-secondary btn-sm" style="flex:1;" data-inspect="${escapeHtml(it.symbol)}">Inspect Chart &amp; Audit</button>
          <button class="btn btn-secondary btn-sm" data-watch="${escapeHtml(it.symbol)}">+ Watch</button>
        </div>
      </div>
    </div>
  `;
}

/* ==================== PAGE 2: STOCK DETAIL & 7-GATE AUDIT ==================== */
async function renderStockDetail(root, symbol) {
  let payload;
  try {
    payload = await apiFetch(`/api/stocks/${encodeURIComponent(symbol)}/analysis`);
  } catch (err) {
    root.innerHTML = `
      <div class="card" style="padding:32px;text-align:center;">
        <h2 style="margin:0 0 8px;">Symbol Not Found</h2>
        <p style="color:var(--text-secondary);">${escapeHtml(err.message)}</p>
        <button class="btn btn-primary" id="btn-back-dash">Back to Dashboard</button>
      </div>
    `;
    root.querySelector("#btn-back-dash").addEventListener("click", () => navigateTo("/"));
    return;
  }

  const s = payload.setup;
  const chgCls = s.change_pct >= 0 ? "pos-text" : "neg-text";
  const eventBanner = s.event_risk?.has_risk
    ? `
      <div class="event-banner">
        <span>&#9888; Event Risk Alert: <strong>${escapeHtml(s.event_risk.event_title)}</strong> scheduled in <strong>${s.event_risk.days_away} trading sessions</strong> (${escapeHtml(s.event_risk.event_date)}). Size cautiously around event volatility.</span>
        <span class="badge badge-warn">Upcoming Catalyst</span>
      </div>
    `
    : "";

  const sb = s.score_breakdown;
  const breakdownBars = [
    ["Candle Quality", sb.candle_quality, 20],
    ["Volume & Delivery", sb.volume_delivery, 25],
    ["Follow-Through & Base", sb.follow_through_tightness, 15],
    ["Relative Strength", sb.relative_strength, 15],
    ["Overhead Clearance", sb.overhead_clearance, 15],
    ["Momentum Health", sb.momentum_health, 10],
  ]
    .map(
      ([lbl, val, max]) => `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;">
        <span style="color:var(--text-secondary);min-width:140px;">${lbl}</span>
        <div style="flex:1;height:7px;background:var(--bg-subtle);border-radius:999px;overflow:hidden;">
          <div style="height:100%;width:${Math.min(100, (val / max) * 100)}%;background:var(--accent-primary);"></div>
        </div>
        <span class="num" style="min-width:52px;text-align:right;font-weight:700;">${Number(val).toFixed(1)}/${max}</span>
      </div>
    `
    )
    .join("");

  const gatesHtml = (s.gates || []).length
    ? s.gates
        .map((g) => {
          const cls = g.status === "FAIL" ? "fail" : g.status === "WARN" ? "warn" : "";
          const badgeCls = badgeClassForStatus(g.status);
          return `
            <div class="gate-row ${cls}">
              <div class="gate-header">
                <span class="gate-title">Gate ${g.gate_number}: ${escapeHtml(g.gate_name)}</span>
                <span class="badge ${badgeCls}">${escapeHtml(g.status)}</span>
              </div>
              <div class="gate-metric num">${escapeHtml(g.metric_label)}</div>
              <div class="gate-reason">${escapeHtml(g.reason)}</div>
            </div>
          `;
        })
        .join("")
    : `<div class="gate-row"><div class="gate-reason">${escapeHtml(s.notes_summary)}</div></div>`;

  const rev = s.execution_review || {
    strategy_name: s.strategy_label,
    strategy_logic: s.notes_summary,
    reasons: [s.notes_summary],
    is_still_valid: s.is_qualified,
    validity_label: s.is_qualified ? "Still Valid — Ready for Execution" : "Invalidated / Blocked",
    validity_summary: s.notes_summary,
  };
  const valBadgeCls = rev.is_still_valid ? (rev.validity_status === "VALID_READY" ? "badge-pass" : "badge-warn") : "badge-trap";

  root.innerHTML = `
    <div style="margin-bottom:14px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;">
      <div style="display:flex;align-items:center;gap:12px;">
        <button class="btn btn-secondary btn-sm" id="btn-back-to-list">&larr; Back</button>
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h1 class="page-title" style="margin:0;">${escapeHtml(s.symbol)}</h1>
            <span class="badge badge-neutral">${escapeHtml(s.sector)}</span>
            <span class="badge ${badgeClassForStatus(s.classification)}">${escapeHtml(s.classification)} &middot; <span class="num">${Number(s.quality_score).toFixed(0)}/100</span></span>
            <span class="badge badge-blue">${escapeHtml(s.strategy_label)} (${escapeHtml(s.age_badge)})</span>
            ${s.hpz && s.hpz.hpz_active ? `<span class="badge badge-pass num" title="${escapeHtml(s.hpz.summary || "")}">HPZ ${Number(s.hpz.hpz_score).toFixed(0)}/100</span>` : ""}
            <span class="badge ${valBadgeCls}">${escapeHtml(rev.validity_label)}</span>
            ${s.ml_prediction ? `<span class="badge badge-pass num">ML Win Prob ${Number(s.ml_prediction.ml_win_prob).toFixed(1)}% (${s.ml_prediction.ml_expected_r >= 0 ? "+" : ""}${Number(s.ml_prediction.ml_expected_r).toFixed(2)}R)</span>` : ""}
          </div>
          <p class="page-subtitle" style="margin-top:2px;">${escapeHtml(s.name)} &middot; ${escapeHtml(s.notes_summary)}</p>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:14px;">
        <button class="btn btn-primary" id="btn-detail-select-exec">Select for Execution</button>
        <div style="text-align:right;" class="num">
          <div style="font-size:22px;font-weight:700;">${formatINR(s.close)}</div>
          <div class="${chgCls}" style="font-size:13px;">${formatPct(s.change_pct)} &middot; RSI(14) ${Number(s.rsi_14).toFixed(1)}</div>
        </div>
      </div>
    </div>

    ${eventBanner}

    <div class="detail-grid">
      <div style="display:flex;flex-direction:column;gap:16px;">
        <div class="card chart-card">
          <div class="chart-toolbar">
            <div>
              <strong id="chart-tf-title" style="font-size:14px;">Daily NSE OHLCV &amp; Breakout Structure</strong>
              <span id="chart-tf-bars" style="font-size:12px;color:var(--text-muted);margin-left:8px;">${(payload.chart.candles || []).length} Bars</span>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
              <div class="chart-toggles" id="chart-tf-group" aria-label="Chart timeframe">
                <button class="toggle-chip" data-tf="5m">5m</button>
                <button class="toggle-chip" data-tf="15m">15m</button>
                <button class="toggle-chip" data-tf="2h">2h</button>
                <button class="toggle-chip" data-tf="4h">4h</button>
                <button class="toggle-chip active" data-tf="1d">1D</button>
              </div>
              <div class="chart-toggles">
                <button class="toggle-chip ${appState.chartToggles.ema20 ? "active" : ""}" data-toggle="ema20">20 EMA</button>
                <button class="toggle-chip ${appState.chartToggles.ema50 ? "active" : ""}" data-toggle="ema50">50 EMA</button>
                <button class="toggle-chip ${appState.chartToggles.ema200 ? "active" : ""}" data-toggle="ema200">200 EMA</button>
                <button class="toggle-chip ${appState.chartToggles.levels ? "active" : ""}" data-toggle="levels">Pivot / SL / Targets</button>
                <button class="toggle-chip ${appState.chartToggles.volumeProfile ? "active" : ""}" data-toggle="volumeProfile">Volume Profile (H)</button>
              </div>
            </div>
          </div>
          <div id="tv-price-chart" class="chart-box"></div>
          <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-top:10px;text-transform:uppercase;">RSI (14) Momentum Oscillator (Sweet Spot 55–72)</div>
          <div id="tv-rsi-chart" class="rsi-box"></div>
        </div>

        <div class="card" style="padding:16px;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;flex-wrap:wrap;gap:8px;">
            <h3 style="margin:0;font-size:15px;font-weight:700;">Why Selected, Strategy Logic &amp; Setup Validity</h3>
            <span class="badge ${valBadgeCls}">${rev.is_still_valid ? "STILL VALID" : "INVALIDATED"}</span>
          </div>
          <p style="margin:0 0 10px;font-size:13px;color:var(--text-primary);font-weight:500;">${escapeHtml(rev.validity_summary)}</p>
          <div style="padding:10px 12px;background:var(--bg-canvas);border:1px solid var(--border-default);border-radius:8px;margin-bottom:10px;">
            <div style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;margin-bottom:4px;">Strategy Used: ${escapeHtml(rev.strategy_name)}</div>
            <div style="font-size:12px;color:var(--text-secondary);">${escapeHtml(rev.strategy_logic)}</div>
          </div>
          <ul class="num" style="margin:0;padding-left:18px;font-size:12px;color:var(--text-primary);line-height:1.55;">
            ${(rev.reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("")}
          </ul>
        </div>

        <div class="card" style="padding:16px;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
            <h3 style="margin:0;font-size:15px;font-weight:700;">Breakout Quality Score Breakdown</h3>
            <span class="num" style="font-size:16px;font-weight:700;color:${scoreColor(s.quality_score)};">${Number(s.quality_score).toFixed(1)} / 100</span>
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">${breakdownBars}</div>
        </div>
      </div>

      <div style="display:flex;flex-direction:column;gap:16px;">
        <div id="position-calc-mount"></div>

        <div class="card" style="padding:16px;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
            <h3 style="margin:0;font-size:15px;font-weight:700;">7-Gate Anti-Trap Audit</h3>
            <span class="badge ${s.is_qualified ? "badge-pass" : "badge-trap"}">
              ${s.is_qualified ? "All Hard Gates Passed" : escapeHtml(s.primary_trap_type || "Blocked")}
            </span>
          </div>
          <div class="audit-list">${gatesHtml}</div>
        </div>
      </div>
    </div>
  `;

  root.querySelector("#btn-back-to-list").addEventListener("click", () => {
    navigateTo(s.is_qualified ? "/" : "/traps");
  });
  root.querySelector("#btn-detail-select-exec").addEventListener("click", () => {
    launchExecutionReview(s);
  });

  const tfChartCache = { "1d": payload.chart };
  let activeTf = "1d";

  const drawCharts = () => {
    if (appState.chartDestroy) {
      appState.chartDestroy();
      appState.chartDestroy = null;
    }
    const priceEl = root.querySelector("#tv-price-chart");
    const rsiEl = root.querySelector("#tv-rsi-chart");
    const currentChart = tfChartCache[activeTf] || payload.chart;
    if (priceEl && rsiEl) {
      appState.chartDestroy = renderStockCharts(priceEl, rsiEl, currentChart, s, appState.chartToggles);
    }
  };
  drawCharts();

  root.querySelectorAll("[data-tf]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const tf = btn.getAttribute("data-tf");
      if (!tf || tf === activeTf) return;

      root.querySelectorAll("[data-tf]").forEach((b) => b.classList.toggle("active", b === btn));
      const titleEl = root.querySelector("#chart-tf-title");
      const barsEl = root.querySelector("#chart-tf-bars");

      if (!tfChartCache[tf]) {
        if (barsEl) barsEl.textContent = "Loading...";
        try {
          const res = await apiFetch(`/api/stocks/${encodeURIComponent(s.symbol)}/chart?timeframe=${encodeURIComponent(tf)}`);
          tfChartCache[tf] = res.chart;
        } catch (err) {
          showToast(`Could not load ${tf} chart: ${err.message}`);
          root.querySelectorAll("[data-tf]").forEach((b) =>
            b.classList.toggle("active", b.getAttribute("data-tf") === activeTf)
          );
          if (barsEl) barsEl.textContent = `${(tfChartCache[activeTf].candles || []).length} Bars`;
          return;
        }
      }

      activeTf = tf;
      const chartObj = tfChartCache[tf];
      if (titleEl) titleEl.textContent = `${chartObj.label || tf.toUpperCase()} & Breakout Structure`;
      if (barsEl) barsEl.textContent = `${(chartObj.candles || []).length} Bars`;
      drawCharts();
    });
  });

  root.querySelectorAll("[data-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.getAttribute("data-toggle");
      appState.chartToggles[k] = !appState.chartToggles[k];
      btn.classList.toggle("active", appState.chartToggles[k]);
      drawCharts();
    });
  });

  const calcMount = root.querySelector("#position-calc-mount");
  bindPositionCalculator(calcMount, s, quickAddWatchlist, executeTradeToPortfolio);
}

/* ==================== PAGE 3: TRAP & FAKEOUT RADAR ==================== */
async function renderTraps(root) {
  const params = new URLSearchParams({
    trap_type: appState.trapFilters.trap_type,
    sector: appState.trapFilters.sector,
    search: appState.trapFilters.search,
  });
  const data = await apiFetch(`/api/setups/traps?${params.toString()}`);

  const trapTypeOpts = ["All", ...(data.trap_types || [])]
    .map(
      (t) =>
        `<option value="${escapeHtml(t)}" ${appState.trapFilters.trap_type === t ? "selected" : ""}>${escapeHtml(t)}</option>`
    )
    .join("");
  const sectorOpts = ["All", ...(data.sectors || [])]
    .map(
      (s) =>
        `<option value="${escapeHtml(s)}" ${appState.trapFilters.sector === s ? "selected" : ""}>${escapeHtml(s)}</option>`
    )
    .join("");

  root.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Trap &amp; Fakeout Radar</h1>
        <p class="page-subtitle">
          Breakout candidates automatically intercepted and blocked by the 7-Gate Anti-Trap Engine to protect capital from bull traps &amp; low-delivery churn.
        </p>
      </div>
      <span class="badge badge-trap num" style="font-size:13px;padding:6px 12px;">${data.count} Blocked Signals</span>
    </div>

    <div class="filter-bar">
      <div class="filter-group">
        <label class="filter-label" for="t-type">Primary Trap Type</label>
        <select id="t-type" class="select-ctrl">${trapTypeOpts}</select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="t-sector">Sector</label>
        <select id="t-sector" class="select-ctrl">${sectorOpts}</select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="t-search">Filter Symbol</label>
        <input id="t-search" class="input-ctrl" type="text" placeholder="e.g. BHEL, SUZLON" value="${escapeHtml(appState.trapFilters.search)}">
      </div>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>Stock</th>
            <th>Primary Trap Type</th>
            <th>Trigger Attempt</th>
            <th>Close / Pivot</th>
            <th>Failing Anti-Trap Metrics</th>
            <th>Rejection Reasons</th>
            <th>Audit</th>
          </tr>
        </thead>
        <tbody>
          ${
            data.items.length
              ? data.items
                  .map((it) => {
                    const failGates = (it.gates || []).filter((g) => g.status === "FAIL");
                    const metricsHtml = failGates
                      .map((g) => `<div class="num" style="font-size:12px;"><strong>G${g.gate_number}:</strong> ${escapeHtml(g.metric_label)}</div>`)
                      .join("");
                    const reasonsHtml = (it.rejection_reasons || [])
                      .map((r) => `<span class="badge badge-trap" style="margin:2px 4px 2px 0;">${escapeHtml(r)}</span>`)
                      .join("");
                    return `
                      <tr>
                        <td>
                          <div class="ticker-cell">
                            <span class="ticker-symbol">${escapeHtml(it.symbol)}</span>
                            <span class="ticker-meta">${escapeHtml(it.sector)} &middot; ${escapeHtml(it.name)}</span>
                          </div>
                        </td>
                        <td><span class="badge badge-trap">${escapeHtml(it.primary_trap_type || "Rejected")}</span></td>
                        <td>
                          <div style="font-weight:600;">${escapeHtml(it.strategy_label)}</div>
                          <span class="badge badge-neutral num">${escapeHtml(it.age_badge)}</span>
                        </td>
                        <td class="num">
                          <div>Close: <strong>${formatINR(it.close)}</strong></div>
                          <div class="ticker-meta">Pivot: ${formatINR(it.pivot)}</div>
                        </td>
                        <td>${metricsHtml || `<span class="num">${Number(it.quality_score).toFixed(1)}/100</span>`}</td>
                        <td>${reasonsHtml}</td>
                        <td>
                          <div style="display:flex;gap:6px;">
                            <button class="btn btn-secondary btn-sm" data-trap-review="${escapeHtml(it.symbol)}">Validity</button>
                            <button class="btn btn-secondary btn-sm" data-inspect="${escapeHtml(it.symbol)}">Chart</button>
                          </div>
                        </td>
                      </tr>
                    `;
                  })
                  .join("")
              : `<tr><td colspan="7" style="text-align:center;padding:28px;color:var(--text-secondary);">No blocked traps match current filters.</td></tr>`
          }
        </tbody>
      </table>
    </div>
  `;

  root.querySelector("#t-type").addEventListener("change", (e) => {
    appState.trapFilters.trap_type = e.target.value;
    renderTraps(root);
  });
  root.querySelector("#t-sector").addEventListener("change", (e) => {
    appState.trapFilters.sector = e.target.value;
    renderTraps(root);
  });
  root.querySelector("#t-search").addEventListener("input", (e) => {
    appState.trapFilters.search = e.target.value;
    renderTraps(root);
  });
  root.querySelectorAll("[data-inspect]").forEach((btn) => {
    btn.addEventListener("click", () => navigateTo(`/stock/${btn.getAttribute("data-inspect")}`));
  });
  root.querySelectorAll("[data-trap-review]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sym = btn.getAttribute("data-trap-review");
      const found = data.items.find((it) => it.symbol === sym);
      if (found) launchExecutionReview(found);
    });
  });
}

/* ==================== PAGE 4: PORTFOLIO & WATCHLIST JOURNAL ==================== */
async function renderWatchlist(root) {
  let data;
  try {
    data = await apiFetch("/api/watchlist");
    localStorage.setItem("gemini_swing_watchlist", JSON.stringify(data.items || []));
  } catch (_) {
    const cached = JSON.parse(localStorage.getItem("gemini_swing_watchlist") || "[]");
    data = { count: cached.length, total_pnl_inr: 0, portfolio_summary: null, items: cached };
  }

  const pSum = data.portfolio_summary || {
    active_count: data.items.filter((i) => i.status === "entered").length,
    watching_count: data.items.filter((i) => i.status === "watching").length,
    closed_count: data.items.filter((i) => i.status === "closed").length,
    total_capital_deployed: 0,
    total_open_risk_inr: 0,
    total_pnl_inr: data.total_pnl_inr || 0,
  };

  const filteredItems =
    appState.portfolioTab === "all"
      ? data.items
      : data.items.filter((i) => i.status === appState.portfolioTab);

  const validityBadge = (v) => {
    if (!v || v === "Valid / Active" || v.startsWith("Target")) return "badge-pass";
    if (v === "Closed") return "badge-neutral";
    return "badge-trap";
  };

  root.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">My Portfolio &amp; Watchlist Journal</h1>
        <p class="page-subtitle">Manage executed swing trades, track live setup validity &amp; capital deployed, and monitor P&amp;L in ₹ and R-multiples.</p>
      </div>
      <div class="segmented" aria-label="Portfolio tabs">
        <button class="seg-btn ${appState.portfolioTab === "all" ? "active" : ""}" data-ptab="all">All (${data.count})</button>
        <button class="seg-btn ${appState.portfolioTab === "entered" ? "active" : ""}" data-ptab="entered">My Portfolio (${pSum.active_count})</button>
        <button class="seg-btn ${appState.portfolioTab === "watching" ? "active" : ""}" data-ptab="watching">Watchlist (${pSum.watching_count})</button>
        <button class="seg-btn ${appState.portfolioTab === "closed" ? "active" : ""}" data-ptab="closed">Closed (${pSum.closed_count})</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="card kpi-card">
        <div class="kpi-label">Active Portfolio Positions</div>
        <div class="kpi-value num" style="color:var(--accent-primary);">${pSum.active_count}</div>
        <div class="kpi-sub">${pSum.watching_count} Watching &middot; ${pSum.closed_count} Closed</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Portfolio Capital Deployed</div>
        <div class="kpi-value num">${formatINR(pSum.total_capital_deployed, 0)}</div>
        <div class="kpi-sub">Total exposure in active positions</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Open Portfolio Risk</div>
        <div class="kpi-value num" style="color:var(--status-trap);">${formatINR(pSum.total_open_risk_inr, 0)}</div>
        <div class="kpi-sub">Total rupee risk to Stop-Loss</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Total Portfolio P&amp;L</div>
        <div class="kpi-value num" style="color:${pSum.total_pnl_inr >= 0 ? "var(--status-pass)" : "var(--status-trap)"};">
          ${formatINR(pSum.total_pnl_inr)}
        </div>
        <div class="kpi-sub">Net mark-to-market + realized</div>
      </div>
    </div>

    <div class="card" style="padding:14px 16px;margin-bottom:16px;">
      <form id="wl-add-form" style="display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;">
        <div class="filter-group">
          <label class="filter-label" for="wl-sym">NSE Symbol</label>
          <input id="wl-sym" class="input-ctrl" type="text" required placeholder="e.g. HAL" style="width:120px;text-transform:uppercase;">
        </div>
        <div class="filter-group">
          <label class="filter-label" for="wl-entry">Entry ₹</label>
          <input id="wl-entry" class="input-ctrl num" type="number" step="0.05" placeholder="Optional" style="width:110px;">
        </div>
        <div class="filter-group">
          <label class="filter-label" for="wl-sl">Stop-Loss ₹</label>
          <input id="wl-sl" class="input-ctrl num" type="number" step="0.05" placeholder="Optional" style="width:110px;">
        </div>
        <div class="filter-group">
          <label class="filter-label" for="wl-qty">Shares</label>
          <input id="wl-qty" class="input-ctrl num" type="number" min="0" step="1" value="0" style="width:90px;">
        </div>
        <div class="filter-group" style="flex:1;min-width:200px;">
          <label class="filter-label" for="wl-notes">Trade Notes</label>
          <input id="wl-notes" class="input-ctrl" type="text" placeholder="Thesis, pivot level, catalyst...">
        </div>
        <button type="submit" class="btn btn-primary">+ Add Position / Watch</button>
      </form>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>Stock &amp; Strategy</th>
            <th>Live Validity</th>
            <th>Status</th>
            <th>Entry / SL / Exit ₹</th>
            <th>Qty &amp; Deployed</th>
            <th>P&amp;L (₹) &amp; R</th>
            <th>Reason &amp; Notes</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          ${
            filteredItems.length
              ? filteredItems
                  .map(
                    (it) => `
                  <tr data-wl-id="${it.id}">
                    <td>
                      <a href="/stock/${escapeHtml(it.symbol)}" class="ticker-symbol" data-inspect="${escapeHtml(it.symbol)}">${escapeHtml(it.symbol)}</a>
                      <div class="ticker-meta">${escapeHtml(it.strategy_label)} &middot; CMP ${formatINR(it.current_price)}</div>
                      ${
                        it.strategy_logic
                          ? `<div class="ticker-meta" title="${escapeHtml(it.strategy_logic)}" style="max-width:210px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Logic: ${escapeHtml(it.strategy_logic)}</div>`
                          : ""
                      }
                    </td>
                    <td>
                      <span class="badge ${validityBadge(it.live_validity)}">${escapeHtml(it.live_validity || "Valid / Active")}</span>
                      ${it.validity_snapshot ? `<div class="ticker-meta" style="margin-top:3px;">${escapeHtml(it.validity_snapshot)}</div>` : ""}
                    </td>
                    <td>
                      <select class="select-ctrl wl-field" data-field="status" style="width:105px;">
                        <option value="watching" ${it.status === "watching" ? "selected" : ""}>Watching</option>
                        <option value="entered" ${it.status === "entered" ? "selected" : ""}>Portfolio</option>
                        <option value="closed" ${it.status === "closed" ? "selected" : ""}>Closed</option>
                      </select>
                    </td>
                    <td>
                      <div style="display:flex;flex-direction:column;gap:4px;">
                        <input class="input-ctrl num wl-field" data-field="entry_price" type="number" step="0.05" value="${it.entry_price ?? ""}" placeholder="Entry" style="width:92px;height:28px;">
                        <input class="input-ctrl num wl-field" data-field="stop_loss" type="number" step="0.05" value="${it.stop_loss ?? ""}" placeholder="SL" style="width:92px;height:28px;">
                        <input class="input-ctrl num wl-field" data-field="exit_price" type="number" step="0.05" value="${it.exit_price ?? ""}" placeholder="Exit ₹" style="width:92px;height:28px;">
                      </div>
                    </td>
                    <td>
                      <input class="input-ctrl num wl-field" data-field="quantity" type="number" min="0" step="1" value="${it.quantity}" style="width:74px;height:28px;">
                      <div class="ticker-meta num" style="margin-top:4px;">${formatINR(it.capital_deployed || 0, 0)}</div>
                    </td>
                    <td class="num">
                      <div style="font-weight:700;color:${it.pnl_inr >= 0 ? "var(--status-pass)" : "var(--status-trap)"};">${formatINR(it.pnl_inr)}</div>
                      <div class="ticker-meta">${it.r_multiple >= 0 ? "+" : ""}${Number(it.r_multiple).toFixed(2)}R</div>
                    </td>
                    <td>
                      <input class="input-ctrl wl-field" data-field="notes" type="text" value="${escapeHtml(it.notes)}" style="min-width:180px;">
                      ${
                        it.selection_reason
                          ? `<div class="ticker-meta" style="margin-top:4px;max-width:230px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${escapeHtml(it.selection_reason)}">${escapeHtml(it.selection_reason)}</div>`
                          : ""
                      }
                    </td>
                    <td>
                      <div style="display:flex;flex-direction:column;gap:5px;">
                        <button class="btn btn-primary btn-sm" data-wl-save="${it.id}">Save</button>
                        ${
                          it.status === "entered"
                            ? `<button class="btn btn-secondary btn-sm" data-wl-close="${it.id}" data-cmp="${it.current_price ?? it.entry_price ?? ""}">Close Trade</button>`
                            : ""
                        }
                        <button class="btn btn-danger-outline btn-sm" data-wl-del="${it.id}">Delete</button>
                      </div>
                    </td>
                  </tr>
                `
                  )
                  .join("")
              : `<tr><td colspan="8" style="text-align:center;padding:28px;color:var(--text-secondary);">No items in this portfolio tab yet. Select a trade for execution from the Dashboard.</td></tr>`
          }
        </tbody>
      </table>
    </div>
  `;

  root.querySelectorAll("[data-ptab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appState.portfolioTab = btn.getAttribute("data-ptab");
      renderWatchlist(root);
    });
  });

  root.querySelector("#wl-add-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const sym = root.querySelector("#wl-sym").value.trim().toUpperCase();
    const entry = root.querySelector("#wl-entry").value;
    const sl = root.querySelector("#wl-sl").value;
    const qty = Number(root.querySelector("#wl-qty").value || 0);
    const notes = root.querySelector("#wl-notes").value;
    if (qty > 0 && entry && sl) {
      await executeTradeToPortfolio({
        symbol: sym,
        entry_price: Number(entry),
        stop_loss: Number(sl),
        quantity: qty,
        notes,
      });
    } else {
      await quickAddWatchlist({
        symbol: sym,
        status: qty > 0 ? "entered" : "watching",
        entry_price: entry ? Number(entry) : null,
        stop_loss: sl ? Number(sl) : null,
        quantity: qty,
        notes,
      });
    }
    renderWatchlist(root);
  });

  root.querySelectorAll("[data-inspect]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.preventDefault();
      navigateTo(`/stock/${el.getAttribute("data-inspect")}`);
    });
  });

  root.querySelectorAll("[data-wl-save]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-wl-save");
      const tr = root.querySelector(`tr[data-wl-id="${id}"]`);
      const payload = {};
      tr.querySelectorAll(".wl-field").forEach((inp) => {
        const f = inp.getAttribute("data-field");
        if (f === "status" || f === "notes") {
          payload[f] = inp.value;
        } else if (f === "quantity") {
          payload[f] = Number(inp.value || 0);
        } else {
          payload[f] = inp.value === "" ? null : Number(inp.value);
        }
      });
      await apiFetch(`/api/watchlist/${id}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      showToast("Portfolio / journal entry updated");
      renderWatchlist(root);
    });
  });

  root.querySelectorAll("[data-wl-close]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-wl-close");
      const tr = root.querySelector(`tr[data-wl-id="${id}"]`);
      const exitInput = tr.querySelector('.wl-field[data-field="exit_price"]');
      const cmp = btn.getAttribute("data-cmp");
      const exitPx = exitInput.value ? Number(exitInput.value) : (cmp ? Number(cmp) : null);
      await apiFetch(`/api/watchlist/${id}`, {
        method: "PUT",
        body: JSON.stringify({ status: "closed", exit_price: exitPx }),
      });
      showToast("Trade closed & P&L realized");
      renderWatchlist(root);
    });
  });

  root.querySelectorAll("[data-wl-del]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-wl-del");
      await apiFetch(`/api/watchlist/${id}`, { method: "DELETE" });
      showToast("Removed from Portfolio / Watchlist");
      renderWatchlist(root);
    });
  });
}

/* ==================== PAGE 5: SCANNER RULES & SETTINGS ==================== */
async function renderSettings(root) {
  const cfg = await apiFetch("/api/settings");

  root.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Scanner Rules &amp; Anti-Trap Thresholds</h1>
        <p class="page-subtitle">Customize NSE universe coverage, recency limits, liquidity floors, and 7-gate anti-trap rules.</p>
      </div>
      <button class="btn btn-secondary" id="btn-reset-settings">Reset to Institutional Defaults</button>
    </div>

    <form id="settings-form" class="settings-grid">
      <div class="card" style="padding:18px;">
        <h3 style="margin:0 0 14px;font-size:15px;">Universe &amp; Liquidity Screening</h3>

        <div class="field-group">
          <label class="field-label" for="cfg-universe">NSE Equity Universe</label>
          <select id="cfg-universe" class="select-ctrl">
            <option value="Nifty 50" ${cfg.universe === "Nifty 50" ? "selected" : ""}>Nifty 50</option>
            <option value="Nifty 200" ${cfg.universe === "Nifty 200" ? "selected" : ""}>Nifty 200</option>
            <option value="Nifty 500" ${cfg.universe === "Nifty 500" ? "selected" : ""}>Nifty 500 (Default)</option>
            <option value="Custom Ticker List" ${cfg.universe === "Custom Ticker List" ? "selected" : ""}>Custom Ticker List</option>
          </select>
        </div>

        <div class="field-group">
          <label class="field-label" for="cfg-custom">Custom NSE Tickers (Comma-separated)</label>
          <input id="cfg-custom" class="input-ctrl" type="text" placeholder="BEL, HAL, COFORGE, TRENT" value="${escapeHtml(cfg.custom_tickers)}">
          <span class="field-hint">Used when Universe is set to Custom Ticker List.</span>
        </div>

        <div class="field-group">
          <label class="field-label" for="cfg-turnover">Min 20-Day Avg Daily Turnover (₹ Cr)</label>
          <input id="cfg-turnover" class="input-ctrl num" type="number" step="1" min="1" value="${cfg.min_avg_turnover_cr}">
        </div>

        <div class="field-group">
          <label class="field-label" for="cfg-price">Min Stock Price (₹)</label>
          <input id="cfg-price" class="input-ctrl num" type="number" step="5" min="10" value="${cfg.min_price}">
        </div>

        <div class="field-group">
          <label class="field-label" for="cfg-age">Max Signal Age (Trading Sessions: 1–3)</label>
          <input id="cfg-age" class="input-ctrl num" type="number" min="1" max="5" step="1" value="${cfg.max_signal_age}">
          <span class="field-hint">Setups older than this window are excluded by the Recency Gate.</span>
        </div>
      </div>

      <div class="card" style="padding:18px;">
        <h3 style="margin:0 0 14px;font-size:15px;">Anti-Trap &amp; Extension Thresholds</h3>

        <div class="calc-grid">
          <div class="field-group">
            <label class="field-label" for="cfg-vol">Min Volume Multiplier (x 20-DMA)</label>
            <input id="cfg-vol" class="input-ctrl num" type="number" step="0.1" min="1.0" value="${cfg.min_volume_mult}">
          </div>
          <div class="field-group">
            <label class="field-label" for="cfg-deliv">Min NSE Delivery %</label>
            <input id="cfg-deliv" class="input-ctrl num" type="number" step="1" min="10" max="90" value="${cfg.min_delivery_pct}">
          </div>
          <div class="field-group">
            <label class="field-label" for="cfg-wick">Max Upper Wick %</label>
            <input id="cfg-wick" class="input-ctrl num" type="number" step="1" min="10" max="60" value="${cfg.max_upper_wick_pct}">
          </div>
          <div class="field-group">
            <label class="field-label" for="cfg-ext-atr">Max Extension (x ATR14)</label>
            <input id="cfg-ext-atr" class="input-ctrl num" type="number" step="0.1" min="0.5" max="3.0" value="${cfg.max_extension_atr}">
          </div>
          <div class="field-group">
            <label class="field-label" for="cfg-rsi-min">RSI(14) Sweet-Spot Min</label>
            <input id="cfg-rsi-min" class="input-ctrl num" type="number" step="1" min="30" max="65" value="${cfg.rsi_min}">
          </div>
          <div class="field-group">
            <label class="field-label" for="cfg-rsi-max">RSI(14) Sweet-Spot Max</label>
            <input id="cfg-rsi-max" class="input-ctrl num" type="number" step="1" min="60" max="85" value="${cfg.rsi_max}">
          </div>
        </div>

        <div class="field-group">
          <label class="field-label" for="cfg-ext-pct">Max Extension Above Pivot (%)</label>
          <input id="cfg-ext-pct" class="input-ctrl num" type="number" step="0.5" min="1.0" max="12.0" value="${cfg.max_extension_pct}">
        </div>

        <button type="submit" class="btn btn-primary" style="width:100%;margin-top:8px;">
          Save Rules &amp; Re-Run Screener
        </button>
      </div>
    </form>
  `;

  root.querySelector("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      universe: root.querySelector("#cfg-universe").value,
      custom_tickers: root.querySelector("#cfg-custom").value,
      min_avg_turnover_cr: Number(root.querySelector("#cfg-turnover").value),
      min_price: Number(root.querySelector("#cfg-price").value),
      max_signal_age: Number(root.querySelector("#cfg-age").value),
      min_volume_mult: Number(root.querySelector("#cfg-vol").value),
      min_delivery_pct: Number(root.querySelector("#cfg-deliv").value),
      max_upper_wick_pct: Number(root.querySelector("#cfg-wick").value),
      rsi_min: Number(root.querySelector("#cfg-rsi-min").value),
      rsi_max: Number(root.querySelector("#cfg-rsi-max").value),
      max_extension_atr: Number(root.querySelector("#cfg-ext-atr").value),
      max_extension_pct: Number(root.querySelector("#cfg-ext-pct").value),
    };
    await apiFetch("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    await apiFetch("/api/scan/run", { method: "POST", body: JSON.stringify({ mode: "live" }) });
    await refreshHeaderRegime();
    showToast("Rules saved & live universe re-scanned");
    navigateTo("/");
  });

  root.querySelector("#btn-reset-settings").addEventListener("click", async () => {
    await apiFetch("/api/settings/reset", { method: "POST" });
    await apiFetch("/api/scan/run", { method: "POST", body: JSON.stringify({ mode: "live" }) });
    await refreshHeaderRegime();
    showToast("Reset to default institutional presets");
    renderSettings(root);
  });
}

/* ==================== ROUTER & GLOBAL INTERACTIONS ==================== */
async function renderRoute() {
  if (appState.chartDestroy) {
    appState.chartDestroy();
    appState.chartDestroy = null;
  }

  const pathname = window.location.pathname || "/";
  updateActiveNav(pathname);

  const root = document.getElementById("app-root");
  root.innerHTML = `<div class="card" style="padding:36px;text-align:center;color:var(--text-secondary);">Loading Gemini Swing Setup...</div>`;

  try {
    if (pathname === "/traps") {
      await renderTraps(root);
    } else if (pathname === "/watchlist") {
      await renderWatchlist(root);
    } else if (pathname === "/lab") {
      await renderMlLab(root, { apiFetch, navigateTo, showToast });
    } else if (pathname === "/smc") {
      await renderSmcPage(root, { apiFetch, navigateTo, launchExecutionReview });
    } else if (pathname === "/index") {
      await renderIndexPage(root, {
        apiFetch,
        showToast,
        chartToggles: appState.chartToggles,
        onSetChartDestroy: (fn) => {
          if (appState.chartDestroy) appState.chartDestroy();
          appState.chartDestroy = fn;
        },
      });
    } else if (pathname === "/settings") {
      await renderSettings(root);
    } else if (pathname.startsWith("/stock/")) {
      const sym = decodeURIComponent(pathname.replace("/stock/", "").split("/")[0]);
      await renderStockDetail(root, sym);
    } else {
      await renderDashboard(root);
    }
  } catch (err) {
    root.innerHTML = `
      <div class="card" style="padding:28px;color:var(--status-trap);">
        <strong>Error loading view:</strong> ${escapeHtml(err.message)}
      </div>
    `;
  }
}

function initGlobalControls() {
  document.querySelectorAll("[data-route]").forEach((link) => {
    link.addEventListener("click", (e) => {
      e.preventDefault();
      navigateTo(link.getAttribute("data-route"));
    });
  });

  window.addEventListener("popstate", renderRoute);

  // Quick NSE symbol search
  const searchInput = document.getElementById("global-search");
  const dropdown = document.getElementById("search-dropdown");
  let searchTimer = null;

  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const q = searchInput.value.trim();
    if (!q) {
      dropdown.classList.remove("open");
      return;
    }
    searchTimer = setTimeout(async () => {
      const res = await apiFetch(`/api/stocks/search?q=${encodeURIComponent(q)}`);
      if (!res.items.length) {
        dropdown.innerHTML = `<div class="search-item"><span style="color:var(--text-muted);">No matching NSE symbols</span></div>`;
      } else {
        dropdown.innerHTML = res.items
          .map(
            (it) => `
            <div class="search-item" data-pick-sym="${escapeHtml(it.symbol)}">
              <div>
                <div style="font-weight:700;">${escapeHtml(it.symbol)}</div>
                <div style="font-size:11px;color:var(--text-muted);">${escapeHtml(it.name)}</div>
              </div>
              <span class="badge ${badgeClassForStatus(it.status)}">${escapeHtml(it.status)}</span>
            </div>
          `
          )
          .join("");
      }
      dropdown.classList.add("open");
      dropdown.querySelectorAll("[data-pick-sym]").forEach((el) => {
        el.addEventListener("click", () => {
          const sym = el.getAttribute("data-pick-sym");
          dropdown.classList.remove("open");
          searchInput.value = "";
          navigateTo(`/stock/${sym}`);
        });
      });
    }, 150);
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-wrap")) {
      dropdown.classList.remove("open");
    }
  });

  // Run Live Scan button
  const scanBtn = document.getElementById("btn-run-scan");
  scanBtn.addEventListener("click", async () => {
    scanBtn.disabled = true;
    const origText = scanBtn.textContent;
    scanBtn.textContent = "Scanning NSE...";
    try {
      const res = await apiFetch("/api/scan/run", {
        method: "POST",
        body: JSON.stringify({ mode: "live" }),
      });
      await refreshHeaderRegime();
      showToast(`Live Scan complete: ${res.qualified_count} qualified, ${res.trap_count} traps blocked`);
      await renderRoute();
    } catch (err) {
      showToast(`Scan error: ${err.message}`);
    } finally {
      scanBtn.disabled = false;
      scanBtn.textContent = origText;
    }
  });
}

(async function bootstrap() {
  initGlobalControls();
  await refreshHeaderRegime();
  await renderRoute();
})();
