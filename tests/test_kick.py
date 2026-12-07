# tests/test_kick.py — 강퇴 즉시 정리 · 재가입 · 방장 위임 · 게임 후 새 판
# 12/5 실행 로그에서 찾은 문제 재현: 강퇴된 사람이 2분 동안 남아 있어
#   ① 같은 ID로 재가입 불가(ID_Taken)  ② 방장이 안 넘어가 start 불가(Not_Host)
# 서버를 짧은 설정으로 먼저 켜 두고 실행:
#   python server.py --rounds 1 --sec 2
#   python tests/test_kick.py

from helper import TestClient, check, summary

admin = TestClient('admin')
c2 = TestClient('2')                 # 먼저 들어와서 방장
c1 = TestClient('1')
for c in (admin, c2, c1):
    c.lines()

# 강퇴: c2는 소켓을 닫지 않는다 (응답 없는 클라이언트 흉내)
admin.send('CONN:KICK:2')
check('강퇴 응답', 'Success:CONN:KICK:2' in admin.lines())
check('강퇴 알림', 'CONN:KICKED:관리자에 의해 퇴장' in c2.lines())
got = c1.lines()
check('남은 사람에게 즉시 퇴장 + 방장 위임', got == ['CONN:LEFT:2:1', 'CONN:HOST:1'], got)

# 새 접속자 3 + 강퇴된 ID 2로 바로 재가입
c3 = TestClient('3')
c2b = TestClient(hello=True)
c2b.send('CONN:ID:2')
check('강퇴된 ID로 즉시 재가입 가능', c2b.lines() == ['Success:CONN:ID:2:1000000'])
check('강퇴된 옛 소켓에는 아무것도 안 감', c2.lines() == [])
c1.lines(); c3.lines()

# 방장(1)이 바로 시작 가능
c3.send('GAME:START')
check('방장 아닌 사람은 거절', c3.lines() == ['Fail:GAME:START:Not_Host'])
c1.send('GAME:START')
check('넘겨받은 방장이 시작', c1.expect('Success:GAME:START') == 'Success:GAME:START')

# 1라운드 게임 끝 → 대기 상태로 돌아와 새 판 가능
end = c1.expect('GAME:END', wait=5)
c1.lines(0.5)
c4 = TestClient(hello=True)
c4.send('CONN:ID:4')
check('게임이 끝나면 새 사람도 가입 가능', c4.lines() == ['Success:CONN:ID:4:1000000'])
c1.send('GAME:START')
check('새 게임 시작', c1.expect('Success:GAME:START') == 'Success:GAME:START')
start = c4.expect('GAME:START:')
check('새 게임은 초기 시세로 시작', 'HANB=70000' in start, start)

# 게임 중 강퇴 → 그 사람은 게임에서 빠진다 (12/7 로그: 강퇴된 2를 얼릴 수 있었고 1등까지 함)
c1.expect('GAME:OPEN:1')
admin.lines()
admin.send('CONN:KICK:4')
admin.expect('Success:CONN:KICK')
c1.send('TRADE:FREEZE:4')
check('강퇴된 사람은 방해 대상 아님', c1.expect('Fail:TRADE:FREEZE') == 'Fail:TRADE:FREEZE:No_Such_User')
end = c1.expect('GAME:END', wait=5)
check('강퇴된 사람은 최종 순위에서 빠짐', '4=' not in end and '1=' in end, end)

for c in (admin, c1, c2b, c3):
    c.send('CONN:QUIT')
    c.close()
c2.close()
summary()
