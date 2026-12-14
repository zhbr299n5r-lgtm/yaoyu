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
  const main = document.querySelector('main');
  main.hidden = !d.market && !Object.keys(t).length;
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
  el('topicDate').textContent = d.topicDay ? '专题日期 ' + d.topicDay : '';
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
  el('coverage').textContent = '有效样本 ' + d.rows.length + ' 只';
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
    r.f14, r.f104, r.f105, r.f106, bn(r.f6), bn(r.f62), bn(r.f70), bn(r.f71), bn(r.f66), time(r.f124)
  ]));
}

let expiry;
async function refresh() {
  try {
    const response = await fetch('api/market', {cache:'no-store', signal:AbortSignal.timeout(18000)});
    if (!response.ok) throw Error();
    const data = await response.json();
    display(data);
    clearTimeout(expiry);
    if (data.live) {
      const oldest = Math.min(data.stamp, ...data.pool.map(r => r.f124));
      expiry = setTimeout(() => {
        el('status').textContent = '行情已过期 · ' + china(data.stamp);
        table('pool', []);
        table('watch', []);
        el('watchTitle').textContent = '样本已过期';
        el('reason').textContent = '行情超时，暂停筛选';
      }, Math.max(0, oldest + 90 - data.now) * 1000);
    }
  } catch {
    clearTimeout(expiry);
    display({error:'请求失败，暂停筛选。请确认 Python 服务正在运行。'});
  } finally {
    setTimeout(refresh, 15000);
  }
}
refresh();
