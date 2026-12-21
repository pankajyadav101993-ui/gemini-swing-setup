/**
 * Interactive ₹ Position Size Calculator.
 */

import { formatINR } from "./formatters.js";

export function computePositionSizing({ capital, riskPct, entryPrice, stopLoss, target1, target2 }) {
  const cap = Math.max(0, Number(capital) || 0);
  const riskP = Math.max(0, Number(riskPct) || 0);
  const entry = Math.max(0, Number(entryPrice) || 0);
  const sl = Math.max(0, Number(stopLoss) || 0);

  const maxRiskBudget = cap * (riskP / 100.0);
  const riskPerShare = Math.max(0, entry - sl);

  if (entry <= 0 || riskPerShare <= 0 || maxRiskBudget <= 0) {
    return {
      qty: 0,
      deployedInr: 0,
      deployedPct: 0,
      actualRiskInr: 0,
      profitT1Inr: 0,
      profitT2Inr: 0,
    };
  }

  let qty = Math.floor(maxRiskBudget / riskPerShare);
  // Keep suggested trade order value within ₹25,000 – ₹30,000
  const minOrderInr = 25000;
  const maxOrderInr = 30000;
  if (entry > maxOrderInr) {
    qty = 1;
  } else {
    const maxQtyAllowed = Math.max(1, Math.floor(maxOrderInr / entry));
    const minQtyTarget = Math.ceil(minOrderInr / entry);
    if (qty * entry > maxOrderInr) {
      qty = maxQtyAllowed;
    } else if (qty * entry < minOrderInr) {
      qty = minQtyTarget <= maxQtyAllowed ? minQtyTarget : maxQtyAllowed;
    }
  }
  // Cap deployed capital to available capital
  if (qty * entry > cap && cap > 0) {
    qty = Math.floor(cap / entry);
  }

  const deployedInr = qty * entry;
  const deployedPct = cap > 0 ? (deployedInr / cap) * 100.0 : 0;
  const actualRiskInr = qty * riskPerShare;
  const t1 = Number(target1) || entry + 2 * riskPerShare;
  const t2 = Number(target2) || entry + 3 * riskPerShare;

  return {
    qty,
    deployedInr,
    deployedPct,
    actualRiskInr,
    profitT1Inr: qty * Math.max(0, t1 - entry),
    profitT2Inr: qty * Math.max(0, t2 - entry),
  };
}

export function bindPositionCalculator(container, setup, onSaveToWatchlist, onExecuteToPortfolio) {
  const state = {
    capital: 500000,
    riskPct: 1.0,
    entryPrice: setup.pivot || setup.close,
    stopLoss: setup.stop_loss,
  };

  container.innerHTML = `
    <div class="card" style="padding:16px;">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
        <h3 style="margin:0;font-size:15px;font-weight:700;">Trade Execution &amp; Position Sizer</h3>
        <span class="badge badge-blue num">1:2 / 1:3 R:R</span>
      </div>

      <div class="levels-grid">
        <div class="level-box">
          <div class="metric-mini-label">Breakout Pivot</div>
          <div class="metric-mini-val num">${formatINR(setup.pivot)}</div>
        </div>
        <div class="level-box">
          <div class="metric-mini-label">Entry Zone (Up to +0.5 ATR)</div>
          <div class="metric-mini-val num">${formatINR(setup.entry_zone_low)} – ${formatINR(setup.entry_zone_high)}</div>
        </div>
        <div class="level-box sl">
          <div class="metric-mini-label">Technical Stop-Loss</div>
          <div class="metric-mini-val num" style="color:var(--status-trap);">
            ${formatINR(setup.stop_loss)} <span style="font-size:11px;">(-${Number(setup.risk_pct).toFixed(2)}%)</span>
          </div>
        </div>
        <div class="level-box target">
          <div class="metric-mini-label">Targets (T1 / T2)</div>
          <div class="metric-mini-val num" style="color:var(--status-pass);font-size:12px;">
            T1: ${formatINR(setup.target_1)} (+${Number(setup.target_1_pct).toFixed(1)}%)<br>
            T2: ${formatINR(setup.target_2)} (+${Number(setup.target_2_pct).toFixed(1)}%)
          </div>
        </div>
      </div>

      <div class="calc-grid">
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label" for="calc-capital">Total Capital (₹)</label>
          <input id="calc-capital" class="input-ctrl num" type="number" min="10000" step="10000" value="${state.capital}">
        </div>
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label" for="calc-risk">Risk per Trade (%)</label>
          <input id="calc-risk" class="input-ctrl num" type="number" min="0.2" max="5" step="0.1" value="${state.riskPct}">
        </div>
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label" for="calc-entry">Entry Price (₹)</label>
          <input id="calc-entry" class="input-ctrl num" type="number" min="1" step="0.5" value="${state.entryPrice}">
        </div>
        <div class="field-group" style="margin-bottom:0;">
          <label class="field-label" for="calc-sl">Stop-Loss (₹)</label>
          <input id="calc-sl" class="input-ctrl num" type="number" min="1" step="0.5" value="${state.stopLoss}">
        </div>
      </div>

      <div class="calc-outputs" id="calc-outputs"></div>

      <div style="display:flex;gap:8px;margin-top:12px;">
        <button class="btn btn-primary" id="btn-execute-portfolio" style="flex:1.2;">
          Execute &amp; Add to Portfolio
        </button>
        <button class="btn btn-secondary" id="btn-save-watchlist-plan" style="flex:1;">
          + Save to Watchlist
        </button>
      </div>
    </div>
  `;

  const outputsEl = container.querySelector("#calc-outputs");
  const capEl = container.querySelector("#calc-capital");
  const riskEl = container.querySelector("#calc-risk");
  const entryEl = container.querySelector("#calc-entry");
  const slEl = container.querySelector("#calc-sl");

  function renderOutputs() {
    state.capital = Number(capEl.value);
    state.riskPct = Number(riskEl.value);
    state.entryPrice = Number(entryEl.value);
    state.stopLoss = Number(slEl.value);

    const out = computePositionSizing({
      ...state,
      target1: setup.target_1,
      target2: setup.target_2,
    });

    outputsEl.innerHTML = `
      <div>
        <div class="metric-mini-label">Share Quantity</div>
        <div class="metric-mini-val num" style="font-size:17px;color:var(--accent-primary);">${out.qty} shares</div>
      </div>
      <div>
        <div class="metric-mini-label">Capital Deployed</div>
        <div class="metric-mini-val num">${formatINR(out.deployedInr, 0)} <span style="font-size:11px;color:var(--text-muted);">(${out.deployedPct.toFixed(1)}%)</span></div>
      </div>
      <div>
        <div class="metric-mini-label">Max Rupee Risk</div>
        <div class="metric-mini-val num" style="color:var(--status-trap);">${formatINR(out.actualRiskInr, 0)}</div>
      </div>
      <div>
        <div class="metric-mini-label">Est. Profit (T1 / T2)</div>
        <div class="metric-mini-val num" style="color:var(--status-pass);font-size:12px;">
          ${formatINR(out.profitT1Inr, 0)} / ${formatINR(out.profitT2Inr, 0)}
        </div>
      </div>
    `;
    return out;
  }

  [capEl, riskEl, entryEl, slEl].forEach((el) => el.addEventListener("input", renderOutputs));
  const initialOut = renderOutputs();

  container.querySelector("#btn-execute-portfolio").addEventListener("click", () => {
    const out = renderOutputs();
    const review = setup.execution_review || {};
    const payload = {
      symbol: setup.symbol,
      entry_price: state.entryPrice,
      stop_loss: state.stopLoss,
      target_1: setup.target_1,
      target_2: setup.target_2,
      quantity: Math.max(1, out.qty || initialOut.qty || 1),
      strategy_label: setup.strategy_label,
      strategy_logic: review.strategy_logic || "",
      selection_reason: (review.reasons || []).join(" | "),
      validity_snapshot: review.validity_label || "Executed",
      notes: `${setup.strategy_label} (${setup.age_badge}) | Score ${setup.quality_score}`,
    };
    if (onExecuteToPortfolio) {
      onExecuteToPortfolio(payload);
    }
  });

  container.querySelector("#btn-save-watchlist-plan").addEventListener("click", () => {
    const out = renderOutputs();
    const review = setup.execution_review || {};
    onSaveToWatchlist({
      symbol: setup.symbol,
      name: setup.name,
      sector: setup.sector,
      strategy_label: setup.strategy_label,
      strategy_logic: review.strategy_logic || "",
      selection_reason: (review.reasons || []).join(" | "),
      validity_snapshot: review.validity_label || "",
      status: "watching",
      entry_price: state.entryPrice,
      stop_loss: state.stopLoss,
      target_1: setup.target_1,
      target_2: setup.target_2,
      quantity: out.qty || initialOut.qty,
      notes: `${setup.strategy_label} (${setup.age_badge}) | Score ${setup.quality_score} | ${setup.notes_summary}`,
    });
  });
}
