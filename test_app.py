"""python test_app.py  (인터넷 없이 실행. 가짜 데이터로 계산과 화면을 점검)"""
import json, math, os, tempfile, threading, urllib.request
import app

assert app.num("12.3배") == 12.3 and app.num("-1,234") == -1234 and app.num("-") is None
assert app.rsi(list(range(1, 40))) == 100 and app.rsi([5] * 40) == 50
assert app.scale(5, 40, 5) == 100 and app.scale(50, 40, 5) == 0
assert app.max_drawdown([100, 50, 80]) == -50

up = [100 * 1.002 ** i for i in range(400)]
down = up[::-1]
assert app.avg(app.tech_scores(up)) > 70 > 40 > app.avg(app.tech_scores(down))
assert app.tech_scores(up[:100]) is None
# 미래 데이터 누출 없음: 뒤를 바꿔도 과거 시점 점수는 같다
assert app.tech_scores(up[:300]) == app.tech_scores((up[:300] + down)[:300])
assert app.backtest(up)["전체"][2] == 100

price = """[['날짜', '시가', '고가', '저가', '종가', '거래량', '외국인소진율'],
""" + ",\n".join('["d%d", 1, 1, 1, %d, 100, 50.0]' % (i, 1000 + i + int(30 * math.sin(i / 9))) for i in range(600)) + "]"
integ = json.dumps({"stockName": "<테스트>", "totalInfos": [{"code": "per", "value": "8.0배"}, {"code": "pbr", "value": "1.0배"}]})
annual = json.dumps({"financeInfo": {
    "trTitleList": [{"key": "202412"}, {"key": "202512"}, {"key": "202612", "isConsensus": "Y"}],
    "rowList": [{"title": "영업이익", "columns": {"202412": {"value": "100"}, "202512": {"value": "150"}, "202612": {"value": "1"}}},
                {"title": "ROE", "columns": {"202512": {"value": "15.0"}}}]}})
name, f = app.parse_fundamentals(integ, annual)
assert f == {"PER": 8.0, "PBR": 1.0, "영업이익 증가율": 50.0, "ROE": 15.0}

bank = json.dumps({"financeInfo": {"trTitleList": [{"key": "202512"}], "rowList": [
    {"title": "당좌비율", "columns": {"202512": {"value": "-"}}}, {"title": "부채비율", "columns": {"202512": {"value": "1,200"}}}]}})
assert "부채비율" not in app.parse_fundamentals(integ, bank)[1]

app.fetch = lambda url, key: (price if "siseJson" in url else integ if "integration" in url else annual, None)
d = app.diagnose("005930")
assert d["coverage"] == 6 and 0 <= d["total"] <= 100

with tempfile.TemporaryDirectory() as tmp:
    app.WATCH = os.path.join(tmp, "w.txt")
    with open(app.WATCH, "w", encoding="utf-8") as fh:
        fh.write("005930 # 삼성전자\n../etc\n")
    assert app.watchlist() == ["005930"]
    server = app.HTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % server.server_port
    get = lambda p: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(base + p).read().decode()
    body = get("/?code=005930")
    assert "종합" in body and "&lt;테스트&gt;" in body and "<테스트>" not in body
    assert "관심종목" in get("/rank")
    found = json.dumps({"result": {"items": [
        {"code": "005930", "name": "삼성전자", "typeName": "코스피", "nationCode": "KOR"},
        {"code": "0162Z0", "name": "<삼성 혼합>", "typeName": "코스피", "nationCode": "KOR"},
        {"code": "2788", "name": "도쿄", "typeName": "도쿄", "nationCode": "JPN"}]}})
    old = app.fetch
    app.fetch = lambda url, key: (found, None) if "autoComplete" in url else old(url, key)
    assert app.resolve("삼성전자") == ("005930", []) and app.resolve("0162z0") == ("0162Z0", [])
    code, items = app.resolve("삼성")
    assert code is None and [i[0] for i in items] == ["005930", "0162Z0"]
    body = get("/?q=%EC%82%BC%EC%84%B1")
    assert "고르세요" in body and "&lt;삼성 혼합&gt;" in body
    assert "종합" in get("/?q=005930")
    assert "형식이 아닙니다" in get("/?code=%3Cx%3E")
    server.shutdown()
import build
app.fetch = lambda url, key: (
    (json.dumps({"totalCount": 1, "stocks": [{"itemCode": "005930"}]}), None) if "marketValue" in url else old(url, key))
with tempfile.TemporaryDirectory() as tmp:
    app.WATCH = os.path.join(tmp, "none.txt")
    build.build(tmp)
    idx = open(os.path.join(tmp, "index.html"), encoding="utf-8").read()
    assert '"005930"' in idx and "<테스트>" not in idx
    assert "종합" in open(os.path.join(tmp, "005930.html"), encoding="utf-8").read()
    app.fetch = lambda url, key: old(url, key) if "siseJson" not in url and "marketValue" not in url else (
        (json.dumps({"totalCount": 1, "stocks": [{"itemCode": "005930"}]}), None) if "marketValue" in url else ("[[]]", None))
    try:
        build.build(tmp)
        raise AssertionError("실패가 많으면 중단해야 함")
    except SystemExit:
        pass
import backtest, rules, view
# 지지선: 100 부근에서 세 번 꺾인 파형
wave = [100 + abs((i % 40) - 20) for i in range(260)]
assert any(n >= 3 and abs(p - 100) < 1 for p, n in rules.levels(wave, -1))
# 외국인 보유율 하락 전환만 켜진다
flat = [100.0] * 300
assert "foreign_exit" in rules.signals(flat, flat, [50.0] * 290 + [50 - i * 0.2 for i in range(10)])
assert "foreign_exit" not in rules.signals(flat, flat, [50.0] * 300)
# 검증기: 차이가 있는 신호는 통과, 없는 신호는 탈락
fake = {d: [(-3 + d % 3 * 0.1, {"foreign_exit"})] * 5 + [(1, {"support"})] * 5 + [(1, set())] * 20 for d in range(20)}
for d in fake:
    fake[d][5:10] = [((5 * fake[d][0][0] + 20) / 25 + (0.2 if d % 2 else -0.2), {"support"})] * 5
res = backtest.evaluate(fake)
assert res["foreign_exit"]["pass"] and not res["support"]["pass"]
page = view.action({"history": (wave + wave[:40], [1] * 300, []), "close": 110.0, "code": "005930"})
assert 'data-code="005930"' in page and "가격 위치" in page and "사세요" not in page

import official
ev = official.parse_events([
    {"stock_code": "005930", "report_nm": "주요사항보고서(유상증자결정)", "rcept_dt": "20260105"},
    {"stock_code": "005930", "report_nm": "[기재정정]주요사항보고서(유상증자결정)", "rcept_dt": "20260106"},
    {"stock_code": "", "report_nm": "주요사항보고서(전환사채권발행결정)", "rcept_dt": "20260105"}])
assert ev == {"005930": {"rights_issue": ["20260105"]}}
# 당일 접수는 아직 모르는 것으로 본다
assert official.recent(ev["005930"], ["20260102", "20260105"]) == set()
assert official.recent(ev["005930"], ["20260102", "20260105", "20260106"]) == {"rights_issue"}

item = {"history": ([100.0] * 260, [1] * 260, []), "close": 100.0, "code": "005930", "days": ["20260102", "20260105"]}
view.EVENTS = None
assert "확인하지 못했습니다" in view.action(item)
view.EVENTS = {"005930": {"rights_issue": ["20260105"]}}
view.verdicts = lambda: {"rights_issue": {"pass": True, "excess": -1.3}}
assert "유상증자 결정 공시" in view.action(item) and "확인하지 못했습니다" not in view.action(item)

print("OK")
