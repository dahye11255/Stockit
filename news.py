# news.py — 뉴스 속보 · 힌트 · 급등락 이유 문장 만들기
# 소켓도 게임 상태도 모르는 순수 함수만 둔다. (무작위는 넘겨받은 rng로 → 테스트에서 고정 가능)

from collections import namedtuple

# code: 종목, kind: GOOD(호재) / BAD(악재) / DELIST(상장폐지), rate: 변동률(DELIST는 -1.0), text: 기사 문장
News = namedtuple('News', 'code kind rate text')

NAMES = {'HANB': '한빛전자', 'NURI': '누리바이오', 'STAR': '별빛게임즈', 'BADA': '바다해운'}

STORIES = {
    'HANB': {'GOOD': ['신형 반도체 대량 수주 성공', '분기 실적 시장 예상 크게 상회'],
             'BAD': ['주력 공장 화재로 생산 차질', '핵심 기술 해외 유출 의혹'],
             'DELIST': ['대규모 회계 부정 적발']},
    'NURI': {'GOOD': ['신약 임상 3상 성공', '글로벌 제약사와 기술 수출 계약'],
             'BAD': ['신약 임상 실패 발표', '주력 제품 부작용 보고'],
             'DELIST': ['임상 데이터 조작 확인']},
    'STAR': {'GOOD': ['신작 출시 첫날 매출 1위', '해외 퍼블리싱 대형 계약'],
             'BAD': ['기대작 출시 무기한 연기', '서버 장애로 이용자 대거 이탈'],
             'DELIST': ['감사의견 거절']},
    'BADA': {'GOOD': ['해상 운임 급등으로 실적 개선', '대형 선박 장기 운송 계약'],
             'BAD': ['유가 급등으로 비용 부담 확대', '화물선 좌초 사고'],
             'DELIST': ['자본 전액 잠식']},
}

GOOD_RATE = (8, 15)      # 호재 +8~15%
BAD_RATE = (8, 15)       # 악재 −8~15%
KIND_WEIGHTS = {'GOOD': 45, 'BAD': 45, 'DELIST': 10}

UP_REASONS = ['외국인 매수세 유입', '업황 개선 기대감', '저가 매수세 유입']
DOWN_REASONS = ['차익 실현 매물 출회', '기관 매도세', '업황 둔화 우려']


def headline(code, story):
    return f'{NAMES[code]} {story}'


def random_news(rng, codes):
    # codes(상장된 종목) 중 하나에 무작위 뉴스. 종목이 없으면 None.
    if not codes:
        return None
    code = rng.choice(sorted(codes))
    kind = rng.choices(list(KIND_WEIGHTS), weights=list(KIND_WEIGHTS.values()))[0]
    if kind == 'GOOD':
        rate = rng.randint(*GOOD_RATE) / 100
    elif kind == 'BAD':
        rate = -rng.randint(*BAD_RATE) / 100
    else:
        rate = -1.0
    return News(code, kind, rate, headline(code, rng.choice(STORIES[code][kind])))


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


def reason(rng, code, rate, net_volume):
    # 뉴스 없이 3% 이상 움직인 종목의 이유. 플레이어 거래가 같은 방향이면 그것이 이유.
    if rate > 0:
        why = f'플레이어 매수세 집중(순매수 {net_volume}주)' if net_volume > 0 else rng.choice(UP_REASONS)
    else:
        why = f'플레이어 매도 물량 출회(순매도 {-net_volume}주)' if net_volume < 0 else rng.choice(DOWN_REASONS)
    return f'{NAMES[code]} {why}'
