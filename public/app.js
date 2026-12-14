// 情绪判断和选股算法
const filters = {
  gap: 3,       // 距离涨停最多3%
  min: 1000,    // 主力净流入至少1000万元
  board: "all",
};

function boardMatches(r) {
  if (filters.board === "all") return true;
  const code = String(r.f12 || "");
  if (filters.board === "main") return /^(60|00)/.test(code);
  if (filters.board === "gem") return code.startsWith("30");
  if (filters.board === "star") return code.startsWith("68");
  return true;
}

function valid(r) {
  return (
    boardMatches(r) &&
    r.f62 >= filters.min * 10000 &&
    r.f72 > 0 &&              // 大单净流入
    r.f66 > 0 &&              // 超大单净流入
    r.gap <= filters.gap &&
    r.f8 >= 0.5 &&
    r.f8 <= 25 &&
    r.f3 > 0
  );
}

function analyse(market) {
  const rows = market.rows || [];
  const sum = k => rows.reduce((a, b) => a + (Number(b["f" + k]) || 0), 0);

  // 涨跌家数是指数口径（后端单独取），不能对个股逐只求和
  const { up = 0, down = 0, flat = 0 } = market.breadth || {};
  const total = up + down + flat;

  const net = sum(62);        // 主力净流入
  const xl = sum(66);         // 超大单净流入
  const big = sum(72);        // 大单净流入

  function strength(amount, maxScore) {
    // 流出时扣分，不再只加不扣
    const s = 4000 * amount / Math.max(1, sum(6));
    return Math.max(-maxScore, Math.min(maxScore, s));
  }

  const score = Math.max(0, Math.min(100, Math.round(
    60 * up / Math.max(1, total)
    + strength(net, 20)
    + strength(xl, 10)
    + strength(big, 10)
  )));

  const mood =
    score >= 80 ? "偏热" :
    score >= 60 ? "偏强" :
    score >= 40 ? "分化" :
    "偏弱";

  const now = market.now || Math.floor(Date.now() / 1000);
  for (const r of rows) {
    // 计算距离涨停的幅度
    r.gap = r.f2 > 0 ? (r.f350 / r.f2 - 1) * 100 : 999;
    // 判断涨停状态
    r.state =
      r.f2 === r.f350 ? 2 :    // 已涨停
      r.f15 >= r.f350 ? 1 :    // 触板回落
      0;                        // 尚未触板
    r.rank =
      // 距离涨停越近，分数越高
      50 * (1 - Math.min(1, Math.max(0, r.gap) / filters.gap))
      // 主力净流入占成交额比例
      + 30 * Math.min(1, r.f6 > 0 ? r.f62 / r.f6 / 0.2 : 0)
      // 主力净流入绝对金额
      + 20 * Math.min(1, r.f62 / 200000000);
  }

  // 筛选候选股票（rank 已先算好，再排序）
  let pool = rows
    .filter(r =>
      !r.state &&
      valid(r) &&
      Math.abs(now - r.f124) <= 180
    )
    .sort((a, b) => b.rank - a.rank);

  // 市场情绪不足时暂停筛选
  if (!market.live || score < 60 || net <= 0) {
    pool = [];
  }

  return { score, mood, up, down, flat, net, xl, big, pool };
}

async function refresh() {
  const res = await fetch("/api/market");
  const market = await res.json();
  const r = analyse(market);

  document.getElementById("status").textContent = market.live
    ? "数据已更新 " + new Date(market.now * 1000).toLocaleTimeString()
    : "接口暂不可用：" + (market.error || "未知错误");
  document.getElementById("score").textContent = market.live ? r.score : "--";
  document.getElementById("mood").textContent = market.live ? r.mood : "离线";
  document.getElementById("breadth").textContent =
    `上涨 ${r.up} · 下跌 ${r.down} · 平盘 ${r.flat}`;
  document.getElementById("flows").textContent =
    `主力净流入 ${(r.net / 1e8).toFixed(2)}亿 · 超大单 ${(r.xl / 1e8).toFixed(2)}亿 · 大单 ${(r.big / 1e8).toFixed(2)}亿`;

  const tbody = document.getElementById("pool");
  tbody.innerHTML = r.pool.map(s => `<tr>
    <td>${s.f12}</td><td>${s.f14}</td><td>${s.f2}</td><td>${s.f3}</td>
    <td>${s.gap.toFixed(2)}</td><td>${s.f8}</td>
    <td>${(s.f62 / 1e4).toFixed(0)}</td><td>${s.rank.toFixed(1)}</td>
  </tr>`).join("");
  const empty = document.getElementById("empty");
  empty.hidden = r.pool.length > 0;
  empty.textContent = market.live
    ? "当前没有符合条件的候选股（或情绪分不足60，暂停筛选）。"
    : "数据接口不可用，暂无候选股。";
}

refresh();
setInterval(refresh, 15000);
