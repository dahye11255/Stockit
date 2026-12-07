# news.py — 단어 조합으로 뉴스 문장 만들기
# 종목마다 '주체 · 사건 단어'만 두고, 정해진 틀에 끼워 문장을 만든다.
#   긴급 뉴스(원인형)  : "{주체}, {큰 사건}…{반응}"        예) 한빛전자 반도체 부문, 대규모 리콜 결정…투자심리 급랭
#   등락 뉴스(설명형)  : "{주체}, {작은 사건}에 {반응}"     예) 바다해운, 운임 상승 기대감에 강세
#   시황 키워드        : "{작은 사건}"                       예) 운임 상승 기대감
# 소켓도 게임 상태도 모르고, 무작위는 넘겨받은 rng로만 → 테스트에서 결과를 고정할 수 있다.
#
# ※ 단어에는 프로토콜 구분자 : , = / 를 쓰지 않는다 (시황 키워드가 필드 안에 들어가기 때문)

from collections import namedtuple

# code: 종목, kind: GOOD(호재) / BAD(악재) / DELIST(상장폐지), rate: 변동률(DELIST는 -1.0), text: 기사 문장
News = namedtuple('News', 'code kind rate text')

NAMES = {'HANB': '한빛전자', 'NURI': '누리바이오', 'STAR': '별빛게임즈', 'BADA': '바다해운'}

# ── 종목별 단어 ──────────────────────────────────────
#   who        : 기사 주체
#   good_big   : 긴급 호재 사건      bad_big  : 긴급 악재 사건      delist : 상장폐지 사유
#   good_small : 작은 상승 이유      bad_small: 작은 하락 이유
WORDS = {
    'HANB': {
        'who': ['한빛전자', '한빛전자 반도체 부문', '한빛전자 스마트폰 사업부'],
        'good_big': ['글로벌 빅테크와 대규모 공급 계약', '차세대 AI 반도체 양산 성공', '분기 영업이익 사상 최대'],
        'bad_big': ['주력 공장 화재로 생산 중단', '핵심 기술 해외 유출 적발', '대규모 리콜 결정'],
        'delist': ['대규모 회계 부정 적발', '감사의견 거절'],
        'good_small': ['수주 기대감', '신제품 호평', '목표주가 상향'],
        'bad_small': ['재고 증가 우려', '원자재 가격 부담', '목표주가 하향'],
    },
    'NURI': {
        'who': ['누리바이오', '누리바이오 연구소', '누리바이오 신약 개발팀'],
        'good_big': ['신약 임상 3상 성공', '글로벌 제약사에 기술 수출', '희귀질환 치료제 허가 획득'],
        'bad_big': ['신약 임상 중단 발표', '주력 제품 부작용 보고', '공장 품질 부적합 판정'],
        'delist': ['임상 데이터 조작 확인', '자본 전액 잠식'],
        'good_small': ['임상 진전 기대감', '학회 발표 호평', '기관 매수 유입'],
        'bad_small': ['임상 일정 지연 우려', '연구비 부담', '기관 매도 출회'],
    },
    'STAR': {
        'who': ['별빛게임즈', '별빛게임즈 개발 스튜디오', '별빛게임즈 대표'],
        'good_big': ['신작 출시 첫날 매출 1위', '해외 대형 퍼블리싱 계약', '흥행작 영화화 확정'],
        'bad_big': ['기대작 출시 무기한 연기', '서버 해킹으로 이용자 정보 유출', '핵심 개발진 집단 퇴사'],
        'delist': ['감사의견 거절', '대표 횡령 혐의로 경영 마비'],
        'good_small': ['사전 예약 호조', '업데이트 호평', '이용자 수 증가'],
        'bad_small': ['이용자 이탈 우려', '신작 흥행 의문', '마케팅 비용 증가'],
    },
    'BADA': {
        'who': ['바다해운', '바다해운 컨테이너 부문', '바다해운 선단'],
        'good_big': ['해상 운임 폭등으로 실적 급증', '대형 장기 운송 계약 체결', '친환경 선박 정부 지원 확정'],
        'bad_big': ['유가 폭등으로 적자 전환', '화물선 좌초 사고', '주요 항만 파업 장기화'],
        'delist': ['자본 전액 잠식', '채권단 지원 중단'],
        'good_small': ['운임 상승 기대감', '물동량 증가', '유가 안정'],
        'bad_small': ['운임 하락', '물동량 감소', '유가 상승 부담'],
    },
}

REACTIONS = {
    'GOOD': ['매수 주문 폭주', '투자자 관심 집중', '시장 환호'],
    'BAD': ['투자심리 급랭', '매도 물량 쏟아져', '시장 충격'],
    'DELIST': ['거래소 상장폐지 결정', '투자자 피해 불가피'],
    'up': ['강세', '상승', '매수세 유입'],
    'down': ['약세', '하락', '매도세 우위'],
}

GOOD_RATE = (8, 15)      # 긴급 호재 +8~15%
BAD_RATE = (8, 15)       # 긴급 악재 −8~15%
KIND_WEIGHTS = {'GOOD': 45, 'BAD': 45, 'DELIST': 10}
VOLUME_REASON = 20       # 플레이어 순매수(순매도)가 이만큼 이상이면 그것을 이유로 쓴다


class NewsWriter:
    # 한 게임 동안 쓰는 뉴스 작성기. 단어를 '섞은 묶음(덱)'에서 하나씩 꺼내 다 쓰기 전엔 반복하지 않는다.
    def __init__(self, rng):
        self.rng = rng
        self.decks = {}

    def pick(self, key, words):
        deck = self.decks.get(key)
        if not deck:
            deck = list(words)
            self.rng.shuffle(deck)
            self.decks[key] = deck
        return deck.pop()

    # ── 긴급 뉴스 (원인형: 뉴스가 먼저 정해지고 그 때문에 시세가 움직인다) ──

    def big_news(self, codes, rng=None):
        # 상장된 종목 중 하나에 긴급 뉴스. 종목이 없으면 None.
        # 종목·종류·변동률은 rng(게임의 뉴스 일정용)로, 문장 단어는 작성기 rng로 고른다.
        if not codes:
            return None
        rng = rng or self.rng
        code = rng.choice(sorted(codes))
        kind = rng.choices(list(KIND_WEIGHTS), weights=list(KIND_WEIGHTS.values()))[0]
        if kind == 'GOOD':
            rate = rng.randint(*GOOD_RATE) / 100
        elif kind == 'BAD':
            rate = -rng.randint(*BAD_RATE) / 100
        else:
            rate = -1.0
        event_key = {'GOOD': 'good_big', 'BAD': 'bad_big', 'DELIST': 'delist'}[kind]
        who = self.rng.choice(WORDS[code]['who'])
        event = self.pick((code, event_key), WORDS[code][event_key])
        react = self.rng.choice(REACTIONS[kind])
        return News(code, kind, rate, f'{who}, {event}…{react}')

    # ── 등락 뉴스 (설명형: 시세가 먼저 움직이고 그 이유를 붙인다) ──

    def small_reason(self, code, rate, net_volume):
        # 시황 키워드 하나. 플레이어 거래가 같은 방향으로 크면 그것이 이유.
        if rate > 0 and net_volume >= VOLUME_REASON:
            return f'플레이어 순매수 {net_volume}주'
        if rate < 0 and net_volume <= -VOLUME_REASON:
            return f'플레이어 순매도 {-net_volume}주'
        key = 'good_small' if rate > 0 else 'bad_small'
        return self.pick((code, key), WORDS[code][key])

    def small_news(self, code, rate, net_volume):
        # 가장 크게 움직인 종목의 한 줄 기사
        reason = self.small_reason(code, rate, net_volume)
        react = self.rng.choice(REACTIONS['up' if rate > 0 else 'down'])
        return f'{NAMES[code]}, {reason}에 {react}'


def headline(code, story):
    # 관리자가 직접 쓴 뉴스 → 회사 이름을 붙인다
    return f'{NAMES[code]} {story}'


def rate_text(news):
    # 프로토콜용 변동률.  +12 / -9 / DELIST
    if news.kind == 'DELIST':
        return 'DELIST'
    return f'{round(news.rate * 100):+d}'


def hint(news):
    # 힌트 = 방향만 알려 준다 (정확한 변동률은 비밀)
    direction = {'GOOD': 'UP', 'BAD': 'DOWN', 'DELIST': 'DELIST'}[news.kind]
    word = {'UP': '큰 호재', 'DOWN': '큰 악재', 'DELIST': '상장폐지급 악재'}[direction]
    return direction, f'이번 라운드 {NAMES[news.code]}({news.code})에 {word}가 터진다는 소문'
