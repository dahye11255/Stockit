# game.py — 게임 계산 (계좌·시세·매수/매도·순위·뉴스·상장폐지)
# 소켓을 전혀 모르는 순수 로직이다. 스레드 보호(Lock)는 이 객체를 쓰는 server.py가 맡는다.

import random

import news as newsmod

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
NEWS_BLOCK = 3           # 긴급 뉴스는 3라운드 묶음(1~3, 4~6, …)마다 최소 1번
NEWS_CHANCE = 0.30       # 매 라운드 긴급 뉴스 확률 (묶음 마지막 라운드까지 없으면 강제)
MOVE_NEWS_RATE = 0.01    # 1% 이상 움직인 종목만 등락 뉴스·시황 대상
BRIEF_MAX = 3            # 시황 한 줄에 넣을 최대 종목 수
DELIST_LINE = 0.50       # 시작가의 50% 미만이면 상장폐지
EVENT_LIMIT = 50         # 관리자 EVENT 변동률 한도 ±50%
FEE_RATE = 0.001         # 정산 매도 수수료 0.1%
TAX_RATE = 0.10          # 수익에 대한 세금 10% (손해면 0)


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
        self.delisted = set()                             # 상장폐지 종목 (가격 0, 거래 불가)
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
            if code in self.delisted:                                    # 상장폐지 종목은 계산하지 않는다
                rates[code] = 0.0
                continue
            if news and news[0] == code:
                rate = news[1]
            else:
                rate = self.rng.uniform(-RANDOM_RANGE, RANDOM_RANGE) + self.net_volume[code] * VOLUME_EFFECT
                rate = max(-LIMIT, min(LIMIT, rate))                    # ±5% 제한
            self.prices[code] = int(round(self.prices[code] * (1 + rate), -1))  # 10원 단위
            rates[code] = rate
        self.net_volume = {code: 0 for code in STOCKS}                  # 거래량 초기화
        self.halted = {c for c, r in rates.items() if r <= HALT_RATE} - self.delisted  # 급락 → 다음 라운드 정지
        return rates, set(self.halted)

    def listed(self):
        # 아직 상장된 종목 코드들
        return [c for c in STOCKS if c not in self.delisted]

    def price_text(self):
        # 프로토콜용 시세 문자열.  예) HANB=70500,NURI=31800,...
        return ','.join(f'{code}={p}' for code, p in self.prices.items())


class Game:
    # 게임 전체 상태. 판정 결과를 (성공 여부, 값)으로 돌려주고, 전송은 서버가 한다.
    def __init__(self, rng=None, seed=None):
        # seed를 주면 시세·뉴스 일정·문장에 각각 다른 고정 난수를 쓴다
        # → 플레이어가 어떻게 거래하든 긴급 뉴스가 나오는 라운드·종목은 매번 같다 (시연 연습용)
        if seed is not None:
            rng = random.Random(seed)
        self.market = Market(rng)
        self.accounts = {}          # {이름: Account}
        self.state = 'WAITING'      # WAITING → RUNNING → ENDED
        self.round_no = 0
        self.market_open = False
        self.rng = random.Random(seed + 1) if seed is not None else self.market.rng      # 뉴스 일정·힌트
        self.start_prices = dict(self.market.prices)
        self.news = None            # 이번 라운드에 터질 긴급 뉴스 (장 마감 때 발표·반영)
        self.block_has_news = False # 지금 3라운드 묶음에 긴급 뉴스가 나왔는지
        self.writer = newsmod.NewsWriter(random.Random(seed + 2) if seed is not None else self.rng)
        self.rounds = 12            # 전체 라운드 수 (서버가 시작할 때 정한다)
        self.item_used = set()      # 방해 아이템(FREEZE)을 이미 쓴 사람
        self.frozen = set()         # 이번 라운드 주문이 막힌 사람
        self.frozen_next = set()    # 다음 라운드 주문이 막힐 사람

    def add_player(self, name):
        self.accounts[name] = Account(name)

    def _check_order(self, name, code, qty):
        # 매수·매도 공통 검사. 문제가 있으면 이유 코드를, 없으면 None을 돌려준다.
        if self.state != 'RUNNING':
            return 'Not_Running'
        if not self.market_open:
            return 'Market_Closed'
        if name in self.frozen:
            return 'Frozen'
        if code not in STOCKS:
            return 'No_Such_Stock'
        if qty <= 0:
            return 'Bad_Qty'
        if code in self.market.delisted:
            return 'Delisted'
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

    def max_qty(self, name, code, act):
        # MAX 매수 = 현금으로 살 수 있는 최대 수량,  ALL 매도 = 보유 수량 전부  (없으면 0 → Bad_Qty)
        acc = self.accounts[name]
        if act == 'SELL':
            return acc.holdings.get(code, 0)
        price = self.market.prices.get(code, 0)
        return acc.cash // price if price else 0

    def ranking(self):
        # 평가 자산 기준 순위: [(이름, 평가 자산), ...] 큰 순서
        prices = self.market.prices
        return sorted(((n, a.value(prices)) for n, a in self.accounts.items()),
                      key=lambda x: x[1], reverse=True)

    def ranking_text(self, top=None):
        # 프로토콜용 순위 문자열.  예) kim=1031000,lee=998000
        rows = self.ranking()[:top] if top else self.ranking()
        return ','.join(f'{n}={v}' for n, v in rows) or '-'

    # ── 라운드 진행 (뉴스 · 상장폐지 · 이유) ─────────────────

    def open_round(self, n):
        # n라운드 장을 연다. 이번 라운드 긴급 뉴스를 미리 정하고, 힌트 받을 사람 이름을 돌려준다(없으면 None).
        # 보장 규칙: 매 라운드 30% → 묶음 마지막 라운드까지 없었으면 그 라운드에 강제로 터뜨린다.
        self.round_no = n
        self.market_open = True
        self.frozen, self.frozen_next = self.frozen_next, set()   # 지난 라운드에 건 방해가 이번 라운드에 적용
        if (n - 1) % NEWS_BLOCK == 0:                             # 새 묶음 시작
            self.block_has_news = False
        last_of_block = n % NEWS_BLOCK == 0 or n == self.rounds
        self.news = None
        if self.rng.random() < NEWS_CHANCE or (last_of_block and not self.block_has_news):
            self.news = self.writer.big_news(self.market.listed(), self.rng)
        if self.news is None:
            return None
        self.block_has_news = True
        return self.rng.choice(sorted(self.accounts)) if self.accounts else None

    def set_event(self, code, rate_text, text):
        # (관리자) 이번 라운드 뉴스를 직접 정한다.  rate_text: '-12', '+10', 'DELIST'
        # 성공: (True, 회차)  실패: (False, 이유 코드)
        if self.state != 'RUNNING' or not self.market_open:
            return False, 'Not_Running'
        if code not in STOCKS:
            return False, 'No_Such_Stock'
        if code in self.market.delisted:
            return False, 'Delisted'
        if rate_text.upper() == 'DELIST':
            kind, rate = 'DELIST', -1.0
        else:
            try:
                pct = int(rate_text)
            except ValueError:
                return False, 'Bad_Rate'
            if pct == 0 or abs(pct) > EVENT_LIMIT:
                return False, 'Bad_Rate'
            kind, rate = ('GOOD' if pct > 0 else 'BAD'), pct / 100
        self.news = newsmod.News(code, kind, rate, newsmod.headline(code, text))
        self.block_has_news = True
        return True, self.round_no

    def close_round(self):
        # 장 마감: 뉴스 반영 → 새 시세 → 상장폐지 → 거래 정지 → 이유.  발표할 내용을 dict로 돌려준다.
        self.market_open = False
        news = self.news
        volume = dict(self.market.net_volume)                 # 초기화되기 전에 이유 계산용으로 보관
        rates, _ = self.market.next_prices((news.code, news.rate) if news else None)

        delisted = []
        if news and news.kind == 'DELIST':
            delisted.append((news.code, '상장폐지 사유 발생'))
        for code in self.market.listed():
            if code not in dict(delisted) and self.market.prices[code] < self.start_prices[code] * DELIST_LINE:
                delisted.append((code, '주가가 시작가의 50% 미만으로 하락'))
        for code, _ in delisted:
            self._delist(code)
        self.market.halted -= self.market.delisted

        # 등락 뉴스: 긴급 뉴스 종목을 뺀 나머지 중 1% 이상 움직인 종목을 큰 순서로
        movers = sorted((c for c in self.market.listed()
                         if (not news or c != news.code) and abs(rates[c]) >= MOVE_NEWS_RATE),
                        key=lambda c: abs(rates[c]), reverse=True)
        top = None
        if movers:                                            # 가장 크게 움직인 1종목 → 한 줄 기사
            c = movers[0]
            top = (c, rates[c], self.writer.small_news(c, rates[c], volume[c]))
        brief = [(c, rates[c], self.writer.small_reason(c, rates[c], volume[c]))   # 그다음 종목들 → 시황 한 줄
                 for c in movers[1:1 + BRIEF_MAX]]

        self.news = None
        return {'news': news, 'delisted': delisted, 'top': top, 'brief': brief,
                'halted': sorted(self.market.halted)}

    def _delist(self, code):
        # 상장폐지: 가격 0, 모든 보유 주식 소멸
        self.market.delisted.add(code)
        self.market.prices[code] = 0
        for acc in self.accounts.values():
            acc.holdings.pop(code, None)

    # ── 방해 아이템 ───────────────────────────────────────

    def freeze(self, name, target):
        # name이 target의 다음 라운드 주문을 막는다. 한 사람당 게임 중 1번.
        # 성공: (True, 막히는 회차)  실패: (False, 이유 코드)
        if self.state != 'RUNNING' or not self.market_open:
            return False, 'Not_Running'
        if name in self.item_used:
            return False, 'Item_Used'
        if target == name:
            return False, 'Self_Target'
        if target not in self.accounts:
            return False, 'No_Such_User'
        if self.round_no >= self.rounds:
            return False, 'Last_Round'
        if target in self.frozen_next:
            return False, 'Already_Frozen'
        self.item_used.add(name)
        self.frozen_next.add(target)
        return True, self.round_no + 1

    # ── 종료 정산 ─────────────────────────────────────────

    def settle(self):
        # 보유 주식을 마지막 시세로 모두 팔고 수수료·세금을 뗀다.
        # 돌려주는 값: [(이름, 매도금액, 수수료, 세금, 최종자산, 수익), ...] 최종자산 큰 순서
        rows = []
        for name, acc in self.accounts.items():
            sold = sum(qty * self.market.prices[code] for code, qty in acc.holdings.items())
            fee = int(sold * FEE_RATE)
            acc.cash += sold - fee
            acc.holdings.clear()
            tax = int((acc.cash - INIT_CASH) * TAX_RATE) if acc.cash > INIT_CASH else 0
            acc.cash -= tax
            rows.append((name, sold, fee, tax, acc.cash, acc.cash - INIT_CASH))
        rows.sort(key=lambda r: r[4], reverse=True)
        return rows
