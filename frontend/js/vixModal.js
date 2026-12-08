/**
 * India VIX Calculation & Regime Impact Modal:
 * Displays live ^INDIAVIX values used, exact 1D change & implied-move formulas,
 * recent ^INDIAVIX sessions, and how VIX gates Market Regime in Gemini Swing Setup.
 */

import { escapeHtml, formatPct } from "./formatters.js";

function zoneBadgeClass(vix) {
  if (vix < 15.0) return "badge-pass";
  if (vix <= 17.5) return "badge-warn";
  return "badge-trap";
}

export async function openVixDetailsModal({ apiFetch, showToast }) {
  const modalRoot = document.getElementById("execution-modal-root");
  if (!modalRoot) return;

  let data;
  try {
    data = await apiFetch("/api/market-regime/vix-details");
  } catch (err) {
    if (showToast) showToast(`Failed to load VIX details: ${err.message}`);
    return;
  }

  const vix = Number(data.india_vix || 0);
  const prev = Number(data.prev_vix || 0);
  const chg = Number(data.vix_change || 0);
  const chgPct = Number(data.vix_change_pct || 0);
  const chgSign = chg >= 0 ? "+" : "";
  const chgColor = chg > 0 ? "var(--status-trap)" : chg < 0 ? "var(--status-pass)" : "var(--text-primary)";

  const thresholds = data.thresholds || {};
  const bullPass = Boolean(thresholds.bullish_vix_pass);
  const bearTrig = Boolean(thresholds.bearish_vix_trigger);

  const sessionsHtml = (data.recent_sessions || [])
    .map((s) => {
      const sChg = Number(s.change_pct || 0);
      const sColor = sChg > 0 ? "var(--status-trap)" : sChg < 0 ? "var(--status-pass)" : "var(--text-secondary)";
      return `
        <tr>
          <td class="num">${escapeHtml(s.date)}</td>
          <td class="num">${Number(s.open).toFixed(2)}</td>
          <td class="num">${Number(s.high).toFixed(2)}</td>
          <td class="num">${Number(s.low).toFixed(2)}</td>
          <td class="num" style="font-weight:700;">${Number(s.close).toFixed(2)}</td>
          <td class="num" style="color:${sColor};font-weight:600;">${formatPct(sChg)}</td>
        </tr>
      `;
    })
    .join("");

  modalRoot.innerHTML = `
    <div class="modal-backdrop" id="vix-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="vix-modal-title">
      <div class="modal-panel" style="max-width:780px;">
        <div class="modal-header">
          <div>
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <h2 id="vix-modal-title" style="margin:0;font-size:18px;">India VIX — Calculation &amp; Regime Logic</h2>
              <span class="badge ${zoneBadgeClass(vix)}">${escapeHtml(data.vix_zone || "")}</span>
            </div>
            <div class="text-muted" style="font-size:12px;margin-top:4px;">
              ${escapeHtml(data.data_source || "NSE India VIX")} &middot; ${escapeHtml(data.synced_at_ist || "")}
            </div>
          </div>
          <button type="button" class="btn btn-secondary" id="vix-modal-close" style="padding:6px 12px;">Close &#10005;</button>
        </div>

        <div class="modal-body">
          <div class="grid-4">
            <div class="metric-mini">
              <div class="metric-mini-label">India VIX (Latest Close)</div>
              <div class="metric-mini-val num" style="font-size:18px;">${vix.toFixed(2)}</div>
              <div class="text-muted num" style="font-size:11px;color:${chgColor};">${chgSign}${chg.toFixed(2)} (${formatPct(chgPct)})</div>
            </div>
            <div class="metric-mini">
              <div class="metric-mini-label">Previous Session Close</div>
              <div class="metric-mini-val num" style="font-size:18px;">${prev.toFixed(2)}</div>
              <div class="text-muted num" style="font-size:11px;">${escapeHtml(data.prev_date || "Prior EOD")}</div>
            </div>
            <div class="metric-mini">
              <div class="metric-mini-label">20-Day Range &amp; Avg</div>
              <div class="metric-mini-val num">${Number(data.vix_20d_low || 0).toFixed(2)} – ${Number(data.vix_20d_high || 0).toFixed(2)}</div>
              <div class="text-muted num" style="font-size:11px;">Avg: ${Number(data.vix_20d_avg || 0).toFixed(2)}</div>
            </div>
            <div class="metric-mini">
              <div class="metric-mini-label">Implied Nifty &plusmn;1&sigma; Move</div>
              <div class="metric-mini-val num">&plusmn;${Number(data.expected_1d_move_pct || 0).toFixed(2)}% / day</div>
              <div class="text-muted num" style="font-size:11px;">30-Day: &plusmn;${Number(data.expected_30d_move_pct || 0).toFixed(2)}%</div>
            </div>
          </div>

          <div class="card" style="padding:14px;background:var(--bg-subtle);border:1px solid var(--border-default);">
            <div style="font-weight:700;font-size:13px;margin-bottom:8px;">Exact Calculation &amp; Values Used</div>
            <div style="display:flex;flex-direction:column;gap:8px;font-size:12.5px;line-height:1.5;color:var(--text-secondary);">
              <div>
                <strong>1. Live Spot Value (<code>india_vix</code>):</strong>
                Taken directly from the latest daily close of NSE ticker <code>^INDIAVIX</code>${data.latest_date ? ` (<strong>${escapeHtml(data.latest_date)}</strong>: Open <span class="num">${Number(data.latest_open).toFixed(2)}</span>, High <span class="num">${Number(data.latest_high).toFixed(2)}</span>, Low <span class="num">${Number(data.latest_low).toFixed(2)}</span>, Close <strong class="num">${vix.toFixed(2)}</strong>)` : ""}.
              </div>
              <div>
                <strong>2. 1-Day Change % Formula:</strong>
                <div class="num" style="margin-top:4px;padding:8px 10px;background:var(--bg-surface);border:1px solid var(--border-default);border-radius:8px;color:var(--text-primary);">
                  ((Latest Close &minus; Prev Close) / Prev Close) &times; 100
                  = ((${vix.toFixed(2)} &minus; ${prev.toFixed(2)}) / ${prev.toFixed(2)}) &times; 100
                  = <strong>${formatPct(chgPct)}</strong> (${chgSign}${chg.toFixed(2)} pts)
                </div>
              </div>
              <div>
                <strong>3. What India VIX Means (NSE Methodology):</strong>
                India VIX measures the market's expected <strong>annualized 30-day volatility (%)</strong> derived from out-of-the-money Nifty 50 Index option prices (CBOE variance-swap model). Lower VIX signals calmer option pricing; spikes signal hedging demand or fear.
                <div class="num" style="margin-top:4px;padding:8px 10px;background:var(--bg-surface);border:1px solid var(--border-default);border-radius:8px;color:var(--text-primary);">
                  1-Day Expected &plusmn;1&sigma; = ${vix.toFixed(2)} / &radic;252 = &plusmn;${Number(data.expected_1d_move_pct || 0).toFixed(2)}%
                  &nbsp;&nbsp;|&nbsp;&nbsp;
                  30-Day Expected &plusmn;1&sigma; = ${vix.toFixed(2)} / &radic;12 = &plusmn;${Number(data.expected_30d_move_pct || 0).toFixed(2)}%
                </div>
              </div>
            </div>
          </div>

          <div class="card" style="padding:14px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:8px;">
              <div style="font-weight:700;font-size:13px;">How India VIX Controls Screener Market Regime</div>
              <span class="badge ${data.regime === "Bullish" ? "badge-pass" : data.regime === "Bearish" ? "badge-trap" : "badge-warn"}">
                Active Regime: ${escapeHtml(data.regime || "Choppy")}
              </span>
            </div>
            <div style="display:flex;flex-direction:column;gap:6px;font-size:12.5px;">
              <div style="display:flex;justify-content:space-between;gap:10px;padding:7px 10px;border-radius:8px;background:${bullPass ? "var(--status-pass-bg)" : "var(--bg-subtle)"};border:1px solid var(--border-default);">
                <span><strong>Bullish Gate (VIX &le; 17.5):</strong> Allows standard <code>1.5x</code> 20-DMA breakout volume when Nifty &gt; 20 EMA &amp; A/D &ge; 0.85.</span>
                <span class="num" style="font-weight:700;white-space:nowrap;">${vix.toFixed(2)} &le; 17.5 &rarr; ${bullPass ? "PASS" : "FAIL"}</span>
              </div>
              <div style="display:flex;justify-content:space-between;gap:10px;padding:7px 10px;border-radius:8px;background:${bearTrig ? "var(--status-trap-bg)" : "var(--bg-subtle)"};border:1px solid var(--border-default);">
                <span><strong>Bearish Stress Trigger (VIX &ge; 19.5):</strong> Forces defensive <code>&ge; 2.0x</code> volume + <code>&gt; 5%</code> RS leadership when Nifty &lt; 20/50 EMAs.</span>
                <span class="num" style="font-weight:700;white-space:nowrap;">${vix.toFixed(2)} &ge; 19.5 &rarr; ${bearTrig ? "TRIGGERED" : "CLEAR"}</span>
              </div>
              <div style="display:flex;justify-content:space-between;gap:10px;padding:7px 10px;border-radius:8px;background:var(--bg-subtle);border:1px solid var(--border-default);">
                <span><strong>Current Index &amp; Breadth Inputs:</strong> Nifty <span class="num">${Number(data.nifty_close || 0).toLocaleString("en-IN")}</span> vs 20 EMA <span class="num">${Number(data.nifty_ema20 || 0).toLocaleString("en-IN")}</span> &amp; 50 EMA <span class="num">${Number(data.nifty_ema50 || 0).toLocaleString("en-IN")}</span></span>
                <span class="num" style="font-weight:700;white-space:nowrap;">A/D ${Number(data.advance_decline_ratio || 0).toFixed(2)}</span>
              </div>
            </div>
          </div>

          ${
            sessionsHtml
              ? `
            <div>
              <div style="font-weight:700;font-size:13px;margin-bottom:6px;">Recent <code>^INDIAVIX</code> Sessions Used</div>
              <div class="table-wrap">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Open</th>
                      <th>High</th>
                      <th>Low</th>
                      <th>Close</th>
                      <th>1D Chg %</th>
                    </tr>
                  </thead>
                  <tbody>${sessionsHtml}</tbody>
                </table>
              </div>
            </div>
          `
              : ""
          }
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
  modalRoot.querySelector("#vix-modal-close")?.addEventListener("click", closeModal);
  modalRoot.querySelector("#vix-modal-backdrop")?.addEventListener("click", (e) => {
    if (e.target.id === "vix-modal-backdrop") closeModal();
  });
}
