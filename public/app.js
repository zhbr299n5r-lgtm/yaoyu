const el = id => document.getElementById(id);
const bn = n => (n / 1e8).toFixed(2) + ' 亿';
const money = n => n == null ? '—' : Math.abs(n) >= 1e8 ? bn(n) : (n / 1e4).toFixed(0) + ' 万';
const china = ts => new Date(ts * 1000 + 28800000).toISOString().slice(0, 19).replace('T', ' ');
const time = ts => china(ts).slice(11);

function message(text) {
  el('warning').hidden = !text;
  el('warning').textContent = text;
}

function table(id, rows) {
  el(id).replaceChildren(...rows.map(values => {
    const tr = document.createElement('tr');
    for (const v of values) tr.insertCell().textContent = v;
    return tr;
  }));
}

function cards(id, values) {
  el(id).replaceChildren(...values.map(([title, text, value]) => {
    const box = document.createElement('div');
    const line = document.createElement('strong');
    line.textContent = text;
    if (value) line.className = value > 0 ? 'up' : 'down';
    box.append(title, line);
    return box;
  }));
}

function display(d) {
  const t = d.topics || {};
  const feeds = d.feeds || {};
  el('backup').hidden = !d.backup?.length;
  el('backup').textContent = '腾讯备用指数（仅供查看）　' + (d.backup || []).map(
    r => r.name + ' ' + r.price + ' (' + r.pct + '%) · ' + china(r.stamp)).join('　');
  showRanks(feeds);
  const times = ['涨停池','炸板池','昨日涨停池'].map(k => {
    const f = feeds[k];
    return k + (f ? (f.cached ? ' 缓存 ' : ' 采集 ') + china(f.at) : ' 暂缺');
  });
  if (t.failureAt) times.push('炸板率取自 ' + china(t.failureAt));
  el('topicTimes').textContent = times.join('　');
  const main = document.querySelector('main');
  main.hidden = !d.market && !Object.keys(t).length && !Object.keys(feeds).length;
  el('summary').hidden = !d.market;
  message([d.error, ...(d.errors || [])].filter(Boolean).join(' · '));
  if (!d.market) {
    el('status').textContent = '沪深资金行情不可用';
    if (main.hidden) {
      table('pool', []);
      table('watch', []);
      return;
    }
  } else {
    overview(d);
  }
  el('topicDate').textContent = Object.values(feeds).some(f => !f.rows && f.cached) ? '部分或全部为缓存 · 北京时间' : '北京时间';
  table('leaders', (t.leaders || []).map(r => [
    r.name + ' ' + r.code, money(r.fund), r.height ?? '—', r.breaks ?? '—'
  ]));
  cards('topics', [
    ['涨停', t.sealed ?? '—'], ['炸板', t.broken ?? '—'],
    ['炸板率', t.failure == null ? '—' : (100 * t.failure).toFixed(1) + '%'],
    ['最高连板', t.height ?? '—'],
    ['昨日涨停股涨幅中位数', t.premium == null ? '—' : t.premium.toFixed(2) + '%', t.premium],
    ['昨日涨停样本', t.samples ?? '—']
  ]);
  el('coverage').textContent = (d.partial ? '部分来源缺失 · ' : '') + '本轮有效样本 ' + d.rows.length + ' 只';
  el('reason').textContent = d.reason || (d.pool.length
    ? '距板 ≤ 3%，尚未触板，连续两个区间主力和大单净额同增'
    : '暂无通过全部条件的股票，连续性判断至少需要三次有效采样。');
  table('pool', d.pool.map(r => [
    r.f14 + ' ' + r.f12, r.f2.toFixed(2), r.f3 + '%', r.f350.toFixed(2), r.gap.toFixed(2) + '%',
    r.f8 + '%', money(r.f70), money(r.f72), money(r.f62), money(r.delta), r.rank, time(r.f124)
  ]));
  el('watchTitle').textContent = '查看基础条件达标股及采样进度 · ' + d.watch.length + ' 只';
  table('watch', d.watch.map(r => [
    r.f14 + ' ' + r.f12, r.gap.toFixed(2) + '%',
    r.rising ? '两段同增' : r.samples === 3 ? '未连续增加' : '采样 ' + (r.samples ?? 0) + '/3',
    r.seconds ? r.seconds + ' 秒' : '—', money(r.buyDelta), money(r.delta), time(r.f124)
  ]));
}

function overview(d) {
  const m = d.market;
  const status = d.error ? '上次快照' : d.live ? '盘中' : '复盘快照';
  el('status').textContent = status + ' · 北京时间 ' + china(d.stamp);
  el('score').textContent = d.score;
  const mood = d.score >= 80 ? '偏热' : d.score >= 60 ? '偏强' : d.score >= 40 ? '分化' : '偏弱';
  const split = m.xl * m.big < 0;
  el('mood').textContent = mood + (split ? ' · 大单与超大单方向分化' : '');
  el('breadth').textContent = '上涨 ' + m.up + ' 家　下跌 ' + m.down + ' 家　平盘 ' + m.flat + ' 家';
  el('parts').textContent = (d.error ? '快照评分 · ' : '') + Object.entries(d.parts).map(([k,v]) => k + ' ' + v).join('　')
    + '　按 ' + d.weight + ' 分折算，缺失项不计';
  cards('flows', [
    ['主力净流入', bn(m.net), m.net], ['超大单净额', bn(m.xl), m.xl],
    ['大单净额', bn(m.big), m.big], ['大单买入', bn(m.buy)],
    ['大单卖出', bn(m.sell)], ['沪深成交额', bn(m.amount)]
  ]);
  table('indices', d.indices.map(r => [
    r.f14, r.f104, r.f105, r.f106, bn(r.f6), bn(r.f62), bn(r.f70), bn(r.f71), bn(r.f72), bn(r.f66), time(r.f124)
  ]));
}

function showRanks(feeds) {
  const root = el('rankings');
  for (const [i, key] of ['净流入榜','涨幅榜','大单买入榜'].entries()) {
    const f = feeds[key];
    const id = 'rank' + i;
    if (!el(id)) {
      const block = document.createElement('details');
      block.innerHTML = '<summary></summary><div class="scroll"><table><thead><tr>' +
        '<th>股票</th><th>现价</th><th>涨幅</th><th>大单买入</th><th>大单净额</th>' +
        '<th>主力净额</th><th>行情时间</th></tr></thead><tbody id="' + id + '"></tbody></table></div>';
      root.append(block);
    }
    el(id).closest('details').querySelector('summary').textContent = key + (f
      ? (f.cached ? ' · 缓存 ' : ' · 最新报价 ') + china(f.stamp) + ' · ' + f.size + ' 只'
      : ' · 暂缺');
    table(id, (f?.rows || []).map(r => [
      r.f14 + ' ' + r.f12, r.f2.toFixed(2), r.f3 + '%', money(r.f70),
      money(r.f72), money(r.f62), china(r.f124)
    ]));
  }
}

let expiry, previous, failures = 0;
function pause(reason) {
  if (!previous) {
    el('status').textContent = '无法读取行情';
    message(reason);
    return;
  }
  const feeds = {};
  for (const [key, row] of Object.entries(previous.feeds)) feeds[key] = {...row, cached:true};
  display({...previous, live:false, error:reason, feeds, rows:[], pool:[], watch:[],
           reason:'行情未更新，暂停筛选'});
}

async function refresh() {
  let seconds;
  try {
    const response = await fetch('api/market', {cache:'no-store', signal:AbortSignal.timeout(18000)});
    if (!response.ok) throw Error();
    const data = await response.json();
    display(data);
    previous = data;
    failures = data.failures;
    seconds = data.nextRefresh;
    clearTimeout(expiry);
    if (data.live) {
      expiry = setTimeout(() => pause('行情已过期'), Math.max(0, data.validUntil - data.servedAt) * 1000);
    }
  } catch {
    clearTimeout(expiry);
    failures = Math.min(failures + 1, 3);
    seconds = [20, 30, 45, 60][failures];
    pause('服务连接失败');
  } finally {
    el('interval').textContent = '本轮刷新间隔 ' + seconds + ' 秒';
    setTimeout(refresh, seconds * 1000);
  }
}
refresh();

// 独立轮询，东方财富慢响应或超时不影响临板表。
function observationStatus(id, feed, trading) {
  const label = el(id);
  label.classList.toggle('cached', Boolean(feed?.cached));
  label.textContent = feed?.at
    ? (feed.cached ? '缓存' : trading ? '采集' : '休市复盘') + ' · ' + china(feed.at)
    : '数据暂缺';
}

function showObservation(d) {
  const near = d.near?.value;
  observationStatus('nearStatus', d.near, d.trading);
  observationStatus('sectorStatus', d.sectors, d.trading);
  if (near) {
    const matched = near.rows.filter(r => r.flow).length;
    el('nearNote').textContent = '预筛 ' + near.total + ' 只 · 报价核对通过 ' + near.matched
      + ' 只 · 临板 ' + near.rows.length + ' 只 · 资金匹配 ' + matched + ' 只'
      + (matched < near.rows.length ? '。未核实的资金显示为 —' : '');
  } else {
    el('nearNote').textContent = '报价暂时无法核对，未生成观察名单。';
  }
  table('nearStocks', (near?.rows || []).map(r => [
    r.name + ' ' + r.code, r.price.toFixed(2), r.pct.toFixed(2) + '%',
    r.limit.toFixed(2), r.gap.toFixed(2) + '%', money(r.flow?.buy), money(r.flow?.net),
    money(r.flow?.xl), china(r.stamp)
  ]));
  const sector = d.sectors?.value || [];
  const ends = sector.length > 6 ? [...sector.slice(0,3), ...sector.slice(-3)] : sector;
  cards('industry', ends.map(r => [r.name, money(r.net), r.net]));
}

let observed;
async function refreshObservation() {
  try {
    const res = await fetch('api/observe', {cache:'no-store', signal:AbortSignal.timeout(16000)});
    if (!res.ok) throw Error();
    observed = await res.json();
    showObservation(observed);
  } catch {
    showObservation({near:{...observed?.near, cached:true}, sectors:{...observed?.sectors, cached:true}});
  } finally {
    setTimeout(refreshObservation, 30000);
  }
}
refreshObservation();
