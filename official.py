"""공식 API. 키는 환경변수(DATA_GO_KR_KEY, DART_API_KEY)로만 받고 파일에 남기지 않는다."""
import datetime as dt, json, os, time, urllib.parse
import app

STOCK_URL = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3?"
DART_URL = "https://opendart.fss.or.kr/api/list.json?"
KINDS = {"rights_issue": ("유상증자결정", "유무상증자결정"), "cb_issue": ("전환사채권발행결정", "신주인수권부사채권발행결정")}


def get(url, key, tries=10):
    """금융위 주소는 연결이 자주 끊겨 다시 시도한다."""
    for i in range(tries):
        try:
            return json.loads(app.fetch(url, key)[0])
        except (OSError, ValueError):
            if i == tries - 1:
                raise
            time.sleep(min(8, 2 ** i))


def listed_codes(day):
    """day(YYYYMMDD) 또는 그 뒤 첫 거래일에 상장돼 있던 종목코드."""
    start = dt.datetime.strptime(day, "%Y%m%d")
    for off in range(7):
        d = (start + dt.timedelta(off)).strftime("%Y%m%d")
        q = urllib.parse.urlencode({"serviceKey": os.environ["DATA_GO_KR_KEY"], "resultType": "json",
                                    "basDt": d, "numOfRows": 3500})
        items = get(STOCK_URL + q, "listed_" + d)["response"]["body"]["items"]["item"]
        if items:
            return {x["srtnCd"][-6:] for x in items}
    return set()


def parse_events(rows):
    """DART 목록 -> {종목코드: {종류: [접수일]}}. 정정 공시는 새 사건이 아니라 뺀다."""
    out = {}
    for r in rows:
        name = r["report_nm"]
        if not r.get("stock_code", "").strip() or name.startswith("["):
            continue
        for kind, words in KINDS.items():
            if any(w in name for w in words):
                out.setdefault(r["stock_code"], {}).setdefault(kind, []).append(r["rcept_dt"])
    return out


def events(start, end):
    """start~end 의 주요사항보고서. 회사 지정 없이는 한 번에 3개월까지라 나눠 받는다."""
    rows, a = [], dt.datetime.strptime(start, "%Y%m%d").date()
    last = dt.datetime.strptime(end, "%Y%m%d").date()
    while a <= last:
        b = min(last, a + dt.timedelta(89))
        page, pages = 1, 1
        while page <= pages:
            q = urllib.parse.urlencode({"crtfc_key": os.environ["DART_API_KEY"], "pblntf_ty": "B", "page_count": 100,
                                        "page_no": page, "bgn_de": a.strftime("%Y%m%d"), "end_de": b.strftime("%Y%m%d")})
            d = get(DART_URL + q, "dart_%s_%s_%d" % (a, b, page))
            if d["status"] not in ("000", "013"):  # 013: 해당 없음
                raise RuntimeError("DART %s %s" % (d["status"], d["message"]))
            rows += d.get("list", [])
            pages, page = d.get("total_page", 1), page + 1
        a = b + dt.timedelta(1)
    return parse_events(rows)


def recent(ev, days):
    """days(거래일 목록, 오래된 것부터) 중 마지막 날보다 앞서 접수된 사건 종류. 당일 접수는 장 뒤일 수 있어 제외."""
    return {k for k, ds in ev.items() if any(days[0] <= d < days[-1] for d in ds)}
