(() => {
  "use strict";

  const FALLBACK_COLORS = {
    indigo: "#4f46e5",
    blue: "#2563eb",
    slate: "#64748b",
    border: "#e2e8f0",
    ink: "#101828",
  };

  const chartFont = "'Plus Jakarta Sans', system-ui, -apple-system, 'Segoe UI', sans-serif";
  const reducedMotion =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const animation = reducedMotion ? false : { duration: 450 };

  const readPayload = (id) => {
    const element = document.getElementById(id);
    if (!element) {
      return null;
    }

    let payload;
    try {
      payload = JSON.parse(element.textContent);
    } catch {
      return null;
    }

    if (
      !payload ||
      !Array.isArray(payload.labels) ||
      !Array.isArray(payload.values) ||
      payload.labels.length === 0 ||
      payload.labels.length !== payload.values.length
    ) {
      return null;
    }

    const total = payload.values.reduce((sum, value) => {
      const number = Number(value);
      return sum + (Number.isFinite(number) ? Math.max(number, 0) : 0);
    }, 0);

    return total > 0 ? payload : null;
  };

  const showFallback = (canvas) => {
    if (!canvas) {
      return;
    }
    const container = canvas.closest("[data-chart-container]");
    canvas.hidden = true;
    const fallback = container ? container.querySelector("[data-chart-fallback]") : null;
    if (fallback) {
      fallback.hidden = false;
    }
  };

  const readColor = (styles, variable, fallback) =>
    styles.getPropertyValue(variable).trim() || fallback;

  const getColors = () => {
    const styles = window.getComputedStyle(document.documentElement);
    return {
      indigo: readColor(styles, "--lf-indigo-600", FALLBACK_COLORS.indigo),
      blue: readColor(styles, "--lf-blue-600", FALLBACK_COLORS.blue),
      slate: readColor(styles, "--lf-slate-500", FALLBACK_COLORS.slate),
      border: readColor(styles, "--lf-border", FALLBACK_COLORS.border),
      ink: readColor(styles, "--lf-ink", FALLBACK_COLORS.ink),
    };
  };

  const canvases = Array.from(document.querySelectorAll(".dashboard-chart__canvas"));
  if (canvases.length === 0) {
    return;
  }

  const chartConstructor = window.Chart;
  if (typeof chartConstructor !== "function") {
    canvases.forEach(showFallback);
    return;
  }

  const colors = getColors();
  const trendCanvas = document.getElementById("click-trend-chart");
  const distributionCanvas = document.getElementById("click-distribution-chart");

  if (trendCanvas) {
    const payload = readPayload("click-trend-data");
    if (!payload) {
      showFallback(trendCanvas);
    } else {
      try {
        new chartConstructor(trendCanvas, {
          type: "line",
          data: {
            labels: payload.labels,
            datasets: [
              {
                label: "Clicks",
                data: payload.values,
                borderColor: colors.indigo,
                backgroundColor: "rgba(79, 70, 229, 0.12)",
                borderWidth: 2.5,
                fill: true,
                tension: 0.3,
                pointRadius: payload.labels.length > 45 ? 0 : 3,
                pointHoverRadius: 5,
                pointBackgroundColor: colors.indigo,
                pointBorderColor: colors.indigo,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            animation,
            interaction: { mode: "index", intersect: false },
            plugins: {
              legend: { display: false },
              tooltip: {
                callbacks: {
                  label: (context) => {
                    const value = Number(context.parsed.y) || 0;
                    return `${value} click${value === 1 ? "" : "s"}`;
                  },
                },
              },
            },
            scales: {
              x: {
                grid: { display: false },
                border: { color: colors.border },
                ticks: {
                  autoSkip: true,
                  color: colors.slate,
                  font: { family: chartFont, size: 11 },
                  maxRotation: 0,
                  maxTicksLimit: 10,
                },
              },
              y: {
                beginAtZero: true,
                border: { display: false },
                grid: { color: "rgba(226, 232, 240, 0.85)" },
                ticks: {
                  color: colors.slate,
                  font: { family: chartFont, size: 11 },
                  precision: 0,
                },
              },
            },
          },
        });
      } catch {
        showFallback(trendCanvas);
      }
    }
  }

  if (distributionCanvas) {
    const payload = readPayload("click-distribution-data");
    if (!payload) {
      showFallback(distributionCanvas);
    } else {
      const palette = [
        colors.indigo,
        colors.blue,
        "#818cf8",
        "#60a5fa",
        "#a5b4fc",
        "#94a3b8",
      ];
      const distributionTotal = payload.values.reduce(
        (sum, value) => sum + (Number(value) || 0),
        0,
      );
      try {
        new chartConstructor(distributionCanvas, {
          type: "doughnut",
          data: {
            labels: payload.labels,
            datasets: [
              {
                label: "Clicks",
                data: payload.values,
                backgroundColor: payload.labels.map(
                  (_, index) => palette[index % palette.length],
                ),
                borderColor: "#ffffff",
                borderWidth: 2,
                hoverOffset: 4,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            animation,
            cutout: "62%",
            plugins: {
              legend: {
                position: "bottom",
                labels: {
                  color: colors.ink,
                  boxWidth: 12,
                  boxHeight: 12,
                  padding: 14,
                  usePointStyle: true,
                  pointStyle: "circle",
                  font: { family: chartFont, size: 11 },
                },
              },
              tooltip: {
                callbacks: {
                  label: (context) => {
                    const value = Number(context.parsed) || 0;
                    const percent =
                      distributionTotal > 0
                        ? ((value / distributionTotal) * 100).toFixed(1)
                        : "0.0";
                    return `${context.label}: ${value} click${value === 1 ? "" : "s"} (${percent}%)`;
                  },
                },
              },
            },
          },
        });
      } catch {
        showFallback(distributionCanvas);
      }
    }
  }
})();
