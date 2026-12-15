"""盤中雷達網頁：讀 radar.json 顯示，每分鐘自動更新；有新的紙上交易開倉／出場會在頂部提醒。"""
from __future__ import annotations

import report

EXTRA_CSS = """
.banner{position:sticky;top:calc(env(safe-area-inset-top,0px) + 96px);z-index:8;margin-top:12px;border-radius:12px;
  padding:10px 12px;background:var(--ink);color:var(--surface);font-size:14px}
.banner[hidden]{display:none}
.banner b{color:var(--surface)}
.banner button{font:inherit;font-size:13px;margin-top:6px;border:0;border-radius:999px;padding:4px 12px;cursor:pointer}
.stat{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:8px 0}
.stat div{border:1px solid var(--line);border-radius:10px;padding:8px 10px}
.stat span{display:block;font-size:12px;color:var(--muted)}
.stat b{font-size:17px}
.grp{border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin:10px 0}
.grp-h{display:flex;justify-content:space-between;gap:8px;align-items:baseline;flex-wrap:wrap}
.grp-h b{font-size:16px}
.flow{font-size:13px;margin:4px 0 6px;padding:6px 8px;border-radius:8px;background:color-mix(in srgb,var(--muted) 9%,transparent)}
.mv{display:grid;grid-template-columns:1fr auto auto;gap:4px 10px;align-items:baseline;padding:6px 0;border-top:1px solid var(--line);font-size:14px}
.mv small{grid-column:1 / -1;margin-top:-2px}
.ev{display:grid;grid-template-columns:auto auto 1fr auto;gap:6px 8px;align-items:baseline;padding:8px 0;border-bottom:1px solid var(--line);font-size:14px}
.ev:last-child{border:0}
.ev small{grid-column:1 / -1}
.ver{display:inline-block;min-width:1.6em;text-align:center;font-weight:700;font-family:var(--mono);border-radius:6px;padding:0 5px;
  border:1px solid var(--line)}
.ver.A{color:#b45309;border-color:currentColor}.ver.B{color:#2563eb;border-color:currentColor}.ver.C{color:#7c3aed;border-color:currentColor}
.score{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.score>div{border:1px solid var(--line);border-radius:10px;padding:10px}
.score .big{font-size:20px;font-family:var(--mono)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.chip{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:2px 8px}
@media (max-width:420px){.score{grid-template-columns:1fr}}
"""

JS = r"""
(function(){
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const sgn = (v, d = 2) => v == null ? '—' : `<span class="num ${v > 0 ? 'up' : v < 0 ? 'dn' : ''}">${v > 0 ? '+' : ''}${(+v).toFixed(d)}%</span>`;
  const money = v => v == null ? '—' : `<span class="num ${v > 0 ? 'up' : v < 0 ? 'dn' : ''}">${v > 0 ? '+' : ''}${Math.round(v).toLocaleString('zh-TW')}</span>`;
  const fmtv = (v, unit) => unit === '股' ? (v >= 1e6 ? (v / 1e6).toFixed(1) + ' 百萬股' : Math.round(v).toLocaleString()) : Math.round(v).toLocaleString('zh-TW') + ' 張';
  let seen = {}; try { seen = JSON.parse(localStorage.getItem('radar-seen') || '{}'); } catch (e) {}

  function groups(scan, unit, cur){
    if (!scan) return '<p class="muted">還沒有掃描資料</p>';
    if (!scan.groups.length) return `<p class="muted">${scan.t} 這次沒有符合條件（15 分鐘漲跌 ≥ 4%、量 ≥ ${unit === '股' ? '100 萬股' : '1000 張'}）的個股。</p>`;
    return scan.groups.map(g => `<div class="grp">
      <div class="grp-h"><b>${esc(g.g)}</b><span class="muted">${g.n_up ? `<span class="up">急漲 ${g.n_up}</span> ` : ''}${g.n_dn ? `<span class="dn">急跌 ${g.n_dn}</span>` : ''}</span></div>
      <p class="flow"><b>金流</b>　${esc(g.text || '—')}${g.pace ? `・族群量能 ${g.pace}× 昨日同時段` : ''}${g.lead ? `・成交值最大：${esc(g.lead[0])} ${sgn(g.lead[2])}` : ''}</p>
      ${g.movers.map(m => `<div class="mv"><b>${esc(m.n)}${unit === '張' ? ` <span class="muted num">${m.c}</span>` : ''}</b>
        <span>${m.gap ? '<span class="muted">開盤</span> ' : ''}${sgn(m.ch15)}</span><span class="num">${cur}${(+m.p).toLocaleString()}</span>
        <small>當日 ${sgn(m.chd)}・累計量 ${fmtv(m.v, unit)}${m.pace ? `・量能 ${m.pace}×` : ''}</small></div>`).join('')}
    </div>`).join('');
  }
  function flows(scan, unit){
    if (!scan || (!scan.top_in.length && !scan.top_out.length)) return '';
    const row = f => `<li class="row"><span>${esc(f.g)}<small>${esc(f.text)}</small></span><span class="num ${f.flow > 0 ? 'up' : 'dn'}">${f.flow > 0 ? '+' : ''}${f.flow.toFixed(2)} 億</span></li>`;
    return `<details><summary>全市場 15 分鐘資金流向（前 5 名流入／流出族群）</summary>
      <h3>流入</h3><ul class="list">${scan.top_in.map(row).join('') || '<li class="muted">無</li>'}</ul>
      <h3>流出</h3><ul class="list">${scan.top_out.map(row).join('') || '<li class="muted">無</li>'}</ul>
      <p class="muted">估算方式：每檔 15 分鐘新增成交值 × 價格方向（漲算流入、跌算流出）加總${unit === '股' ? '（美元）' : ''}，僅供參考。</p></details>`;
  }
  function history(scans){
    if (!scans || !scans.length) return '';
    return `<details><summary>今天每次掃描（${scans.length} 次）</summary><ul class="list">${scans.slice().reverse().map(s =>
      `<li class="row"><span>${s.t}<small>${s.groups.map(g => `${esc(g[0])} ${g[1]}`).join('・') || '沒有急漲急跌'}</small></span><span class="num">${s.n} 檔</span></li>`).join('')}</ul></details>`;
  }
  function events(evs){
    if (!evs || !evs.length) return '<p class="muted">今天還沒有開倉或出場。</p>';
    return evs.slice().reverse().map(e => `<div class="ev"><span class="num muted">${e.t}</span><span class="ver ${e.ver}">${e.ver}</span>
      <span><b>${e.kind}</b>　${esc(e.n)} <span class="muted num">${e.c}</span></span>
      <span class="num">${(+e.price).toLocaleString()}${e.pnl != null ? ' ' + sgn(e.pnl) : ''}</span><small>${esc(e.g)}・${esc(e.why)}</small></div>`).join('');
  }
  function positions(ps){
    const open = (ps || []).filter(p => p.open);
    if (!open.length) return '<p class="muted">目前沒有持倉。</p>';
    return open.map(p => `<div class="ev"><span class="num muted">${p.entry_t}</span><span class="ver ${p.ver}">${p.ver}</span>
      <span>${esc(p.n)} <span class="muted num">${p.c}</span></span><span class="num">${(+p.entry).toLocaleString()}</span>
      <small>停利 ${p.tp}・停損 ${p.sl}・${esc(p.why_in)}</small></div>`).join('');
  }
  function score(s, title){
    return `<h3>${title}</h3><div class="score">${['A', 'B', 'C'].map(v => { const x = s[v] || {}; return `<div>
      <span class="ver ${v}">${v}</span> 版
      <div class="big">${x.win == null ? '—' : x.win + '%'}</div><span class="muted">勝率（${x.n || 0} 筆${x.open ? `，持倉 ${x.open}` : ''}）</span>
      <div>平均 ${sgn(x.avg)}</div><div class="muted">損益 ${money(x.money)} 元</div></div>`; }).join('')}</div>`;
  }
  function days(rows){
    if (!rows || !rows.length) return '';
    const by = {}; rows.forEach(r => { (by[r['日期']] = by[r['日期']] || {})[r['版本']] = r; });
    return `<details><summary>每日成績（最近 ${Object.keys(by).length} 天）</summary><div class="scroll"><table>
      <tr><th>日期</th><th>A 勝率／均</th><th>B 勝率／均</th><th>C 勝率／均</th></tr>
      ${Object.entries(by).reverse().map(([d, r]) => `<tr><td>${d.slice(5)}</td>${['A', 'B', 'C'].map(v => { const x = r[v];
        return `<td>${x && +x['筆數'] ? `${x['勝率%']}%／${sgn(+x['平均損益%'])}<span class="muted">（${x['筆數']}）</span>` : '—'}</td>`; }).join('')}</tr>`).join('')}
    </table></div></details>`;
  }

  function newEvents(evs){
    const fresh = (evs || []).filter(e => !seen[`${e.t}${e.ver}${e.c}${e.kind}`]);
    if (!fresh.length) return;
    $('#banner').hidden = false;
    $('#bannertext').innerHTML = fresh.slice(-5).reverse().map(e => `<div><span class="ver ${e.ver}" style="color:inherit;border-color:currentColor">${e.ver}</span> ${e.t} <b>${e.kind}</b> ${esc(e.n)} ${(+e.price).toLocaleString()}${e.pnl != null ? `（${e.pnl > 0 ? '+' : ''}${e.pnl}%）` : ''}</div>`).join('');
    try { if (window.Notification && Notification.permission === 'granted') fresh.slice(-3).forEach(e =>
      new Notification(`${e.ver} 版 ${e.kind}：${e.n}`, {body: `${e.t} ${e.price}${e.pnl != null ? `（${e.pnl}%）` : ''}・${e.why}`})); } catch (x) {}
    $('#ack').onclick = () => { fresh.forEach(e => seen[`${e.t}${e.ver}${e.c}${e.kind}`] = 1);
      try { localStorage.setItem('radar-seen', JSON.stringify(seen)); } catch (x) {} $('#banner').hidden = true; };
  }

  async function load(){
    try {
      const r = await fetch(`radar.json?t=${Date.now()}`, {cache: 'no-store'});
      const d = await r.json(); const tw = d.tw || {}, us = d.us || {};
      $('#updated').textContent = `台股 ${tw.updated || '—'}・美股 ${us.updated || '—'}`;
      const ls = tw.latest;
      $('#tw').innerHTML = `<p class="muted">${esc(tw.status || '')}${ls ? `・最近一次掃描 ${ls.t}${ls.first ? '（開盤第一次，和昨收比）' : ''}` : ''}</p>
        ${ls ? `<div class="stat"><div><span>上漲家數</span><b class="num up">${ls.n_up}</b></div><div><span>下跌家數</span><b class="num dn">${ls.n_dn}</b></div>
        <div><span>急漲急跌</span><b class="num">${ls.groups.reduce((a, g) => a + g.movers.length, 0)}</b></div></div>` : ''}
        ${groups(ls, '張', '')}${flows(ls, '張')}${history(tw.scans)}`;
      $('#paper').innerHTML = `<h3>今日開倉／出場</h3>${events(tw.events)}<h3>目前持倉</h3>${positions(tw.positions)}`;
      $('#score').innerHTML = (tw.score ? score(tw.score, tw.final ? '今日成績單' : '今日成績（盤中，持續更新）') : '')
        + (tw.history ? score(tw.history.total, `累計成績（${tw.history.ndays} 個交易日）`) + days(tw.history.days) : '');
      const lu = us.latest;
      $('#us').innerHTML = `<p class="muted">${esc(us.status || '')}${us.ny ? `・美東 ${us.ny}` : ''}${lu ? `・最近一次掃描（美東）${lu.t}` : ''}</p>
        ${groups(lu, '股', '$')}${flows(lu, '股')}${history(us.scans)}`;
      newEvents(tw.events);
    } catch (e) { $('#updated').textContent = '資料暫時讀不到，稍後自動重試'; }
  }
  $('#notify').addEventListener('click', async () => {
    if (!window.Notification) { $('#notify').textContent = '這個瀏覽器不支援通知'; return; }
    const p = await Notification.requestPermission(); $('#notify').textContent = p === 'granted' ? '已開啟通知 ✔' : '沒有允許通知';
  });
  load(); setInterval(load, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
})();
"""


def build_html() -> str:
    body = """
<div class="banner" id="banner" hidden><b>紙上交易新動態</b><div id="bannertext"></div><button id="ack" type="button">知道了</button></div>
<section class="block" id="twbox" data-nav="台股">
 <h2 class="sec-title">台股急漲急跌（依族群）</h2>
 <p class="muted" id="updated">讀取中…</p>
 <div id="tw"></div>
</section>
<section class="block" id="paperbox" data-nav="紙上交易">
 <h2 class="sec-title">紙上交易（不用真錢）</h2>
 <div id="paper"></div>
 <p><button class="btn" id="notify" type="button" style="font:inherit;font-size:13px;border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:999px;padding:4px 12px">開啟瀏覽器通知</button>
 <span class="muted">（頁面開著時，有新開倉／出場會跳通知）</span></p>
</section>
<section class="block" id="scorebox" data-nav="成績單"><h2 class="sec-title">成績單</h2><div id="score"></div></section>
<section class="block" id="usbox" data-nav="美股"><h2 class="sec-title">美股急漲急跌（依族群）</h2><div id="us"></div></section>
<section class="block" id="rules" data-nav="規則">
 <h2 class="sec-title">規則說明</h2>
 <ul class="list">
  <li class="row"><span>掃描時間<small>台股 09:00～13:30、美股美東 09:30～16:00，每 15 分鐘一次；頁面每分鐘自動更新。</small></span><span></span></li>
  <li class="row"><span>掃描範圍<small>台股：上市＋上櫃可現股當沖的股票（不含 ETF）。美股：Nasdaq 全市場、股價 5 美元以上。</small></span><span></span></li>
  <li class="row"><span>急漲急跌<small>和上一次掃描（約 15 分鐘前）比漲跌 ≥ 4%，且當日累計量 ≥ 1000 張（美股 100 萬股）。開盤第一次掃描改和昨收比，只通知不交易。</small></span><span></span></li>
  <li class="row"><span>族群<small>依 族群.txt 細分（PCB、ABF 載板、散熱、矽光子、重電、貨櫃航運…），沒列到的用官方產業別。</small></span><span></span></li>
  <li class="row"><span>金流判讀<small>價量關係（價漲量增＝資金流入…）、族群量能 vs 昨日同時段、15 分鐘估計淨流入流出（新增成交值 × 價格方向）。</small></span><span></span></li>
  <li class="row"><span><span class="ver A">A</span> 版<small>同一族群 3 檔以上同時急跌 ≥ 4% → 這些股票各假設買進。</small></span><span></span></li>
  <li class="row"><span><span class="ver B">B</span> 版<small>急跌後，等下一根爆量上漲 K（15 分鐘量 ≥ 前面平均 2 倍且 ≥ 200 張），再下一根不破這根低點 → 假設買進。急跌後 1 小時內沒等到就放棄。</small></span><span></span></li>
  <li class="row"><span><span class="ver C">C</span> 版<small>B 版成立，且同族群（含本身）至少 3 檔在這 15 分鐘同步上漲（族群共振）。</small></span><span></span></li>
  <li class="row"><span>出場<small>停利 +2%、停損 −2%（同一段時間兩個都碰到，保守算停損）；12:15 後不開新倉；12:30 全部結清。每筆假設投入 10 萬元。</small></span><span></span></li>
  <li class="row"><span>限制<small>15 分鐘K線是用相鄰兩次快照推算，成交價以掃描當下為準，沒有計手續費、交易稅與滑價，實際交易結果會不同。</small></span><span></span></li>
 </ul>
</section>
<script>""" + JS + "</script>"
    return report.shell("盤中雷達", "每分鐘自動更新", body, extra_css=EXTRA_CSS)
