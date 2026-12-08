/**
 * TradingView Lightweight Charts (Strictly Light Theme) with EMA, Pivot/SL/Target & RSI panes.
 */

export function renderStockCharts(priceContainer, rsiContainer, chartData, setup, toggles, volContainer = null) {
  const LWC = window.LightweightCharts;
  if (!LWC) {
    priceContainer.innerHTML = '<div style="padding:24px;color:#DC2626;">Chart library failed to load.</div>';
    return null;
  }

  priceContainer.innerHTML = "";
  if (volContainer) volContainer.innerHTML = "";
  rsiContainer.innerHTML = "";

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
      timeVisible: true,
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

  const showVolPane = Boolean(volContainer && toggles.volume !== false);
  let volChart = null;
  if (!showVolPane && toggles.volume !== false) {
    // Fallback overlay when no dedicated volume container is provided
    const volSeries = priceChart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
    });
    priceChart.priceScale("vol").applyOptions({
      scaleMargins: { top: 0.80, bottom: 0.0 },
    });
    volSeries.setData(
      (chartData.volume || []).map((v) => ({
        time: v.time,
        value: v.value,
        color: v.color === "#059669" ? "rgba(5, 150, 105, 0.35)" : "rgba(220, 38, 38, 0.35)",
      }))
    );
  }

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
  }

  // Dedicated Volume & 20-DMA Sub-Chart
  if (showVolPane) {
    volChart = LWC.createChart(volContainer, {
      ...commonOptions,
      width: volContainer.clientWidth || 760,
      height: volContainer.clientHeight || 130,
    });
    const volBars = volChart.addHistogramSeries({
      priceFormat: { type: "volume" },
    });
    const rawVol = chartData.volume || [];
    volBars.setData(
      rawVol.map((v) => ({
        time: v.time,
        value: v.value,
        color: v.color === "#059669" ? "rgba(5, 150, 105, 0.72)" : "rgba(220, 38, 38, 0.72)",
      }))
    );
    const volAvg20 = [];
    let rollingSum = 0;
    for (let i = 0; i < rawVol.length; i++) {
      rollingSum += Number(rawVol[i].value || 0);
      if (i >= 20) rollingSum -= Number(rawVol[i - 20].value || 0);
      const denom = Math.min(i + 1, 20);
      volAvg20.push({ time: rawVol[i].time, value: Math.round(rollingSum / denom) });
    }
    const volAvgLine = volChart.addLineSeries({
      color: "#2563EB",
      lineWidth: 1.5,
      title: "20-DMA Vol",
      priceFormat: { type: "volume" },
    });
    volAvgLine.setData(volAvg20);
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
  const allCharts = [priceChart, ...(volChart ? [volChart] : []), rsiChart];
  const totalBars = chartData.candles.length;
  if (totalBars > 95) {
    const initialRange = { from: totalBars - 95, to: totalBars + 4 };
    allCharts.forEach((ch) => ch.timeScale().setVisibleLogicalRange(initialRange));
  } else {
    allCharts.forEach((ch) => ch.timeScale().fitContent());
  }

  let syncing = false;
  allCharts.forEach((src) => {
    src.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (syncing || !range) return;
      syncing = true;
      allCharts.forEach((dst) => {
        if (dst !== src) dst.timeScale().setVisibleLogicalRange(range);
      });
      syncing = false;
    });
  });

  const ro = new ResizeObserver(() => {
    if (priceContainer.clientWidth > 0) {
      priceChart.applyOptions({ width: priceContainer.clientWidth });
      if (volChart && volContainer) {
        volChart.applyOptions({ width: volContainer.clientWidth || priceContainer.clientWidth });
      }
      rsiChart.applyOptions({ width: rsiContainer.clientWidth });
    }
  });
  ro.observe(priceContainer);

  return () => {
    ro.disconnect();
    allCharts.forEach((ch) => ch.remove());
  };
}
