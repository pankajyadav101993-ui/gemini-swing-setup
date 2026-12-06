/**
 * Indian Rupee (en-IN) currency, percentage, and escaping utilities.
 */

export function formatINR(value, decimals = 2) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  return "₹" + num.toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatNumber(value, decimals = 2) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  return Number(value).toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatPct(value, showSign = true) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "—";
  }
  const num = Number(value);
  const sign = showSign && num > 0 ? "+" : "";
  return `${sign}${num.toFixed(2)}%`;
}

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function scoreColor(score) {
  if (score >= 80) return "#059669";
  if (score >= 65) return "#2563EB";
  return "#DC2626";
}

export function badgeClassForStatus(status) {
  if (status === "PASS" || status === "High Conviction" || status === "Confirmed") return "badge-pass";
  if (status === "WARN" || status === "Pending Day-1" || status === "Qualified / Watch") return "badge-warn";
  return "badge-trap";
}
