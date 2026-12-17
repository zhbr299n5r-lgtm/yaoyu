"use strict";
const $ = (selector) => document.querySelector(selector);
const esc = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const fmt = (v, unit = "", n = 2) => (Number.isFinite(v) ? v.toFixed(n) + unit : "—");
const yi = (v) => (v == null ? "—" : fmt(v / 1e8, " 亿"));
const delta = (v) =>
  v == null
    ? "—"
    : '<span class="' +
      (v > 0 ? "up" : v < 0 ? "down" : "") +
      '">' +
      (v > 0 ? "+" : "") +
      fmt(v, "%") +
      "</span>";
const metric = (k, v, sub = "") =>
  '<div class="metric"><div><span>' +
  k +
  "</span><strong>" +
  v +
  "</strong><span>" +
  sub +
  "</span></div></div>";
const track = (percent) => '<span class="track"><i style="width:' + percent + '%"></i></span>';
const statusTag = (s) => '<span class="status s' + s + '">' + s + "</span>";
const regular = [
  ["股票", "code"],
  ["筛选状态", "state"],
  ["综合分", "score"],
  ["行业", "sector"],
  ["收盘价", "price"],
  ["近 60 日", "line"],
  ["20 日涨幅", "r20"],
  ["营收同比", "sales"],
  ["归母同比", "earn"],
  ["三年现金覆盖", "coverage"],
  ["风险分", "risk"],
];
const broad = [
  ["股票", "code"],
  ["行业", "sector"],
  ["营收同比", "sales"],
  ["扣非同比", "earn"],
  ["三年现金 / 归母利润", "coverage"],
  ["负债率", "debt"],
  ["复查", "action"],
];
const pageSize = 20;
let wide = false,
  rows = [],
  filtered = [],
  filter = "全部",
  page = 1,
  sort = "",
  dir = -1;
let timer,
  version = 0,
  detailID = 0;

function spark(prices) {
  if (!prices?.length) return "—";
  const low = Math.min(...prices),
    spread = Math.max(...prices) - low || 1;
  const points = prices
    .map(
      (v, i) =>
        ((i * 99) / (prices.length - 1)).toFixed(1) + "," + (29 - ((v - low) * 26) / spread).toFixed(1),
    )
    .join(" ");
  return (
    '<svg width="100" height="32" viewBox="0 0 100 32" aria-label="60日收盘走势" class="' +
    (prices.at(-1) >= prices[0] ? "up" : "down") +
    '"><polygon points="0,32 ' +
    points +
    ' 99,32" fill="currentColor" opacity=".07"/><polyline points="' +
    points +
    '" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>'
  );
}

function overview() {
  const n = rows.length;
  if (wide) {
    $("#overview").innerHTML =
      metric("初筛通过", n + " 家", "按两项增速的较低值排序") +
      metric("覆盖行业", new Set(rows.map((r) => r.sector)).size + " 个", "沪深非金融样本") +
      '<div class="leaders">初筛仅用东方财富财报，未核查审计意见和行情。点选股票可用新浪财报再次核对。初筛现金覆盖分母为归母净利润。</div>';
    return;
  }
  const candidates = rows.filter((r) => r.state === "候选").length;
  const rated = rows.filter((r) => r.score != null);
  const trend = rated.filter((r) => r.price > r.ma60).length;
  const sectors = [
    ...new Map(rated.filter((r) => r.industryRank).map((r) => [r.sector, r.industry])).entries(),
  ].sort((a, b) => b[1] - a[1]);
  const share = Math.round((100 * candidates) / (n || 1));
  $("#overview").innerHTML =
    '<div class="metric feature"><div><span>通过筛选</span><strong>' +
    candidates +
    "<em>/ " +
    n +
    ' 家</em></strong><span>多因子候选</span></div><div class="ring" style="--share:' +
    share +
    '%"><b>' +
    share +
    "%</b></div></div>" +
    metric("参与评分", rated.length + " 家", "覆盖 " + sectors.length + " 个可比行业") +
    metric(
      "站上 60 日线",
      rated.length ? fmt((trend * 100) / rated.length, "%", 0) : "—",
      "已评分样本中 " + trend + " 家",
    ) +
    '<div class="leaders"><small>行业强度前三</small>' +
    sectors
      .slice(0, 3)
      .map(([k, v]) => "<div><i></i>" + esc(k) + "<span>" + delta(v) + "</span></div>")
      .join("") +
    "</div>";
}

function cell(r, k) {
  switch (k) {
    case "code":
      return (
        '<button aria-label="查看' +
        esc(r.name) +
        '详情">' +
        esc(r.name) +
        "</button><small>" +
        esc(r.code) +
        "</small>"
      );
    case "sector":
      return esc(r.sector);
    case "state":
      return statusTag(r.state);
    case "score":
      return r.score == null
        ? "—"
        : track(r.score) + '<span class="score">' + fmt(r.score, "", 1) + "</span>";
    case "line":
      return spark(r.line);
    case "price":
      return fmt(r.price);
    case "risk":
      return r.risk == null
        ? "—"
        : r.risk + (r.unknown.length ? '<small title="部分项目未核实"> *</small>' : "");
    case "coverage":
      return fmt(r.coverage, "×");
    case "debt":
      return fmt(r.debt, "%");
    case "action":
      return "<button>单股体检 ↗</button>";
    default:
      return delta(r[k]);
  }
}

function render() {
  const cols = wide ? broad : regular;
  const q = $("#query").value.trim().toUpperCase(),
    sector = $("#sector").value;
  const subset = rows.filter(
    (r) => (!sector || sector === r.sector) && (r.code + r.name).toUpperCase().includes(q),
  );
  $("#tabs").innerHTML = wide
    ? "<b>符合财务条件</b>"
    : ["全部", "候选", "观察", "复核", "缺项"]
        .map(
          (s) =>
            '<button data-state="' +
            s +
            '" aria-pressed="' +
            (filter === s) +
            '">' +
            s +
            "<span>" +
            subset.filter((r) => s === "全部" || s === r.state).length +
            "</span></button>",
        )
        .join("");
  $("#focus").hidden = wide;
  filtered = subset.filter(
    (r) =>
      wide ||
      ($("#strict").checked ? r.strict && r.state === "候选" : filter === "全部" || filter === r.state),
  );
  if (sort)
    filtered.sort((a, b) =>
      a[sort] == null ? (b[sort] == null ? 0 : 1) : b[sort] == null ? -1 : dir * (a[sort] - b[sort]),
    );
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  page = Math.min(page, pages);
  $("thead").innerHTML =
    "<tr>" +
    cols
      .map(
        ([k, f]) =>
          "<th>" +
          (["code", "state", "sector", "line", "action"].includes(f)
            ? k
            : '<button data-sort="' +
              f +
              '">' +
              k +
              (sort === f ? (dir < 0 ? " ↓" : " ↑") : " ↕") +
              "</button>") +
          "</th>",
      )
      .join("") +
    "</tr>";
  $("tbody").innerHTML =
    filtered
      .slice((page - 1) * pageSize, page * pageSize)
      .map(
        (r) =>
          '<tr data-code="' +
          esc(r.code) +
          '">' +
          cols.map(([, k]) => "<td>" + cell(r, k) + "</td>").join("") +
          "</tr>",
      )
      .join("") || '<tr><td colspan="' + cols.length + '">未找到匹配股票，可输入六位代码单独体检。</td></tr>';
  $("#count").textContent = "共 " + filtered.length + " 家" + (wide ? "" : " · * 风险项缺失");
  $("#page").textContent = page + " / " + pages;
  $("#prev").disabled = page === 1;
  $("#next").disabled = page === pages;
  $("#csv").disabled = !filtered.length;
}

async function load(refresh = false) {
  clearTimeout(timer);
  const id = ++version;
  $("#reload").disabled = true;
  const msg = $("#message");
  try {
    const res = await fetch(
      "/api/screen?scope=" + (wide ? "wide" : "sample") + (refresh ? "&refresh=1" : ""),
    );
    if (!res.ok) throw Error();
    const data = await res.json();
    if (id !== version) return;
    msg.className = data.error ? "warn" : "";
    msg.textContent = [
      data.error,
      data.busy
        ? wide
          ? "正在核对沪深财务数据…"
          : "正在核对财报与日线 " + data.done + " / " + data.total + "，首次加载可能需要几分钟…"
        : "",
    ]
      .filter(Boolean)
      .join(" ");
    msg.hidden = !msg.textContent;
    if (data.busy) timer = setTimeout(() => load(), 3000);
    $("#reload").disabled = data.busy;
    if (!data.rows) {
      rows = [];
      $("#results").hidden = $("#overview").hidden = true;
      if (!data.busy && !data.error) timer = setTimeout(() => load(), 3000);
      return;
    }
    rows = data.rows;
    const date = rows
      .map((r) => r.asof)
      .filter(Boolean)
      .sort()
      .at(-1);
    $("#source").textContent =
      (wide ? "东方财富 · 初筛通过名单" : "新浪财报 · 腾讯日线 " + (date || "缺失")) +
      "　报告期 " +
      data.period;
    const sector = $("#sector").value;
    $("#sector").innerHTML = '<option value="">全部行业</option>';
    [...new Set(rows.map((r) => r.sector))]
      .sort((a, b) => a.localeCompare(b, "zh"))
      .forEach((s) => $("#sector").add(new Option(s, s)));
    $("#sector").value = rows.some((r) => r.sector === sector) ? sector : "";
    $("#overview").hidden = $("#results").hidden = false;
    overview();
    render();
  } catch {
    if (id !== version) return;
    msg.className = "warn";
    msg.hidden = false;
    rows = [];
    $("#results").hidden = $("#overview").hidden = true;
    msg.textContent = "暂时无法连接选股服务，请重新计算。";
    $("#reload").disabled = false;
  }
}

function modal(title, html) {
  $("#detailTitle").textContent = title;
  $("article").innerHTML = html;
  if (!$("dialog").open) $("dialog").showModal();
  $("dialog").scrollTop = 0;
}
function list(values) {
  return "<ul>" + values.map((s) => "<li>" + esc(s) + "</li>").join("") + "</ul>";
}
function details(r) {
  const items = {
    营业总收入同比: delta(r.sales),
    归母利润同比: delta(r.earn),
    三年现金覆盖: fmt(r.coverage, "×", 3),
    资产负债率: fmt(r.debt, "%"),
    应收增速差: fmt(r.receivable, " 点"),
    存货增速差: fmt(r.inventory, " 点"),
    "商誉 / 净资产": fmt(r.goodwill, "%"),
    现金借款较低占比: fmt(r.dual, "%"),
    期内经营现金流: yi(r.ocf),
    期内归母利润: yi(r.profit),
    "期末口径 ROE": fmt(r.roe, "%"),
    估算滚动市盈率: fmt(r.pe, "×"),
    收盘价: fmt(r.price),
    "5 日涨幅": delta(r.r5),
    "20 日均价": fmt(r.ma20),
    "60 日均价": fmt(r.ma60),
    日均成交额估算: fmt(r.amount, " 亿"),
    行业强度名次: r.industryRank ?? "—",
  };
  const max = [25, 20, 25, 15, 15];
  const parts = r.parts
    ? "<h3>综合分 " +
      fmt(r.score, "", 1) +
      " · 样本第 " +
      r.position +
      ' 名</h3><div class="parts">' +
      Object.entries(r.parts)
        .map(
          ([k, v], i) =>
            "<span>" + esc(k) + "</span>" + track((v * 100) / max[i]) + "<b>" + v + " / " + max[i] + "</b>",
        )
        .join("") +
      "</div>"
    : "";
  const reason = r.reasons?.length
    ? list(r.reasons)
    : r.state === "候选"
      ? "达到基础条件" + (r.strict ? "，并通过强势筛选" : "，未达到强势筛选条件")
      : "单股核查不计算样本分位，也不产生候选结论。";
  modal(
    r.name + "　" + r.code,
    '<div class="notice">' +
      (r.state ? statusTag(r.state) + "　" : "") +
      reason +
      "</div>" +
      "<p>" +
      esc(r.sector) +
      " · 新浪财报 " +
      esc(r.period || "缺失") +
      " · 所用报表最晚公告 " +
      esc(r.notice || "未核实") +
      "<br>" +
      esc(r.source || "日线缺失") +
      " " +
      esc(r.asof) +
      "</p>" +
      "<h3>已识别风险 " +
      (r.risk ?? "—") +
      " 分</h3><p>最近完整年报 · " +
      esc(r.audit || "审计意见未取得") +
      "</p>" +
      (r.flags.length ? list(r.flags) : r.risk == null ? "" : "<p>已检查项目未触发加分项</p>") +
      (r.unknown.length
        ? '<div class="notice warn">未核实或基数无效 · ' + esc(r.unknown.join("、")) + "</div>"
        : "") +
      parts +
      "<h3>财报与交易指标</h3><dl>" +
      Object.entries(items)
        .map(([k, v]) => "<div><dt>" + k + "</dt><dd>" + v + "</dd></div>")
        .join("") +
      "</dl>" +
      (r.annual
        ? "<h3>近三年现金与利润</h3><table><tr><th>年报</th><th>经营现金净额</th><th>合并净利润</th></tr>" +
          r.annual
            .map(
              (a) =>
                "<tr><td>" +
                esc(a.year) +
                "</td><td>" +
                yi(a.cash) +
                "</td><td>" +
                yi(a.profit) +
                "</td></tr>",
            )
            .join("") +
          "</table>"
        : "") +
      '<a target="_blank" rel="noopener noreferrer" href="https://www.cninfo.com.cn/new/fulltextSearch?keyWord=' +
      encodeURIComponent(r.code) +
      '">去巨潮资讯查公告 ↗</a><p>请另查立案调查、会计差错更正、资金占用与监管处罚。系统未核验这些事项，风险分为零也无法排除造假。</p>',
  );
}

async function inspect(code) {
  const row = !wide && rows.find((r) => r.code === code);
  if (row) return details(row);
  if (!/^(00|30|60|68)[0-9]{4}$/.test(code))
    return modal("单股体检", "请输入沪深 A 股的六位代码。也可直接点击表格中的股票。");
  const id = ++detailID;
  modal(code, "正在读取新浪三张财报与行情…");
  try {
    const d = await (await fetch("/api/screen?code=" + code)).json();
    if (id === detailID) d.row ? details(d.row) : modal(code, esc(d.error));
  } catch {
    if (id === detailID) modal(code, "获取失败，请稍后再试。");
  }
}

$("#help").onclick = () =>
  modal(
    "筛选规则",
    "<h3>多因子选股</h3>10 个行业共 60 家非金融公司，分数仅在可比样本内有效。日线截至今天之前的最近交易日，财报取最近已过法定披露截止日的统一报告期。" +
      "<h3>第一步 · 检查财务风险</h3>三年经营现金流净额合计除以合并净利润合计，低于 0.6 倍加 25 分。应收账款、存货同比增速超过营收增速 30 个百分点，分别加 15、10 分。负债率达到 70%、经营现金流为负各加 10 分。商誉超过净资产 40%、货币资金与长短借款同时达到总资产 20% 各加 15 分。" +
      "<p>风险达到 40 分、非标审计、亏损或净资产非正等进入复核。关键项缺失、利润同比基数非正、滚动每股收益非正或日线不足 250 天不评分。星号表示部分风险项无有效数据，暂停进入候选。</p>" +
      "<h3>第二步 · 比较五项分位</h3>成长 25 分看营收与归母利润增速，质量 20 分看期末口径 ROE 与现金覆盖，动量 25 分看距今 120、60、20 日到 5 日前的涨幅，权重为 40%、35%、25%。估值 15 分偏好低滚动市盈率，稳健 15 分偏好低波动和低负债。" +
      "<h3>第三步 · 确认趋势</h3>候选需综合分至少 65，现金覆盖至少 0.6 倍，20 日均线和收盘价均高于 60 日均线，5 日涨幅低于 15%，20 日估算日均成交额至少 1 亿元。仅看强势候选再要求个股前 10%、行业前 25%，名额向上取整。行业强度取 20 日和 60 日涨幅按六四加权后的中位数，每组至少 3 家。" +
      "<h3>可选 · 沪深财务初筛</h3>东方财富批量财报，排除金融、风险警示及关键数据不足的记录。要求营收与扣非利润同比增长、归母和扣非利润及经营现金流为正，负债率低于 70%，应收和存货增速差均不超过 30 个百分点，三年经营现金流合计与归母净利润合计之比至少 0.6。仅列通过者。",
  );
$("#close").onclick = () => $("dialog").close();
$("dialog").onclose = () => detailID++;
$("#lookup").onsubmit = (e) => {
  e.preventDefault();
  inspect($("#query").value.trim());
};
$("tbody").onclick = (e) => {
  const tr = e.target.closest("tr[data-code]");
  if (tr) inspect(tr.dataset.code);
};
$("#tabs").onclick = (e) => {
  const btn = e.target.closest("[data-state]");
  if (btn) {
    filter = btn.dataset.state;
    $("#strict").checked = false;
    page = 1;
    render();
  }
};
$("#scope").onclick = (e) => {
  const s = e.target.dataset.scope;
  if (!s || wide === (s === "wide")) return;
  wide = s === "wide";
  sort = "";
  filter = "全部";
  page = 1;
  rows = [];
  document
    .querySelectorAll("[data-scope]")
    .forEach((b) => b.setAttribute("aria-pressed", b.dataset.scope === s));
  $("#query").value = $("#sector").value = "";
  $("#strict").checked = false;
  $("#overview").hidden = $("#results").hidden = true;
  $("#message").hidden = false;
  $("#message").textContent = "正在载入…";
  $("#source").textContent = wide ? "东方财富 · 批量初筛" : "新浪财报 · 腾讯日线";
  load();
};
$("thead").onclick = (e) => {
  const f = e.target.dataset.sort;
  if (f) {
    dir = sort === f ? -dir : -1;
    sort = f;
    page = 1;
    render();
  }
};
$("#reload").onclick = () => load(true);
$("#query").oninput = $("#sector").onchange = () => {
  page = 1;
  render();
};
$("#strict").onchange = () => {
  filter = $("#strict").checked ? "候选" : "全部";
  page = 1;
  render();
};
function flip(n) {
  page += n;
  render();
  $("#results").scrollIntoView();
}
$("#prev").onclick = () => flip(-1);
$("#next").onclick = () => flip(1);
$("#csv").onclick = () => {
  const cols = (wide ? broad : regular).filter(([, k]) => !["action", "line", "code"].includes(k));
  const val = (v) =>
    '"' +
    String(v ?? "")
      .replace(/^[=+@\t\r-]/, (x) => (typeof v === "number" ? x : "'" + x))
      .replaceAll('"', '""') +
    '"';
  const cells = [
    ["代码", "名称", ...cols.map(([k]) => k), "未入选原因", "风险提示", "未核实项", "行情日", "报告期"],
    ...filtered.map((r) => [
      r.code,
      r.name,
      ...cols.map(([, k]) => r[k]),
      r.reasons?.join("、"),
      r.flags?.join("、"),
      r.unknown?.join("、"),
      r.asof,
      r.period || $("#source").textContent.slice(-10),
    ]),
  ];
  const url = URL.createObjectURL(
    new Blob(["\ufeff" + cells.map((row) => row.map(val).join(",")).join("\r\n")], {
      type: "text/csv;charset=utf-8",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = wide ? "财务初筛.csv" : "多因子选股.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
load();
