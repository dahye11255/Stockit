# tests/helper.py — 테스트용 간단 클라이언트 (서버를 먼저 켜 두고 사용)
import os
import sys
import time
from socket import *

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from protocol import HOST, PORT, VERSION


class TestClient:
    def __init__(self, name=None, hello=True):
        self.sock = socket(AF_INET, SOCK_STREAM)
        self.sock.connect((HOST, PORT))
        self.sock.settimeout(0.2)
        self.buf = b''
        self.pending = []
        if hello:
            self.send(f'CONN:HELLO:{VERSION}')
            self.expect('Success:CONN:HELLO')
        if name == 'admin':
            self.send('CONN:ADMIN:admin1234')
            self.expect('Success:CONN:ADMIN')
        elif name:
            self.send(f'CONN:ID:{name}')
            self.expect(f'Success:CONN:ID:{name}')

    def send(self, text):
        self.sock.sendall((text + '\n').encode())

    def lines(self, wait=0.3):
        # wait초 동안 들어온 줄을 모두 돌려준다. (expect가 남겨 둔 줄부터)
        end = time.time() + wait
        out, self.pending = self.pending, []
        while time.time() < end:
            try:
                data = self.sock.recv(4096)
                if not data:
                    break
                self.buf += data
            except timeout:
                pass
            while b'\n' in self.buf:
                line, self.buf = self.buf.split(b'\n', 1)
                out.append(line.decode())
        return out

    def expect(self, prefix, wait=3.0):
        # prefix로 시작하는 줄이 올 때까지 기다린다. 그 사이 다른 줄은 버린다.
        end = time.time() + wait
        while time.time() < end:
            got = self.lines(0.1)
            for i, line in enumerate(got):
                if line.startswith(prefix):
                    self.pending = got[i + 1:]          # 뒤에 온 줄은 다음 읽기를 위해 남겨 둔다
                    return line
        raise AssertionError(f'{prefix!r} 로 시작하는 메시지가 오지 않음')

    def close(self):
        self.sock.close()


results = []


def check(name, cond, detail=''):
    results.append(bool(cond))
    print(('통과' if cond else '실패'), name, '' if cond else f'  → {detail}')


def summary():
    print(f'\n{sum(results)}/{len(results)} 통과')
