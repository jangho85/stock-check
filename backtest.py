"""전 상장주식으로 규칙을 검증해 verdicts.json 을 만든다.  python backtest.py [캐시폴더]

통과 기준은 결과를 보기 전에 정했다:
  같은 날 전체 종목 평균을 뺀 20거래일 수익률이
  (1) 기대 방향으로 0.5%p 이상, (2) 앞쪽·뒤쪽 기간 모두 같은 방향, (3) 날짜 단위 t값 2 이상.
"""
import json, math, statistics, sys
from concurrent.futures import ThreadPoolExecutor
import app, build, rules

HOLD = 20
EXPECT = {"support": 1, "pullback": 1, "oversold": 1, "breakout": 1, "foreign_turn": 1,
          "resist": -1, "overbought": -1, "downtrend": -1, "breakdown": -1, "foreign_exit": -1}


def history(code):
    try:
        return app.load(code)[1]
    except Exception:
        return None


def observations(p):
    c, v, f, d = p["close"], p["volume"], p["foreign"], p["date"]
    if len(f) != len(c):
        f = []
    for t in range(WARMUP, len(c) - HOLD):
        if d[t] in DATES:
            fwd = max(-0.6, min(1.0, c[t + HOLD] / c[t] - 1)) * 100  # 극단값 제한
            s = max(0, t - 299)
            yield d[t], fwd, rules.signals(c[s:t + 1], v[s:t + 1], f[s:t + 1])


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
    with ThreadPoolExecutor(8) as pool:
        hist = [p for p in pool.map(history, codes) if p and len(p["close"]) > WARMUP + HOLD]
    calendar = sorted({d for p in hist for d in p["date"]})
    DATES = set(calendar[WARMUP:-HOLD:HOLD])  # 보유기간이 겹치지 않는 날짜만
    by_date = {}
    for p in hist:
        for d, fwd, sig in observations(p):
            by_date.setdefault(d, []).append((fwd, sig))
    res = evaluate(by_date)
    meta = {"stocks": len(hist), "from": min(by_date), "to": max(by_date), "hold": HOLD, "rules": res}
    with open("verdicts.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    print(len(codes), len(hist), meta["from"], meta["to"])
    for k, r in res.items():
        print("%-13s %+5.2f%%p t=%+5.1f 앞 %+5.2f 뒤 %+5.2f n=%6d %s" % (k, r["excess"], r["t"], r["first"], r["second"], r["n"], "통과" if r["pass"] else "-"))
