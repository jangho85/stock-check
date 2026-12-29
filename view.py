"""'내 평단' 화면: 검증을 통과한 경고, 가격 위치, 평단 계산기. 사고팔라는 지시는 검증을 통과한 것만 쓴다."""
import json, os
import official, rules

EVENTS = None  # {코드: {종류: [접수일]}}. None 이면 공시를 확인하지 못한 상태 (build.py 가 채운다)

NAMES = {"support": "과거 저점대 바로 위", "resist": "과거 고점대 바로 아래", "pullback": "상승 중 20일선 눌림",
         "oversold": "과매도(RSI 30 이하)", "overbought": "과열(RSI 70 이상)", "downtrend": "이동평균 역배열",
         "breakdown": "60일 저점 이탈", "breakout": "거래량 실린 60일 고점 돌파",
         "foreign_turn": "외국인 보유율 반등", "foreign_exit": "외국인 보유율 하락 전환",
         "rights_issue": "최근 유상증자 결정 공시", "cb_issue": "최근 전환사채·신주인수권부사채 발행 공시"}
WARNING = {"rights_issue": "최근 20거래일 안에 유상증자 결정 공시가 있었어요. 지금은 비중을 늘리지 않는 편이 낫습니다.",
           "foreign_exit": "외국인이 빠지기 시작했어요. 지금은 비중을 늘리지 않는 편이 낫습니다."}

SCRIPT = """<script>
(function(){
const box=document.getElementById("my"), px=+box.dataset.px, key="pos:"+box.dataset.code, out=document.getElementById("myout");
const el=id=>document.getElementById(id), num=id=>parseFloat(el(id).value.replace(/,/g,""))||0;
const f=v=>v.toLocaleString("ko-KR",{maximumFractionDigits:2}), pct=v=>(v>0?"+":"")+v.toFixed(1)+"%";
function show(){
  const a=num("avg"), q=num("qty"), n=num("add"), lines=[];
  if(a>0){
    lines.push("지금 손익 "+pct((px/a-1)*100)+(q>0?" ("+f(Math.round((px-a)*q))+")":""));
    if(px<a) lines.push("본전까지 "+pct((a/px-1)*100)+" 올라야 합니다");
    if(q>0&&n>0){ const na=(a*q+px*n)/(q+n);
      lines.push("지금 가격에 "+f(n)+"주 더 사면 평단 "+f(Math.round(na*100)/100)+", 추가 금액 "+f(px*n)+", 총 투자금 "+f(Math.round(a*q+px*n))); }
  }
  out.textContent="";
  for(const t of lines){const p=document.createElement("p"); p.textContent=t; out.append(p);}
  try{ localStorage.setItem(key, JSON.stringify([el("avg").value, el("qty").value])); }catch(e){}
}
try{ const s=JSON.parse(localStorage.getItem(key)); if(s){ el("avg").value=s[0]; el("qty").value=s[1]; } }catch(e){}
box.addEventListener("input",show); show();
})();
</script>"""


def verdicts():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verdicts.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)["rules"]


def action(d):
    c, v, f = d["history"]
    px, res, korean = d["close"], verdicts(), d["code"][0].isdigit()
    out = []
    on = rules.signals(c, v, f) if len(c) >= rules.WINDOW else set()
    if korean and len(c) >= rules.WINDOW and EVENTS and d["code"] in EVENTS:
        # 화면에서는 마지막 거래일에 접수된 공시도 알려 준다
        on |= official.recent(EVENTS[d["code"]], d["days"] + ["99999999"])
    warns = [WARNING[k] for k in WARNING if k in on and res.get(k, {}).get("pass")] if korean else []
    if warns:
        out += ['<h3 class="w">⚠ %s</h3>' % w for w in warns]
    elif len(c) >= rules.WINDOW and korean:
        out.append("<h3>검증된 경고 신호는 없습니다</h3><p>오른다는 뜻은 아닙니다. 사라는 신호는 검증을 통과한 것이 없어 표시하지 않습니다.</p>")
    else:
        out.append("<p>신호 검증 대상이 아닙니다(상장 1년 미만 또는 해외 종목).</p>")
    if korean and EVENTS is None:
        out.append("<p><small>유상증자 등 공시는 이번에 확인하지 못했습니다.</small></p>")

    out.append('<div id="my" data-code="%s" data-px="%r"><p><label>내 평단 <input id="avg" inputmode="decimal" size="9"></label> '
               '<label>수량 <input id="qty" inputmode="numeric" size="5"></label></p>'
               '<p><label>더 살 수량(계산용) <input id="add" inputmode="numeric" size="5"></label></p>'
               '<div id="myout" aria-live="polite"></div><p><small>평단과 수량은 이 기기에만 저장됩니다.</small></p></div>'
               % (d["code"], px))

    rows = []
    for side, label, pick in ((1, "위쪽 과거 고점대", lambda p: p > px), (-1, "아래쪽 과거 저점대", lambda p: p < px)):
        near = sorted((x for x in rules.levels(c, 1) + rules.levels(c, -1) if pick(x[0])), key=lambda x: abs(x[0] - px))
        shown = []
        for p, n in near:
            if all(abs(p / q - 1) > 0.03 for q, _ in shown):
                shown.append((p, n))
        for p, n in sorted(shown[:2], reverse=True):
            rows.append((p, "<tr><td>%s</td><td>%s</td><td>%+.1f%%</td><td>%d번</td></tr>"
                         % (label, format(round(p, 2), ",.10g"), (p / px - 1) * 100, n)))
    now = (px, "<tr><th>지금</th><th>%s</th><th></th><th></th></tr>" % format(px, ",.10g"))
    out.append("<h3>가격 위치</h3><table><tr><th>구분</th><th>가격</th><th>거리</th><th>꺾인 횟수</th></tr>%s</table>"
               % "".join(r for _, r in sorted(rows + [now], reverse=True)))

    if korean and on:
        trs = []
        for k in sorted(on):
            r = res.get(k)
            trs.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                NAMES[k], "%+.2f%%p" % r["excess"] if r else "-", "통과" if r and r["pass"] else "차이 확인 안 됨"))
        out.append("<h3>지금 켜진 신호와 과거 결과</h3><table><tr><th>신호</th><th>20거래일 뒤 (시장 평균 대비)</th>"
                   "<th>검증</th></tr>%s</table>" % "".join(trs))
    return "".join(out) + SCRIPT
