/* FUSE dashboard rendering. Reads window.FUSE_DATA (bundled by
   dashboard/build_dashboard_data.py) and renders every section with plain
   DOM/SVG — no charting library, so every visual choice here is deliberate. */

(function () {
  "use strict";

  const DATA = window.FUSE_DATA;
  const analysis = DATA.analysis;
  const insightsRaw = DATA.insights;
  const verification = DATA.verification;

  const DEPT_COLOR = {
    Sales: "var(--dept-sales)",
    Operations: "var(--dept-operations)",
    Technology: "var(--dept-technology)",
    Marketing: "var(--dept-marketing)",
  };
  // Resolved hex (for SVG fill, which can't read CSS custom props directly
  // in all contexts reliably across inline SVG usages here).
  const DEPT_HEX = {
    Sales: "#257de0",
    Operations: "#f47230",
    Technology: "#00897a",
    Marketing: "#b9860a",
  };
  const DEPT_ORDER = ["Sales", "Operations", "Technology", "Marketing"];
  const MONTH_ABBR = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const fmtUSD = (n) => "$" + Math.round(n).toLocaleString("en-US");
  const fmtUSD2 = (n) => "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmtPct = (n, digits = 1) => (n > 0 ? "+" : "") + n.toFixed(digits) + "%";

  // ---------------- Run metadata ----------------
  document.getElementById("run-meta").innerHTML =
    `${analysis.kpis.transaction_count.toLocaleString()} transactions analyzed<br>` +
    `${insightsRaw.length} AI commentary lines generated &amp; checked`;

  // ---------------- Assumptions (sidebar) ----------------
  const tol = verification.tolerances;
  const assumptionsEl = document.getElementById("assumptions-list");
  const assumptions = [
    ["Anomaly method", `${analysis.anomalies.method}, |z| ≥ ${analysis.anomalies.threshold}, computed ${analysis.anomalies.scope}.`],
    ["Verification tolerance", `Dollar claims: within $${tol.dollar_abs_floor.toFixed(2)} or ${(tol.dollar_pct_tolerance * 100).toFixed(1)}% of ground truth, whichever is larger. Percent claims: within ${tol.pct_point_tolerance} pct. point.`],
    ["Variance convention", "variance % = (actual − budget) / budget. Positive = unfavorable (over budget)."],
    ["Time-saved estimate", "Assumes ~6 minutes of manual analyst time per department/month variance line (pull ledger, compute variance, identify driver, draft commentary) — a planning assumption, not a measured figure."],
  ];
  assumptionsEl.innerHTML = assumptions.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");

  // ---------------- Metric strip ----------------
  const kpis = analysis.kpis;
  const verifiedPassRate = verification.summary.pass_rate * 100;
  const manualMinutes = insightsRaw.length * 6;
  const manualHours = (manualMinutes / 60).toFixed(1);

  const metricTiles = [
    {
      label: "Overall variance",
      value: fmtPct(kpis.overall_variance_pct),
      cls: kpis.overall_variance_pct > 0 ? "positive" : "negative",
      footnote: `${fmtUSD(kpis.total_actual)} actual vs. ${fmtUSD(kpis.total_budget)} budget`,
    },
    {
      label: "Anomalies flagged",
      value: String(kpis.anomaly_count_total),
      cls: "",
      footnote: `of ${analysis.anomalies.all_cells.length} department/month cells reviewed`,
    },
    {
      label: "AI-claim verification",
      value: verifiedPassRate.toFixed(0) + "%",
      cls: verifiedPassRate === 100 ? "negative" : "positive",
      footnote: `${verification.summary.verified_count}/${verification.summary.total_claims_checked} commentary lines fully verified`,
    },
    {
      label: "Est. analyst time saved",
      value: `~${manualHours}h`,
      cls: "",
      footnote: `vs. ~${manualMinutes} min manual (assumption, see sidebar) — pipeline runtime: <0.3s`,
    },
  ];
  document.getElementById("metric-strip").innerHTML = metricTiles
    .map(
      (t) => `<div class="metric-tile">
        <div class="label">${t.label}</div>
        <div class="value ${t.cls}">${t.value}</div>
        <div class="footnote">${t.footnote}</div>
      </div>`
    )
    .join("");

  // ---------------- Tooltip helper ----------------
  const tooltipEl = document.getElementById("tooltip");
  function showTooltip(evt, html) {
    tooltipEl.innerHTML = html;
    tooltipEl.style.left = evt.clientX + "px";
    tooltipEl.style.top = evt.clientY + "px";
    tooltipEl.classList.add("visible");
  }
  function hideTooltip() {
    tooltipEl.classList.remove("visible");
  }

  const svgns = "http://www.w3.org/2000/svg";
  function el(tag, attrs) {
    const e = document.createElementNS(svgns, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }

  // ---------------- Chart 1: department totals, budget vs actual ----------------
  (function renderDeptBars() {
    const svg = document.getElementById("chart-dept-bars");
    const totals = analysis.variance.by_department_total;
    const W = 640, H = 320, padL = 70, padR = 20, padT = 16, padB = 36;
    const plotW = W - padL - padR, plotH = H - padT - padB;

    const maxVal = Math.max(...totals.map((d) => Math.max(d.budget_amount, d.actual_amount))) * 1.08;
    const groupW = plotW / totals.length;
    const barW = groupW * 0.28;

    const yScale = (v) => padT + plotH - (v / maxVal) * plotH;

    // gridlines + y axis labels
    const ticks = 5;
    for (let i = 0; i <= ticks; i++) {
      const v = (maxVal / ticks) * i;
      const y = yScale(v);
      svg.appendChild(el("line", { x1: padL, x2: W - padR, y1: y, y2: y, stroke: "#e6e4de", "stroke-width": 1 }));
      const t = el("text", { x: padL - 10, y: y + 4, "text-anchor": "end", class: "axis-label" });
      t.textContent = "$" + Math.round(v / 1000) + "k";
      svg.appendChild(t);
    }

    totals.forEach((d, i) => {
      const gx = padL + i * groupW + groupW / 2;
      const budgetX = gx - barW - 4;
      const actualX = gx + 4;

      const budgetY = yScale(d.budget_amount);
      const actualY = yScale(d.actual_amount);

      const budgetRect = el("rect", {
        x: budgetX, y: budgetY, width: barW, height: padT + plotH - budgetY,
        fill: "#b9bcc2", rx: 2, class: "bar-tooltip-target",
      });
      const actualRect = el("rect", {
        x: actualX, y: actualY, width: barW, height: padT + plotH - actualY,
        fill: DEPT_HEX[d.department], rx: 2, class: "bar-tooltip-target",
      });

      [budgetRect, actualRect].forEach((rect) => {
        rect.addEventListener("mousemove", (evt) => {
          showTooltip(
            evt,
            `<b>${d.department}</b><br>Budget: ${fmtUSD(d.budget_amount)}<br>Actual: ${fmtUSD(d.actual_amount)}<br>Variance: ${fmtPct(d.variance_pct)} (${fmtUSD(d.variance_dollars)})`
          );
        });
        rect.addEventListener("mouseleave", hideTooltip);
      });

      svg.appendChild(budgetRect);
      svg.appendChild(actualRect);

      const label = el("text", { x: gx, y: H - 10, "text-anchor": "middle", class: "axis-label" });
      label.textContent = d.department;
      label.setAttribute("font-weight", "600");
      label.setAttribute("fill", "#363a40");
      svg.appendChild(label);
    });

    document.getElementById("bar-legend").innerHTML =
      `<span><span class="swatch" style="background:#b9bcc2"></span>Budget</span>` +
      DEPT_ORDER.map((d) => `<span><span class="swatch" style="background:${DEPT_HEX[d]}"></span>${d} (actual)</span>`).join("");
  })();

  // ---------------- Chart 2: monthly variance % trend, small multiples as overlaid lines ----------------
  (function renderTrend() {
    const svg = document.getElementById("chart-trend");
    const byMonth = analysis.variance.by_department_month;
    const W = 440, H = 320, padL = 44, padR = 14, padT = 16, padB = 30;
    const plotW = W - padL - padR, plotH = H - padT - padB;

    const allPct = byMonth.map((d) => d.variance_pct);
    const maxAbs = Math.max(...allPct.map(Math.abs)) * 1.15;

    const xScale = (m) => padL + ((m - 1) / 11) * plotW;
    const yScale = (v) => padT + plotH / 2 - (v / maxAbs) * (plotH / 2);

    // zero baseline
    svg.appendChild(el("line", { x1: padL, x2: W - padR, y1: yScale(0), y2: yScale(0), stroke: "#c7c5bd", "stroke-width": 1.2 }));
    const zeroLabel = el("text", { x: padL - 8, y: yScale(0) + 4, "text-anchor": "end", class: "axis-label" });
    zeroLabel.textContent = "0%";
    svg.appendChild(zeroLabel);

    // month axis labels (every other month to avoid crowding)
    for (let m = 1; m <= 12; m += 2) {
      const t = el("text", { x: xScale(m), y: H - 10, "text-anchor": "middle", class: "axis-label" });
      t.textContent = MONTH_ABBR[m];
      svg.appendChild(t);
    }

    const flaggedSet = new Set(analysis.anomalies.flagged.map((a) => a.department + "-" + a.month));

    DEPT_ORDER.forEach((dept) => {
      const series = byMonth.filter((d) => d.department === dept).sort((a, b) => a.month - b.month);
      const points = series.map((d) => [xScale(d.month), yScale(d.variance_pct)]);
      const pathD = points.map((p, i) => (i === 0 ? "M" : "L") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
      svg.appendChild(el("path", { d: pathD, fill: "none", stroke: DEPT_HEX[dept], "stroke-width": 2, "stroke-linecap": "round" }));

      series.forEach((d, i) => {
        const isAnomaly = flaggedSet.has(dept + "-" + d.month);
        const r = isAnomaly ? 4.5 : 2.6;
        const dot = el("circle", {
          cx: points[i][0], cy: points[i][1], r: r,
          fill: isAnomaly ? "#b23030" : DEPT_HEX[dept],
          stroke: isAnomaly ? "#fff" : "none",
          "stroke-width": isAnomaly ? 1.5 : 0,
          class: "bar-tooltip-target",
        });
        dot.addEventListener("mousemove", (evt) => {
          showTooltip(
            evt,
            `<b>${dept}</b> — ${MONTH_ABBR[d.month]}<br>Variance: ${fmtPct(d.variance_pct)}${isAnomaly ? "<br><b style=\"color:#ff8a8a\">flagged anomaly</b>" : ""}`
          );
        });
        dot.addEventListener("mouseleave", hideTooltip);
        svg.appendChild(dot);
      });
    });

    const title = el("text", { x: padL, y: 12, class: "axis-label", "font-weight": "600" });
    title.textContent = "Variance % by month (red = flagged anomaly)";
    svg.insertBefore(title, svg.firstChild);
  })();

  // ---------------- Anomalies table ----------------
  document.getElementById("anomaly-method-note").textContent =
    `Method: ${analysis.anomalies.method}, computed ${analysis.anomalies.scope}. A cell is flagged when |z| ≥ ${analysis.anomalies.threshold}. ` +
    `${analysis.anomalies.anomaly_count} of ${analysis.anomalies.all_cells.length} department/month cells were flagged.`;

  const tbody = document.getElementById("anomaly-table-body");
  const sortedCells = [...analysis.anomalies.all_cells].sort((a, b) => Math.abs(b.z_score) - Math.abs(a.z_score));
  tbody.innerHTML = sortedCells
    .map((c) => {
      const pillClass = c.variance_dollars > 0 ? "unfavorable" : "favorable";
      return `<tr>
        <td class="dept-cell">${c.department}</td>
        <td>${MONTH_ABBR[c.month]}</td>
        <td><span class="pill ${pillClass}">${fmtPct(c.variance_pct)}</span></td>
        <td>${fmtUSD(c.variance_dollars)}</td>
        <td>${c.z_score.toFixed(2)}</td>
        <td>${c.flagged ? '<span class="verify-badge unverified" style="background:var(--status-critical-bg);color:var(--status-critical)">FLAGGED</span>' : '<span style="color:var(--ink-400)">—</span>'}</td>
      </tr>`;
    })
    .join("");

  // ---------------- Insights + verification ----------------
  const verifByKey = {};
  verification.records.forEach((r) => {
    verifByKey[r.department + "-" + r.month] = r;
  });

  function renderInsights(filter) {
    const list = document.getElementById("insight-list");
    const items = insightsRaw
      .map((ins) => ({ ins, v: verifByKey[ins.department + "-" + ins.month] }))
      .filter(({ v }) => {
        if (filter === "verified") return v.overall_status === "VERIFIED";
        if (filter === "unverified") return v.overall_status === "UNVERIFIED";
        return true;
      })
      .sort((a, b) => Math.abs(b.ins.variance_dollars) - Math.abs(a.ins.variance_dollars));

    list.innerHTML = items
      .map(({ ins, v }) => {
        const verified = v.overall_status === "VERIFIED";
        const claimLine = Object.entries(v.claims)
          .map(([k, cv]) => `${k.replace(/_/g, " ")}: ${cv.status === "VERIFIED" ? "✓" : "✗"}`)
          .join(" · ");
        return `<div class="insight-card">
          <div class="insight-dept">
            <span class="dept-dot" style="background:${DEPT_HEX[ins.department]}"></span>
            <div>${ins.department}<span class="insight-month">${MONTH_ABBR[ins.month]}</span></div>
          </div>
          <div class="insight-commentary">
            ${ins.commentary}
            <span class="source-tag">source: ${ins.source}</span>
          </div>
          <div class="verify-status">
            <span class="verify-badge ${verified ? "verified" : "unverified"}">${verified ? "VERIFIED" : "UNVERIFIED"}</span>
            <div class="verify-claims-detail">${claimLine}</div>
          </div>
        </div>`;
      })
      .join("") || `<p style="color:var(--ink-400);font-size:13px;">No insights match this filter.</p>`;
  }

  renderInsights("all");
  document.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderInsights(btn.dataset.filter);
    });
  });
})();
