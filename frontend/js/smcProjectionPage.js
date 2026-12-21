/**
 * Smart Money Projection Success Rate Tab (/smc-success):
 * Tracks every auto-executed Prime SMC trade (live + historical backfill),
 * computes Win Rate, > +1% Move Ratio, T1 Hit Rate, Expectancy (R), and Pattern Breakdown.
 */

import { escapeHtml, formatINR, formatPct } from "./formatters.js";

function outcomeBadge(status) {
  if (status === "WIN_T1" || status === "PARTIAL_1R_BE") return "badge-pass";
  if (status === "LOSS_SL") return "badge-trap";
  if (status === "TIME_EXIT") return "badge-warn";
  return "badge-blue";
}

export async function renderSmcProjectionPage(root, { apiFetch, navigateTo, showToast }) {
  const state = root._smcProjState || {
    source: "All",
    outcome: "All",
    pattern: "All",
    search: "",
  };
  root._smcProjState = state;

  const data = await apiFetch("/api/smc/projection");
  const allTrades = data.trades || [];

  const patternRowsHtml = (data.by_pattern || [])
    .map(
      (p) => `
      <tr>
        <td><strong>${escapeHtml(p.pattern)}</strong></td>
        <td class="num">${Number(p.total)}</td>
        <td class="num">${Number(p.closed)}</td>
        <td class="num">${Number(p.wins)}</td>
        <td class="num" style="font-weight:700;color:${p.win_rate_pct >= 50 ? "var(--status-pass)" : "var(--status-trap)"};">${Number(p.win_rate_pct).toFixed(1)}%</td>
        <td class="num" style="font-weight:700;color:var(--accent-blue);">${Number(p.moved_1pct_rate_pct).toFixed(1)}%</td>
        <td class="num">${Number(p.t1_hits)}</td>
        <td class="num">${Number(p.sl_hits)}</td>
        <td class="num" style="font-weight:700;color:${p.avg_r >= 0 ? "var(--status-pass)" : "var(--status-trap)"};">${p.avg_r >= 0 ? "+" : ""}${Number(p.avg_r).toFixed(2)}R</td>
      </tr>
    `
    )
    .join("");

  const patterns = Array.from(new Set(allTrades.map((t) => t.smc_pattern))).sort();
  const patternOpts = ["All", ...patterns]
    .map((p) => `<option value="${escapeHtml(p)}" ${state.pattern === p ? "selected" : ""}>${escapeHtml(p)}</option>`)
    .join("");

  root.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:10px;margin-bottom:14px;">
      <div>
        <h1 class="page-title" style="margin:0;">Smart Money Projection Success Rate</h1>
        <p class="page-subtitle" style="margin-top:2px;">
          Auto-executed <strong>Prime SMC</strong> paper trades &amp; historical Nifty 500 backfill (50% partial at +1.0R &amp; breakeven trail)
        </p>
      </div>
      <button type="button" class="btn btn-primary btn-sm" id="btn-smc-proj-sync">Scan, Auto-Execute &amp; Refresh Outcomes</button>
    </div>

    <div class="kpi-grid">
      <div class="card kpi-card">
        <div class="kpi-label">Prime SMC Win Rate</div>
        <div class="kpi-value num" style="color:${Number(data.win_rate_pct) >= 50 ? "var(--status-pass)" : "var(--status-warn)"};">${Number(data.win_rate_pct || 0).toFixed(1)}%</div>
        <div class="kpi-sub">${Number(data.win_count || 0)} wins / ${Number(data.closed_count || 0)} closed (${Number(data.open_count || 0)} open)</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Moved &gt; +1% Post-Entry</div>
        <div class="kpi-value num" style="color:var(--accent-blue);">${Number(data.moved_1pct_rate_pct || 0).toFixed(1)}%</div>
        <div class="kpi-sub">${Number(data.moved_1pct_count || 0)} / ${Number(data.tracked_post_count || 0)} tracked (Avg Peak +${Number(data.avg_peak_pct || 0).toFixed(2)}%)</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Expectancy &amp; Profit Factor</div>
        <div class="kpi-value num" style="color:${Number(data.avg_realized_r) >= 0 ? "var(--status-pass)" : "var(--status-trap)"};">${Number(data.avg_realized_r) >= 0 ? "+" : ""}${Number(data.avg_realized_r || 0).toFixed(2)}R</div>
        <div class="kpi-sub">Profit Factor: ${Number(data.profit_factor || 0).toFixed(2)} &middot; T1 Hits: ${Number(data.t1_win_count || 0)}</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Auto-Executed Trades</div>
        <div class="kpi-value num">${Number(data.total_trades || 0)}</div>
        <div class="kpi-sub">Live Auto: ${Number(data.live_auto_count || 0)} &middot; Backfill: ${Number(data.backfill_count || 0)}</div>
      </div>
    </div>

    <div class="card" style="padding:16px;margin-bottom:16px;">
      <h2 style="margin:0 0 10px;font-size:15px;font-weight:700;">Success Rate by SMC Pattern</h2>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>SMC Pattern</th>
              <th>Total</th>
              <th>Closed</th>
              <th>Wins</th>
              <th>Win Rate</th>
              <th>Moved &gt; +1%</th>
              <th>Target 1</th>
              <th>SL Hits</th>
              <th>Avg R</th>
            </tr>
          </thead>
          <tbody>${patternRowsHtml || '<tr><td colspan="9" style="text-align:center;padding:16px;">No data yet.</td></tr>'}</tbody>
        </table>
      </div>
    </div>

    <div class="filter-bar">
      <div class="filter-group">
        <label class="filter-label" for="smcp-source">Source</label>
        <select id="smcp-source" class="select-ctrl">
          <option value="All" ${state.source === "All" ? "selected" : ""}>All Sources</option>
          <option value="live_auto" ${state.source === "live_auto" ? "selected" : ""}>Live Auto-Executed</option>
          <option value="historical_backfill" ${state.source === "historical_backfill" ? "selected" : ""}>Historical Backfill</option>
        </select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smcp-outcome">Outcome</label>
        <select id="smcp-outcome" class="select-ctrl">
          <option value="All" ${state.outcome === "All" ? "selected" : ""}>All Outcomes</option>
          <option value="OPEN" ${state.outcome === "OPEN" ? "selected" : ""}>OPEN</option>
          <option value="WIN_T1" ${state.outcome === "WIN_T1" ? "selected" : ""}>WIN_T1</option>
          <option value="PARTIAL_1R_BE" ${state.outcome === "PARTIAL_1R_BE" ? "selected" : ""}>PARTIAL_1R_BE</option>
          <option value="TIME_EXIT" ${state.outcome === "TIME_EXIT" ? "selected" : ""}>TIME_EXIT</option>
          <option value="LOSS_SL" ${state.outcome === "LOSS_SL" ? "selected" : ""}>LOSS_SL</option>
        </select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smcp-pattern">Pattern</label>
        <select id="smcp-pattern" class="select-ctrl">${patternOpts}</select>
      </div>
      <div class="filter-group">
        <label class="filter-label" for="smcp-search">Filter Symbol</label>
        <input id="smcp-search" class="select-ctrl" type="search" value="${escapeHtml(state.search)}" placeholder="e.g. MGL">
      </div>
    </div>

    <div class="card" style="padding:0;overflow:hidden;">
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Stock &amp; Date</th>
              <th>Pattern &amp; Source</th>
              <th>HPZ / Score</th>
              <th>Entry &rarr; Latest ₹</th>
              <th>SL / Target 1</th>
              <th>Peak % (&gt;+1%)</th>
              <th>Realized R</th>
              <th>Outcome</th>
            </tr>
          </thead>
          <tbody id="smcp-tbody"></tbody>
        </table>
      </div>
    </div>
  `;

  function applyFilters() {
    const q = (state.search || "").trim().toLowerCase();
    const filtered = allTrades.filter((t) => {
      if (state.source !== "All" && t.source !== state.source) return false;
      if (state.outcome !== "All" && t.outcome_status !== state.outcome) return false;
      if (state.pattern !== "All" && t.smc_pattern !== state.pattern) return false;
      if (q && !t.symbol.toLowerCase().includes(q) && !(t.name || "").toLowerCase().includes(q)) return false;
      return true;
    });

    const tbody = root.querySelector("#smcp-tbody");
    if (!tbody) return;
    tbody.innerHTML = filtered.length
      ? filtered
          .slice(0, 150)
          .map((t) => {
            const retCls = t.realized_r > 0 ? "val-pos" : t.realized_r < 0 ? "val-neg" : "";
            return `
              <tr>
                <td>
                  <a href="/stock/${encodeURIComponent(t.symbol)}" class="smcp-sym" data-sym="${escapeHtml(t.symbol)}" style="font-weight:700;color:var(--accent-blue);text-decoration:none;">${escapeHtml(t.symbol)}</a>
                  <div class="text-muted num" style="font-size:11px;">${escapeHtml(t.trigger_date)} &middot; ${escapeHtml(t.sector)}</div>
                </td>
                <td>
                  <span class="badge badge-blue">${escapeHtml(t.smc_pattern)}</span>
                  <div class="text-muted" style="font-size:11px;margin-top:3px;">${t.source === "live_auto" ? "Live Auto" : "Backfill"}</div>
                </td>
                <td class="num">
                  <strong>${Number(t.hpz_score).toFixed(0)}</strong>
                  <div class="text-muted" style="font-size:11px;">Score ${Number(t.smc_score).toFixed(0)}</div>
                </td>
                <td class="num">
                  <div>${formatINR(t.entry_price)} &rarr; <strong>${formatINR(t.latest_close)}</strong></div>
                  <div class="${Number(t.return_pct) >= 0 ? "val-pos" : "val-neg"}" style="font-size:11px;">${formatPct(t.return_pct)}</div>
                </td>
                <td class="num" style="font-size:12px;">
                  <div style="color:var(--status-trap);">SL ${formatINR(t.stop_loss)}</div>
                  <div style="color:var(--status-pass);">T1 ${formatINR(t.target_1)}</div>
                </td>
                <td class="num">
                  <strong class="${t.moved_1pct ? "val-pos" : ""}">${formatPct(t.peak_pct)}</strong>
                  <div class="text-muted" style="font-size:11px;">${t.moved_1pct ? "Hit > +1%" : t.bars_tracked > 0 ? "< +1%" : "Pending"}</div>
                </td>
                <td class="num ${retCls}" style="font-weight:700;">
                  ${t.realized_r >= 0 ? "+" : ""}${Number(t.realized_r).toFixed(2)}R
                </td>
                <td>
                  <span class="badge ${outcomeBadge(t.outcome_status)}">${escapeHtml(t.outcome_status)}</span>
                </td>
              </tr>
            `;
          })
          .join("")
      : `<tr><td colspan="8" style="text-align:center;padding:28px;color:var(--text-secondary);">No trades match your filters.</td></tr>`;

    tbody.querySelectorAll(".smcp-sym").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.preventDefault();
        const sym = el.getAttribute("data-sym");
        if (sym) navigateTo(`/stock/${encodeURIComponent(sym)}`);
      });
    });
  }

  root.querySelector("#smcp-source")?.addEventListener("change", (e) => {
    state.source = e.target.value;
    applyFilters();
  });
  root.querySelector("#smcp-outcome")?.addEventListener("change", (e) => {
    state.outcome = e.target.value;
    applyFilters();
  });
  root.querySelector("#smcp-pattern")?.addEventListener("change", (e) => {
    state.pattern = e.target.value;
    applyFilters();
  });
  root.querySelector("#smcp-search")?.addEventListener("input", (e) => {
    state.search = e.target.value;
    applyFilters();
  });

  root.querySelector("#btn-smc-proj-sync")?.addEventListener("click", async () => {
    const btn = root.querySelector("#btn-smc-proj-sync");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Scanning & Updating...";
    }
    try {
      const res = await apiFetch("/api/smc/projection/sync", { method: "POST" });
      if (showToast) {
        showToast(
          `Synced SMC: +${res.live_auto_executed} live auto-executed, ${res.open_refreshed} open updated.`
        );
      }
      await renderSmcProjectionPage(root, { apiFetch, navigateTo, showToast });
    } catch (err) {
      if (showToast) showToast(`Sync failed: ${err.message}`);
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Scan, Auto-Execute & Refresh Outcomes";
      }
    }
  });

  applyFilters();
}
