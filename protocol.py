# protocol.py — SBP(StockBattle Protocol) 공용 정의
# 서버와 클라이언트가 같은 약속을 쓰도록 상수와 전송 함수를 한 곳에 모은다.

VERSION = 'SBP/1.0'  # 프로토콜 버전 — 접속 첫 메시지 HELLO:SBP/1.0 으로 확인한다
HOST = '127.0.0.1'   # 클라이언트가 접속할 서버 주소 (같은 컴퓨터)
PORT = 5000
SEP = ':'            # 필드 구분자
BUFSIZE = 1024       # recv 한 번에 받을 최대 바이트
MAX_LINE = 4096      # '\n' 없이 이만큼 쌓이면 비정상 데이터로 보고 연결을 끊는다


def make_line(*fields):
    # 필드들을 ':'로 잇고 끝에 '\n'을 붙인 바이트로 만든다.  예) BUY:HANB:10\n
    return (SEP.join(str(f) for f in fields) + '\n').encode()


def send_line(sock, *fields):
    # 한 줄(메시지 하나)을 끝까지 보낸다.
    sock.sendall(make_line(*fields))
