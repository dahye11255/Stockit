# client.py — StockBattle 클라이언트 (1단계: 연결·ID 등록·수신 스레드·종료)
# 구조는 수업 7_Client_pro와 같다: 메인(입력·전송) + 수신 스레드(출력).
# 1단계에서는 입력한 줄을 그대로 서버에 보낸다(프로토콜 테스트용).

import sys
from socket import *
from threading import Thread, Event
from protocol import HOST, PORT, SEP, BUFSIZE, send_line

stop = Event()   # 어느 쪽이든 끝나면 set → 다른 쪽도 종료


def show(line):
    # 서버 메시지를 화면에 표시한다. (6단계에서 보기 좋게 바꾼다)
    print('<', line)


def receiver(sock):
    buf = b''
    try:
        while not stop.is_set():
            data = sock.recv(BUFSIZE)
            if not data:
                print('\n서버와 연결이 끊어졌습니다. 엔터를 누르면 종료됩니다.')
                break
            buf += data
            while b'\n' in buf:                 # 서버와 같은 방식으로 줄 단위 분리
                line, buf = buf.split(b'\n', 1)
                show(line.decode().strip())
    except OSError:
        if not stop.is_set():
            print('\n수신 오류. 엔터를 누르면 종료됩니다.')
    stop.set()


if __name__ == '__main__':
    my_id = input('내 ID 입력: ').strip()
    while not my_id or SEP in my_id or ' ' in my_id:
        my_id = input('ID에는 공백과 ":"를 쓸 수 없습니다. 다시 입력: ').strip()

    server_host = sys.argv[1] if len(sys.argv) > 1 else HOST   # 다른 PC 서버면 IP를 인자로
    sock = socket(AF_INET, SOCK_STREAM)
    try:
        sock.connect((server_host, PORT))
    except OSError:
        print('서버에 연결할 수 없습니다.')
        sys.exit()

    send_line(sock, 'ID', my_id)
    Thread(target=receiver, args=(sock,), daemon=True).start()
    print('입력한 줄을 그대로 서버로 보냅니다(테스트용). q = 종료')

    while not stop.is_set():
        try:
            msg = input()
        except EOFError:
            break
        if stop.is_set():
            break
        if msg in ('q', 'Q'):
            send_line(sock, 'QUIT', my_id)
            break
        if msg:
            sock.sendall((msg + '\n').encode())

    stop.set()
    sock.close()
    print('종료')
