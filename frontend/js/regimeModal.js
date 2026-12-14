/**
 * Markov-Switching GARCH(1,1) / 3-State HMM Regime Modal:
 * Displays filtered regime probabilities P(Bullish/Choppy/Bearish),
 * 1-day-ahead Markov transition forecast, GARCH(1,1) conditional volatility,
 * and the learned 3x3 transition matrix.
 */

import { escapeHtml } from "./formatters.js";

function regimeColor(name) {
  if (name === "Bullish") return "var(--status-pass)";
  if (name === "Bearish") return "var(--status-trap)";
  return "var(--status-warn)";
}

function regimeBadge(name) {
  if (name === "Bullish") return "badge-pass";
  if (name === "Bearish") return "badge-trap";
  return "badge-warn";
}

export async function openRegimeHmmModal({ apiFetch, showToast }) {
  const modalRoot = document.getElementById("execution-modal-root");
  if (!modalRoot) return;

  let data;
  try {
    data = await apiFetch("/api/market-regime/hmm");
  } catch (err) {
    if (showToast) showToast(`Failed to load HMM regime details: ${err.message}`);
    return;
  }

  const probs = data.state_probs || {};
  const nextProbs = data.next_day_probs || {};
  const trans = data.transition_matrix || {};
  const persist = data.persistence_days || {};
  const stats = data.state_stats || {};
  const states = ["Bullish", "Choppy", "Bearish"];

  const probBarsHtml = states
    .map((st) => {
      const p = Number(probs[st] || 0);
      const np = Number(nextProbs[st] || 0);
      const expDays = Number(persist[st] || 0);
      return `
        <div style="display:flex;flex-direction:column;gap:4px;">
          <div style="display:flex;justify-content:space-between;font-size:12.5px;">
            <span><strong>${st}</strong> <span class="text-muted num" style="font-size:11px;">(Avg Duration: ${expDays.toFixed(1)}d)</span></span>
            <span class="num"><strong>${p.toFixed(1)}%</strong> <span class="text-muted" style="font-size:11px;">(Next-Day Forecast: ${np.toFixed(1)}%)</span></span>
          </div>
          <div style="height:8px;background:var(--bg-subtle);border-radius:99px;overflow:hidden;border:1px solid var(--border-default);">
            <div style="height:100%;width:${Math.min(100, Math.max(0, p))}%;background:${regimeColor(st)};"></div>
          </div>
        </div>
      `;
    })
    .join("");

  const transRowsHtml = states
    .map((fromSt) => {
      const row = trans[fromSt] || {};
      const stStat = stats[fromSt] || {};
      return `
        <tr>
          <td><strong>${fromSt}</strong></td>
          <td class="num">${Number(row.Bullish || 0).toFixed(1)}%</td>
          <td class="num">${Number(row.Choppy || 0).toFixed(1)}%</td>
          <td class="num">${Number(row.Bearish || 0).toFixed(1)}%</td>
          <td class="num">${Number(stStat.mean_daily_ret_pct || 0) >= 0 ? "+" : ""}${Number(stStat.mean_daily_ret_pct || 0).toFixed(2)}%</td>
          <td class="num">${Number(stStat.mean_garch_ann_vol_pct || 0).toFixed(1)}%</td>
        </tr>
      `;
    })
    .join("");

  modalRoot.innerHTML = `
    <div class="modal-backdrop" id="hmm-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="hmm-modal-title">
      <div class="modal-panel" style="max-width:780px;">
        <div class="modal-header">
          <div>
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <h2 id="hmm-modal-title" style="margin:0;font-size:18px;">Market Regime — Markov-Switching GARCH / HMM</h2>
              <span class="badge ${regimeBadge(data.hmm_regime)}">HMM: ${escapeHtml(data.hmm_regime || "Choppy")}</span>
              <span class="badge ${regimeBadge(data.rule_regime)}">Rule: ${escapeHtml(data.rule_regime || "Choppy")}</span>
            </div>
            <div class="text-muted" style="font-size:12px;margin-top:4px;">
              3-State Gaussian HMM + GARCH(1,1) over ${Number(data.bars_used || 0)} Nifty 50 sessions &middot; ${escapeHtml(data.synced_at_ist || "")}
            </div>
          </div>
          <button type="button" class="btn btn-secondary" id="hmm-modal-close" style="padding:6px 12px;">Close &#10005;</button>
        </div>

        <div class="modal-body">
          <div class="grid-4">
            <div class="metric-mini">
              <div class="metric-mini-label">HMM Latent Regime</div>
              <div class="metric-mini-val" style="font-size:17px;">${escapeHtml(data.hmm_regime || "Choppy")}</div>
              <div class="text-muted num" style="font-size:11px;">Rule Filter: ${escapeHtml(data.rule_regime || "Choppy")}</div>
            </div>
            <div class="metric-mini">
              <div class="metric-mini-label">GARCH(1,1) Ann. Vol</div>
              <div class="metric-mini-val num" style="font-size:17px;">${Number(data.garch_vol_annualized_pct || 0).toFixed(2)}%</div>
              <div class="text-muted num" style="font-size:11px;">Daily 1&sigma;: ${Number(data.garch_vol_daily_pct || 0).toFixed(2)}%</div>
            </div>
            <div class="metric-mini">
              <div class="metric-mini-label">India VIX vs GARCH</div>
              <div class="metric-mini-val num" style="font-size:17px;">${Number(data.india_vix || 0).toFixed(2)}</div>
              <div class="text-muted num" style="font-size:11px;">Spread: ${(Number(data.india_vix || 0) - Number(data.garch_vol_annualized_pct || 0)).toFixed(2)} pts</div>
            </div>
            <div class="metric-mini">
              <div class="metric-mini-label">Dominant State Prob</div>
              <div class="metric-mini-val num" style="font-size:17px;">${Number(probs[data.hmm_regime] || 0).toFixed(1)}%</div>
              <div class="text-muted num" style="font-size:11px;">Next-Day: ${Number(nextProbs[data.hmm_regime] || 0).toFixed(1)}%</div>
            </div>
          </div>

          <div class="card" style="padding:14px;background:var(--bg-subtle);border:1px solid var(--border-default);">
            <div style="font-weight:700;font-size:13px;margin-bottom:10px;">Filtered State Probabilities &amp; 1-Day Markov Forecast (&pi;<sub>t+1</sub> = &pi;<sub>t</sub>A)</div>
            <div style="display:flex;flex-direction:column;gap:10px;">${probBarsHtml}</div>
          </div>

          <div class="card" style="padding:14px;">
            <div style="font-weight:700;font-size:13px;margin-bottom:8px;">Learned 3&times;3 Markov Transition Matrix &amp; Regime Parameters</div>
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>From \ To</th>
                    <th>Bullish</th>
                    <th>Choppy</th>
                    <th>Bearish</th>
                    <th>Mean Daily Ret</th>
                    <th>Mean GARCH Vol</th>
                  </tr>
                </thead>
                <tbody>${transRowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  function closeModal() {
    modalRoot.innerHTML = "";
    document.removeEventListener("keydown", onKeyDown);
  }
  function onKeyDown(e) {
    if (e.key === "Escape") closeModal();
  }
  document.addEventListener("keydown", onKeyDown);
  modalRoot.querySelector("#hmm-modal-close")?.addEventListener("click", closeModal);
  modalRoot.querySelector("#hmm-modal-backdrop")?.addEventListener("click", (e) => {
    if (e.target.id === "hmm-modal-backdrop") closeModal();
  });
}
