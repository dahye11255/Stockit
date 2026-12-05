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

# 3라운드: 뉴스 확정 + 플레이어 한 명에게만 힌트
lee.expect('GAME:OPEN:3', wait=5)
kim.expect('GAME:OPEN:3', wait=5)
got_kim = [l for l in kim.lines(0.5) if l.startswith('NEWS:HINT')]
got_lee = [l for l in lee.lines(0.5) if l.startswith('NEWS:HINT')]
check('힌트는 정확히 한 명만', len(got_kim) + len(got_lee) == 1, (got_kim, got_lee))
check('관리자는 힌트 안 받음', not any(l.startswith('NEWS:HINT') for l in admin.lines(0.1)))
hinted = (got_kim + got_lee)[0].split(':')[2]
brk = lee.expect('NEWS:BREAK', wait=5)
check('3라운드 속보 = 힌트 종목', brk.split(':')[2] == hinted, (hinted, brk))
check('게임 종료', lee.expect('GAME:END', wait=5).startswith('GAME:END:'))

for c in (kim, lee, admin):
    c.send('CONN:QUIT')
    c.close()
summary()
