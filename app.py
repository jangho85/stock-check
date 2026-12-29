"""종목 진단기: 파이썬 표준 라이브러리만 사용. AI 호출 없음, 유료 API 없음."""
import ast, datetime as dt, hashlib, html, json, math, os, re, statistics, sys, time, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, "cache")
WATCH = os.path.join(BASE, "watchlist.txt")
CODE_RE = re.compile(r"^(\d[0-9A-Z]{5}|[A-Z]{1,5}([.-][A-Z])?)$")
HORIZON = 60  # 과거 검증에서 보는 기간(거래일)


# ---------- 데이터 ----------
def fetch(url, key):
    """1시간 안에 받은 것은 다시 받지 않는다. 실패하면 예전 캐시를 쓰고 경고를 함께 돌려준다."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, key)
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 3600:
        with open(path, encoding="utf-8") as f:
            return f.read(), None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            text = r.read().decode("utf-8", "replace")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return text, None
    except OSError as e:
        if os.path.exists(path):
            when = dt.date.fromtimestamp(os.path.getmtime(path))
            with open(path, encoding="utf-8") as f:
                return f.read(), "새 데이터를 받지 못해 %s 저장본 사용 (%s)" % (when, e)
        raise


def num(s):
    """'12.3배', '1,234', '-' 같은 값을 float 또는 None 으로."""
    m = re.search(r"-?\d+(\.\d+)?", str(s).replace(",", ""))
    return float(m.group()) if m else None


def parse_naver_price(text):
    rows = ast.literal_eval(text.strip().replace("null", "None"))[1:]
    rows = [r for r in rows if r[4]]  # 거래정지 등 종가 0 제외
    return {"date": [str(r[0]) for r in rows], "close": [float(r[4]) for r in rows],
            "volume": [float(r[5] or 0) for r in rows],
            "foreign": [float(r[6]) for r in rows if len(r) > 6 and r[6] is not None]}


def parse_yahoo_price(text):
    res = json.loads(text)["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    rows = [(t, c, v) for t, c, v in zip(res["timestamp"], adj, q["volume"]) if c]
    return {"date": [dt.date.fromtimestamp(t).strftime("%Y%m%d") for t, _, _ in rows],
            "close": [float(c) for _, c, _ in rows],
            "volume": [float(v or 0) for _, _, v in rows], "foreign": []}


def parse_fundamentals(integration, annual):
    """네이버 모바일 증권 JSON -> (종목명, 지표 dict). 없는 값은 빠진다."""
    out = {}
    info = json.loads(integration) if integration else {}
    for it in info.get("totalInfos", []):
        k = {"per": "PER", "pbr": "PBR", "dividendYieldRatio": "배당수익률"}.get(it.get("code"))
        if k and num(it.get("value")) is not None:
            out[k] = num(it["value"])
    fin = (json.loads(annual) if annual else {}).get("financeInfo") or {}
    years = sorted(t["key"] for t in fin.get("trTitleList", []) if t.get("isConsensus") != "Y")
    rows = fin.get("rowList", [])
    # 은행·보험은 당좌비율이 비어 있고 부채비율이 구조적으로 커서 비교에서 뺀다
    financial = any(r["title"] == "당좌비율" and all(num(c.get("value")) is None for c in r["columns"].values())
                    for r in rows)
    for row in rows:
        vals = [num(row["columns"].get(y, {}).get("value")) for y in years]
        vals = [v for v in vals if v is not None]
        if not vals:
            continue
        if row["title"] in ("ROE", "영업이익률") or (row["title"] == "부채비율" and not financial):
            out[row["title"]] = vals[-1]
        if row["title"] == "영업이익" and len(vals) > 1 and vals[-2]:
            out["영업이익 증가율"] = (vals[-1] - vals[-2]) / abs(vals[-2]) * 100
    return info.get("stockName"), out


def load(code):
    warns = []
    if code[0].isdigit():
        today = dt.date.today()
        start = today - dt.timedelta(days=365 * 6)
        price, w = fetch("https://api.finance.naver.com/siseJson.naver?symbol=%s&requestType=1"
                         "&startTime=%s&endTime=%s&timeframe=day"
                         % (code, start.strftime("%Y%m%d"), today.strftime("%Y%m%d")), code + ".price")
        warns.append(w)
        p = parse_naver_price(price)
        texts = []
        for suffix in ("integration", "finance/annual"):
            try:
                t, w = fetch("https://m.stock.naver.com/api/stock/%s/%s" % (code, suffix),
                             "%s.%s" % (code, suffix.replace("/", "_")))
                warns.append(w)
            except OSError as e:
                t = None
                warns.append("재무 데이터 수신 실패: %s" % e)
            texts.append(t)
        try:
            name, fund = parse_fundamentals(*texts)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            name, fund = None, {}
            warns.append("재무 데이터 형식이 바뀐 것 같습니다: %r" % e)
    else:
        price, w = fetch("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=5y&interval=1d" % code.replace(".", "-"),
                         code + ".price")
        warns.append(w)
        p, name, fund = parse_yahoo_price(price), code, {}
    if not p["close"]:
        raise ValueError("가격 데이터가 없습니다. 종목코드를 확인하세요.")
    return name or code, p, fund, [w for w in warns if w]


def search(q):
    """종목명 또는 코드 -> [(코드, 이름, 시장)]. 국내와 미국만."""
    text, _ = fetch("https://m.stock.naver.com/front-api/search/autoComplete?target=stock&query=" + quote(q),
                    "search_" + hashlib.md5(q.encode("utf-8")).hexdigest())
    items = json.loads(text)["result"]["items"]
    return [(i["code"], i["name"], i["typeName"]) for i in items
            if i.get("nationCode") in ("KOR", "USA") and CODE_RE.match(i["code"])]


def resolve(q):
    """입력 -> (코드, []) 또는 (None, 후보 목록)."""
    q = q.strip()[:40]
    code = q.upper()
    if CODE_RE.match(code) and code[0].isdigit():
        return code, []
    try:
        found = search(q)
    except (OSError, ValueError, KeyError, TypeError):
        if CODE_RE.match(code):  # 검색이 안 되면 티커로 간주
            return code, []
        raise
    norm = lambda s: s.replace(" ", "").upper()
    for col in (1, 0):  # 이름이 정확히 같은 것 우선, 그다음 코드
        for item in found:
            if norm(item[col]) == norm(q):
                return item[0], []
    if len(found) == 1:
        return found[0][0], []
    if not found and CODE_RE.match(code):
        return code, []
    return None, found


# ---------- 지표와 점수 ----------
def sma(x, n):
    return sum(x[-n:]) / n


def rsi(c, n=14):
    """Wilder RSI."""
    d = [b - a for a, b in zip(c, c[1:])]
    up = sum(max(v, 0) for v in d[:n]) / n
    dn = sum(max(-v, 0) for v in d[:n]) / n
    for v in d[n:]:
        up = (up * (n - 1) + max(v, 0)) / n
        dn = (dn * (n - 1) + max(-v, 0)) / n
    if up == dn == 0:
        return 50.0
    return 100.0 if dn == 0 else 100 - 100 / (1 + up / dn)


def scale(v, bad, good):
    """bad 이하 0점, good 이상 100점, 사이는 직선. bad > good 이면 낮을수록 좋음."""
    return max(0.0, min(100.0, (v - bad) / (good - bad) * 100))


def max_drawdown(c):
    peak, worst = c[0], 0.0
    for v in c:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst * 100


def volatility(c):
    r = [b / a - 1 for a, b in zip(c, c[1:])]
    return statistics.pstdev(r) * math.sqrt(252) * 100


def tech_scores(c):
    """최근 253일 종가만 사용. 반환: {영역: (점수, [근거])}. 253일 미만이면 None."""
    if len(c) < 253:
        return None
    c = c[-253:]
    last, m20, m60, m200 = c[-1], sma(c, 20), sma(c, 60), sma(c, 200)
    trend = sum([last > m20, m20 > m60, m60 > m200, last > m200]) * 25
    r3 = (last / c[-64] - 1) * 100
    r12 = (c[-22] / c[0] - 1) * 100  # 최근 1개월을 뺀 12개월 모멘텀
    mom = (scale(r3, -20, 30) + scale(r12, -30, 50)) / 2
    vol, mdd = volatility(c), max_drawdown(c)
    risk = (scale(vol, 70, 20) + scale(mdd, -60, -10)) / 2
    return {
        "추세": (trend, ["현재가가 200일선 %s (%+.1f%%)" % ("위" if last > m200 else "아래", (last / m200 - 1) * 100),
                       "20일선이 60일선 %s" % ("위" if m20 > m60 else "아래")]),
        "모멘텀": (mom, ["3개월 수익률 %+.1f%%" % r3, "12개월(최근 1개월 제외) %+.1f%%" % r12]),
        "위험": (risk, ["연 변동성 %.0f%%" % vol, "1년 최대낙폭 %.0f%%" % mdd]),
    }


def fund_scores(f):
    groups = {"가치": [("PER", 40, 5), ("PBR", 4, 0.5), ("배당수익률", 0, 5)],
              "수익성": [("ROE", 0, 20), ("영업이익률", 0, 20)],
              "성장·안정": [("영업이익 증가율", -30, 30), ("부채비율", 250, 50)]}
    out = {}
    for g, items in groups.items():
        scores, why = [], []
        for k, bad, good in items:
            v = f.get(k)
            if v is None:
                continue
            # 적자면 PER 이 음수/무의미 -> 0점
            scores.append(0.0 if k in ("PER", "PBR") and v <= 0 else scale(v, bad, good))
            why.append("%s %.1f" % (k, v))
        if scores:
            out[g] = (sum(scores) / len(scores), why)
    return out


def avg(parts):
    return sum(s for s, _ in parts.values()) / len(parts)


def backtest(c):
    """과거 각 시점의 기술점수와 그 뒤 HORIZON 일 수익률. 미래 데이터는 점수에 쓰지 않는다."""
    buckets = {"전체": [], "70점 이상": [], "40점 미만": []}
    for i in range(253, len(c) - HORIZON + 1, 5):
        s = avg(tech_scores(c[i - 253:i]))
        r = (c[i - 1 + HORIZON] / c[i - 1] - 1) * 100
        buckets["전체"].append(r)
        if s >= 70:
            buckets["70점 이상"].append(r)
        elif s < 40:
            buckets["40점 미만"].append(r)
    return {k: (len(v), sum(v) / len(v), sum(x > 0 for x in v) / len(v) * 100) for k, v in buckets.items() if v}


def diagnose(code):
    name, p, fund, warns = load(code)
    c = p["close"]
    tech = tech_scores(c)
    if tech is None:
        warns.append("상장 1년 미만이라 기술 점수는 계산하지 않습니다.")
    parts = dict(tech or {})
    parts.update(fund_scores(fund))
    total = avg(parts) if parts else None
    flags = []
    if len(c) > 15:
        r = rsi(c[-200:])
        if r >= 70:
            flags.append("RSI %.0f: 단기 과열" % r)
        elif r <= 30:
            flags.append("RSI %.0f: 단기 과매도" % r)
    v = p["volume"]
    if len(v) > 20 and sum(v[-21:-1]) and v[-1] > 3 * sum(v[-21:-1]) / 20:
        flags.append("거래량이 20일 평균의 %.1f배" % (v[-1] / (sum(v[-21:-1]) / 20)))
    fr = p["foreign"]
    if len(fr) > 20 and abs(fr[-1] - fr[-21]) >= 1:
        flags.append("외국인 보유율 20일 변화 %+.1f%%p" % (fr[-1] - fr[-21]))
    if fund.get("PER") is None and code[0].isdigit():
        flags.append("PER 없음: 적자이거나 데이터 누락")
    if fund.get("부채비율", 0) > 200:
        flags.append("부채비율 200% 초과")
    return {"code": code, "name": name, "date": p["date"][-1], "close": c[-1], "series": c[-250:],
            "days": p["date"][-20:], "history": (c[-300:], v[-300:], fr[-300:] if len(fr) == len(c) else []),
            "parts": parts, "total": total, "flags": flags, "warns": warns, "backtest": backtest(c),
            "coverage": len(parts)}


def verdict(t):
    if t is None:
        return "판단 불가"
    return "양호" if t >= 70 else "보통" if t >= 40 else "주의"


# ---------- 화면 ----------
CSS = """body{font-family:'Malgun Gothic',sans-serif;max-width:760px;margin:20px auto;padding:0 12px}
table{border-collapse:collapse;width:100%;margin:12px 0;word-break:keep-all;overflow-wrap:anywhere}td,th{border:1px solid #ccc;padding:6px;text-align:left}
.w{color:#a40000}svg{width:100%;height:auto;border:1px solid #ccc}input,button{font-size:16px;padding:10px}
li,a{line-height:1.8}@media(max-width:500px){body{margin:10px auto}td,th{padding:4px;font-size:14px}}"""


def chart(c):
    ma = [sum(c[max(0, i - 19):i + 1]) / min(i + 1, 20) for i in range(len(c))]
    lo, hi = min(c), max(c)

    def pts(s):
        return " ".join("%.1f,%.1f" % (i * 700 / max(1, len(s) - 1), 190 - (v - lo) / ((hi - lo) or 1) * 180)
                        for i, v in enumerate(s))
    return ('<svg viewBox="0 0 700 200" role="img" aria-label="최근 1년 종가, 최저 %s 최고 %s">'
            '<polyline fill="none" stroke="#06c" stroke-width="2" points="%s"/>'
            '<polyline fill="none" stroke="#e80" points="%s"/></svg>'
            '<div>파랑: 종가 / 주황: 20일 평균 / 범위 %s ~ %s</div>'
            % (format(lo, ",g"), format(hi, ",g"), pts(c), pts(ma), format(lo, ",.10g"), format(hi, ",.10g")))


NAV = ('<form action="/"><input name="q" aria-label="종목명 또는 코드" placeholder="삼성전자, 005930, 애플" required> '
       '<button>진단</button> <a href="/rank">관심종목 순위</a></form>')


def page(body, nav=NAV):
    title = '<a href="/">종목 진단기</a>' if nav else "종목 진단기"
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>종목 진단기</title><style>%s</style><h1>%s</h1>%s%s'
            '<p><small>공개 데이터를 규칙으로 계산한 참고 자료이며 투자 권유가 아닙니다.</small></p>' % (CSS, title, nav, body))


def render(d):
    import view  # view -> rules -> app 순환을 피한다
    e = html.escape
    total = "-" if d["total"] is None else "%.0f" % d["total"]
    out = ["<h2>%s (%s)</h2><p>%s 기준 종가 %s</p>" % (e(d["name"]), e(d["code"]), e(d["date"]), format(d["close"], ",.10g")),
           "<h2>종합 %s점 · %s</h2><p>6개 영역 중 %d개로 계산</p>" % (total, verdict(d["total"]), d["coverage"])]
    out += ['<p class="w">%s</p>' % e(w) for w in d["warns"]]
    out.insert(1, view.action(d))
    if d["flags"]:
        out.append("<ul>%s</ul>" % "".join('<li class="w">%s</li>' % e(f) for f in d["flags"]))
    out.append("<table><tr><th>영역</th><th>점수</th><th>근거</th></tr>%s</table>" % "".join(
        "<tr><td>%s</td><td>%.0f</td><td>%s</td></tr>" % (e(k), s, e(", ".join(why)))
        for k, (s, why) in d["parts"].items()))
    out.append(chart(d["series"]))
    if d["backtest"]:
        out.append("<h3>이 종목의 과거: 기술점수별 %d거래일 뒤 성과</h3><table><tr><th>당시 점수</th><th>표본</th>"
                   "<th>평균 수익률</th><th>상승 비율</th></tr>%s</table><p><small>표본 기간이 서로 겹치고 한 종목만 본 "
                   "결과라 예측력을 증명하지 않습니다. 개발 시 35종목 점검에서도 70점 이상 구간이 40점 미만보다 나았던 "
                   "종목은 34개 중 15개뿐이었습니다. 점수는 현재 상태 요약이지 상승 예측이 아닙니다. 재무 점수는 "
                   "과거 검증에 포함되지 않습니다.</small></p>"
                   % (HORIZON, "".join("<tr><td>%s</td><td>%d</td><td>%+.1f%%</td><td>%.0f%%</td></tr>" % ((k,) + v)
                                       for k, v in d["backtest"].items())))
    return "".join(out)


def watchlist():
    if not os.path.exists(WATCH):
        return []
    with open(WATCH, encoding="utf-8-sig") as f:
        codes = [l.split("#")[0].strip().upper() for l in f]
    return [c for c in codes if CODE_RE.match(c)]


def rank():
    rows, errors = [], []
    for code in watchlist():
        try:
            rows.append(diagnose(code))
        except Exception as ex:  # 한 종목 실패가 전체를 멈추지 않게
            errors.append("%s: %r" % (code, ex))
    rows.sort(key=lambda d: -1 if d["total"] is None else d["total"], reverse=True)
    trs = "".join('<tr><td><a href="/?code=%s">%s</a></td><td>%s</td><td>%d/6</td><td>%s</td></tr>'
                  % (d["code"], html.escape(d["name"]), "-" if d["total"] is None else "%.0f" % d["total"],
                     d["coverage"], html.escape(", ".join(d["flags"] + d["warns"]))) for d in rows)
    return ("<h2>관심종목 순위</h2><p>watchlist.txt 에 종목코드를 한 줄에 하나씩 적으세요.</p>"
            "<table><tr><th>종목</th><th>점수</th><th>영역</th><th>주의</th></tr>%s</table>%s"
            % (trs, "".join('<p class="w">%s</p>' % html.escape(x) for x in errors)))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        args = parse_qs(u.query)
        code = args.get("code", [""])[0].strip().upper()
        q = args.get("q", [""])[0].strip()
        try:
            if u.path == "/rank":
                body = rank()
            elif u.path != "/":
                return self.send_error(404)
            elif q:
                found_code, found = resolve(q)
                if found_code:
                    body = render(diagnose(found_code))
                elif found:
                    body = "<p>종목을 고르세요.</p><ul>%s</ul>" % "".join(
                        '<li><a href="/?code=%s">%s</a> (%s, %s)</li>'
                        % tuple(html.escape(x) for x in (c, n, c, m)) for c, n, m in found)
                else:
                    body = '<p class="w">찾는 종목이 없습니다.</p>'
            elif not code:
                body = "<p>국내·미국 종목의 이름이나 코드를 입력하세요.</p>"
            elif not CODE_RE.match(code):
                body = '<p class="w">코드 형식이 아닙니다.</p>'
            else:
                body = render(diagnose(code))
        except Exception as ex:
            body = '<p class="w">진단 실패: %s</p>' % html.escape(repr(ex))
        data = page(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = HTTPServer(("127.0.0.1", port), Handler)  # 이 PC 에서만 접속 가능
    url = "http://127.0.0.1:%d" % port
    print("실행 중:", url, "(창을 닫으면 종료)")
    webbrowser.open(url)
    server.serve_forever()
