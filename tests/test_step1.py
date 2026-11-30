# tests/test_step1.py — 접속·버전·등록·메시지 경계 확인
# 서버를 먼저 켜 두고 실행:  python tests/test_step1.py

from helper import TestClient, check, summary

# 버전 확인
c = TestClient(hello=False)
c.send('ID:kim')
check('HELLO 전 명령 거절', 'Fail:ID:Need_Hello' in c.lines())
c.send('HELLO:SBP/9.9')
check('버전 불일치 → 거절 후 연결 종료', 'Fail:HELLO:Version_Mismatch' in c.lines())
c.close()

# 등록 + 방장
kim = TestClient()
kim.send('ID:kim')
got = kim.lines()
check('kim 등록 + 방장', got == ['Success:ID:kim:1000000', 'PLAYER:HOST:kim'], got)

# 메시지 경계: 한 줄을 두 번에 나눠 보내기
lee = TestClient()
lee.sock.sendall(b'ID:l')
lee.lines(0.2)
lee.sock.sendall(b'ee\n')
check('쪼개 보낸 ID:lee 등록', lee.lines() == ['Success:ID:lee:1000000'])
check('kim이 입장 알림 받음', kim.lines() == ['PLAYER:JOIN:lee:2'])

# 메시지 경계: 두 줄을 한 번에 보내기
lee.sock.sendall(b'HELLO2\nBUY:HANB:10\n')
got = lee.lines()
check('붙여 보낸 두 줄을 각각 처리', got == ['Fail:HELLO2:Unknown_Command', 'Fail:BUY:Not_Running'], got)

dup = TestClient()
dup.send('ID:kim')
check('중복 ID 거절', dup.lines() == ['Fail:ID:ID_Taken'])
dup.send('ME')
check('등록 전 명령 거절', dup.lines() == ['Fail:ME:Need_ID'])
dup.close()

# 방장이 나가면 위임
kim.send('QUIT:kim')
got = lee.lines()
check('퇴장 알림 + 방장 위임', got == ['PLAYER:LEFT:kim:1', 'PLAYER:HOST:lee'], got)

lee.send('QUIT:lee')
lee.close()
kim.close()
summary()
