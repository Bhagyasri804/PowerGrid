/* PowerGrid Chart.js rendering helpers with empty states */
window.PowerGridCharts = (function () {
  const PALETTE = [
    "#315FCA",
    "#172B4D",
    "#0F766E",
    "#D97706",
    "#DC2626",
    "#0284C7",
    "#4F46E5",
    "#64748B",
  ];

  function hasData(values) {
    return Array.isArray(values) && values.length > 0 && values.some(function (v) { return Number(v) !== 0; });
  }

  function showEmptyState(canvas, message) {
    const parent = canvas.parentElement;
    canvas.style.display = "none";
    const empty = document.createElement("div");
    empty.className = "pg-empty-chart";
    empty.innerHTML =
      '<i class="bi bi-bar-chart-line fs-2 mb-2 text-secondary"></i>' +
      '<div class="fw-semibold small">' + (message || "No records available yet") + "</div>" +
      '<div class="text-muted" style="font-size:0.75rem;">Charts update automatically as data is recorded.</div>';
    parent.appendChild(empty);
  }

  function renderLine(canvasId, labels, values, label, color) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === "undefined") return;
    if (!labels || !labels.length || !hasData(values)) {
      showEmptyState(canvas, "No trend records yet");
      return;
    }
    new Chart(canvas, {
      type: "line",
      data: {
        labels: labels,
        datasets: [{
          label: label,
          data: values,
          borderColor: color || "#315FCA",
          backgroundColor: (color || "#315FCA") + "1A",
          borderWidth: 2.5,
          fill: true,
          tension: 0.35,
          pointRadius: 3.5,
          pointHoverRadius: 5.5,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: { beginAtZero: true, grid: { color: "#EEF2F6" } },
          x: { grid: { display: false } },
        },
      },
    });
  }

  function renderBar(canvasId, labels, values, label, horizontal, color) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === "undefined") return;
    if (!labels || !labels.length || !hasData(values)) {
      showEmptyState(canvas, "No chart records yet");
      return;
    }
    new Chart(canvas, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [{
          label: label,
          data: values,
          backgroundColor: color || PALETTE[0],
          borderRadius: 6,
          maxBarThickness: 38,
        }],
      },
      options: {
        indexAxis: horizontal ? "y" : "x",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { beginAtZero: true, grid: { display: Boolean(horizontal), color: "#EEF2F6" } },
          y: { beginAtZero: true, grid: { display: !horizontal, color: "#EEF2F6" } },
        },
      },
    });
  }

  function renderGroupedBar(canvasId, labels, seriesA, seriesB, labelA, labelB) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === "undefined") return;
    if (!labels || !labels.length || (!hasData(seriesA) && !hasData(seriesB))) {
      showEmptyState(canvas, "No billing comparison data yet");
      return;
    }
    new Chart(canvas, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          { label: labelA, data: seriesA, backgroundColor: "#172B4D", borderRadius: 5 },
          { label: labelB, data: seriesB, backgroundColor: "#315FCA", borderRadius: 5 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom" } },
        scales: {
          y: { beginAtZero: true, grid: { color: "#EEF2F6" } },
          x: { grid: { display: false } },
        },
      },
    });
  }

  function renderDoughnut(canvasId, labels, values, emptyMsg) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || typeof Chart === "undefined") return;
    if (!labels || !labels.length || !hasData(values)) {
      showEmptyState(canvas, emptyMsg || "No distribution data yet");
      return;
    }
    new Chart(canvas, {
      type: "doughnut",
      data: {
        labels: labels,
        datasets: [{
          data: values,
          backgroundColor: PALETTE.slice(0, labels.length),
          borderWidth: 2,
          borderColor: "#FFFFFF",
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, padding: 12 } },
        },
      },
    });
  }

  return {
    PALETTE: PALETTE,
    renderLine: renderLine,
    renderBar: renderBar,
    renderGroupedBar: renderGroupedBar,
    renderDoughnut: renderDoughnut,
  };
})();
