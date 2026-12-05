# tests/test_news.py — 뉴스 속보 · 힌트 · 상장폐지 · 관리자 EVENT 확인
# 서버를 짧은 설정으로 먼저 켜 두고 실행:
#   python server.py --rounds 3 --sec 2
#   python tests/test_news.py

from helper import TestClient, check, summary

kim = TestClient('kim')
lee = TestClient('lee')
admin = TestClient('admin')
for c in (kim, lee, admin):
    c.lines()

# 게임 전 EVENT
admin.send('NEWS:EVENT:HANB:-12:공장 화재')
check('게임 전 EVENT 거절', admin.lines() == ['Fail:NEWS:EVENT:Not_Running'])

kim.send('GAME:START')
kim.expect('Success:GAME:START')
for c in (kim, lee, admin):
    c.expect('GAME:OPEN:1')

# 권한 · 형식
kim.send('NEWS:EVENT:HANB:-12:나도 뉴스')
check('플레이어의 EVENT 거절', kim.expect('Fail:NEWS:EVENT') == 'Fail:NEWS:EVENT:Not_Admin')
admin.send('NEWS:EVENT:HANB:-99:과한 악재')
check('변동률 범위 밖 거절', admin.expect('Fail:NEWS:EVENT') == 'Fail:NEWS:EVENT:Bad_Rate')

# 1라운드: kim이 STAR를 산 뒤 관리자가 STAR 상장폐지 뉴스를 지정
kim.send('TRADE:BUY:STAR:10')
kim.expect('Success:TRADE:BUY:STAR')
admin.send('NEWS:EVENT:STAR:DELIST:감사의견 거절')
check('EVENT 예약', admin.expect('Success:NEWS:EVENT') == 'Success:NEWS:EVENT:1')

check('장 마감 후 속보', lee.expect('NEWS:BREAK') == 'NEWS:BREAK:STAR:DELIST:별빛게임즈 감사의견 거절')
check('시세에 상장폐지 반영', 'STAR=0' in lee.expect('MARKET:TICK:1'))
check('상장폐지 알림', lee.expect('MARKET:DELIST') == 'MARKET:DELIST:STAR:상장폐지 사유 발생')

kim.expect('GAME:OPEN:2')
kim.send('TRADE:ME')
me = kim.expect('Success:TRADE:ME')
check('보유 주식 소멸 (STAR 없음)', 'STAR' not in me, me)
kim.send('TRADE:BUY:STAR:1')
check('폐지 종목 주문 거절', kim.expect('Fail:TRADE:BUY') == 'Fail:TRADE:BUY:Delisted')

# 2~3라운드: 라운드별 규칙 확인 (게임 끝까지 받은 줄을 모아 라운드별로 나눈다)
def collect(c):
    out = []
    while not any(l.startswith('GAME:END') for l in out):
        got = c.lines(0.5)
        if not got and len(out) > 200:
            break
        out += got
    return out


def by_round(lines):
    rounds, cur = {}, None
    for l in lines:
        if l.startswith('GAME:OPEN:'):
            cur = int(l.split(':')[2])
        if cur:
            rounds.setdefault(cur, []).append(l)
    return rounds


kim_r, lee_r = by_round(collect(kim)), by_round(collect(lee))
ok_hint, ok_lines = True, True
for r in (2, 3):
    k, l = kim_r.get(r, []), lee_r.get(r, [])
    if r == 3:                                            # kim의 2라운드 줄은 위 expect에서 이미 읽어서 3라운드만 본다
        hints = [x for x in k + l if x.startswith('NEWS:HINT')]
        breaks = [x for x in l if x.startswith('NEWS:BREAK')]
        if breaks:                                        # 긴급 뉴스가 있으면 정확히 한 명만 같은 종목 힌트
            ok_hint &= len(hints) == 1 and hints[0].split(':')[2] == breaks[0].split(':')[2]
        else:
            ok_hint &= len(hints) == 0
    ok_lines &= sum(x.startswith('NEWS:REASON') for x in l) <= 1 and sum(x.startswith('NEWS:BRIEF') for x in l) <= 1
check('긴급 뉴스마다 한 명에게만 같은 종목 힌트', ok_hint, (kim_r, lee_r))
check('등락 뉴스·시황은 라운드당 최대 1줄씩', ok_lines)
brief = [x for x in sum(lee_r.values(), []) if x.startswith('NEWS:BRIEF')]
check('시황 형식 종목=변동률/키워드', all('=' in i and '/' in i for b in brief for i in b.split(':', 2)[2].split(',')), brief)
check('게임 종료', any(x.startswith('GAME:END') for x in lee_r.get(3, [])))

for c in (kim, lee, admin):
    c.send('CONN:QUIT')
    c.close()
summary()
