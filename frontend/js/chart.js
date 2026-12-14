/**
 * TradingView Lightweight Charts (Strictly Light Theme) with EMA, Pivot/SL/Target & RSI panes.
 */

export function renderStockCharts(priceContainer, rsiContainer, chartData, setup, toggles) {
  const LWC = window.LightweightCharts;
  if (!LWC) {
    priceContainer.innerHTML = '<div style="padding:24px;color:#DC2626;">Chart library failed to load.</div>';
    return null;
  }

  priceContainer.innerHTML = "";
  rsiContainer.innerHTML = "";
  priceContainer.style.position = "relative";

  const commonOptions = {
    layout: {
      background: { type: "solid", color: "#FFFFFF" },
      textColor: "#334155",
      fontFamily: "'JetBrains Mono', ui-monospace, monospace",
    },
    grid: {
      vertLines: { color: "#F1F5F9" },
      horzLines: { color: "#F1F5F9" },
    },
    crosshair: {
      mode: LWC.CrosshairMode.Normal,
      vertLine: { color: "#94A3B8", labelBackgroundColor: "#0F172A" },
      horzLine: { color: "#94A3B8", labelBackgroundColor: "#0F172A" },
    },
    rightPriceScale: {
      borderColor: "#E2E8F0",
    },
    timeScale: {
      borderColor: "#E2E8F0",
      timeVisible: Boolean(chartData.is_intraday),
      secondsVisible: false,
    },
  };

  const priceChart = LWC.createChart(priceContainer, {
    ...commonOptions,
    width: priceContainer.clientWidth || 760,
    height: priceContainer.clientHeight || 390,
  });

  const candleSeries = priceChart.addCandlestickSeries({
    upColor: "#059669",
    downColor: "#DC2626",
    borderUpColor: "#059669",
    borderDownColor: "#DC2626",
    wickUpColor: "#059669",
    wickDownColor: "#DC2626",
  });
  candleSeries.setData(chartData.candles);

  // Volume Histogram in bottom 20% of price chart
  const volSeries = priceChart.addHistogramSeries({
    priceFormat: { type: "volume" },
    priceScaleId: "vol",
  });
  priceChart.priceScale("vol").applyOptions({
    scaleMargins: { top: 0.80, bottom: 0.0 },
  });
  volSeries.setData(
    chartData.volume.map((v) => ({
      time: v.time,
      value: v.value,
      color: v.color === "#059669" ? "rgba(5, 150, 105, 0.25)" : "rgba(220, 38, 38, 0.25)",
    }))
  );

  // Toggleable EMAs
  if (toggles.ema20) {
    const s20 = priceChart.addLineSeries({ color: "#2563EB", lineWidth: 1.5, title: "20 EMA" });
    s20.setData(chartData.ema20);
  }
  if (toggles.ema50) {
    const s50 = priceChart.addLineSeries({ color: "#D97706", lineWidth: 1.5, title: "50 EMA" });
    s50.setData(chartData.ema50);
  }
  if (toggles.ema200) {
    const s200 = priceChart.addLineSeries({ color: "#64748B", lineWidth: 1.5, lineStyle: LWC.LineStyle.Dashed, title: "200 EMA" });
    s200.setData(chartData.ema200);
  }

  // Price Levels: Pivot, Stop-Loss, T1 & T2
  if (toggles.levels && setup) {
    if (setup.pivot) {
      candleSeries.createPriceLine({
        price: setup.pivot,
        color: "#2563EB",
        lineWidth: 1.5,
        lineStyle: LWC.LineStyle.Dashed,
        axisLabelVisible: true,
        title: "Pivot",
      });
    }
    if (setup.stop_loss) {
      candleSeries.createPriceLine({
        price: setup.stop_loss,
        color: "#DC2626",
        lineWidth: 1.5,
        lineStyle: LWC.LineStyle.Solid,
        axisLabelVisible: true,
        title: "Stop-Loss",
      });
    }
    if (setup.target_1) {
      candleSeries.createPriceLine({
        price: setup.target_1,
        color: "#059669",
        lineWidth: 1,
        lineStyle: LWC.LineStyle.Dashed,
        axisLabelVisible: true,
        title: "Target 1 (2R)",
      });
    }
    if (setup.target_2) {
      candleSeries.createPriceLine({
        price: setup.target_2,
        color: "#047857",
        lineWidth: 1,
        lineStyle: LWC.LineStyle.Dotted,
        axisLabelVisible: true,
        title: "Target 2 (3R)",
      });
    }
    if (setup.hpz && setup.hpz.hpz_active) {
      if (setup.hpz.matched_fib_price) {
        candleSeries.createPriceLine({
          price: setup.hpz.matched_fib_price,
          color: "#7C3AED",
          lineWidth: 1,
          lineStyle: LWC.LineStyle.Dashed,
          axisLabelVisible: true,
          title: `Fib ${setup.hpz.matched_fib_ratio || ""}`,
        });
      }
      if (setup.hpz.ob_low && setup.hpz.ob_high) {
        candleSeries.createPriceLine({
          price: setup.hpz.ob_high,
          color: "#0D9488",
          lineWidth: 1,
          lineStyle: LWC.LineStyle.Dotted,
          axisLabelVisible: false,
          title: "OB High",
        });
        candleSeries.createPriceLine({
          price: setup.hpz.ob_low,
          color: "#0D9488",
          lineWidth: 1,
          lineStyle: LWC.LineStyle.Dotted,
          axisLabelVisible: false,
          title: "OB Low",
        });
      }
    }
  }

  // RSI(14) Sub-Chart
  const rsiChart = LWC.createChart(rsiContainer, {
    ...commonOptions,
    width: rsiContainer.clientWidth || 760,
    height: rsiContainer.clientHeight || 145,
  });

  const rsiSeries = rsiChart.addLineSeries({
    color: "#2563EB",
    lineWidth: 1.8,
    title: "RSI(14)",
  });
  rsiSeries.setData(chartData.rsi);
  rsiSeries.createPriceLine({ price: 72, color: "#D97706", lineWidth: 1, lineStyle: LWC.LineStyle.Dashed, title: "72" });
  rsiSeries.createPriceLine({ price: 55, color: "#059669", lineWidth: 1, lineStyle: LWC.LineStyle.Dashed, title: "55" });

  // Fit last ~90 bars cleanly and synchronize time scales
  const totalBars = chartData.candles.length;
  if (totalBars > 95) {
    priceChart.timeScale().setVisibleLogicalRange({ from: totalBars - 95, to: totalBars + 4 });
    rsiChart.timeScale().setVisibleLogicalRange({ from: totalBars - 95, to: totalBars + 4 });
  } else {
    priceChart.timeScale().fitContent();
    rsiChart.timeScale().fitContent();
  }

  let syncing = false;
  let rafId = null;

  // Horizontal Volume-at-Price (Volume Profile) overlay aligned to price scale
  const vpCanvas = document.createElement("canvas");
  vpCanvas.style.cssText =
    "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:2;";
  priceContainer.appendChild(vpCanvas);

  const volByTime = new Map((chartData.volume || []).map((v) => [v.time, Number(v.value || 0)]));

  function drawVolumeProfile() {
    const width = priceContainer.clientWidth || 760;
    const height = priceContainer.clientHeight || 390;
    const dpr = window.devicePixelRatio || 1;
    vpCanvas.width = Math.max(1, Math.round(width * dpr));
    vpCanvas.height = Math.max(1, Math.round(height * dpr));

    const ctx = vpCanvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    if (toggles.volumeProfile === false || !chartData.candles || !chartData.candles.length) {
      return;
    }

    const candles = chartData.candles;
    const visRange = priceChart.timeScale().getVisibleLogicalRange();
    let fromIdx = visRange ? Math.max(0, Math.floor(visRange.from)) : 0;
    let toIdx = visRange ? Math.min(candles.length - 1, Math.ceil(visRange.to)) : candles.length - 1;
    if (toIdx < fromIdx) {
      fromIdx = 0;
      toIdx = candles.length - 1;
    }

    let minLow = Infinity;
    let maxHigh = -Infinity;
    for (let i = fromIdx; i <= toIdx; i++) {
      const c = candles[i];
      if (c.low < minLow) minLow = c.low;
      if (c.high > maxHigh) maxHigh = c.high;
    }
    if (!Number.isFinite(minLow) || !Number.isFinite(maxHigh) || maxHigh <= minLow) return;

    const numBins = 26;
    const step = (maxHigh - minLow) / numBins;
    const bins = Array.from({ length: numBins }, () => ({ up: 0, down: 0, total: 0 }));

    for (let i = fromIdx; i <= toIdx; i++) {
      const c = candles[i];
      const rawVol = volByTime.get(c.time) || 0;
      const vol = rawVol > 0 ? rawVol : 1; // TPO price-activity fallback if feed reports 0 volume (e.g. index intraday)
      const isUp = c.close >= c.open;
      const bStart = Math.max(0, Math.min(numBins - 1, Math.floor((c.low - minLow) / step)));
      const bEnd = Math.max(bStart, Math.min(numBins - 1, Math.floor((c.high - minLow) / step)));
      const span = bEnd - bStart + 1;
      const share = vol / span;
      for (let b = bStart; b <= bEnd; b++) {
        if (isUp) bins[b].up += share;
        else bins[b].down += share;
        bins[b].total += share;
      }
    }

    let maxBinVol = 0;
    let totalProfileVol = 0;
    let pocIdx = -1;
    for (let b = 0; b < numBins; b++) {
      totalProfileVol += bins[b].total;
      if (bins[b].total > maxBinVol) {
        maxBinVol = bins[b].total;
        pocIdx = b;
      }
    }
    if (maxBinVol <= 0 || pocIdx < 0) return;

    // Value Area (70% of total volume expanding around POC)
    const inVA = new Set([pocIdx]);
    let vaVol = bins[pocIdx].total;
    let loIdx = pocIdx - 1;
    let hiIdx = pocIdx + 1;
    while (vaVol < totalProfileVol * 0.70 && (loIdx >= 0 || hiIdx < numBins)) {
      const loV = loIdx >= 0 ? bins[loIdx].total : -1;
      const hiV = hiIdx < numBins ? bins[hiIdx].total : -1;
      if (hiV >= loV && hiIdx < numBins) {
        vaVol += hiV;
        inVA.add(hiIdx++);
      } else if (loIdx >= 0) {
        vaVol += loV;
        inVA.add(loIdx--);
      } else {
        break;
      }
    }
    const vaLowIdx = Math.min(...inVA);
    const vaHighIdx = Math.max(...inVA);
    const valPrice = minLow + vaLowIdx * step;
    const vahPrice = minLow + (vaHighIdx + 1) * step;
    const pocPriceNum = minLow + (pocIdx + 0.5) * step;

    const rightAxisWidth = priceChart.priceScale("right").width() || 64;
    const plotRight = Math.max(100, width - rightAxisWidth - 2);
    const maxBarWidth = Math.min(150, plotRight * 0.26);
    const plotBottom = Math.max(40, height - 28);

    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, plotRight, plotBottom);
    ctx.clip();

    // 1. Shade 70% Value Area band (VAL -> VAH) across the chart
    const yVah = candleSeries.priceToCoordinate(vahPrice);
    const yVal = candleSeries.priceToCoordinate(valPrice);
    const yPoc = candleSeries.priceToCoordinate(pocPriceNum);

    if (yVah !== null && yVal !== null) {
      const vaTop = Math.min(yVah, yVal);
      const vaH = Math.abs(yVal - yVah);
      ctx.fillStyle = "rgba(37, 99, 235, 0.045)";
      ctx.fillRect(0, vaTop, plotRight, vaH);
    }

    // Helper to draw full-width zone line + left-side pill label
    function drawZoneLine(yCoord, color, label, dashed) {
      if (yCoord === null || yCoord < 4 || yCoord > plotBottom - 4) return;
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = dashed ? 1 : 1.5;
      if (dashed) ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(0, yCoord);
      ctx.lineTo(plotRight, yCoord);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.font = "600 10px 'JetBrains Mono', ui-monospace, monospace";
      const lw = ctx.measureText(label).width;
      const boxY = Math.max(28, Math.min(plotBottom - 18, yCoord - 9));
      ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.fillRect(8, boxY, lw + 10, 16);
      ctx.strokeRect(8, boxY, lw + 10, 16);
      ctx.fillStyle = color;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(label, 13, boxY + 8);
      ctx.restore();
    }

    drawZoneLine(yVah, "#475569", `VAH ₹${vahPrice.toFixed(1)}`, true);
    drawZoneLine(yVal, "#475569", `VAL ₹${valPrice.toFixed(1)}`, true);
    drawZoneLine(yPoc, "#1D4ED8", `POC ₹${pocPriceNum.toFixed(1)}`, false);

    // 2. Draw horizontal Volume Profile bars + HVN / LVN markers
    for (let b = 0; b < numBins; b++) {
      const bin = bins[b];
      if (bin.total <= 0) continue;
      const pLow = minLow + b * step;
      const pHigh = pLow + step;
      const yTop = candleSeries.priceToCoordinate(pHigh);
      const yBot = candleSeries.priceToCoordinate(pLow);
      if (yTop === null || yBot === null) continue;

      const barY = Math.min(yTop, yBot) + 1;
      const barH = Math.max(2, Math.abs(yBot - yTop) - 2);
      const totalW = Math.max(2, (bin.total / maxBinVol) * maxBarWidth);
      const upW = totalW * (bin.up / bin.total);
      const downW = totalW - upW;
      const startX = plotRight - totalW;
      const isVa = inVA.has(b);
      const isHvn = b !== pocIdx && bin.total >= maxBinVol * 0.72;
      const isLvn = isVa && bin.total <= maxBinVol * 0.22;

      if (downW > 0) {
        ctx.fillStyle = b === pocIdx ? "rgba(220, 38, 38, 0.45)" : isVa ? "rgba(220, 38, 38, 0.28)" : "rgba(220, 38, 38, 0.14)";
        ctx.fillRect(startX, barY, downW, barH);
      }
      if (upW > 0) {
        ctx.fillStyle = b === pocIdx ? "rgba(5, 150, 105, 0.48)" : isVa ? "rgba(5, 150, 105, 0.32)" : "rgba(5, 150, 105, 0.16)";
        ctx.fillRect(startX + downW, barY, upW, barH);
      }

      if (b === pocIdx) {
        ctx.strokeStyle = "rgba(37, 99, 235, 0.95)";
        ctx.lineWidth = 1.4;
        ctx.strokeRect(startX + 0.5, barY + 0.5, Math.max(1, totalW - 1), Math.max(1, barH - 1));
      } else if (isHvn) {
        ctx.strokeStyle = "rgba(217, 119, 6, 0.75)";
        ctx.lineWidth = 1;
        ctx.strokeRect(startX + 0.5, barY + 0.5, Math.max(1, totalW - 1), Math.max(1, barH - 1));
        ctx.font = "600 9px 'JetBrains Mono', ui-monospace, monospace";
        ctx.fillStyle = "#B45309";
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillText("HVN", startX - 4, barY + barH / 2);
      } else if (isLvn) {
        ctx.font = "600 9px 'JetBrains Mono', ui-monospace, monospace";
        ctx.fillStyle = "#94A3B8";
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillText("LVN", startX - 4, barY + barH / 2);
      }
    }

    // 3. Compact VPVR summary pill at top-left showing visible bar count & zones
    const visibleBarsCount = Math.max(1, toIdx - fromIdx + 1);
    const legendText = `VP (${visibleBarsCount} bars)  POC ₹${pocPriceNum.toFixed(1)}  |  VAH ₹${vahPrice.toFixed(1)}  |  VAL ₹${valPrice.toFixed(1)}`;
    ctx.font = "600 10.5px 'JetBrains Mono', ui-monospace, monospace";
    const textW = ctx.measureText(legendText).width;
    ctx.fillStyle = "rgba(248, 250, 252, 0.94)";
    ctx.strokeStyle = "#CBD5E1";
    ctx.lineWidth = 1;
    ctx.fillRect(8, 8, textW + 14, 20);
    ctx.strokeRect(8, 8, textW + 14, 20);
    ctx.fillStyle = "#1E293B";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(legendText, 15, 18);

    ctx.restore();
  }

  function scheduleVolumeProfile() {
    if (rafId !== null) cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(() => {
      rafId = null;
      drawVolumeProfile();
    });
  }

  scheduleVolumeProfile();
  setTimeout(scheduleVolumeProfile, 120);

  priceChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    scheduleVolumeProfile();
    if (syncing || !range) return;
    syncing = true;
    rsiChart.timeScale().setVisibleLogicalRange(range);
    syncing = false;
  });
  rsiChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    if (syncing || !range) return;
    syncing = true;
    priceChart.timeScale().setVisibleLogicalRange(range);
    syncing = false;
  });

  const onInteract = () => scheduleVolumeProfile();
  priceContainer.addEventListener("wheel", onInteract, { passive: true });
  priceContainer.addEventListener("pointerup", onInteract, { passive: true });

  const ro = new ResizeObserver(() => {
    if (priceContainer.clientWidth > 0) {
      priceChart.applyOptions({ width: priceContainer.clientWidth });
      rsiChart.applyOptions({ width: rsiContainer.clientWidth });
      scheduleVolumeProfile();
    }
  });
  ro.observe(priceContainer);

  return () => {
    if (rafId !== null) cancelAnimationFrame(rafId);
    priceContainer.removeEventListener("wheel", onInteract);
    priceContainer.removeEventListener("pointerup", onInteract);
    ro.disconnect();
    priceChart.remove();
    rsiChart.remove();
  };
}
