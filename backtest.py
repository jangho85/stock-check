"""전 상장주식(상장폐지 포함)으로 규칙을 검증해 verdicts.json 을 만든다.  python backtest.py [캐시폴더]
환경변수 DATA_GO_KR_KEY, DART_API_KEY 가 필요하다.

통과 기준은 결과를 보기 전에 정했다:
  같은 날 전체 종목 평균을 뺀 20거래일 수익률이
  (1) 기대 방향으로 0.5%p 이상, (2) 앞쪽·뒤쪽 기간 모두 같은 방향, (3) 날짜 단위 t값 2 이상.
"""
import datetime as dt, json, math, statistics, sys
from concurrent.futures import ThreadPoolExecutor
import app, build, official, rules

HOLD = 20
EXPECT = {"support": 1, "pullback": 1, "oversold": 1, "breakout": 1, "foreign_turn": 1,
          "resist": -1, "overbought": -1, "downtrend": -1, "breakdown": -1, "foreign_exit": -1, "rights_issue": -1, "cb_issue": -1}


def history(code):
    try:
        return dict(app.load(code)[1], code=code)
    except Exception:
        return None


def observations(p, gone=False, events=None):
    """gone: 상장폐지 종목. 보유 중 거래가 끝나면 마지막 가격에 판 것으로 본다."""
    c, v, f, d = p["close"], p["volume"], p["foreign"], p["date"]
    if len(f) != len(c):
        f = []
    for t in range(WARMUP, len(c) - (1 if gone else HOLD)):
        if d[t] in DATES:
            fwd = min(1.0, c[min(t + HOLD, len(c) - 1)] / c[t] - 1) * 100  # 급등 극단값만 제한
            s = max(0, t - 299)
            sig = rules.signals(c[s:t + 1], v[s:t + 1], f[s:t + 1])
            if events:
                sig |= official.recent(events, d[t - HOLD:t + 1])
            yield d[t], fwd, sig


def evaluate(by_date):
    """by_date: {날짜: [(수익률, 신호들)]} -> 규칙별 결과."""
    dates = sorted(by_date)
    out = {}
    for name, sign in EXPECT.items():
        daily, n = [], 0
        for d in dates:
            obs = by_date[d]
            base = sum(r for r, _ in obs) / len(obs)
            hit = [r - base for r, s in obs if name in s]
            if len(hit) >= 5:
                daily.append(sum(hit) / len(hit))
                n += len(hit)
        if len(daily) < 10:
            continue
        mean = statistics.mean(daily)
        t = mean / (statistics.stdev(daily) / math.sqrt(len(daily)))
        a, b = statistics.mean(daily[:len(daily) // 2]), statistics.mean(daily[len(daily) // 2:])
        out[name] = {"excess": round(mean, 2), "t": round(t, 1), "first": round(a, 2), "second": round(b, 2),
                     "n": n, "dates": len(daily),
                     "pass": bool(mean * sign >= 0.5 and a * sign > 0 and b * sign > 0 and t * sign >= 2)}
    return out


WARMUP = 250
DATES = set()

if __name__ == "__main__":
    if len(sys.argv) > 1:
        app.CACHE = sys.argv[1]
    codes = []
    for market in ("KOSPI", "KOSDAQ"):
        page, total = 1, 1
        while (page - 1) * 100 < total:
            d = json.loads(app.fetch(build.LIST_URL % (market, page), "list_%s_%d" % (market, page))[0])
            total, page = d["totalCount"], page + 1
            codes += [s["itemCode"] for s in d["stocks"] if s["stockEndType"] == "stock"]
    # 반년마다의 상장 목록에서 지금 없는 종목을 더한다 (상장폐지 편향 제거)
    days = ["%d%s" % (y, md) for y in range(2022, 2027) for md in ("0103", "0701")]
    gone = set().union(*map(official.listed_codes, days)) - set(codes)
    current = len(codes)
    codes += sorted(c for c in gone if app.CODE_RE.match(c))
    with ThreadPoolExecutor(8) as pool:
        hist = [p for p in pool.map(history, codes) if p and len(p["close"]) > WARMUP + 1]
    print("현재", current, "사라진", len(codes) - current, "사용", len(hist), flush=True)
    calendar = sorted({d for p in hist for d in p["date"]})
    DATES = set(calendar[WARMUP:-HOLD:HOLD])  # 보유기간이 겹치지 않는 날짜만
    events = official.events("20211001", dt.date.today().strftime("%Y%m%d"))
    print("공시 있는 회사", len(events), flush=True)
    by_date = {}
    for p in hist:
        for d, fwd, sig in observations(p, p["code"] in gone, events.get(p["code"])):
            by_date.setdefault(d, []).append((fwd, sig))
    res = evaluate(by_date)
    meta = {"stocks": len(hist), "delisted": sum(p["code"] in gone for p in hist), "from": min(by_date), "to": max(by_date), "hold": HOLD, "rules": res}
    with open("verdicts.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    print(len(codes), len(hist), meta["delisted"], meta["from"], meta["to"])
    for k, r in res.items():
        print("%-13s %+5.2f%%p t=%+5.1f 앞 %+5.2f 뒤 %+5.2f n=%6d %s" % (k, r["excess"], r["t"], r["first"], r["second"], r["n"], "통과" if r["pass"] else "-"))
