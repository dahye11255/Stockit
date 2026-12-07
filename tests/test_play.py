# tests/test_play.py — 메시지(귓속말·채팅·공지)·관리자·게임 진행 확인
# 서버를 짧은 설정으로 먼저 켜 두고 실행:
#   python server.py --rounds 2 --sec 2
#   python tests/test_play.py

from helper import TestClient, check, summary

kim = TestClient('kim')
lee = TestClient('lee')
park = TestClient('park')
admin = TestClient('admin')
for c in (kim, lee, park, admin):
    c.lines()

# MSG:TO — 1명 / 여러 명 / 없는 사람
kim.send('MSG:TO:lee:안녕: 콜론도 됩니다')
check('1:1 귓속말 전송', kim.lines() == ['Success:MSG:TO:1'])
check('lee만 받음', lee.lines() == ['MSG:TO:kim:lee:안녕: 콜론도 됩니다'] and park.lines() == [])

kim.send('MSG:TO:lee,park:같이 사요')
kim.lines()
check('여러 명에게 각각 전송',
      lee.lines() == ['MSG:TO:kim:lee,park:같이 사요'] and park.lines() == ['MSG:TO:kim:lee,park:같이 사요'])

kim.send('MSG:TO:lee,nobody:비밀')
check('없는 사람 포함 → 전체 실패', kim.lines() == ['Fail:MSG:TO:No_Such_User'] and lee.lines() == [])

# MSG:ALL — 방 채팅
lee.send('MSG:ALL:다들 뭐 사요?')
check('채팅은 본인 외 전원(관리자 포함)',
      kim.lines() == ['MSG:ALL:lee:다들 뭐 사요?'] and admin.lines() == ['MSG:ALL:lee:다들 뭐 사요?']
      and lee.lines() == ['Success:MSG:ALL'])
park.lines()

# 권한
kim.send('MSG:NOTICE:나도 공지')
check('플레이어의 관리자 명령 거절', kim.lines() == ['Fail:MSG:NOTICE:Not_Admin'])
admin.send('TRADE:BUY:HANB:1')
check('관리자의 주문 거절', admin.lines() == ['Fail:TRADE:BUY:Not_Player'])
admin.send('MSG:NOTICE:곧 시작합니다')
check('공지 전송', admin.lines() == ['Success:MSG:NOTICE:3'] and park.lines() == ['MSG:NOTICE:곧 시작합니다'])
kim.lines(); lee.lines()

# CONN:KICK — 강퇴
admin.send('CONN:KICK:park')
check('park 강퇴됨', 'CONN:KICKED:관리자에 의해 퇴장' in park.lines(0.5))
check('남은 사람에게 퇴장 알림', 'CONN:LEFT:park:2' in kim.lines(0.5))
lee.lines(); admin.lines()

# GAME:START — 권한·조건
lee.send('GAME:START')
check('방장 아닌 사람 시작 거절', lee.lines() == ['Fail:GAME:START:Not_Host'])
kim.send('GAME:START')
kim.expect('Success:GAME:START')
check('게임 시작 알림', lee.expect('GAME:START:2:2:').startswith('GAME:START'))
lee.expect('GAME:OPEN:1')

# TRADE — 주문
kim.send('TRADE:BUY:HANB:10')
check('매수 체결', kim.expect('Success:TRADE:BUY') == 'Success:TRADE:BUY:HANB:10:70000:300000')
check('남의 체결은 알리지 않음', not any(l.startswith('TRADE') for l in lee.lines(0.3) + admin.lines(0.1)))
kim.send('TRADE:BUY:HANB:100')
check('현금 부족', kim.expect('Fail:TRADE:BUY') == 'Fail:TRADE:BUY:No_Cash')
kim.send('TRADE:ME')
check('내 계좌 조회', kim.expect('Success:TRADE:ME').startswith('Success:TRADE:ME:300000:HANB*10:'))
admin.send('MARKET:PRICE')
check('관리자도 시세 조회 가능', admin.expect('Success:MARKET:PRICE').startswith('Success:MARKET:PRICE:1:HANB='))

# 라운드 진행
check('장 마감', lee.expect('GAME:CLOSE:1') == 'GAME:CLOSE:1')
check('시세 발표', lee.expect('MARKET:TICK:1:').startswith('MARKET:TICK:1:HANB='))
check('중간 순위', lee.expect('MARKET:RANK:1:').startswith('MARKET:RANK:1:'))
end = lee.expect('GAME:END', wait=6)
check('게임 종료 + 최종 순위', end.startswith('GAME:END:') and 'kim=' in end and 'lee=' in end, end)

for c in (kim, lee, admin):
    c.send('CONN:QUIT')
    c.close()
summary()
