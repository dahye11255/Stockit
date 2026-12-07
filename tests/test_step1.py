# tests/test_step1.py — 접속·버전·등록·메시지 경계·문법 오류 확인
# 서버를 먼저 켜 두고 실행:  python tests/test_step1.py

from helper import TestClient, check, summary

# 버전 확인
c = TestClient(hello=False)
c.send('CONN:ID:kim')
check('HELLO 전 명령 거절', 'Fail:CONN:ID:Need_Hello' in c.lines())
c.send('CONN:HELLO:SBP/9.9')
check('버전 불일치 → 거절 후 연결 종료', 'Fail:CONN:HELLO:Version_Mismatch' in c.lines())
c.close()

# 등록 + 방장
kim = TestClient()
kim.send('CONN:ID:kim')
got = kim.lines()
check('kim 등록 + 방장', got == ['Success:CONN:ID:kim:1000000', 'CONN:HOST:kim'], got)
kim.send('CONN:ID:kim2')
check('이미 등록한 사람의 재등록 거절', kim.lines() == ['Fail:CONN:ID:Already_Reg'])

# 메시지 경계: 한 줄을 두 번에 나눠 보내기
lee = TestClient()
lee.sock.sendall(b'CONN:ID:l')
lee.lines(0.2)
lee.sock.sendall(b'ee\n')
check('쪼개 보낸 CONN:ID:lee 등록', lee.lines() == ['Success:CONN:ID:lee:1000000'])
check('kim이 입장 알림 받음', kim.lines() == ['CONN:JOIN:lee:2'])

# 메시지 경계: 두 줄을 한 번에 보내기
lee.sock.sendall(b'HELLO2\nTRADE:BUY:HANB:10\n')
got = lee.lines()
check('붙여 보낸 두 줄을 각각 처리', got == ['Fail:HELLO2:-:Unknown_Command', 'Fail:TRADE:BUY:Not_Running'], got)

# 문법 오류: 없는 동작 / 인자 개수
lee.send('TRADE:STEAL:HANB:10')
check('카테고리는 맞고 동작이 없음', lee.lines() == ['Fail:TRADE:STEAL:Unknown_Command'])
lee.send('TRADE:BUY:HANB')
check('인자 개수 틀림', lee.lines() == ['Fail:TRADE:BUY:Bad_Format'])
lee.send('trade:me')
check('소문자로 보내도 처리', lee.lines()[0].startswith('Success:TRADE:ME:1000000'))

lee.send('MSG:ALL:' + 'x' * 201)
check('200자 넘는 본문 거절', lee.lines() == ['Fail:MSG:ALL:Too_Long'])
lee.send('MSG:ALL:' + 'x' * 200)
check('200자까지는 전송', lee.lines() == ['Success:MSG:ALL'])
kim.lines()
lee.sock.sendall(b'\xff\xfe\n')
check('깨진 바이트에도 연결 유지', lee.lines()[0].endswith('Unknown_Command'))

dup = TestClient()
dup.send('CONN:ID:kim')
check('중복 ID 거절', dup.lines() == ['Fail:CONN:ID:ID_Taken'])
dup.send('CONN:ID:a=b')
check('구분자 들어간 ID 거절', dup.lines() == ['Fail:CONN:ID:Bad_Format'])
dup.send('TRADE:ME')
check('등록 전 명령 거절', dup.lines() == ['Fail:TRADE:ME:Need_ID'])
dup.close()

# 방장이 나가면 위임
kim.send('CONN:QUIT')
got = lee.lines()
check('퇴장 알림 + 방장 위임', got == ['CONN:LEFT:kim:1', 'CONN:HOST:lee'], got)

lee.send('CONN:QUIT')
lee.close()
kim.close()
summary()
