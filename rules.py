"""가격 규칙. 검증(backtest.py)과 화면이 같은 함수를 쓴다. 모든 함수는 t 시점까지의 값만 받는다."""
import app

WINDOW = 250  # 지지·저항을 찾는 기간(거래일)


def levels(c, side, width=5, band=0.03):
    """최근 WINDOW 일의 꺾인 저점(side=-1)/고점(side=+1)을 band 안에서 묶는다. [(가격, 횟수)]."""
    c = c[-WINDOW:]
    pts = sorted(c[i] for i in range(width, len(c) - width)
                 if c[i] * side == max(v * side for v in c[i - width:i + width + 1]))
    groups = []
    for p in pts:
        if groups and p <= groups[-1][0] * (1 + band):
            groups[-1].append(p)
        else:
            groups.append([p])
    return [(sum(g) / len(g), len(g)) for g in groups if len(g) >= 2]


def signals(c, v, f):
    """c 종가, v 거래량, f 외국인 보유율(없으면 []). 지금 켜진 신호 이름의 집합."""
    on = set()
    px = c[-1]
    m20, m60, m200 = app.sma(c, 20), app.sma(c, 60), app.sma(c, 200)
    if any(0 <= px / p - 1 <= 0.03 for p, _ in levels(c, -1)):
        on.add("support")
    if any(0 <= p / px - 1 <= 0.03 for p, _ in levels(c, 1)):
        on.add("resist")
    if px > m200 and m60 > m200 and abs(px / m20 - 1) <= 0.02:
        on.add("pullback")
    if px < m20 < m60 < m200:
        on.add("downtrend")
    r = app.rsi(c[-120:])
    if r <= 30:
        on.add("oversold")
    if r >= 70:
        on.add("overbought")
    if px < min(c[-61:-1]):
        on.add("breakdown")
    if px > max(c[-61:-1]) and sum(v[-21:-1]) and v[-1] > 2 * sum(v[-21:-1]) / 20:
        on.add("breakout")
    if len(f) > 40:
        now, before = f[-1] - f[-11], f[-11] - f[-31]
        if before < -0.5 and now > 0:
            on.add("foreign_turn")
        if now < -0.5 and before >= 0:
            on.add("foreign_exit")
    return on
