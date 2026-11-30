# tests/test_step1.py — 1단계 자동 확인 (서버를 먼저 켜 두고 실행)
# 확인하는 것: 등록·방장·입장 알림, 중복 ID, 메시지 경계(쪼개 보내기/붙여 보내기), 오류 응답, 퇴장·방장 위임

import os
import sys
import time
from socket import *

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from protocol import HOST, PORT

received = {}


def connect():
    s = socket(AF_INET, SOCK_STREAM)
    s.connect((HOST, PORT))
    s.settimeout(0.5)
    return s


def read_all(s):
    # 잠깐 기다렸다가 지금까지 온 줄을 전부 읽는다.
    time.sleep(0.3)
    data = b''
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    except timeout:
        pass
    return [l for l in data.decode().split('\n') if l]


def check(name, got, expected):
    ok = got == expected
    print(('통과' if ok else '실패'), name)
    if not ok:
        print('   기대:', expected)
        print('   실제:', got)
    return ok


results = []

kim = connect()
kim.sendall(b'ID:kim\n')
results.append(check('kim 등록 + 방장', read_all(kim), ['Success:ID:kim:1000000', 'PLAYER:HOST:kim']))

# 메시지 경계: 한 줄을 두 번에 나눠 보낸다
lee = connect()
lee.sendall(b'ID:l')
time.sleep(0.2)
lee.sendall(b'ee\n')
results.append(check('쪼개 보낸 ID:lee 등록', read_all(lee), ['Success:ID:lee:1000000']))
results.append(check('kim이 입장 알림 받음', read_all(kim), ['PLAYER:JOIN:lee:2']))

# 메시지 경계: 두 줄을 한 번에 보낸다
lee.sendall(b'HELLO\nBUY:HANB:10\n')
results.append(check('붙여 보낸 두 줄을 각각 처리', read_all(lee),
                     ['Fail:HELLO:Unknown_Command', 'Fail:BUY:Unknown_Command']))

dup = connect()
dup.sendall(b'ID:kim\n')
results.append(check('중복 ID 거절', read_all(dup), ['Fail:ID:ID_Taken']))
dup.sendall(b'ME\n')
results.append(check('등록 전 명령 거절', read_all(dup), ['Fail:ME:Need_ID']))
dup.close()

# 방장 kim이 나가면 lee에게 위임
kim.sendall(b'QUIT:kim\n')
results.append(check('퇴장 알림 + 방장 위임', read_all(lee), ['PLAYER:LEFT:kim:1', 'PLAYER:HOST:lee']))

lee.sendall(b'QUIT:lee\n')
lee.close()
kim.close()
print(f'\n{sum(results)}/{len(results)} 통과')
