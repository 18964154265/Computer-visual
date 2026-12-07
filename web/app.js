"use strict";
const $ = (id) => document.getElementById(id);
let metadata,
  current,
  pendingAnswer,
  pendingDateChoice,
  questionGeneration = 0,
  evidenceResult,
  recordPlan,
  page = 0,
  totalRecords = 0,
  generation = 0,
  recordGeneration = 0;
const charts = {};
const palette = {
  ink: "#111827",
  muted: "#6b7280",
  line: "#e5e7eb",
  gray: "#9ca3af",
  surface: "#f3f4f6",
  white: "#ffffff",
  blue: "#2563eb",
  deepBlue: "#1e40af",
  lightBlue: "#eff6ff",
  midBlue: "#60a5fa",
};
const fmt = (v, n = 2) =>
  v == null
    ? "—"
    : Number(v).toLocaleString("zh-CN", {
        maximumFractionDigits: n,
        minimumFractionDigits: n,
      });
const safe = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const shiftDay = (s, n) => {
  const d = new Date(s + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
const label = (s) => metadata.station_labels[s] || s;
async function api(path, data) {
  const response = await fetch(
    path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        },
  );
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || "请求失败");
    error.code = result.code;
    error.currentRange = result.current_range;
    throw error;
  }
  return result;
}
function status(text, error = false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", error);
}
function getPlan() {
  return {
    metric: $("metric").value,
    start: $("start").value,
    end_exclusive: shiftDay($("end").value, 1),
    stations: [...document.querySelectorAll("#stations input:checked")].map(
      (e) => e.value,
    ),
    min_valid_hours: Number($("threshold").value),
    date_alignment: $("alignment").value,
    weather: $("weather").value,
    operation: "compare",
  };
}
function putPlan(p) {
  $("metric").value = p.metric;
  $("start").value = p.start;
  $("end").value = shiftDay(p.end_exclusive, -1);
  $("threshold").value = p.min_valid_hours;
  $("alignment").value = p.date_alignment;
  $("weather").value = p.weather;
  document
    .querySelectorAll("#stations input")
    .forEach((e) => (e.checked = p.stations.includes(e.value)));
}
function scope(p) {
  return `${p.start} 至 ${shiftDay(p.end_exclusive, -1)}（含） · ${p.stations.length} 个站点 · ${p.metric} · ≥${p.min_valid_hours} 小时/日 · ${p.date_alignment === "intersection" ? "共同有效日期" : "各站可用日期"}`;
}
function showTab(id) {
  document
    .querySelectorAll(".tab-panel")
    .forEach((e) => (e.hidden = e.id !== id));
  document.querySelectorAll(".tabs button").forEach((e) => {
    const active = e.dataset.tab === id;
    e.classList.toggle("active", active);
    e.setAttribute("aria-selected", active);
  });
  requestAnimationFrame(() =>
    Object.values(charts)
      .filter((c) => c.getDom().offsetParent !== null)
      .forEach((c) => c.resize()),
  );
}
function chart(id, options) {
  if (!charts[id])
    charts[id] = echarts.init($(id), null, {
      renderer: "canvas",
      width: $(id).clientWidth || $("overview").clientWidth - 46,
      height: parseFloat(getComputedStyle($(id)).height),
    });
  charts[id].setOption(
    {
      animation: false,
      color: [palette.blue, palette.gray, palette.ink],
      backgroundColor: palette.white,
      axisPointer: { lineStyle: { color: palette.gray } },
      textStyle: {
        fontFamily: "-apple-system, PingFang SC, sans-serif",
        fontSize: 12,
        color: palette.muted,
      },
      ...options,
    },
    true,
  );
  return charts[id];
}
async function analyze(p) {
  invalidateQuestion();
  const ticket = ++generation;
  status("正在计算真实观测…");
  $("apply").disabled = true;
  try {
    const r = await api("/api/analyze", p);
    if (ticket !== generation) return;
    current = r;
    putPlan(r.plan);
    render(r);
    showEvidence(r, "当前分析的证据快照");
    recordPlan = r.plan;
    page = 0;
    await loadRecords();
    status("分析已更新 · 图表与问答共享同一计算内核");
  } catch (e) {
    if (ticket === generation) status(e.message, true);
  } finally {
    if (ticket === generation) $("apply").disabled = false;
  }
}
function render(r) {
  const s = r.summary;
  $("scope").textContent = scope(r.plan);
  $("mean").textContent = fmt(s.mean);
  $("unit").textContent = r.unit;
  $("hours").textContent =
    `${fmt(s.valid_hours, 0)} / ${fmt(s.total_hours, 0)}`;
  $("coverage").textContent =
    `有效覆盖 ${s.total_hours ? fmt((s.valid_hours / s.total_hours) * 100, 1) : 0}%`;
  $("station-days").textContent = fmt(s.station_days, 0);
  $("days").textContent = `${s.dates} 个纳入日期`;
  $("missing").textContent = fmt(s.missing_or_invalid_hours, 0);
  $("excluded").textContent =
    `另有 ${fmt(s.excluded_valid_hours, 0)} 个有效小时未纳入日均`;
  const grid = {
    left: 65,
    right: 30,
    top: 30,
    bottom: 65,
    containLabel: false,
  };
  const trend = chart("trend", {
    tooltip: {
      trigger: "axis",
      valueFormatter: (v) =>
        v == null ? "缺失 / 未纳入" : fmt(v) + " " + r.unit,
    },
    grid: { ...grid, bottom: 85 },
    xAxis: { type: "category", data: r.dates, boundaryGap: false },
    yAxis: {
      type: "value",
      name: r.unit,
      splitLine: { lineStyle: { color: palette.line } },
    },
    dataZoom: [{
      type: "slider", bottom: 10, height: 23,
      borderColor: palette.line, backgroundColor: palette.surface,
      fillerColor: "rgba(37, 99, 235, 0.12)",
      dataBackground: { lineStyle: { color: palette.gray }, areaStyle: { color: palette.line } },
      selectedDataBackground: { lineStyle: { color: palette.blue }, areaStyle: { color: palette.blue } },
      handleStyle: { color: palette.white, borderColor: palette.gray },
      moveHandleStyle: { color: palette.gray },
      emphasis: { handleStyle: { borderColor: palette.blue }, moveHandleStyle: { color: palette.blue } },
    }],
    brush: {
      toolbox: ["lineX", "clear"],
      xAxisIndex: 0,
      brushMode: "single",
      brushStyle: { color: "rgba(37, 99, 235, 0.12)", borderColor: palette.blue },
      throttleType: "debounce",
      throttleDelay: 300,
    },
    toolbox: { right: 20, iconStyle: { borderColor: palette.muted }, emphasis: { iconStyle: { borderColor: palette.blue } } },
    series: [
      {
        name: "所选站点平均",
        type: "line",
        data: r.trend.map((d) => d.value),
        connectNulls: false,
        symbolSize: 5,
        showSymbol: r.dates.length < 40,
        lineStyle: { width: 2, color: palette.blue },
        itemStyle: { color: palette.blue },
        areaStyle: { color: palette.blue, opacity: 0.07 },
      },
    ],
  });
  trend.off("click");
  trend.on("click", (e) => {
    if (e.componentType === "series")
      openRecords({
        ...r.plan,
        start: r.dates[e.dataIndex],
        end_exclusive: shiftDay(r.dates[e.dataIndex], 1),
      });
  });
  trend.off("brushEnd");
  trend.on("brushEnd", (e) => {
    if (!e.areas?.length) return;
    const range = e.areas[0].coordRange;
    const first = Math.max(0, Math.ceil(range[0])),
      last = Math.min(r.dates.length - 1, Math.floor(range[1]));
    if (first <= last)
      analyze({
        ...r.plan,
        start: r.dates[first],
        end_exclusive: shiftDay(r.dates[last], 1),
      });
  });
  const ss = r.plan.stations,
    di = new Map(r.dates.map((d, i) => [d, i]));
  const valid = [],
    missing = [];
  for (const d of r.daily) {
    const v = [di.get(d.day), ss.indexOf(d.station), d.value, d.n, d.included];
    if (d.n >= r.plan.min_valid_hours) valid.push(v);
    else
      missing.push({
        value: [v[0], v[1], 0, v[3], false],
        label: { show: true, formatter: "×", color: palette.muted },
        itemStyle: { color: palette.line },
      });
  }
  const heat = chart("heatmap", {
    tooltip: {
      formatter: (e) => {
        const v = e.value;
        return `${safe(label(ss[v[1]]))} · ${r.dates[v[0]]}<br>${e.seriesIndex === 1 ? "未达到有效小时门槛" : fmt(v[2]) + " " + r.unit}<br>有效小时：${v[3]} / 24<br>${v[4] ? "已纳入比较" : "未纳入比较"}`;
      },
    },
    grid: { left: 75, right: 25, top: 10, bottom: 75 },
    xAxis: {
      type: "category",
      data: r.dates,
      axisLabel: {
        formatter: (d) => d.slice(5),
        rotate: r.dates.length > 45 ? 45 : 0,
      },
    },
    yAxis: { type: "category", data: ss.map(label) },
    visualMap: {
      min: 0,
      max: metadata.display_max[r.plan.metric],
      dimension: 2,
      seriesIndex: 0,
      orient: "horizontal",
      left: "center",
      bottom: 0,
      calculable: false,
      inRange: {
        color: [palette.lightBlue, palette.blue, palette.deepBlue],
      },
      text: [`高 ${r.unit}`, "低"],
    },
    series: [
      {
        type: "heatmap",
        data: valid,
        itemStyle: { borderWidth: 0.5, borderColor: "white" },
      },
      {
        type: "heatmap",
        data: missing,
        itemStyle: { borderWidth: 0.5, borderColor: "white" },
      },
    ],
  });
  heat.off("click");
  heat.on("click", (e) => {
    const v = e.value;
    analyze({
      ...r.plan,
      stations: [ss[v[1]]],
      start: r.dates[v[0]],
      end_exclusive: shiftDay(r.dates[v[0]], 1),
    });
  });
  const outliers = r.stations.flatMap((s, i) => s.outliers.map((v) => [i, v]));
  chart("box", {
    tooltip: { trigger: "item" },
    grid,
    xAxis: {
      type: "category",
      data: r.stations.map((s) => s.label),
      axisLabel: { interval: 0, rotate: ss.length > 6 ? 30 : 0 },
    },
    yAxis: {
      type: "value",
      name: r.unit,
      splitLine: { lineStyle: { color: palette.line } },
    },
    series: [
      {
        name: "日均值分布",
        type: "boxplot",
        data: r.stations.map((s) => s.box),
        itemStyle: { color: palette.surface, borderColor: palette.blue },
      },
      {
        name: "离群观测（保留）",
        type: "scatter",
        data: outliers,
        itemStyle: { color: palette.ink },
        symbolSize: 5,
      },
    ],
  });
  $("comparison").innerHTML = r.stations
    .map(
      (s) =>
        `<tr><td>${safe(s.label)}</td><td>${fmt(s.mean)} ${r.unit}</td><td>${s.days}</td><td>${fmt(s.box[2])}</td><td>${fmt(s.box[1])} / ${fmt(s.box[3])}</td></tr>`,
    )
    .join("");
  renderAssociation(r);
}
function renderAssociation(r) {
  const sc = r.scatter;
  $("correlation-note").textContent =
    `${sc.n} 对有效站点日均值 · Spearman ρ = ${fmt(sc.rho, 4)} · ${sc.x} (${sc.x_unit})`;
  const scatter = chart("scatter", {
    tooltip: {
      formatter: (e) => {
        const v = e.value;
        return `${safe(label(v[2]))} · ${v[3]}<br>${sc.x}: ${fmt(v[0])} ${sc.x_unit}<br>${r.plan.metric}: ${fmt(v[1])} ${r.unit}`;
      },
    },
    grid: { left: 65, right: 35, top: 35, bottom: 50 },
    xAxis: {
      type: "value",
      name: `${sc.x} (${sc.x_unit})`,
      nameLocation: "middle",
      nameGap: 30,
      scale: true,
    },
    yAxis: { type: "value", name: `${r.plan.metric} (${r.unit})`, scale: true },
    series: [
      {
        type: "scatter",
        data: sc.points,
        symbolSize: 6,
        itemStyle: { color: palette.blue, opacity: 0.4 },
      },
    ],
  });
  scatter.off("click");
  scatter.on("click", (e) =>
    openRecords({
      ...r.plan,
      stations: [e.value[2]],
      start: e.value[3],
      end_exclusive: shiftDay(e.value[3], 1),
    }),
  );
  const c = r.correlation;
  const corr = chart("correlation", {
    tooltip: {
      formatter: (e) =>
        `${c.fields[e.value[0]]} / ${c.fields[e.value[1]]}<br>ρ = ${fmt(e.value[2], 4)}<br>配对样本：${e.value[3]}`,
    },
    grid: { left: 65, right: 35, top: 10, bottom: 70 },
    xAxis: { type: "category", data: c.fields },
    yAxis: { type: "category", data: c.fields },
    visualMap: {
      min: -1,
      max: 1,
      dimension: 2,
      orient: "horizontal",
      left: "center",
      bottom: 0,
      inRange: { color: [palette.gray, palette.white, palette.midBlue] },
      text: ["正相关（蓝）", "负相关（灰）"],
    },
    series: [
      {
        type: "heatmap",
        data: c.cells.map((x) => ({
          value: [x.x, x.y, x.rho, x.n],
          label: { show: true, formatter: x.rho == null ? "—" : fmt(x.rho, 2), color: palette.ink },
          itemStyle: x.rho == null ? { color: palette.line } : {},
        })),
        itemStyle: { borderColor: "white", borderWidth: 2 },
      },
    ],
  });
  corr.off("click");
  corr.on("click", (e) => {
    const a = c.fields[e.value[0]],
      b = c.fields[e.value[1]],
      weather = a === r.plan.metric ? b : a;
    if (weather !== r.plan.metric) {
      $("weather").value = weather;
      analyze({ ...r.plan, weather });
    }
  });
}
function showEvidence(r, title) {
  evidenceResult = r;
  $("evidence-title").textContent = title;
  $("evidence-scope").textContent = scope(r.plan);
  const s = r.summary;
  $("evidence-info").innerHTML =
    `<b>证据编号</b> ${r.evidence_id}<br><b>数据 SHA-256</b> ${r.dataset_sha256}<br><b>计算版本 SHA-256</b> ${r.engine_sha256}<br><b>统计口径</b> ${safe(r.semantics.weighting)}；${safe(r.semantics.missing)}。<br><b>有效样本</b> ${s.valid_hours} 小时；纳入 ${s.included_hours} 小时 / ${s.station_days} 个站点日。<br><b>小时加权均值（不同口径）</b> ${fmt(s.hourly_weighted_mean)} ${r.unit}<br><b>来源</b> ${safe(r.source)} · ${safe(r.semantics.timezone)}`;
  $("csv").href = "/api/export?id=" + r.evidence_id +
    (r.result_sha256 ? "&plan=" + encodeURIComponent(JSON.stringify(r.plan)) : "");
  $("replay-result").textContent = "";
}
async function openRecords(p) {
  recordPlan = p;
  page = 0;
  showTab("evidence");
  await loadRecords();
}
async function loadRecords() {
  if (!recordPlan) return;
  const ticket = ++recordGeneration;
  try {
    const r = await api("/api/records", { plan: recordPlan, page, limit: 50 });
    if (ticket !== recordGeneration) return;
    totalRecords = r.total;
    $("record-scope").textContent = scope(r.plan) + " · " + r.note;
    const col = metadata.fields[r.plan.metric][0];
    $("records").innerHTML =
      r.rows
        .map(
          (d) =>
            `<tr><td>${d.timestamp.replace("T", " ")}</td><td>${safe(label(d.station))}</td><td>${d[col] == null ? "缺失 / 无效" : fmt(d[col])} ${metadata.fields[r.plan.metric][1]}</td><td>${fmt(d.wspm)}</td><td>${safe(d.source_file.split("/").pop())}</td><td>${d.source_line}</td></tr>`,
        )
        .join("") || '<tr><td colspan="6">没有记录</td></tr>';
    $("page-info").textContent =
      `第 ${page + 1} / ${Math.max(1, Math.ceil(r.total / 50))} 页 · ${fmt(r.total, 0)} 条`;
    $("prev").disabled = page === 0;
    $("next").disabled = (page + 1) * 50 >= r.total;
  } catch (e) {
    status(e.message, true);
  }
}
document
  .querySelectorAll(".tabs button")
  .forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("filters").addEventListener("submit", (e) => {
  e.preventDefault();
  try {
    analyze(getPlan());
  } catch (x) {
    status(x.message, true);
  }
});
$("all-stations").onclick = () => {
  const any = [...document.querySelectorAll("#stations input")].some(
    (e) => !e.checked,
  );
  document
    .querySelectorAll("#stations input")
    .forEach((e) => (e.checked = any));
};
$("reset").onclick = () => {
  putPlan({
    metric: "PM2.5",
    start: "2016-01-01",
    end_exclusive: "2016-02-01",
    stations: metadata.stations,
    min_valid_hours: 18,
    date_alignment: "intersection",
    weather: "WSPM",
  });
  analyze(getPlan());
};
$("full-range").onclick = () =>
  analyze({
    ...current.plan,
    start: metadata.start,
    end_exclusive: shiftDay(metadata.last_day, 1),
  });
$("weather").onchange = () => {
  if (current) analyze({ ...current.plan, weather: $("weather").value });
};
$("prev").onclick = () => {
  if (page > 0) {
    page--;
    loadRecords();
  }
};
$("next").onclick = () => {
  if ((page + 1) * 50 < totalRecords) {
    page++;
    loadRecords();
  }
};
$("current-records").onclick = () => openRecords(current.plan);
$("replay").onclick = async () => {
  const id = evidenceResult.evidence_id;
  $("replay").disabled = true;
  try {
    const r = await api("/api/replay", {
      id,
      ...(evidenceResult.result_sha256 ? {
        plan:evidenceResult.plan,
        result_sha256:evidenceResult.result_sha256,
        dataset_sha256:evidenceResult.dataset_sha256,
        engine_sha256:evidenceResult.engine_sha256,
      } : {}),
    });
    $("replay-result").textContent = r.consistent
      ? "重跑一致：相同数据、算法版本和查询条件得到完全一致的结果。"
      : "重跑结果不一致，请检查版本与数据。";
  } catch (e) {
    $("replay-result").textContent = e.message;
  } finally {
    $("replay").disabled = false;
  }
};
$("json").onclick = () => {
  const a = document.createElement("a");
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(evidenceResult, null, 2)], {
      type: "application/json",
    }),
  );
  a.href = url;
  a.download = "evidence-" + evidenceResult.evidence_id.slice(0, 12) + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
document.querySelectorAll(".examples button").forEach(
  (b) =>
    (b.onclick = () => {
      invalidateQuestion();
      $("question").value = b.textContent;
      $("question").focus();
    }),
);
function clearDateChoice() {
  pendingDateChoice = null;
  $("date-choice").hidden = true;
}
function invalidateQuestion() {
  ++questionGeneration;
  clearDateChoice();
  pendingAnswer = null;
  $("answer-actions").hidden = true;
  $("ask").disabled = false;
}
$("question").addEventListener("input", invalidateQuestion);
async function submitQuestion(useCurrentRange = false, confirmed = null) {
  if (!current || $("apply").disabled) return;
  if (useCurrentRange && (!confirmed ||
      confirmed.ticket !== questionGeneration ||
      confirmed.question !== $("question").value ||
      JSON.stringify(confirmed.context) !== JSON.stringify(current.plan))) {
    invalidateQuestion();
    return;
  }
  const question = $("question").value;
  const context = JSON.parse(JSON.stringify(current.plan));
  const ticket = ++questionGeneration;
  clearDateChoice();
  $("ask").disabled = true;
  $("answer").textContent = "正在解析问题并核算…";
  $("answer-actions").hidden = true;
  pendingAnswer = null;
  try {
    const r = await api("/api/query", {
      question,
      context,
      use_current_range: useCurrentRange,
    });
    if (ticket !== questionGeneration) return;
    pendingAnswer = r.result;
    $("answer").textContent =
      r.answer +
      "\n解析方式：" +
      r.parser_mode +
      "\n证据编号：" +
      r.result.evidence_id.slice(0, 16);
    $("answer-actions").hidden = false;
  } catch (x) {
    if (ticket !== questionGeneration) return;
    $("answer").textContent = x.message;
    if (x.code === "date_required" && x.currentRange?.start === context.start &&
        x.currentRange?.end_exclusive === context.end_exclusive) {
      pendingDateChoice = { ticket, question, context };
      $("use-current-range").textContent =
        `使用当前图表范围：${context.start} 至 ${shiftDay(context.end_exclusive, -1)}（含）`;
      $("date-choice").hidden = false;
    }
  } finally {
    if (ticket === questionGeneration) $("ask").disabled = false;
  }
}
$("question-form").onsubmit = async (e) => {
  e.preventDefault();
  await submitQuestion();
};
$("use-current-range").onclick = () => {
  const confirmed = pendingDateChoice;
  if (confirmed) submitQuestion(true, confirmed);
};
$("apply-answer").onclick = () => {
  if (pendingAnswer) {
    analyze(pendingAnswer.plan);
    showTab("overview");
  }
};
$("answer-evidence").onclick = () => {
  if (pendingAnswer) {
    showEvidence(pendingAnswer, "问答结果的证据快照（独立范围）");
    openRecords(pendingAnswer.plan);
  }
};
window.addEventListener("resize", () =>
  Object.values(charts)
    .filter((c) => c.getDom().offsetParent !== null)
    .forEach((c) => c.resize()),
);
(async () => {
  try {
    metadata = await api("/api/meta");
    $("mode").textContent = metadata.parser_mode;
    $("stations").innerHTML = metadata.stations
      .map(
        (s) =>
          `<label><input type="checkbox" value="${safe(s)}" checked>${safe(label(s))}</label>`,
      )
      .join("");
    await analyze(getPlan());
  } catch (e) {
    status("加载失败：" + e.message, true);
  }
})();
