/**
 * Trade Execution Review Modal:
 * Displays Live Setup Validity ("Is Setup Still Valid?"), Strategy Used & Logic,
 * Quantified Selection Reasons, Position Sizing, and Execute-to-Portfolio action.
 */

import { badgeClassForStatus, escapeHtml, formatINR, formatPct } from "./formatters.js";
import { computePositionSizing } from "./positionCalc.js?v=20261221c";

function validityStyle(status) {
  if (status === "VALID_READY") {
    return { boxCls: "pass", badgeCls: "badge-pass", icon: "&#10004;" };
  }
  if (status === "VALID_WAIT_PULLBACK" || status === "VALID_PENDING_CONFIRMATION") {
    return { boxCls: "warn", badgeCls: "badge-warn", icon: "&#9888;" };
  }
  return { boxCls: "fail", badgeCls: "badge-trap", icon: "&#10006;" };
}

export function openExecutionModal({
  setup,
  apiFetch,
  onExecuted,
  onWatchlisted,
  onInspectChart,
  showToast,
}) {
  const modalRoot = document.getElementById("execution-modal-root");
  if (!modalRoot) return;

  const review = setup.execution_review || {
    strategy_name: setup.strategy_label,
    strategy_logic: setup.notes_summary || "Systematic swing setup.",
    reasons: [setup.notes_summary || "Meets strategy criteria."],
    is_still_valid: setup.is_qualified,
    validity_status: setup.is_qualified ? "VALID_READY" : "INVALIDATED",
    validity_label: setup.is_qualified ? "Still Valid — Ready for Execution" : "Invalidated / Blocked",
    validity_summary: setup.notes_summary || "",
    validity_checks: [],
  };

  const vs = validityStyle(review.validity_status);
  const initialEntry = Number(setup.close || setup.pivot);
  const initialSl = Number(setup.stop_loss);
  const initSizing = computePositionSizing({
    capital: 500000,
    riskPct: 1.0,
    entryPrice: initialEntry,
    stopLoss: initialSl,
    target1: setup.target_1,
    target2: setup.target_2,
  });

  const checksHtml = (review.validity_checks || [])
    .map(
      (c) => `
      <div class="exec-check-row ${c.passed ? "ok" : "bad"}">
        <span class="badge ${c.passed ? "badge-pass" : "badge-trap"}">${c.passed ? "VALID" : "FAIL"}</span>
        <div>
          <div style="font-weight:600;font-size:12px;color:var(--text-primary);">${escapeHtml(c.label)}</div>
          <div class="num" style="font-size:11px;color:var(--text-secondary);">${escapeHtml(c.detail)}</div>
        </div>
      </div>
    `
    )
    .join("");

  const reasonsHtml = (review.reasons || [])
    .map((r) => `<li style="margin-bottom:5px;">${escapeHtml(r)}</li>`)
    .join("");

  const gatesChips = (setup.gates || [])
    .map(
      (g) =>
        `<span class="badge ${badgeClassForStatus(g.status)}" title="${escapeHtml(g.reason)}">G${g.gate_number} ${escapeHtml(g.gate_name.split(" ")[0])}: ${escapeHtml(g.status)}</span>`
    )
    .join("");

  modalRoot.innerHTML = `
    <div class="modal-backdrop" id="exec-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="exec-modal-title">
      <div class="modal-panel">
        <div class="modal-header">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <h2 id="exec-modal-title" style="margin:0;font-size:18px;font-weight:700;">
                Select Trade for Execution: ${escapeHtml(setup.symbol)}
              </h2>
              <span class="badge badge-blue num">${escapeHtml(setup.age_badge)}</span>
              <span class="badge ${badgeClassForStatus(setup.classification)} num">Score ${Number(setup.quality_score).toFixed(0)}/100</span>
              ${setup.ml_prediction ? `<span class="badge badge-pass num">ML Win Prob ${Number(setup.ml_prediction.ml_win_prob).toFixed(1)}% (${setup.ml_prediction.ml_expected_r >= 0 ? "+" : ""}${Number(setup.ml_prediction.ml_expected_r).toFixed(2)}R)</span>` : ""}
            </div>
            <div style="font-size:12px;color:var(--text-muted);margin-top:2px;">
              ${escapeHtml(setup.name)} &middot; ${escapeHtml(setup.sector)} &middot;
              <span class="num">CMP ${formatINR(setup.close)} (${formatPct(setup.change_pct)})</span>
            </div>
          </div>
          <button class="btn btn-secondary btn-sm" id="exec-modal-close" aria-label="Close modal">&#10005; Close</button>
        </div>

        <div class="modal-body">
          <div class="exec-validity-banner ${vs.boxCls}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
              <strong style="font-size:14px;">${vs.icon} Is Setup Still Valid? &mdash; ${escapeHtml(review.validity_label)}</strong>
              <span class="badge ${vs.badgeCls}">${review.is_still_valid ? "SETUP VALID" : "INVALIDATED"}</span>
            </div>
            <div style="font-size:13px;">${escapeHtml(review.validity_summary)}</div>
          </div>

          <div class="exec-two-col">
            <div style="display:flex;flex-direction:column;gap:12px;">
              <div class="exec-section">
                <div class="exec-section-title">Strategy Used &amp; Institutional Logic</div>
                <div style="font-weight:700;color:var(--accent-primary);margin-bottom:4px;">${escapeHtml(review.strategy_name)}</div>
                <p style="margin:0;font-size:13px;color:var(--text-secondary);line-height:1.5;">
                  ${escapeHtml(review.strategy_logic)}
                </p>
              </div>

              <div class="exec-section">
                <div class="exec-section-title">Why This Trade Was Selected (Quantified Reasons)</div>
                <ul class="num" style="margin:0;padding-left:18px;font-size:12px;color:var(--text-primary);line-height:1.5;">
                  ${reasonsHtml}
                </ul>
                <div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:10px;">
                  ${gatesChips}
                </div>
              </div>

              <div class="exec-section">
                <div class="exec-section-title">Live Setup Validity Checklist</div>
                <div style="display:flex;flex-direction:column;gap:6px;">
                  ${checksHtml}
                </div>
              </div>
            </div>

            <div class="exec-section" style="background:var(--bg-canvas);">
              <div class="exec-section-title">Execution Order &amp; Portfolio Sizing</div>

              <div class="levels-grid" style="margin-bottom:12px;">
                <div class="level-box" style="background:var(--bg-surface);">
                  <div class="metric-mini-label">Breakout Pivot</div>
                  <div class="metric-mini-val num">${formatINR(setup.pivot)}</div>
                </div>
                <div class="level-box" style="background:var(--bg-surface);">
                  <div class="metric-mini-label">Entry Zone</div>
                  <div class="metric-mini-val num">${formatINR(setup.entry_zone_low)}–${formatINR(setup.entry_zone_high)}</div>
                </div>
              </div>

              <div class="calc-grid">
                <div class="field-group" style="margin-bottom:0;">
                  <label class="field-label" for="ex-cap">Portfolio Capital (₹)</label>
                  <input id="ex-cap" class="input-ctrl num" type="number" min="10000" step="10000" value="500000">
                </div>
                <div class="field-group" style="margin-bottom:0;">
                  <label class="field-label" for="ex-risk">Risk per Trade (%)</label>
                  <input id="ex-risk" class="input-ctrl num" type="number" min="0.2" max="5" step="0.1" value="1.0">
                </div>
                <div class="field-group" style="margin-bottom:0;">
                  <label class="field-label" for="ex-entry">Execution Entry (₹)</label>
                  <input id="ex-entry" class="input-ctrl num" type="number" min="1" step="0.05" value="${initialEntry.toFixed(2)}">
                </div>
                <div class="field-group" style="margin-bottom:0;">
                  <label class="field-label" for="ex-sl">Stop-Loss (₹)</label>
                  <input id="ex-sl" class="input-ctrl num" type="number" min="1" step="0.05" value="${initialSl.toFixed(2)}">
                </div>
                <div class="field-group" style="margin-bottom:0;">
                  <label class="field-label" for="ex-t1">Target 1 (1:2 R:R)</label>
                  <input id="ex-t1" class="input-ctrl num" type="number" min="1" step="0.05" value="${Number(setup.target_1).toFixed(2)}">
                </div>
                <div class="field-group" style="margin-bottom:0;">
                  <label class="field-label" for="ex-qty">Order Quantity (Shares)</label>
                  <input id="ex-qty" class="input-ctrl num" type="number" min="1" step="1" value="${Math.max(1, initSizing.qty)}">
                </div>
              </div>

              <div class="calc-outputs" id="ex-sizing-summary" style="margin-top:10px;background:var(--bg-surface);"></div>

              <div class="field-group" style="margin-top:10px;">
                <label class="field-label" for="ex-notes">Execution Notes</label>
                <input id="ex-notes" class="input-ctrl" type="text" value="${escapeHtml(`${setup.strategy_label} (${setup.age_badge}) | ${review.validity_label}`)}">
              </div>

              <div style="display:flex;flex-direction:column;gap:8px;margin-top:12px;">
                <button class="btn btn-primary" id="ex-btn-execute" style="width:100%;height:38px;">
                  ${review.is_still_valid ? "Execute Trade &amp; Add to My Portfolio" : "Force Add to Portfolio (Setup Invalidated Warning)"}
                </button>
                <div style="display:flex;gap:8px;">
                  <button class="btn btn-secondary" id="ex-btn-watch" style="flex:1;">Save to Watchlist Only</button>
                  <button class="btn btn-secondary" id="ex-btn-chart" style="flex:1;">Inspect Full Chart</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const closeModal = () => {
    modalRoot.innerHTML = "";
  };

  modalRoot.querySelector("#exec-modal-close").addEventListener("click", closeModal);
  modalRoot.querySelector("#exec-modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "exec-modal-backdrop") closeModal();
  });

  const capEl = modalRoot.querySelector("#ex-cap");
  const riskEl = modalRoot.querySelector("#ex-risk");
  const entryEl = modalRoot.querySelector("#ex-entry");
  const slEl = modalRoot.querySelector("#ex-sl");
  const t1El = modalRoot.querySelector("#ex-t1");
  const qtyEl = modalRoot.querySelector("#ex-qty");
  const summaryEl = modalRoot.querySelector("#ex-sizing-summary");

  function updateSummary(recomputeQty = true) {
    const entry = Number(entryEl.value) || 0;
    const sl = Number(slEl.value) || 0;
    const t1 = Number(t1El.value) || 0;
    if (recomputeQty) {
      const s = computePositionSizing({
        capital: Number(capEl.value),
        riskPct: Number(riskEl.value),
        entryPrice: entry,
        stopLoss: sl,
        target1: t1,
        target2: setup.target_2,
      });
      qtyEl.value = String(Math.max(1, s.qty));
    }
    const qty = Math.max(0, Math.floor(Number(qtyEl.value) || 0));
    const capitalDeployed = qty * entry;
    const capTotal = Number(capEl.value) || 1;
    const riskInr = qty * Math.max(0, entry - sl);
    const estProfitT1 = qty * Math.max(0, t1 - entry);
    summaryEl.innerHTML = `
      <div>
        <div class="metric-mini-label">Capital Required</div>
        <div class="metric-mini-val num">${formatINR(capitalDeployed, 0)} <span style="font-size:11px;color:var(--text-muted);">(${((capitalDeployed / capTotal) * 100).toFixed(1)}%)</span></div>
      </div>
      <div>
        <div class="metric-mini-label">Max Rupee Risk</div>
        <div class="metric-mini-val num" style="color:var(--status-trap);">${formatINR(riskInr, 0)}</div>
      </div>
      <div>
        <div class="metric-mini-label">Target 1 Profit</div>
        <div class="metric-mini-val num" style="color:var(--status-pass);">${formatINR(estProfitT1, 0)}</div>
      </div>
      <div>
        <div class="metric-mini-label">Target 2 Price</div>
        <div class="metric-mini-val num">${formatINR(setup.target_2)}</div>
      </div>
    `;
  }

  [capEl, riskEl, entryEl, slEl, t1El].forEach((el) =>
    el.addEventListener("input", () => updateSummary(true))
  );
  qtyEl.addEventListener("input", () => updateSummary(false));
  updateSummary(false);

  modalRoot.querySelector("#ex-btn-execute").addEventListener("click", async () => {
    const qty = Math.max(1, Math.floor(Number(qtyEl.value) || 1));
    const payload = {
      symbol: setup.symbol,
      entry_price: Number(entryEl.value),
      stop_loss: Number(slEl.value),
      target_1: Number(t1El.value),
      target_2: Number(setup.target_2),
      quantity: qty,
      notes: modalRoot.querySelector("#ex-notes").value,
      strategy_label: setup.strategy_label,
      strategy_logic: review.strategy_logic,
      selection_reason: (review.reasons || []).join(" | "),
      validity_snapshot: review.validity_label,
    };
    try {
      await apiFetch("/api/portfolio/execute", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      showToast(`${setup.symbol} executed (${qty} shares) & added to My Portfolio`);
      if (onExecuted) onExecuted(payload);
    } catch (err) {
      showToast(`Execution error: ${err.message}`);
    }
  });

  modalRoot.querySelector("#ex-btn-watch").addEventListener("click", async () => {
    const payload = {
      symbol: setup.symbol,
      name: setup.name,
      sector: setup.sector,
      strategy_label: setup.strategy_label,
      strategy_logic: review.strategy_logic,
      selection_reason: (review.reasons || []).join(" | "),
      validity_snapshot: review.validity_label,
      status: "watching",
      entry_price: Number(entryEl.value),
      stop_loss: Number(slEl.value),
      target_1: Number(t1El.value),
      target_2: Number(setup.target_2),
      quantity: 0,
      notes: modalRoot.querySelector("#ex-notes").value,
    };
    try {
      await apiFetch("/api/watchlist", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal();
      showToast(`${setup.symbol} saved to Watchlist`);
      if (onWatchlisted) onWatchlisted(payload);
    } catch (err) {
      showToast(`Save error: ${err.message}`);
    }
  });

  modalRoot.querySelector("#ex-btn-chart").addEventListener("click", () => {
    closeModal();
    if (onInspectChart) onInspectChart(setup.symbol);
  });
}
