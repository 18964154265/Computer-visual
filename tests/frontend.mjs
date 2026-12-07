// DOM + real ECharts SVG renderer integration. This is not a real-browser test.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { JSDOM, VirtualConsole } from "jsdom";
const base = process.env.TEST_URL || "http://127.0.0.1:8765";
const html = await fs.readFile("web/index.html", "utf8");
const errors = [];
const consoleHook = new VirtualConsole();
consoleHook.on("jsdomError", (e) => errors.push(e.message));
consoleHook.on("error", (e) => errors.push(String(e)));
const dom = new JSDOM(html, {
  url: base,
  runScripts: "outside-only",
  pretendToBeVisual: true,
  virtualConsole: consoleHook,
});
const w = dom.window,
  doc = w.document;
w.addEventListener("error", (e) => errors.push(e.message));
w.addEventListener("unhandledrejection", (e) => errors.push(String(e.reason)));
const queryRequests = [];
w.fetch = (path, options) => {
  if (path === "/api/query") queryRequests.push(JSON.parse(options.body));
  return fetch(new URL(path, base), options);
};
Object.defineProperty(w.HTMLElement.prototype, "clientWidth", {
  get() {
    return this.id === "overview" ? 1100 : 1000;
  },
});
Object.defineProperty(w.HTMLElement.prototype, "offsetParent", {
  get() {
    return this.closest("[hidden]") ? null : doc.body;
  },
});
w.HTMLCanvasElement.prototype.getContext = () => ({
  measureText: (text) => ({ width: String(text).length * 8 }),
});
const style = doc.createElement("style");
style.textContent = await fs.readFile("web/style.css", "utf8");
doc.head.append(style);
w.eval(await fs.readFile("node_modules/echarts/dist/echarts.min.js", "utf8"));
const original = w.echarts.init;
w.echarts.init = (el, theme, options) =>
  original(el, theme, { ...options, renderer: "svg" });
w.eval(await fs.readFile("web/app.js", "utf8"));
const $ = (id) => doc.getElementById(id);
async function until(check, message) {
  for (let i = 0; i < 300; i++) {
    if (check()) return;
    await new Promise((r) => setTimeout(r, 30));
  }
  throw new Error(
    message +
      "; status: " +
      $("status").textContent +
      "; errors: " +
      errors.join(";"),
  );
}
const submit = (id) =>
  $(id).dispatchEvent(
    new w.Event("submit", { bubbles: true, cancelable: true }),
  );
const passed = [];
await until(
  () => $("status").textContent.includes("分析已更新"),
  "initial render",
);
assert.equal(doc.querySelectorAll("#stations input").length, 12);
assert.equal(doc.querySelectorAll("#comparison tr").length, 12);
assert.equal(doc.querySelectorAll("#records tr").length, 50);
assert.equal(doc.querySelectorAll("svg").length, 5);
passed.push("真实 API 初始加载、12 站点、五个 ECharts SVG 图及 50 条记录");
const initialMean = $("mean").textContent;
doc
  .querySelectorAll("#stations input")
  .forEach((e) => (e.checked = e.value === "Changping"));
$("metric").value = "O3";
submit("filters");
await until(
  () =>
    $("scope").textContent.includes("1 个站点 · O3") && !$("apply").disabled,
  "station and metric filter",
);
assert.equal(doc.querySelectorAll("#comparison tr").length, 1);
assert.notEqual($("mean").textContent, initialMean);
passed.push("站点与污染物筛选同步更新 KPI、图表、表格");
doc.querySelector('[data-tab="association"]').click();
assert.equal($("association").hidden, false);
$("weather").value = "TEMP";
$("weather").dispatchEvent(new w.Event("change"));
await until(
  () =>
    $("correlation-note").textContent.includes("TEMP") && !$("apply").disabled,
  "weather switch",
);
passed.push("关联页签切换与气象变量更新");
$("question").value = "比较2016年1月奥体中心和昌平的PM2.5日均值";
submit("question-form");
await until(
  () => !$("ask").disabled && !$("answer-actions").hidden,
  "question",
);
assert.match($("answer").textContent, /2 个所选站点/);
assert.match($("scope").textContent, /1 个站点 · O3/);
passed.push("问答显示独立范围，未自动覆盖图表状态");
$("answer-evidence").click();
await until(
  () => $("record-scope").textContent.includes("2 个站点 · PM2.5"),
  "answer evidence",
);
assert.equal($("evidence").hidden, false);
assert.match($("evidence-title").textContent, /独立范围/);
$("replay").click();
await until(
  () => $("replay-result").textContent.includes("重跑一致"),
  "replay",
);
passed.push("问答证据、原始记录回查及重跑按钮");
$("next").click();
await until(() => $("page-info").textContent.includes("第 2 /"), "pagination");
$("prev").click();
await until(
  () => $("page-info").textContent.includes("第 1 /"),
  "pagination back",
);
passed.push("原始小时记录分页");
$("apply-answer").click();
await until(
  () =>
    $("scope").textContent.includes("2 个站点 · PM2.5") && !$("apply").disabled,
  "apply answer",
);
passed.push("显式应用问答计划到图表");
const setQuestion = (text) => {
  $("question").value = text;
  $("question").dispatchEvent(new w.Event("input", { bubbles: true }));
};
setQuestion("昌平PM2.5平均值");
submit("question-form");
await until(() => !$("ask").disabled && !$("date-choice").hidden, "missing date clarification");
assert.match($("answer").textContent, /请指定日期范围/);
assert.equal($("answer-actions").hidden, true);
assert.match($("use-current-range").textContent, /2016-01-01 至 2016-01-31/);
assert.equal(queryRequests.at(-1).use_current_range, false);
passed.push("缺日期时停止查询，显示澄清与当前图表日期选项");
$("use-current-range").click();
await until(() => !$("ask").disabled && !$("answer-actions").hidden, "confirm chart range");
assert.equal(queryRequests.at(-1).use_current_range, true);
assert.equal(queryRequests.at(-1).question, "昌平PM2.5平均值");
assert.match($("answer").textContent, /2016-01-01 至 2016-02-01/);
assert.match($("answer").textContent, /1 个所选站点/);
assert.match($("scope").textContent, /2 个站点/);
assert.equal($("date-choice").hidden, true);
passed.push("点击确认后使用所示日期，保留原问题与独立问答范围");
submit("question-form");
await until(() => !$("date-choice").hidden, "date choice again");
setQuestion("昌平O3平均值");
assert.equal($("date-choice").hidden, true);
let queryCount = queryRequests.length;
$("use-current-range").click();
assert.equal(queryRequests.length, queryCount);
passed.push("编辑问题立即撤销旧日期确认，旧按钮不能发起查询");
submit("question-form");
await until(() => !$("date-choice").hidden, "old chart date choice");
$("start").value = "2016-02-01";
$("end").value = "2016-02-29";
assert.match($("use-current-range").textContent, /2016-01-31/); // draft filters are not applied
submit("filters");
await until(() => $("scope").textContent.startsWith("2016-02-01") && !$("apply").disabled, "new chart date");
assert.equal($("date-choice").hidden, true);
queryCount = queryRequests.length;
$("use-current-range").click();
assert.equal(queryRequests.length, queryCount);
submit("question-form");
await until(() => !$("date-choice").hidden, "new date choice");
assert.match($("use-current-range").textContent, /2016-02-01 至 2016-02-29/);
$("use-current-range").click();
await until(() => !$("ask").disabled && !$("answer-actions").hidden, "new date confirmation");
assert.equal(queryRequests.at(-1).context.end_exclusive, "2016-03-01");
assert.match($("answer").textContent, /2016-02-01 至 2016-03-01/);
passed.push("图表更新撤销旧确认，新确认使用已生效范围并正确包含闰日");
setQuestion("2016年1月昌平PM2.5均值");
submit("question-form");
await until(() => !$("ask").disabled && !$("answer-actions").hidden, "explicit date on different chart");
assert.match($("answer").textContent, /2016-01-01 至 2016-02-01/);
assert.equal($("date-choice").hidden, true);
assert.match($("scope").textContent, /^2016-02-01/);
passed.push("明确日期优先于图表日期，不显示多余确认选项");
const liveFetch = w.fetch;
let releaseLate, delayedStarted = false;
w.fetch = async (path, options) => {
  const response = await liveFetch(path, options);
  if (path === "/api/query") {
    delayedStarted = true;
    await new Promise((resolve) => { releaseLate = resolve; });
  }
  return response;
};
setQuestion("昌平PM2.5平均值");
submit("question-form");
await until(() => delayedStarted, "hold old clarification response");
setQuestion("2016年1月昌平O3均值");
releaseLate();
w.fetch = liveFetch;
await until(() => !$("ask").disabled, "discard stale response");
await new Promise((resolve) => setTimeout(resolve, 50));
assert.equal($("date-choice").hidden, true);
assert.equal($("answer-actions").hidden, true);
passed.push("迟到的旧澄清响应不会重新显示已撤销的日期选项");
$("question").value = "预测明天PM2.5";
submit("question-form");
await until(() => !$("ask").disabled, "unsupported query");
assert.match($("answer").textContent, /历史日期/);
assert.equal($("answer-actions").hidden, true);
passed.push("不支持的问题显示错误，不留下旧答案操作按钮");
$("all-stations").click(); // current two stations -> all checked
$("all-stations").click(); // all -> none
submit("filters");
await until(() => $("status").classList.contains("error"), "empty selection");
assert.match($("status").textContent, /未选择站点/);
$("reset").click();
await until(
  () =>
    $("scope").textContent.includes("12 个站点 · PM2.5") &&
    !$("apply").disabled,
  "reset",
);
passed.push("空站点选择报错与重置恢复");
// Trigger ECharts events through its public event API, without claiming pointer coverage.
const trend = w.echarts.getInstanceByDom($("trend"));
trend.trigger("brushend", { areas: [{ coordRange: [3, 7] }] });
await until(
  () =>
    $("scope").textContent.startsWith("2016-01-04 至 2016-01-08") &&
    !$("apply").disabled,
  "brush handler",
);
passed.push("日期框选事件联动（通过 ECharts 事件接口触发）");
const heat = w.echarts.getInstanceByDom($("heatmap"));
heat.trigger("click", { value: [0, 0, 1, 24, true] });
await until(
  () => $("scope").textContent.includes("1 个站点") && !$("apply").disabled,
  "heatmap click handler",
);
passed.push("热力单元格下钻事件");
assert.deepEqual(errors, []);
await fs.mkdir("tmp/frontend", { recursive: true });
await fs.writeFile(
  "tmp/frontend/trend-render.svg",
  w.echarts.getInstanceByDom($("trend")).renderToSVGString(),
);
await fs.writeFile(
  "evaluation/frontend-results.json",
  JSON.stringify(
    {
      date: new Intl.DateTimeFormat("en-CA", {timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date()),
      environment:
        "JSDOM + real ECharts SVG renderer + live local HTTP; no real browser",
      passed: passed.length,
      checks: passed,
      errors,
    },
    null,
    2,
  ) + "\n",
);
console.log(
  JSON.stringify({ passed: passed.length, errors, checks: passed }, null, 2),
);
dom.window.close();
