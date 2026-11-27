// LLM Cost Radar - Interactive Calculator & Filter Engine
(function () {
  const dataEl = document.getElementById("models-data");
  if (!dataEl) return;

  const models = JSON.parse(dataEl.textContent || "[]");
  const tbody = document.getElementById("models-tbody");
  const inInput = document.getElementById("calc-in");
  const outInput = document.getElementById("calc-out");
  const reqInput = document.getElementById("calc-req");
  const searchInput = document.getElementById("search-input");
  const summaryEl = document.getElementById("calc-summary-text");
  const countEl = document.getElementById("visible-count");
  const shareBtn = document.getElementById("copy-share-btn");
  const exportBtn = document.getElementById("export-csv-btn");

  const PRESETS = {
    chatbot: { in: 1000, out: 400, req: 100 },
    coding: { in: 12000, out: 2500, req: 80 },
    rag: { in: 25000, out: 800, req: 50 },
  };

  let activeFilter = document.body.dataset.defaultFilter || "all";
  let sortKey = "monthly";
  let sortDir = 1; // 1 = asc, -1 = desc

  // Load URL params (?in=2000&out=500&req=100)
  const params = new URLSearchParams(window.location.search);
  if (params.has("in")) inInput.value = Math.max(0, Number(params.get("in")) || 0);
  if (params.has("out")) outInput.value = Math.max(0, Number(params.get("out")) || 0);
  if (params.has("req")) reqInput.value = Math.max(0, Number(params.get("req")) || 0);
  if (params.has("q") && searchInput) searchInput.value = params.get("q") || "";

  function calcMonthly(m, inTok, outTok, reqDay) {
    if (m.v) return null; // variable pricing
    if (m.f) return 0;
    const monthlyReqs = reqDay * 30;
    const inCost = ((inTok * monthlyReqs) / 1e6) * m.i;
    const outCost = ((outTok * monthlyReqs) / 1e6) * m.o;
    return inCost + outCost;
  }

  function fmtMoney(val) {
    if (val === null || val === undefined) return "Variable";
    if (val === 0) return "$0.00";
    if (val < 0.01) return "$" + val.toFixed(4);
    if (val < 10) return "$" + val.toFixed(2);
    return "$" + val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtPrice1M(val) {
    if (val === null || val === undefined) return "Variable";
    if (val === 0) return "$0.00";
    if (val < 0.01) return "$" + val.toFixed(4);
    if (val < 1) return "$" + val.toFixed(3);
    return "$" + val.toFixed(2);
  }

  function fmtCtx(ctx) {
    if (!ctx) return "—";
    if (ctx >= 1000000) return (ctx / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
    if (ctx >= 1000) return Math.round(ctx / 1000) + "K";
    return String(ctx);
  }

  function escHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function syncUrl(inTok, outTok, reqDay) {
    const url = new URL(window.location.href);
    url.searchParams.set("in", String(inTok));
    url.searchParams.set("out", String(outTok));
    url.searchParams.set("req", String(reqDay));
    window.history.replaceState({}, "", url.toString());
  }

  function getFilteredAndSorted() {
    const inTok = Math.max(0, Number(inInput.value) || 0);
    const outTok = Math.max(0, Number(outInput.value) || 0);
    const reqDay = Math.max(0, Number(reqInput.value) || 0);
    const query = (searchInput ? searchInput.value : "").trim().toLowerCase();

    const rows = [];
    for (const m of models) {
      if (activeFilter === "free" && !m.f) continue;
      if (activeFilter === "budget" && (m.v || m.f || m.b >= 1.0)) continue;
      if (activeFilter === "vision" && !m.vis) continue;
      if (query) {
        const hay = (m.n + " " + m.id + " " + m.p).toLowerCase();
        if (!hay.includes(query)) continue;
      }
      const monthly = calcMonthly(m, inTok, outTok, reqDay);
      rows.push({ m, monthly });
    }

    rows.sort((a, b) => {
      let va, vb;
      if (sortKey === "monthly") {
        va = a.monthly === null ? 1e12 : a.monthly;
        vb = b.monthly === null ? 1e12 : b.monthly;
      } else if (sortKey === "in") {
        va = a.m.i === null ? 1e12 : a.m.i;
        vb = b.m.i === null ? 1e12 : b.m.i;
      } else if (sortKey === "out") {
        va = a.m.o === null ? 1e12 : a.m.o;
        vb = b.m.o === null ? 1e12 : b.m.o;
      } else if (sortKey === "ctx") {
        va = a.m.c;
        vb = b.m.c;
      } else {
        va = a.m.n.toLowerCase();
        vb = b.m.n.toLowerCase();
      }
      if (va < vb) return -1 * sortDir;
      if (va > vb) return 1 * sortDir;
      return b.m.c - a.m.c;
    });

    return { rows, inTok, outTok, reqDay };
  }

  function render() {
    const { rows, inTok, outTok, reqDay } = getFilteredAndSorted();
    syncUrl(inTok, outTok, reqDay);

    if (summaryEl) {
      const mIn = ((inTok * reqDay * 30) / 1e6).toFixed(2);
      const mOut = ((outTok * reqDay * 30) / 1e6).toFixed(2);
      summaryEl.textContent = `Monthly volume: ${mIn}M input + ${mOut}M output tokens (${(reqDay * 30).toLocaleString()} requests/mo)`;
    }
    if (countEl) {
      countEl.textContent = `${rows.length} models shown`;
    }

    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="muted">No models match your current filters.</td></tr>';
      return;
    }

    const htmlParts = [];
    for (const { m, monthly } of rows) {
      const nameHtml = m.seo
        ? `<a href="models/${escHtml(m.s)}.html">${escHtml(m.n)}</a>`
        : escHtml(m.n);
      const freeBadge = m.f ? '<span class="badge badge-free">FREE</span>' : "";
      const visBadge = m.vis ? '<span class="badge badge-vision">Vision</span>' : "";
      const costClass = m.f ? "monthly-cost free num" : "monthly-cost num";

      htmlParts.push(`<tr>
        <td class="model-cell">
          <div class="model-name">${nameHtml} ${freeBadge} ${visBadge}</div>
          <div class="model-id-row">
            <span class="mono">${escHtml(m.id)}</span>
            <button type="button" class="copy-btn" data-copy="${escHtml(m.id)}">Copy</button>
          </div>
        </td>
        <td>${escHtml(m.p)}</td>
        <td class="num">${fmtCtx(m.c)}</td>
        <td class="num">${fmtPrice1M(m.i)}</td>
        <td class="num">${fmtPrice1M(m.o)}</td>
        <td class="${costClass}">${fmtMoney(monthly)}/mo</td>
      </tr>`);
    }
    tbody.innerHTML = htmlParts.join("");
  }

  // Event listeners
  [inInput, outInput, reqInput].forEach((el) => {
    if (el) el.addEventListener("input", () => {
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      render();
    });
  });

  if (searchInput) searchInput.addEventListener("input", render);

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = PRESETS[btn.dataset.preset];
      if (!p) return;
      inInput.value = p.in;
      outInput.value = p.out;
      reqInput.value = p.req;
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      render();
    });
  });

  document.querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.filter || "all";
      document.querySelectorAll(".filter-pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      render();
    });
  });

  document.querySelectorAll("th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (sortKey === key) {
        sortDir *= -1;
      } else {
        sortKey = key;
        sortDir = key === "ctx" ? -1 : 1;
      }
      render();
    });
  });

  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".copy-btn");
    if (!btn) return;
    const text = btn.getAttribute("data-copy");
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      const old = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = old; }, 1200);
    });
  });

  if (shareBtn) {
    shareBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(window.location.href).then(() => {
        const old = shareBtn.textContent;
        shareBtn.textContent = "Link Copied!";
        setTimeout(() => { shareBtn.textContent = old; }, 1500);
      });
    });
  }

  if (exportBtn) {
    exportBtn.addEventListener("click", () => {
      const { rows } = getFilteredAndSorted();
      const header = ["id", "name", "provider", "context_length", "input_per_1m_usd", "output_per_1m_usd", "monthly_cost_usd", "is_free", "is_vision"];
      const lines = [header.join(",")];
      for (const { m, monthly } of rows) {
        const row = [
          `"${m.id.replace(/"/g, '""')}"`,
          `"${m.n.replace(/"/g, '""')}"`,
          `"${m.p}"`,
          m.c,
          m.i === null ? "" : m.i,
          m.o === null ? "" : m.o,
          monthly === null ? "" : monthly.toFixed(4),
          m.f,
          m.vis,
        ];
        lines.push(row.join(","));
      }
      const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "llm-cost-radar.csv";
      a.click();
      URL.revokeObjectURL(url);
    });
  }

  render();
})();
