/**
 * Smart Money Concepts (SMC) Tab (/smc):
 * Dedicated scanner & trade suggestions based on Bullish Order Blocks, Market Structure Shift (MSS),
 * Liquidity Sweeps, Fair Value Gaps (FVG), and Fibonacci Gaussian HPZ confluence.
 */

import { escapeHtml, formatINR, formatPct, scoreColor } from "./formatters.js";

function gradeBadge(grade) {
  return grade === "Prime SMC" ? "badge-pass" : "badge-warn";
}

export async function renderSmcPage(root, { apiFetch, navigateTo, launchExecutionReview }, forceRefresh = false) {
  const state = root._smcState || {
    pattern: "All",
    grade: "All",
    min_hpz: 55,
    sector: "All",
    search: "",
  };
  root._smcState = state;

  const data = await apiFetch(`/api/smc/setups${forceRefresh ? "?refresh=true" : ""}`);
  const allItems = data.items || [];
  const bySym = new Map(allItems.map((it) => [it.symbol, it]));

  const patternOpts = ["All", ...(data.patterns || [])]
    .map((p) => `<option value="${escapeHtml(p)}" ${state.pattern === p ? "selected" : ""}>${escapeHtml(p)}</option>`)
    .join("");
  const sectorOpts = ["All", ...(data.sectors || [])]
    .map((s) => `<option value="${escapeHtml(s)}" ${state.sector === s ? "selected" : ""}>${escapeHtml(s)}</option>`)
    .join("");

  root.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:10px;margin-bottom:14px;">
      <div>
        <h1 class="page-title" style="margin:0;">Smart Money Concepts (SMC) Trade Suggestions</h1>
        <p class="page-subtitle" style="margin-top:2px;">
          Bullish Order Blocks, Market Structure Shifts (MSS), Liquidity Sweeps, Fair Value Gaps &amp; Fibonacci HPZ confluence across ${Number(data.total_universe || 0)} NSE stocks &middot; ${escapeHtml(data.synced_at_ist || "")}
        </p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" id="btn-smc-refresh">Refresh SMC Scan</button>
    </div>

    <div class="kpi-grid">
      <div class="card kpi-card">
        <div class="kpi-label">SMC Setups Detected</div>
        <div class="kpi-value num">${Number(data.total_smc || 0)}</div>
        <div class="kpi-sub">Showing <span id="smc-shown-count" class="num">${allItems.length}</span> matching filters</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Prime SMC (HPZ &ge; 68)</div>
        <div class="kpi-value num" style="color:var(--status-pass);">${Number(data.prime_count || 0)}</div>
        <div class="kpi-sub">OB + Fib + Volume alignment</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Order Block + MSS</div>
        <div class="kpi-value num" style="color:var(--accent-blue);">${Number(data.mss_count || 0)}</div>
        <div class="kpi-sub">Confirmed structure break</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Liquidity Sweeps / FVGs</div>
        <div class="kpi-value num" style="color:var(--status-warn);">${Number(data.sweep_fvg_count || 0)}</div>
        <div class="kpi-sub">Stop-hunts &amp; imbalances</div>
      </div>
    </div>

    <div class="filter-bar">
      <div class="filter-group">
        <label class="filter-label" for="smc-pattern">SMC Pattern</label>
        <select id="smc-pattern" class="select-ctrl">${patternOpts}</select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smc-grade">Conviction Grade</label>
        <select id="smc-grade" class="select-ctrl">
          <option value="All" ${state.grade === "All" ? "selected" : ""}>All Grades</option>
          <option value="Prime SMC" ${state.grade === "Prime SMC" ? "selected" : ""}>Prime SMC Only</option>
          <option value="Developing SMC" ${state.grade === "Developing SMC" ? "selected" : ""}>Developing SMC</option>
        </select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smc-hpz">Min HPZ Score</label>
        <select id="smc-hpz" class="select-ctrl">
          <option value="55" ${Number(state.min_hpz) === 55 ? "selected" : ""}>55+ (Standard)</option>
          <option value="65" ${Number(state.min_hpz) === 65 ? "selected" : ""}>65+ (Strong)</option>
          <option value="75" ${Number(state.min_hpz) === 75 ? "selected" : ""}>75+ (High Confluence)</option>
        </select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smc-sector">Sector</label>
        <select id="smc-sector" class="select-ctrl">${sectorOpts}</select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smc-search">Filter Symbol</label>
        <input id="smc-search" class="select-ctrl" type="search" value="${escapeHtml(state.search)}" placeholder="e.g. RELIANCE">
      </div>
    </div>

    <div class="card" style="padding:0;overflow:hidden;">
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Stock</th>
              <th>SMC Pattern &amp; Grade</th>
              <th>SMC / HPZ Score</th>
              <th>OB / FVG &amp; Fib Zone</th>
              <th>CMP</th>
              <th>Stop-Loss</th>
              <th>Target 1 (2R)</th>
              <th>Vol &amp; Delivery</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody id="smc-tbody"></tbody>
        </table>
      </div>
    </div>
  `;

  function applyClientFilters() {
    const q = (state.search || "").trim().toLowerCase();
    const minHpz = Number(state.min_hpz || 55);
    const filtered = allItems.filter((it) => {
      if (state.pattern !== "All" && it.smc_pattern !== state.pattern) return false;
      if (state.grade !== "All" && it.smc_grade !== state.grade) return false;
      if (minHpz > 55 && Number(it.hpz_score || 0) < minHpz) return false;
      if (state.sector !== "All" && (it.sector || "").toLowerCase() !== state.sector.toLowerCase()) return false;
      if (q && !it.symbol.toLowerCase().includes(q) && !(it.name || "").toLowerCase().includes(q)) return false;
      return true;
    });

    const countEl = root.querySelector("#smc-shown-count");
    if (countEl) countEl.textContent = String(filtered.length);

    const tbody = root.querySelector("#smc-tbody");
    if (!tbody) return;

    tbody.innerHTML = filtered.length
      ? filtered
          .map((it) => {
            const hpz = it.hpz || {};
            const chgCls = Number(it.change_pct || 0) >= 0 ? "val-pos" : "val-neg";
            const fibLbl = hpz.matched_fib_ratio
              ? `Fib ${escapeHtml(hpz.matched_fib_ratio)} (${formatINR(hpz.matched_fib_price)})`
              : "&mdash;";
            const obZone = `${formatINR(it.zone_low)} – ${formatINR(it.zone_high)}`;
            return `
              <tr>
                <td>
                  <a href="/stock/${encodeURIComponent(it.symbol)}" class="smc-sym-link" data-sym="${escapeHtml(it.symbol)}" style="font-weight:700;color:var(--accent-blue);text-decoration:none;">
                    ${escapeHtml(it.symbol)}
                  </a>
                  <div class="text-muted" style="font-size:11px;">${escapeHtml(it.sector)}</div>
                </td>
                <td>
                  <span class="badge badge-blue">${escapeHtml(it.smc_pattern)}</span>
                  <div style="margin-top:4px;">
                    <span class="badge ${gradeBadge(it.smc_grade)}">${escapeHtml(it.smc_grade)}</span>
                  </div>
                </td>
                <td class="num" style="font-weight:700;color:${scoreColor(it.smc_score)};">
                  ${Number(it.smc_score).toFixed(1)}
                  <div class="text-muted" style="font-size:11px;font-weight:500;">HPZ ${Number(it.hpz_score).toFixed(0)}/100</div>
                </td>
                <td class="num" style="font-size:12px;">
                  <div>${obZone}</div>
                  <div class="text-muted" style="font-size:11px;">${fibLbl}</div>
                </td>
                <td class="num">
                  <strong>${formatINR(it.close)}</strong>
                  <div class="${chgCls}" style="font-size:11px;">${formatPct(it.change_pct)}</div>
                </td>
                <td class="num">
                  <span style="color:var(--status-trap);font-weight:600;">${formatINR(it.stop_loss)}</span>
                  <div class="text-muted" style="font-size:11px;">-${Number(it.risk_pct).toFixed(1)}%</div>
                </td>
                <td class="num">
                  <span style="color:var(--status-pass);font-weight:600;">${formatINR(it.target_1)}</span>
                  <div class="text-muted" style="font-size:11px;">+${Number(it.target_1_pct).toFixed(1)}% (2R)</div>
                </td>
                <td class="num">
                  <div>${Number(it.volume_ratio).toFixed(2)}x</div>
                  <div class="text-muted" style="font-size:11px;">Deliv ${Number(it.delivery_pct).toFixed(0)}%</div>
                </td>
                <td style="white-space:nowrap;">
                  <button type="button" class="btn btn-secondary btn-sm smc-chart-btn" data-sym="${escapeHtml(it.symbol)}">Chart</button>
                  <button type="button" class="btn btn-primary btn-sm smc-exec-btn" data-sym="${escapeHtml(it.symbol)}">Review</button>
                </td>
              </tr>
            `;
          })
          .join("")
      : `
        <tr>
          <td colspan="9" style="text-align:center;padding:30px;color:var(--text-secondary);">
            No Smart Money Concepts setups match your current filters. Lower Min HPZ Score or set Pattern/Grade to All.
          </td>
        </tr>
      `;

    tbody.querySelectorAll(".smc-sym-link, .smc-chart-btn").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.preventDefault();
        const sym = el.getAttribute("data-sym");
        if (sym) navigateTo(`/stock/${encodeURIComponent(sym)}`);
      });
    });

    tbody.querySelectorAll(".smc-exec-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sym = btn.getAttribute("data-sym");
        const setup = bySym.get(sym);
        if (setup) launchExecutionReview(setup);
      });
    });
  }

  root.querySelector("#smc-pattern")?.addEventListener("change", (e) => {
    state.pattern = e.target.value;
    applyClientFilters();
  });
  root.querySelector("#smc-grade")?.addEventListener("change", (e) => {
    state.grade = e.target.value;
    applyClientFilters();
  });
  root.querySelector("#smc-hpz")?.addEventListener("change", (e) => {
    state.min_hpz = Number(e.target.value);
    applyClientFilters();
  });
  root.querySelector("#smc-sector")?.addEventListener("change", (e) => {
    state.sector = e.target.value;
    applyClientFilters();
  });
  root.querySelector("#smc-search")?.addEventListener("input", (e) => {
    state.search = e.target.value;
    applyClientFilters();
  });
  root.querySelector("#btn-smc-refresh")?.addEventListener("click", () => {
    renderSmcPage(root, { apiFetch, navigateTo, launchExecutionReview }, true);
  });

  applyClientFilters();
}
