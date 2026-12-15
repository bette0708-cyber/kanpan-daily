"""盤中雷達（核心邏輯）：全市場每 15 分鐘掃描＋金流判讀＋紙上交易（A/B/C 三版）。

台股：上市＋上櫃、可現股當沖的股票（排除 ETF），09:00～13:30 每 15 分鐘。
美股：Nasdaq 全市場（股價 ≥ 5 美元），美東 09:30～16:00 每 15 分鐘；只通知，不做紙上交易。

急漲急跌條件：和上一次掃描（約 15 分鐘前）比，漲跌超過 ±4%，且當日累計量 ≥ 1000 張（美股 100 萬股）。

紙上交易（不用真錢，每筆假設投入 10 萬元）：
  A 版：同一族群 3 檔以上同時急跌超過 4% → 這些股票各假設買進
  B 版：急跌後，等下一根「爆量上漲 K」（15 分鐘量 ≥ 前面平均 2 倍），
        再下一根不破這根的低點 → 確認後假設買進
  C 版：B 版條件成立，且同族群（含本身）至少 3 檔在這 15 分鐘同步上漲（族群共振）
  三版都是：停利 +2%、停損 −2%；12:15 後不再開倉；12:30 全部結清。

15 分鐘K線是用相鄰兩次快照推算的：開＝上次價、收＝這次價、高低＝期間有刷新當日高低就算進去。
停利停損：期間最高價碰到停利、最低價碰到停損就出場；同一段時間兩個都碰到，保守當作停損。
"""
from __future__ import annotations

from dataclasses import dataclass

TH_MOVE = 4.0          # 15 分鐘漲跌門檻（%）
TH_VOL_TW = 1000       # 台股當日累計量門檻（張）
TH_VOL_US = 1_000_000  # 美股當日累計量門檻（股）
US_MIN_PRICE = 5.0
TP, SL = 2.0, 2.0      # 停利、停損（%）
LOT = 100_000          # 每筆紙上交易投入金額（元）
LAST_ENTRY = "12:15"
CLOSE_ALL = "12:30"
SURGE = 2.0            # 爆量：這根 15 分鐘量 ≥ 前面平均的幾倍
SURGE_MIN = 200        # 爆量的最低張數
WATCH_BARS = 4         # 急跌後最多等幾根（1 小時）
GROUP_N = 3            # A 版、C 版的族群檔數門檻


@dataclass
class Quote:
    p: float          # 現價
    y: float          # 昨收
    v: float          # 當日累計量（張／股）
    h: float          # 當日最高
    l: float          # 當日最低


def pct(a, b):
    return (a / b - 1) * 100 if a and b else 0.0


def scan_movers(prev: dict, cur: dict[str, Quote], uni: dict, vol_th: float, frac: float | None = None,
                min_price: float = 0) -> list[dict]:
    """找出這 15 分鐘的急漲急跌股。prev 為空（今天第一次掃描）時不判斷。"""
    out = []
    if not prev:
        return out
    for c, q in cur.items():
        pq = prev.get(c)
        if not pq or q.p < min_price or q.v < vol_th:
            continue
        ch = pct(q.p, pq["p"])
        if abs(ch) >= TH_MOVE:
            u = uni.get(c, {})
            out.append({"c": c, "n": u.get("n", c), "g": u.get("g", "其他"), "ch15": round(ch, 2),
                        "chd": round(pct(q.p, q.y), 2), "p": q.p, "v": q.v,
                        "pace": pace(q.v, u.get("yv"), frac)})
    return out


def pace(v, yv, frac):
    """量能倍數：今天到目前的量 ÷ 昨天同時段的量（以昨日全天量 × 經過時間比例估算）。"""
    if not yv or not frac:
        return None
    return round(v / (yv * frac), 2)


def money_flow(prev: dict, cur: dict[str, Quote], uni: dict, frac: float | None, unit: float) -> dict[str, dict]:
    """各族群金流：15 分鐘估計淨流入（成交值變化 × 價格方向）、量能倍數、漲跌家數。unit：每單位量的股數。"""
    g: dict[str, dict] = {}
    for c, q in cur.items():
        u = uni.get(c)
        if not u:
            continue
        x = g.setdefault(u["g"], {"flow": 0.0, "turn": 0.0, "up": 0, "dn": 0, "v": 0.0, "yv": 0.0,
                                  "ch15": [], "lead": None})
        turn = q.v * unit * q.p
        x["turn"] += turn
        x["v"] += q.v
        x["yv"] += u.get("yv") or 0
        if q.p > q.y:
            x["up"] += 1
        elif q.p < q.y:
            x["dn"] += 1
        pq = prev.get(c)
        if pq:
            dturn = max(q.v - pq["v"], 0) * unit * q.p
            sign = 1 if q.p > pq["p"] else -1 if q.p < pq["p"] else 0
            x["flow"] += dturn * sign
            x["ch15"].append(pct(q.p, pq["p"]))
        if not x["lead"] or turn > x["lead"][1]:
            x["lead"] = (u["n"], turn, round(pct(q.p, q.y), 2))
    out = {}
    for name, x in g.items():
        avg15 = sum(x["ch15"]) / len(x["ch15"]) if x["ch15"] else 0.0
        pc = round(x["v"] / (x["yv"] * frac), 2) if frac and x["yv"] else None
        out[name] = {"flow": x["flow"], "turn": x["turn"], "up": x["up"], "dn": x["dn"], "avg15": round(avg15, 2),
                     "pace": pc, "lead": x["lead"], "text": read_flow(avg15, pc, x["flow"], x["up"], x["dn"])}
    return out


def read_flow(avg15, pc, flow, up, dn) -> str:
    """金流判讀（價量關係）。"""
    big = pc is not None and pc >= 1.3
    thin = pc is not None and pc < 0.8
    if avg15 <= -1.5:
        s = "價跌量增：資金明顯撤出、賣壓沉重" if big else "價跌量縮：賣壓來自少數個股，還沒全面出逃" if thin else "價跌量平：族群轉弱，留意是否擴散"
    elif avg15 >= 1.5:
        s = "價漲量增：資金積極流入、追價意願強" if big else "價漲量縮：拉抬為主、追價資金有限" if thin else "價漲量平：溫和走強"
    elif up and dn and min(up, dn) / max(up, dn) > 0.6:
        s = "族群分歧：漲跌互見，資金在個股間輪動"
    else:
        s = "量價平穩"
    if flow:
        s += f"；近 15 分鐘估計{'流入' if flow > 0 else '流出'} {abs(flow) / 1e8:.1f} 億"
    return s


def bar_of(pq: dict, q: Quote) -> dict:
    """用兩次快照推算這 15 分鐘的K線。"""
    hi = max(pq["p"], q.p, q.h if q.h > pq["h"] else 0)
    lo = min(pq["p"], q.p, q.l if q.l < pq["l"] else float("inf"))
    return {"o": pq["p"], "c": q.p, "h": hi, "l": lo, "vol": max(q.v - pq["v"], 0)}


def tw_paper(state: dict, cur: dict[str, Quote], uni: dict, movers: list[dict], hhmm: str) -> list[dict]:
    """紙上交易一步：先處理出場，再處理開倉。回傳這次的事件（開倉／出場）。state 會被就地更新。"""
    prev = state.get("snap", {})
    pos = state.setdefault("positions", [])
    watch = state.setdefault("watch", {})
    nbar = state.get("nbar", 0)                 # 今天已經走完的 15 分鐘根數（這次掃描之前）
    events = []

    def ev(kind, p, price, why, pnl=None):
        e = {"t": hhmm, "kind": kind, "ver": p["ver"], "c": p["c"], "n": p["n"], "g": p["g"],
             "price": round(price, 2), "why": why}
        if pnl is not None:
            e["pnl"] = round(pnl, 2)
        events.append(e)

    # ── 出場 ──
    for p in [x for x in pos if x["open"]]:
        q, pq = cur.get(p["c"]), prev.get(p["c"])
        if not q:
            continue
        hi = q.h if pq and q.h > pq["h"] else q.p
        lo = q.l if pq and q.l < pq["l"] else q.p
        hi, lo = max(hi, q.p), min(lo, q.p)
        exitp, why = None, ""
        if lo <= p["sl"]:
            exitp, why = p["sl"], f"停損 −{SL:g}%"
        elif hi >= p["tp"]:
            exitp, why = p["tp"], f"停利 +{TP:g}%"
        elif hhmm >= CLOSE_ALL:
            exitp, why = q.p, "12:30 收盤前結清"
        if exitp is not None:
            p.update(open=False, exit=round(exitp, 2), exit_t=hhmm, why=why, pnl=round(pct(exitp, p["entry"]), 2))
            ev("出場", p, exitp, why, p["pnl"])

    can_enter = hhmm <= LAST_ENTRY

    def holding(ver, c):
        return any(x["ver"] == ver and x["c"] == c for x in pos)   # 同一版本同一檔一天只做一次

    def enter(ver, c, why):
        q = cur[c]
        u = uni.get(c, {})
        p = {"ver": ver, "c": c, "n": u.get("n", c), "g": u.get("g", "其他"), "entry": q.p, "entry_t": hhmm,
             "tp": round(q.p * (1 + TP / 100), 2), "sl": round(q.p * (1 - SL / 100), 2), "open": True, "why_in": why}
        pos.append(p)
        ev("開倉", p, q.p, why)

    drops = [m for m in movers if m["ch15"] <= -TH_MOVE]

    # ── A 版：同族群 ≥3 檔同時急跌 ──
    by_g: dict[str, list] = {}
    for m in drops:
        by_g.setdefault(m["g"], []).append(m)
    if can_enter:
        for g, ms in by_g.items():
            if len(ms) >= GROUP_N and g != "其他":
                for m in ms:
                    if not holding("A", m["c"]):
                        enter("A", m["c"], f"{g} {len(ms)} 檔同時急跌（本檔 {m['ch15']:+.1f}%）")

    # ── B／C 版：觀察中的股票往下推進 ──
    # 這 15 分鐘同族群上漲家數（族群共振用）
    up_by_g: dict[str, int] = {}
    for c, q in cur.items():
        pq = prev.get(c)
        if pq and q.p > pq["p"] and c in uni:
            up_by_g[uni[c]["g"]] = up_by_g.get(uni[c]["g"], 0) + 1
    for c, w in list(watch.items()):
        q, pq = cur.get(c), prev.get(c)
        if not q or not pq:
            continue
        b = bar_of(pq, q)
        avg = pq["v"] / nbar if nbar else 0
        surge = b["vol"] >= max(SURGE * avg, SURGE_MIN)
        if w["stage"] == "up":
            if b["c"] > b["o"] and surge:
                w.update(stage="hold", low=b["l"], up_t=hhmm)
            elif nbar - w["since"] >= WATCH_BARS:
                del watch[c]
        elif w["stage"] == "hold":
            if b["l"] >= w["low"]:
                if can_enter:
                    if not holding("B", c):
                        enter("B", c, f"{w['t']} 急跌 → {w['up_t']} 爆量上漲K → 不破低 {w['low']:g}")
                    g = uni.get(c, {}).get("g", "其他")
                    if g != "其他" and up_by_g.get(g, 0) >= GROUP_N and not holding("C", c):
                        enter("C", c, f"B 版確認＋{g} {up_by_g[g]} 檔同步上漲（族群共振）")
                del watch[c]
            else:
                w.update(stage="up")              # 破低 → 重新等爆量上漲K
                if nbar - w["since"] >= WATCH_BARS:
                    del watch[c]
    # 新的急跌股加入觀察
    for m in drops:
        if m["c"] not in watch:
            watch[m["c"]] = {"stage": "up", "since": nbar + 1, "t": hhmm}
    return events


def scorecard(positions: list[dict]) -> dict:
    """各版本今日成績：筆數、勝率、平均損益、總損益（元）。"""
    out = {}
    for ver in ("A", "B", "C"):
        done = [p for p in positions if p["ver"] == ver and not p["open"]]
        n = len(done)
        wins = sum(p["pnl"] > 0 for p in done)
        avg = sum(p["pnl"] for p in done) / n if n else 0.0
        out[ver] = {"n": n, "win": round(wins / n * 100, 1) if n else None, "avg": round(avg, 2),
                    "money": round(sum(p["pnl"] for p in done) / 100 * LOT),
                    "open": sum(p["ver"] == ver and p["open"] for p in positions)}
    return out
