/**
 * ML Edge & Calibration Lab (/lab):
 * Historical 499-stock signal backfill, Purged Walk-Forward ML validation,
 * Counterfactual 7-Gate Trap Effectiveness Audit, Feature Attribution, and
 * Guarded Score Weight Promotion / Rollback.
 */

import { escapeHtml, formatINR, formatPct } from "./formatters.js";

const PILLAR_LABELS = {
  candle_quality: "Candle & Close Quality",
  volume_delivery: "Volume & NSE Delivery",
  follow_through_tightness: "Follow-Through & Tightness",
  relative_strength: "Relative Strength vs Nifty",
  overhead_clearance: "Overhead Clearance (R:R)",
  momentum_health: "Momentum Health (RSI/Trend)",
};

export async function renderMlLab(root, { apiFetch, navigateTo, showToast }) {
  const data = await apiFetch("/api/ml/overview");
  const ds = data.dataset || { total: 0, closed: 0, open: 0, qualified: 0, traps: 0 };
  const active = data.active_model;
  const focus = active || data.latest_model;

  root.innerHTML = `
    <div class="page-header">
      <div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <h1 class="page-title" style="margin:0;">ML Edge &amp; Calibration Lab</h1>
          <span class="badge ${active ? "badge-pass" : "badge-neutral"}">
            ${active ? `Active Model: ${escapeHtml(active.version_tag)}` : "Rule-Based Baseline Active (No ML Override)"}
          </span>
        </div>
        <p class="page-subtitle">
          Purged walk-forward meta-labeling (Calibrated Logistic Regression + Random Forest) &amp; counterfactual 7-gate trap audit across live Nifty 500 history.
        </p>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <select id="ml-horizon" class="select-ctrl" style="height:34px;">
          <option value="20" ${!focus || focus.horizon_days === 20 ? "selected" : ""}>20-Session Horizon (Default)</option>
          <option value="10" ${focus && focus.horizon_days === 10 ? "selected" : ""}>10-Session Short Swing</option>
        </select>
        <button class="btn btn-primary" id="btn-ml-train">Backfill 500 Stocks &amp; Train ML</button>
        ${
          active
            ? `<button class="btn btn-danger-outline" id="btn-ml-rollback">Rollback to Baseline</button>`
            : ""
        }
      </div>
    </div>

    <div class="kpi-grid">
      <div class="card kpi-card">
        <div class="kpi-label">Labeled Historical Signals</div>
        <div class="kpi-value num">${ds.closed}</div>
        <div class="kpi-sub num">${ds.qualified} Qualified &middot; ${ds.traps} Blocked Traps &middot; ${ds.open} Open</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">OOS ML-Filtered Win Rate</div>
        <div class="kpi-value num" style="color:var(--status-pass);">${focus ? `${Number(focus.oos_win_rate).toFixed(1)}%` : "—"}</div>
        <div class="kpi-sub num">Baseline Rules: ${focus ? `${Number(focus.baseline_win_rate).toFixed(1)}%` : "—"}</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">OOS Expectancy &amp; PF</div>
        <div class="kpi-value num" style="color:var(--accent-primary);">${focus ? `${focus.oos_expectancy_r >= 0 ? "+" : ""}${Number(focus.oos_expectancy_r).toFixed(2)}R` : "—"}</div>
        <div class="kpi-sub num">Profit Factor: ${focus ? Number(focus.oos_profit_factor).toFixed(2) : "—"} &middot; Base ${focus ? `${Number(focus.baseline_expectancy_r).toFixed(2)}R` : "—"}</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Anti-Trap Loss Avoidance</div>
        <div class="kpi-value num" style="color:var(--status-pass);">${focus ? `${Number(focus.trap_save_rate).toFixed(1)}%` : "—"}</div>
        <div class="kpi-sub">% of blocked traps ending &le; 0R</div>
      </div>
    </div>

    ${
      !focus
        ? `
        <div class="card" style="padding:36px;text-align:center;color:var(--text-secondary);">
          <h3 style="margin:0 0 8px;color:var(--text-primary);">No ML Calibration Model Trained Yet</h3>
          <p style="margin:0 auto 16px;max-width:620px;font-size:13px;">
            Click <strong>Backfill 500 Stocks &amp; Train ML</strong> above to replay your exact 3 strategies &amp; 7 Anti-Trap gates
            over 1 year of live Nifty 500 OHLCV data, evaluate T+20 outcomes with zero look-ahead bias, and train purged walk-forward models.
          </p>
        </div>
      `
        : renderTrainedAnalytics(focus, data.models, data.recent_outcomes)
    }
  `;

  root.querySelector("#btn-ml-train").addEventListener("click", async () => {
    const btn = root.querySelector("#btn-ml-train");
    const horizon = Number(root.querySelector("#ml-horizon").value || 20);
    btn.disabled = true;
    btn.textContent = "Backfilling & Training...";
    try {
      const res = await apiFetch("/api/ml/backfill-and-train", {
        method: "POST",
        body: JSON.stringify({ horizon_days: horizon }),
      });
      showToast(
        `Trained ${res.model.version_tag} on ${res.backfill.closed_outcomes} closed signals (OOS Win ${res.model.oos_win_rate}%)`
      );
      renderMlLab(root, { apiFetch, navigateTo, showToast });
    } catch (err) {
      showToast(`Training error: ${err.message}`);
      btn.disabled = false;
      btn.textContent = "Backfill 500 Stocks & Train ML";
    }
  });

  const rbBtn = root.querySelector("#btn-ml-rollback");
  if (rbBtn) {
    rbBtn.addEventListener("click", async () => {
      await apiFetch("/api/ml/models/rollback", { method: "POST" });
      showToast("Rolled back to pure rule-based institutional baseline");
      renderMlLab(root, { apiFetch, navigateTo, showToast });
    });
  }

  root.querySelectorAll("[data-promote-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-promote-id");
      await apiFetch(`/api/ml/models/${id}/promote`, { method: "POST" });
      showToast("Model promoted — live setups now display ML Win Prob % & calibrated score");
      renderMlLab(root, { apiFetch, navigateTo, showToast });
    });
  });

  root.querySelectorAll("[data-inspect]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.preventDefault();
      navigateTo(`/stock/${el.getAttribute("data-inspect")}`);
    });
  });
}

function renderTrainedAnalytics(focus, models, recentOutcomes) {
  const weightsObj = focus.proposed_weights || {};
  const baseW = weightsObj.baseline || {};
  const propW = weightsObj.proposed || {};

  const weightRows = Object.keys(baseW)
    .map((k) => {
      const b = Number(baseW[k] || 0);
      const p = Number(propW[k] || b);
      const diff = p - b;
      const diffStr = `${diff >= 0 ? "+" : ""}${diff.toFixed(1)}`;
      return `
        <tr>
          <td style="font-weight:600;">${escapeHtml(PILLAR_LABELS[k] || k)}</td>
          <td class="num">${b.toFixed(1)} pts</td>
          <td class="num" style="font-weight:700;color:var(--accent-primary);">${p.toFixed(1)} pts</td>
          <td class="num ${diff >= 0 ? "pos-text" : "neg-text"}">${diffStr} pts</td>
        </tr>
      `;
    })
    .join("");

  const featRows = (focus.feature_attribution || [])
    .slice(0, 10)
    .map((fa) => {
      const isHelp = fa.direction === "Helps Win Rate";
      const pctBar = Math.min(100, Math.round(fa.combined_importance * 100));
      return `
        <div style="display:flex;align-items:center;gap:10px;font-size:12px;">
          <span style="min-width:190px;font-weight:600;color:var(--text-primary);">${escapeHtml(fa.label)}</span>
          <div style="flex:1;height:8px;background:var(--bg-subtle);border-radius:999px;overflow:hidden;">
            <div style="height:100%;width:${pctBar}%;background:${isHelp ? "var(--status-pass)" : "var(--status-trap)"};"></div>
          </div>
          <span class="badge ${isHelp ? "badge-pass" : "badge-trap"}" style="min-width:105px;justify-content:center;">
            ${isHelp ? "Helps (+)" : "Hurts (-)"}
          </span>
          <span class="num" style="min-width:52px;text-align:right;color:var(--text-muted);">${Number(fa.rf_importance).toFixed(1)}%</span>
        </div>
      `;
    })
    .join("");

  const gateRows = (focus.gate_audit || [])
    .map(
      (g) => `
      <tr>
        <td style="font-weight:600;">Gate ${g.gate_number}: ${escapeHtml(g.gate_name)}</td>
        <td class="num">${g.blocked_count}</td>
        <td class="num pos-text">${Number(g.saved_loss_pct).toFixed(1)}%</td>
        <td class="num neg-text">${Number(g.missed_2r_pct).toFixed(1)}%</td>
        <td class="num ${g.avg_realized_r <= 0 ? "pos-text" : "neg-text"}">${g.avg_realized_r >= 0 ? "+" : ""}${Number(g.avg_realized_r).toFixed(2)}R</td>
      </tr>
    `
    )
    .join("");

  const matrixRows = (focus.strategy_regime_matrix || [])
    .map(
      (m) => `
      <tr>
        <td style="font-weight:600;">${escapeHtml(m.strategy)}</td>
        <td><span class="badge ${m.regime === "Bullish" ? "badge-pass" : m.regime === "Choppy" ? "badge-warn" : "badge-trap"}">${escapeHtml(m.regime)}</span></td>
        <td class="num">${m.qualified_signals} / ${m.total_signals}</td>
        <td class="num">${Number(m.win_rate).toFixed(1)}%</td>
        <td class="num ${m.avg_r >= 0 ? "pos-text" : "neg-text"}">${m.avg_r >= 0 ? "+" : ""}${Number(m.avg_r).toFixed(2)}R</td>
        <td class="num">${Number(m.profit_factor).toFixed(2)}</td>
      </tr>
    `
    )
    .join("");

  const modelRows = (models || [])
    .map(
      (m) => `
      <tr>
        <td class="num" style="font-weight:700;">${escapeHtml(m.version_tag)}</td>
        <td class="num">${m.horizon_days}D</td>
        <td class="num">${m.sample_count}</td>
        <td class="num">${Number(m.oos_win_rate).toFixed(1)}% <span class="ticker-meta">(base ${Number(m.baseline_win_rate).toFixed(1)}%)</span></td>
        <td class="num ${m.oos_expectancy_r >= 0 ? "pos-text" : "neg-text"}">${m.oos_expectancy_r >= 0 ? "+" : ""}${Number(m.oos_expectancy_r).toFixed(2)}R</td>
        <td class="num">${Number(m.oos_brier_score).toFixed(2)}</td>
        <td>
          ${
            m.is_active
              ? `<span class="badge badge-pass">Active in Screener</span>`
              : `<button class="btn btn-primary btn-sm" data-promote-id="${m.id}">Promote to Live Screener</button>`
          }
        </td>
      </tr>
    `
    )
    .join("");

  const sampleRows = (recentOutcomes || [])
    .map(
      (r) => `
      <tr>
        <td>
          <a href="/stock/${escapeHtml(r.symbol)}" class="ticker-symbol" data-inspect="${escapeHtml(r.symbol)}">${escapeHtml(r.symbol)}</a>
          <div class="ticker-meta num">${escapeHtml(r.trigger_date)}</div>
        </td>
        <td>
          <div style="font-weight:600;">${escapeHtml(r.strategy_label)}</div>
          <div class="ticker-meta">${escapeHtml(r.market_regime)}</div>
        </td>
        <td>
          ${
            r.is_qualified
              ? `<span class="badge badge-pass">Qualified (${Number(r.quality_score).toFixed(0)})</span>`
              : `<span class="badge badge-trap">${escapeHtml(r.primary_trap_type || "Blocked")}</span>`
          }
        </td>
        <td class="num">${formatINR(r.entry_ref)}</td>
        <td>
          <span class="badge ${r.outcome_status === "WIN_T1" ? "badge-pass" : r.outcome_status === "LOSS_SL" ? "badge-trap" : "badge-neutral"}">
            ${escapeHtml(r.outcome_status)} (${r.bars_tracked}d)
          </span>
        </td>
        <td class="num ${r.realized_r >= 0 ? "pos-text" : "neg-text"}">${r.realized_r >= 0 ? "+" : ""}${Number(r.realized_r).toFixed(2)}R (${formatPct(r.return_pct)})</td>
        <td class="num">${Number(r.mfe_r).toFixed(2)}R / ${Number(r.mae_r).toFixed(2)}R</td>
      </tr>
    `
    )
    .join("");

  return `
    <div class="settings-grid" style="margin-bottom:16px;">
      <div class="card" style="padding:16px;">
        <h3 style="margin:0 0 12px;font-size:15px;">Top Predictive Features (LogReg + Random Forest)</h3>
        <div style="display:flex;flex-direction:column;gap:9px;">${featRows}</div>
      </div>

      <div class="card" style="padding:16px;">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">
          <h3 style="margin:0;font-size:15px;">Guarded Quality Score Weight Calibration</h3>
          <span class="badge badge-blue num">Bounded &plusmn;5.0 pts</span>
        </div>
        <div class="table-wrap" style="border:none;box-shadow:none;">
          <table class="data-table">
            <thead>
              <tr><th>Quality Score Pillar</th><th>Baseline</th><th>ML Proposed</th><th>Shift</th></tr>
            </thead>
            <tbody>${weightRows}</tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="settings-grid" style="margin-bottom:16px;">
      <div class="card" style="padding:16px;">
        <h3 style="margin:0 0 10px;font-size:15px;">7-Gate Counterfactual Trap Effectiveness Audit</h3>
        <p style="margin:0 0 10px;font-size:12px;color:var(--text-secondary);">Measures how often stocks blocked by each Anti-Trap gate actually lost money vs. hit +2R.</p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>Anti-Trap Gate</th><th>Blocked</th><th>Loss Saved %</th><th>Missed +2R %</th><th>Avg R</th></tr>
            </thead>
            <tbody>${gateRows || `<tr><td colspan="5" style="text-align:center;">No blocked traps in closed history yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>

      <div class="card" style="padding:16px;">
        <h3 style="margin:0 0 10px;font-size:15px;">Strategy &times; Market Regime Performance</h3>
        <p style="margin:0 0 10px;font-size:12px;color:var(--text-secondary);">Out-of-sample &amp; historical expectancy across qualifying setups by NSE regime.</p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>Strategy</th><th>Regime</th><th>Qual / Total</th><th>Win Rate</th><th>Avg R</th><th>PF</th></tr>
            </thead>
            <tbody>${matrixRows}</tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card" style="padding:16px;margin-bottom:16px;">
      <h3 style="margin:0 0 10px;font-size:15px;">Walk-Forward Model Registry &amp; Governance</h3>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Version</th><th>Horizon</th><th>Closed Signals</th><th>OOS Win Rate</th><th>OOS Expectancy</th><th>Brier Score</th><th>Action</th></tr>
          </thead>
          <tbody>${modelRows}</tbody>
        </table>
      </div>
    </div>

    <div class="card" style="padding:16px;">
      <h3 style="margin:0 0 10px;font-size:15px;">Recent Labeled Nifty 500 Signals (T+${focus.horizon_days} Replay)</h3>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Stock</th><th>Strategy &amp; Regime</th><th>Gate Result</th><th>Entry Ref</th><th>Outcome</th><th>Realized R / %</th><th>MFE / MAE</th></tr>
          </thead>
          <tbody>${sampleRows}</tbody>
        </table>
      </div>
    </div>
  `;
}
