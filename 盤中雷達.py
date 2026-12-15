"""盤中雷達（執行入口）

用法：
  python 盤中雷達.py tw     # 台股掃描一次（雲端在 09:00～13:30 每 15 分鐘執行）
  python 盤中雷達.py us     # 美股掃描一次（美東 09:30～16:00 每 15 分鐘）

狀態存在 盤中/（快照、觀察名單、紙上交易、成績），網頁資料寫到 報告/radar.json、網頁 報告/盤中雷達.html。
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import requests  # noqa: E402

import radar as R  # noqa: E402
import radar_page  # noqa: E402
from data import UA, now_tpe  # noqa: E402

STATE = HERE / "盤中"                    # 成績.csv、交易紀錄.csv（存進 GitHub）
SNAP = STATE / "state"                   # 快照、觀察名單、持倉（雲端放 GitHub 快取，不進版本紀錄）
OUT = HERE / "報告"
SITE_JSON = HERE / "site" / "radar.json"
GROUP_FILE = HERE / "族群.txt"
MIS = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
FORCE = bool(__import__("os").environ.get("RADAR_FORCE"))   # 測試用：忽略交易時間限制

INDUSTRY = {
    "01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織", "05": "電機機械", "06": "電器電纜", "08": "玻璃陶瓷",
    "09": "造紙", "10": "鋼鐵", "11": "橡膠", "12": "汽車", "13": "電子", "14": "建材營造", "15": "航運",
    "16": "觀光餐旅", "17": "金融保險", "18": "貿易百貨", "19": "綜合", "20": "其他", "21": "化學", "22": "生技醫療",
    "23": "油電燃氣", "24": "半導體", "25": "電腦週邊", "26": "光電", "27": "通信網路", "28": "電子零組件",
    "29": "電子通路", "30": "資訊服務", "31": "其他電子", "32": "文化創意", "33": "農業科技", "34": "電子商務",
    "35": "綠能環保", "36": "數位雲端", "37": "運動休閒", "38": "居家生活",
}


def jget(url, params=None, tries=3, timeout=30):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            t = r.text.strip()
            if r.ok and t[:1] in "[{":
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(2 + i * 2)
    return None


def num(s):
    try:
        v = float(str(s).replace(",", "").strip())
        return v if v > 0 else None
    except ValueError:
        return None


def load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def read_groups() -> dict[str, str]:
    out = {}
    if GROUP_FILE.exists():
        for line in GROUP_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.split("#")[0].strip()
            if ":" in line:
                g, codes = line.split(":", 1)
                for c in codes.split():
                    out.setdefault(c.strip(), g.strip())
    return out


# ================================================================== 台股
def tw_universe(today: dt.date) -> dict:
    """可現股當沖的上市櫃股票（排除 ETF）＋名稱、族群、昨量、昨收。每天建一次。"""
    cache = SNAP / "tw_universe.json"
    old = load(cache, {})
    if old.get("date") == f"{today}":
        return old["stocks"]
    daytrade: set[str] = set()
    got_tw = got_otc = False
    for k in range(1, 12):                       # 往前找最近一個有資料的交易日
        d = today - dt.timedelta(days=k)
        if d.weekday() >= 5:
            continue
        if not got_tw:
            j = jget("https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U", {"date": f"{d:%Y%m%d}", "response": "json"})
            rows = (j or {}).get("tables", [{}, {}])[1].get("data") if j and len(j.get("tables", [])) > 1 else None
            if rows:
                daytrade |= {r[0].strip() for r in rows}
                got_tw = True
            time.sleep(2.5)
        if not got_otc:
            j = jget("https://www.tpex.org.tw/www/zh-tw/intraday/stat",
                     {"type": "Daily", "date": f"{d:%Y/%m/%d}", "response": "json"})
            rows = (j or {}).get("tables", [{}, {}])[1].get("data") if j and len(j.get("tables", [])) > 1 else None
            if rows:
                daytrade |= {r[0].strip() for r in rows}
                got_otc = True
        if got_tw and got_otc:
            break
    groups = read_groups()
    ind = {}
    for x in jget("https://openapi.twse.com.tw/v1/opendata/t187ap03_L") or []:
        ind[x.get("公司代號", "").strip()] = INDUSTRY.get(str(x.get("產業別", "")).zfill(2), "其他")
    for x in jget("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O") or []:
        ind[x.get("SecuritiesCompanyCode", "").strip()] = INDUSTRY.get(str(x.get("SecuritiesIndustryCode", "")).zfill(2), "其他")
    stocks = {}
    for x in jget("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL") or []:
        c = x.get("Code", "")
        if len(c) == 4 and c.isdigit() and c in daytrade:
            stocks[c] = {"n": x["Name"].strip(), "m": "tse", "yv": round((num(x.get("TradeVolume")) or 0) / 1000),
                         "yc": num(x.get("ClosingPrice"))}
    for x in jget("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes") or []:
        c = x.get("SecuritiesCompanyCode", "")
        if len(c) == 4 and c.isdigit() and c in daytrade and c not in stocks:
            stocks[c] = {"n": x["CompanyName"].strip(), "m": "otc", "yv": round((num(x.get("TradingShares")) or 0) / 1000),
                         "yc": num(x.get("Close"))}
    for c, u in stocks.items():
        u["g"] = groups.get(c) or ind.get(c) or "其他"
    if stocks:
        save(cache, {"date": f"{today}", "stocks": stocks})
    return stocks


def fetch_tw(uni: dict) -> tuple[dict[str, R.Quote], str]:
    """證交所 MIS 即時報價，每次 100 檔。回傳 {代號: Quote}、報價日期。"""
    codes = list(uni)
    cur, mdate = {}, ""
    for i in range(0, len(codes), 100):
        ex = "|".join(f"{uni[c]['m']}_{c}.tw" for c in codes[i:i + 100])
        j = None
        for k in range(3):
            try:
                r = requests.get(MIS, params={"ex_ch": ex, "json": 1, "delay": 0},
                                 headers={**UA, "Referer": "https://mis.twse.com.tw/stock/index.jsp"}, timeout=30)
                j = r.json()
                if j.get("msgArray") is not None:
                    break
            except (requests.RequestException, ValueError):
                pass
            time.sleep(3)
        for m in (j or {}).get("msgArray", []):
            c = m.get("c")
            p = num(m.get("z"))
            if p is None:
                b, a = num((m.get("b") or "").split("_")[0]), num((m.get("a") or "").split("_")[0])
                p = (a + b) / 2 if a and b else (b or a)
            y = num(m.get("y"))
            if not c or not p or not y:
                continue
            cur[c] = R.Quote(p=p, y=y, v=num(m.get("v")) or 0, h=num(m.get("h")) or p, l=num(m.get("l")) or p)
            mdate = mdate or m.get("d", "")
        time.sleep(1.8)                                  # 證交所約每 5 秒 3 次的限制
    return cur, mdate


def run_tw():
    now = now_tpe()
    today = now.date()
    hhmm = now.strftime("%H:%M")
    st = load(SNAP / "tw_state.json", {})
    if st.get("date") != f"{today}":
        st = {"date": f"{today}", "snap": {}, "tmin": 0, "nscan": 0, "positions": [], "watch": {},
              "events": [], "scans": []}
    page = {"updated": now.strftime("%m/%d %H:%M"), "status": ""}
    if now.weekday() >= 5:
        page["status"] = "今天休市（週末）"
        return finish("tw", st, page)
    if not FORCE and not ("08:59" <= hhmm <= "13:40"):
        page["status"] = "非交易時間（顯示今天最後一次掃描）"
        return finish("tw", st, page)
    uni = tw_universe(today)
    print(f"台股：可當沖股票 {len(uni)} 檔")
    cur, mdate = fetch_tw(uni)
    print(f"抓到即時報價 {len(cur)} 檔（報價日期 {mdate}）")
    if mdate != f"{today:%Y%m%d}" or not cur:
        page["status"] = "今天休市或尚未開盤（證交所報價不是今天的）"
        return finish("tw", st, page)

    tmin = max((now.hour * 60 + now.minute) - 9 * 60, 0)
    frac = min(max(tmin / 270, 0.03), 1)
    first = not st["snap"]
    movers = R.scan_movers(st["snap"], cur, uni, R.TH_VOL_TW, frac)
    if first:   # 今天第一次掃描：和昨收比，列出開盤大漲大跌（只通知，不做紙上交易）
        movers = [{"c": c, "n": uni[c]["n"], "g": uni[c]["g"], "ch15": round(R.pct(q.p, q.y), 2),
                   "chd": round(R.pct(q.p, q.y), 2), "p": q.p, "v": q.v, "pace": R.pace(q.v, uni[c].get("yv"), frac),
                   "gap": True}
                  for c, q in cur.items() if abs(R.pct(q.p, q.y)) >= R.TH_MOVE and q.v >= R.TH_VOL_TW]
    flows = R.money_flow(st["snap"], cur, uni, frac, 1000)

    # 紙上交易：tw_paper 用 nbar（上次快照時已走完的 15 分鐘根數）估平均量
    st["nbar"] = max(st.get("tmin", 0) // 15, 1)
    events = [] if first else R.tw_paper(st, cur, uni, movers, hhmm)
    st["events"] += events
    st["snap"] = {c: {"p": q.p, "v": q.v, "h": q.h, "l": q.l} for c, q in cur.items()}
    st["tmin"], st["nscan"] = tmin, st["nscan"] + 1
    scan = build_scan(hhmm, movers, flows, first, cur)
    st["scans"].append(scan)
    for e in events:
        print(f"  [{e['ver']} 版] {e['kind']} {e['n']} {e['price']} {e.get('pnl', '')} {e['why']}")
    print(f"急漲急跌 {len(movers)} 檔、紙上交易事件 {len(events)} 筆")

    final = hhmm >= "13:30"
    page.update(status="盤中掃描中" if not final else "今日已收盤", final=final)
    if final or any(e["kind"] == "出場" for e in events):
        save_score(today, st["positions"])
    return finish("tw", st, page)


def build_scan(hhmm, movers, flows, first, cur) -> dict:
    groups: dict[str, list] = {}
    for m in sorted(movers, key=lambda m: m["ch15"]):
        groups.setdefault(m["g"], []).append(m)
    g_list = []
    for g, ms in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        f = flows.get(g, {})
        g_list.append({"g": g, "movers": ms, "n_up": sum(m["ch15"] > 0 for m in ms), "n_dn": sum(m["ch15"] < 0 for m in ms),
                       "flow": round(f.get("flow", 0) / 1e8, 2), "turn": round(f.get("turn", 0) / 1e8, 1),
                       "pace": f.get("pace"), "text": f.get("text", ""), "lead": f.get("lead")})
    ranked = sorted(((g, f) for g, f in flows.items() if f["flow"]), key=lambda kv: kv[1]["flow"])
    fl = lambda g, f: {"g": g, "flow": round(f["flow"] / 1e8, 2), "avg15": f["avg15"], "text": f["text"]}
    return {"t": hhmm, "first": first, "groups": g_list,
            "top_in": [fl(g, f) for g, f in ranked[::-1][:5] if f["flow"] > 0],
            "top_out": [fl(g, f) for g, f in ranked[:5] if f["flow"] < 0],
            "n_up": sum(q.p > q.y for q in cur.values()), "n_dn": sum(q.p < q.y for q in cur.values())}


def save_score(today, positions):
    """把今天的紙上交易寫進 盤中/交易紀錄.csv、盤中/成績.csv（同一天重算會覆蓋）。"""
    STATE.mkdir(exist_ok=True)
    if not any(not p["open"] for p in positions):     # 今天沒有任何已結束的交易，不寫空白成績
        return
    tf = STATE / "交易紀錄.csv"
    rows = [r for r in read_csv(tf) if r["日期"] != f"{today}"]
    for p in positions:
        if not p["open"]:
            rows.append({"日期": f"{today}", "版本": p["ver"], "代號": p["c"], "名稱": p["n"], "族群": p["g"],
                         "進場時間": p["entry_t"], "進場價": p["entry"], "出場時間": p["exit_t"], "出場價": p["exit"],
                         "損益%": p["pnl"], "出場原因": p["why"], "進場理由": p["why_in"]})
    write_csv(tf, rows)
    sf = STATE / "成績.csv"
    rows = [r for r in read_csv(sf) if r["日期"] != f"{today}"]
    for ver, s in R.scorecard(positions).items():
        rows.append({"日期": f"{today}", "版本": ver, "筆數": s["n"], "勝率%": s["win"] if s["win"] is not None else "",
                     "平均損益%": s["avg"], "損益元": s["money"]})
    write_csv(sf, rows)


def read_csv(f: Path) -> list[dict]:
    if not f.exists():
        return []
    with f.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(f: Path, rows: list[dict]):
    if not rows:
        return
    keys = list(rows[0].keys())
    with f.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def history() -> dict:
    """歷史成績（全部天數合計）＋最近 10 天每日成績。"""
    rows = read_csv(STATE / "交易紀錄.csv")
    out = {}
    for ver in ("A", "B", "C"):
        t = [float(r["損益%"]) for r in rows if r["版本"] == ver]
        out[ver] = {"n": len(t), "win": round(sum(x > 0 for x in t) / len(t) * 100, 1) if t else None,
                    "avg": round(sum(t) / len(t), 2) if t else 0.0, "money": round(sum(t) / 100 * R.LOT)}
    days = read_csv(STATE / "成績.csv")
    return {"total": out, "days": days[-30:], "ndays": len({r["日期"] for r in rows})}


# ================================================================== 美股
US_THEME = {
    **dict.fromkeys("NVDA AMD AVGO MRVL ARM QCOM INTC".split(), "AI晶片/半導體"),
    **dict.fromkeys("TSM ASML AMAT LRCX KLAC TER ONTO".split(), "晶圓代工/設備"),
    **dict.fromkeys("MU WDC STX SNDK".split(), "記憶體/儲存"),
    **dict.fromkeys("ANET CIEN COHR LITE AAOI FN CRDO ALAB".split(), "光通訊/矽光子"),
    **dict.fromkeys("SMCI DELL HPE".split(), "AI伺服器"),
    **dict.fromkeys("VRT ETN GEV".split(), "電力設備/散熱"),
    **dict.fromkeys("CEG VST OKLO SMR NNE CCJ LEU TLN".split(), "核能/電力"),
    **dict.fromkeys("IONQ RGTI QBTS QUBT".split(), "量子運算"),
    **dict.fromkeys("TSLA RIVN LCID".split(), "電動車"),
    **dict.fromkeys("PLTR SNOW CRWD NET DDOG MDB".split(), "軟體/雲端資安"),
    **dict.fromkeys("COIN MSTR MARA RIOT CLSK HOOD".split(), "加密貨幣概念"),
    **dict.fromkeys("RKLB ASTS LUNR".split(), "太空/衛星"),
    **dict.fromkeys("ZIM MATX".split(), "貨櫃航運"),
}
US_INDUSTRY = {
    "Semiconductors": "半導體", "Computer Software: Prepackaged Software": "軟體",
    "EDP Services": "資訊服務", "Biotechnology: Pharmaceutical Preparations": "生技製藥",
    "Biotechnology: Biological Products (No Diagnostic Substances)": "生物製劑",
    "Major Banks": "大型銀行", "Oil & Gas Production": "油氣開採", "Electric Utilities: Central": "電力公用事業",
    "Computer Communications Equipment": "通訊設備", "Industrial Machinery/Components": "工業機械",
    "Medical/Dental Instruments": "醫療器材", "Real Estate Investment Trusts": "REITs",
    "Investment Bankers/Brokers/Service": "券商投行", "Auto Manufacturing": "汽車",
    "Electronic Components": "電子零組件", "Aerospace": "航太", "Military/Government/Technical": "國防軍工",
    "Computer Manufacturing": "電腦硬體", "Telecommunications Equipment": "電信設備",
    "Metal Mining": "金屬礦業", "Precious Metals": "貴金屬", "Integrated oil Companies": "綜合石油",
    "Catalog/Specialty Distribution": "電商零售", "Business Services": "商業服務",
}


def run_us():
    from zoneinfo import ZoneInfo
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    today = now.date()
    hhmm = now.strftime("%H:%M")
    st = load(SNAP / "us_state.json", {})
    if st.get("date") != f"{today}":
        st = {"date": f"{today}", "snap": {}, "scans": []}
    page = {"updated": now_tpe().strftime("%m/%d %H:%M"), "ny": now.strftime("%m/%d %H:%M"), "status": ""}
    j = jget("https://api.nasdaq.com/api/screener/stocks", {"tableonly": "true", "limit": 10000, "download": "true"},
             timeout=60)
    rows = ((j or {}).get("data") or {}).get("rows") or []
    print(f"美股：Nasdaq 全市場 {len(rows)} 檔")
    cur, uni = {}, {}
    for r in rows:
        s = (r.get("symbol") or "").strip()
        p = num((r.get("lastsale") or "").replace("$", ""))
        chg = r.get("netchange")
        try:
            y = p - float(chg) if p is not None and chg not in (None, "", "UNCH") else p
        except ValueError:
            y = p
        if not s or not p or p < R.US_MIN_PRICE or "^" in s or "/" in s:
            continue
        v = num(r.get("volume")) or 0
        cur[s] = R.Quote(p=p, y=y or p, v=v, h=p, l=p)
        ind = r.get("industry") or ""
        uni[s] = {"n": f"{s} {(r.get('name') or '')[:28]}".strip(),
                  "g": US_THEME.get(s) or US_INDUSTRY.get(ind) or (ind or r.get("sector") or "其他")}
    if now.weekday() >= 5 or not cur:
        page["status"] = "美股休市"
        return finish("us", st, page)
    if not FORCE and not ("09:29" <= hhmm <= "16:10"):
        page["status"] = "美股非交易時間（顯示最近一次掃描）"
        return finish("us", st, page)
    first = not st["snap"]
    movers = R.scan_movers(st["snap"], cur, uni, R.TH_VOL_US, None, R.US_MIN_PRICE)
    flows = R.money_flow(st["snap"], cur, uni, None, 1)
    st["snap"] = {s: {"p": q.p, "v": q.v, "h": q.h, "l": q.l} for s, q in cur.items()}
    st["scans"].append(build_scan(hhmm, movers, flows, first, cur))
    print(f"急漲急跌 {len(movers)} 檔")
    page["status"] = "盤中掃描中（美東時間）" if hhmm < "16:00" else "美股已收盤"
    return finish("us", st, page)


# ================================================================== 輸出
def finish(mkt: str, st: dict, page: dict):
    save(SNAP / f"{mkt}_state.json", st)
    data = load(SITE_JSON, {}) or load(OUT / "radar.json", {})
    sc = st.get("scans", [])
    page.update(latest=sc[-1] if sc else None,
                scans=[{"t": s["t"], "n": sum(len(g["movers"]) for g in s["groups"]),
                        "groups": [[g["g"], len(g["movers"]), g["n_up"], g["n_dn"]] for g in s["groups"][:6]]}
                       for s in sc][-30:])
    if mkt == "tw":
        page.update(positions=st.get("positions", []), events=st.get("events", []),
                    score=R.scorecard(st.get("positions", [])), history=history(),
                    rules={"tp": R.TP, "sl": R.SL, "lot": R.LOT, "last": R.LAST_ENTRY, "close": R.CLOSE_ALL})
    data[mkt] = page
    OUT.mkdir(exist_ok=True)
    save(OUT / "radar.json", data)
    (OUT / "盤中雷達.html").write_text(radar_page.build_html(), encoding="utf-8")
    print(f"完成：{page.get('status', '')}")
    return 0


if __name__ == "__main__":
    mkt = (sys.argv[1] if len(sys.argv) > 1 else "tw").lower()
    raise SystemExit(run_tw() if mkt == "tw" else run_us())
