# server.py — StockBattle 서버 (1단계: 접속·메시지 경계·ID 등록·방장·종료)
# 구조는 수업 7_Server_Pro와 같다: accept 스레드 + 클라이언트마다 스레드 1개.

from socket import *
from threading import Thread, Lock
from protocol import PORT, SEP, BUFSIZE, MAX_LINE, send_line

INIT_CASH = 1_000_000

lock = Lock()        # 아래 공유 데이터는 반드시 lock 안에서만 바꾼다
clients = {}         # {ID: 소켓} — dict는 들어온 순서를 기억한다
host_id = None       # 방장 ID (첫 접속자)
state = 'WAITING'    # WAITING(대기) → RUNNING(진행) → ENDED(종료)


def find_id(cs):
    # 소켓으로 등록된 ID를 찾는다. (lock 안에서 호출)
    for cid, s in clients.items():
        if s is cs:
            return cid
    return None


def broadcast(targets, *fields):
    # 여러 소켓에 같은 줄을 보낸다. 한 명이 실패해도 나머지에게는 계속 보낸다.
    for s in targets:
        try:
            send_line(s, *fields)
        except OSError:
            pass


def remove_client(cs):
    # 어떻게 끝나든 정리는 여기 한 곳에서 한다.
    global host_id
    new_host = None
    with lock:
        cid = find_id(cs)
        if cid is not None:
            del clients[cid]
            if cid == host_id:                       # 방장이 나가면
                host_id = next(iter(clients), None)  # 다음으로 먼저 들어온 사람에게 위임
                new_host = host_id
        targets = list(clients.values())
        count = len(clients)
    try:
        cs.close()
    except OSError:
        pass
    if cid is not None:
        print(f'퇴장: {cid} (남은 인원 {count})')
        broadcast(targets, 'PLAYER', 'LEFT', cid, count)
        if new_host is not None:
            broadcast(targets, 'PLAYER', 'HOST', new_host)


def handle_id(cs, tokens):
    # ID:kim → 등록. 첫 접속자는 방장이 된다.
    global host_id
    if len(tokens) != 2 or not tokens[1] or ' ' in tokens[1]:
        send_line(cs, 'Fail', 'ID', 'Bad_Format')
        return
    name = tokens[1]
    with lock:
        if find_id(cs) is not None:
            reason = 'Already_Reg'
        elif state != 'WAITING':
            reason = 'Game_Running'
        elif name in clients:
            reason = 'ID_Taken'
        else:
            reason = None
            clients[name] = cs
            if host_id is None:
                host_id = name
            is_host = (host_id == name)
            others = [s for s in clients.values() if s is not cs]
            count = len(clients)
    # 전송은 lock 밖에서
    if reason:
        send_line(cs, 'Fail', 'ID', reason)
        return
    print(f'등록: {name} (현재 {count}명{", 방장" if is_host else ""})')
    send_line(cs, 'Success', 'ID', name, INIT_CASH)
    if is_host:
        send_line(cs, 'PLAYER', 'HOST', name)
    broadcast(others, 'PLAYER', 'JOIN', name, count)


def msg_proc(cs, line):
    # 한 줄을 처리한다. False를 돌려주면 이 클라이언트와의 통신을 끝낸다.
    if not line:
        return True
    tokens = line.split(SEP)
    code = tokens[0].upper()

    if code == 'ID':
        handle_id(cs, tokens)
    elif code == 'QUIT':
        return False                     # 실제 정리는 remove_client가 한다
    else:
        with lock:
            registered = find_id(cs) is not None
        if not registered:
            send_line(cs, 'Fail', code, 'Need_ID')
        else:
            send_line(cs, 'Fail', code, 'Unknown_Command')   # 나머지 명령은 다음 단계에서 추가
    return True


def client_com(cs):
    # 클라이언트 한 명 전담 스레드: recv → 버퍼 → '\n' 단위로 잘라 처리
    buf = b''
    try:
        while True:
            data = cs.recv(BUFSIZE)
            if not data:                                  # 상대가 연결을 닫음
                break
            buf += data
            if len(buf) > MAX_LINE and b'\n' not in buf:  # 줄바꿈 없는 긴 데이터 = 비정상
                print('비정상 데이터로 연결 종료')
                break
            running = True
            while b'\n' in buf:                           # 완성된 줄만 하나씩 꺼낸다
                line, buf = buf.split(b'\n', 1)
                if not msg_proc(cs, line.decode().strip()):
                    running = False
                    break
            if not running:
                break
    except (OSError, UnicodeDecodeError) as e:
        print('연결 오류:', e)
    finally:
        remove_client(cs)


def client_acpt(server_sock):
    # 접속을 받을 때마다 그 클라이언트 전용 스레드를 만든다.
    while True:
        try:
            cs, addr = server_sock.accept()
        except OSError:
            break
        print('연결 수락:', addr)
        Thread(target=client_com, args=(cs,), daemon=True).start()


if __name__ == '__main__':
    server_sock = socket(AF_INET, SOCK_STREAM)
    server_sock.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    server_sock.bind(('', PORT))
    server_sock.listen(10)
    print(f'StockBattle 서버 대기 중 (포트 {PORT}) — 엔터를 누르면 종료')

    Thread(target=client_acpt, args=(server_sock,), daemon=True).start()
    input()

    with lock:
        socks = list(clients.values())
    for s in socks:
        try:
            s.shutdown(SHUT_RDWR)
            s.close()
        except OSError:
            pass
    server_sock.close()
    print('서버 종료')
