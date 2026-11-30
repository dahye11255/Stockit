# game.py — 게임 계산 (계좌·시세·매수/매도·순위)
# 소켓을 전혀 모르는 순수 로직이다. 스레드 보호(Lock)는 이 객체를 쓰는 server.py가 맡는다.

import random

INIT_CASH = 1_000_000

# 가상 종목: 코드 → (이름, 시작가)
STOCKS = {
    'HANB': ('한빛전자', 70_000),
    'NURI': ('누리바이오', 32_000),
    'STAR': ('별빛게임즈', 15_000),
    'BADA': ('바다해운', 8_000),
}

RANDOM_RANGE = 0.02      # 기본 무작위 변동 ±2%
VOLUME_EFFECT = 0.0005   # 순매수 1주당 +0.05%
LIMIT = 0.05             # 뉴스 없는 종목의 한 라운드 변동 한도 ±5%
HALT_RATE = -0.10        # 한 라운드에 이만큼 이상 떨어지면 다음 라운드 거래 정지


class Account:
    # 플레이어 한 명의 계좌
    def __init__(self, name):
        self.name = name
        self.cash = INIT_CASH
        self.holdings = {}           # {종목코드: 수량}

    def value(self, prices):
        # 평가 자산 = 현금 + 보유 수량 × 현재가
        return self.cash + sum(qty * prices[code] for code, qty in self.holdings.items())

    def holdings_text(self):
        # 프로토콜용 보유 종목 문자열.  예) HANB*10,STAR*5  (없으면 '-')
        if not self.holdings:
            return '-'
        return ','.join(f'{code}*{qty}' for code, qty in self.holdings.items())


class Market:
    # 시세와 라운드별 거래량
    def __init__(self, rng=None):
        self.prices = {code: start for code, (_, start) in STOCKS.items()}
        self.net_volume = {code: 0 for code in STOCKS}   # 이번 라운드 순매수 수량(매수 − 매도)
        self.halted = set()                               # 이번 라운드 거래 정지 종목
        self.rng = rng or random.Random()

    def record(self, code, qty):
        # 체결 수량을 누적한다. 매수는 +, 매도는 −.
        self.net_volume[code] += qty

    def next_prices(self, news=None):
        # 장 마감 때 새 시세를 계산한다.
        # news = (종목코드, 변동률) 이면 그 종목은 뉴스 변동률을 그대로 쓴다(거래량·한도 무시).
        # 돌려주는 값: {종목코드: 변동률}, 다음 라운드 거래 정지 종목 집합
        rates = {}
        for code in STOCKS:
            if news and news[0] == code:
                rate = news[1]
            else:
                rate = self.rng.uniform(-RANDOM_RANGE, RANDOM_RANGE) + self.net_volume[code] * VOLUME_EFFECT
                rate = max(-LIMIT, min(LIMIT, rate))                    # ±5% 제한
            self.prices[code] = int(round(self.prices[code] * (1 + rate), -1))  # 10원 단위
            rates[code] = rate
        self.net_volume = {code: 0 for code in STOCKS}                  # 거래량 초기화
        self.halted = {code for code, r in rates.items() if r <= HALT_RATE}  # 급락 → 다음 라운드 정지
        return rates, set(self.halted)

    def price_text(self):
        # 프로토콜용 시세 문자열.  예) HANB=70500,NURI=31800,...
        return ','.join(f'{code}={p}' for code, p in self.prices.items())


class Game:
    # 게임 전체 상태. 판정 결과를 (성공 여부, 값)으로 돌려주고, 전송은 서버가 한다.
    def __init__(self, rng=None):
        self.market = Market(rng)
        self.accounts = {}          # {이름: Account}
        self.state = 'WAITING'      # WAITING → RUNNING → ENDED
        self.round_no = 0
        self.market_open = False

    def add_player(self, name):
        self.accounts[name] = Account(name)

    def _check_order(self, name, code, qty):
        # 매수·매도 공통 검사. 문제가 있으면 이유 코드를, 없으면 None을 돌려준다.
        if self.state != 'RUNNING':
            return 'Not_Running'
        if not self.market_open:
            return 'Market_Closed'
        if code not in STOCKS:
            return 'No_Such_Stock'
        if qty <= 0:
            return 'Bad_Qty'
        if code in self.market.halted:
            return 'Halted'
        return None

    def buy(self, name, code, qty):
        # 성공: (True, (체결가, 남은 현금))  실패: (False, 이유 코드)
        reason = self._check_order(name, code, qty)
        if reason:
            return False, reason
        acc = self.accounts[name]
        price = self.market.prices[code]
        cost = price * qty
        if acc.cash < cost:
            return False, 'No_Cash'
        acc.cash -= cost
        acc.holdings[code] = acc.holdings.get(code, 0) + qty
        self.market.record(code, qty)
        return True, (price, acc.cash)

    def sell(self, name, code, qty):
        reason = self._check_order(name, code, qty)
        if reason:
            return False, reason
        acc = self.accounts[name]
        if acc.holdings.get(code, 0) < qty:
            return False, 'No_Stock'
        price = self.market.prices[code]
        acc.cash += price * qty
        acc.holdings[code] -= qty
        if acc.holdings[code] == 0:
            del acc.holdings[code]
        self.market.record(code, -qty)
        return True, (price, acc.cash)

    def ranking(self):
        # 평가 자산 기준 순위: [(이름, 평가 자산), ...] 큰 순서
        prices = self.market.prices
        return sorted(((n, a.value(prices)) for n, a in self.accounts.items()),
                      key=lambda x: x[1], reverse=True)

    def ranking_text(self, top=None):
        # 프로토콜용 순위 문자열.  예) kim=1031000,lee=998000
        rows = self.ranking()[:top] if top else self.ranking()
        return ','.join(f'{n}={v}' for n, v in rows) or '-'
