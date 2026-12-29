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
print("OK")
