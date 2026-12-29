"""전종목을 진단해 정적 웹페이지를 만든다.  python build.py [출력폴더] [종목수 제한(시험용)]"""
import datetime as dt, html, json, os, sys
from concurrent.futures import ThreadPoolExecutor
import app, official, view

LIST_URL = "https://m.stock.naver.com/api/stocks/marketValue/%s?page=%d&pageSize=100"
MAX_FAIL = 0.2  # 이보다 많이 실패하면 배포하지 않아 이전 페이지가 남는다
KST = dt.timezone(dt.timedelta(hours=9))
HEAD = '<meta name="robots" content="noindex"><p><a href="index.html">← 종목 검색</a></p>'
SEARCH = """<input id="q" aria-label="종목명 또는 코드" placeholder="종목명 또는 코드" autocomplete="off">
<p id="n" aria-live="polite"></p><table><thead><tr><th>종목</th><th>점수</th><th>영역</th></tr></thead><tbody id="t"></tbody></table>
<script>
const S=%s, q=document.getElementById("q");
function show(){
  const k=q.value.replace(/\\s/g,"").toUpperCase();
  const m=k?S.filter(s=>(s[0]+s[1]).replace(/\\s/g,"").toUpperCase().includes(k)):S;
  if(k) m.sort((a,b)=>(b[1].toUpperCase()===k)-(a[1].toUpperCase()===k));
  document.getElementById("n").textContent=k?m.length+"종목":"점수 상위 (전체 "+S.length+"종목, 6개 영역 모두 계산된 종목만)";
  const t=document.getElementById("t"); t.textContent="";
  for(const s of (k?m:m.filter(s=>s[3]===6)).slice(0,50)){
    const r=t.insertRow(), a=document.createElement("a");
    a.href=s[0]+".html"; a.textContent=s[1]; r.insertCell().append(a);
    r.insertCell().textContent=s[2]===null?"-":s[2]; r.insertCell().textContent=s[3]+"/6";
  }
}
q.addEventListener("input",show); show();
</script>"""


def all_codes():
    codes = []
    for market in ("KOSPI", "KOSDAQ"):
        page, total = 1, 1
        while (page - 1) * 100 < total:
            text, _ = app.fetch(LIST_URL % (market, page), "list_%s_%d" % (market, page))
            d = json.loads(text)
            total = d["totalCount"]
            codes += [s["itemCode"] for s in d["stocks"]]
            page += 1
    return codes


def site_page(body):
    stamp = dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    return app.page(HEAD + "<p>갱신: %s (한국시간)</p>" % stamp + body, nav="")


def one(code):
    """성공하면 (진단, 경고 없음 여부), 실패하면 (None, 이유)."""
    try:
        d = app.diagnose(code)
        # 신규 상장 안내 같은 것은 실패가 아니다. 수신·형식 문제만 센다
        return d, not any(k in w for w in d["warns"] for k in ("실패", "저장본", "형식"))
    except Exception as ex:  # 한 종목 실패가 전체를 멈추지 않게
        return None, "%s: %r" % (code, ex)


def load_events():
    """최근 공시. 키가 없거나 실패하면 None -> 화면에 '확인하지 못함'으로 표시한다."""
    if not os.environ.get("DART_API_KEY"):
        print("DART_API_KEY 없음: 공시 경고를 건너뜁니다.")
        return None
    today = dt.datetime.now(KST).date()
    try:
        ev = official.events((today - dt.timedelta(45)).strftime("%Y%m%d"), today.strftime("%Y%m%d"))
    except Exception as ex:  # 공시가 안 돼도 가격 진단은 올린다
        print("공시 수신 실패:", type(ex).__name__, ex)
        return None
    print("최근 공시 회사", len(ev))
    return ev


def build(out, limit=None):
    view.EVENTS = load_events()
    codes = all_codes()[:limit] + app.watchlist()
    codes = [c for c in dict.fromkeys(codes) if app.CODE_RE.match(c)]  # 파일 이름이 되므로 검사
    os.makedirs(out, exist_ok=True)
    index, failed = [], []
    with ThreadPoolExecutor(8) as pool:
        for code, (d, ok) in zip(codes, pool.map(one, codes)):
            if not ok or d is None:
                failed.append(ok or "%s: %s" % (code, d["warns"]))
            if d is None:
                continue
            with open(os.path.join(out, code + ".html"), "w", encoding="utf-8") as f:
                f.write(site_page(app.render(d)))
            total = None if d["total"] is None else int("%.0f" % d["total"])
            index.append([code, d["name"], total, d["coverage"]])
    print("대상 %d, 생성 %d, 수신 실패 %d" % (len(codes), len(index), len(failed)))
    for x in failed[:20]:
        print(" ", x)
    if not index or len(failed) > MAX_FAIL * len(codes):
        sys.exit("실패가 너무 많아 중단합니다.")
    index.sort(key=lambda s: -1 if s[2] is None else s[2], reverse=True)
    data = json.dumps(index, ensure_ascii=False).replace("<", "\\u003c")
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(site_page(SEARCH % data))


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "site", int(sys.argv[2]) if len(sys.argv) > 2 else None)
