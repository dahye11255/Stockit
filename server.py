# server.py — StockBattle 서버 (테스트 버전)
# 실행: python server.py [--rounds 12] [--sec 10] [--admin-pw admin1234]
#
# 구조: accept 스레드 + 클라이언트마다 스레드 1개 + 라운드를 진행하는 게임 스레드 1개.
# 공유 데이터는 lock 하나로 보호하고, 전송은 항상 lock 밖에서 한다.

import argparse
import logging
import time
from socket import *
from threading import Thread, Lock

from protocol import PORT, SEP, BUFSIZE, MAX_LINE, VERSION, make_line
from game import Game, INIT_CASH

MIN_PLAYERS = 2
ROUNDS = 12          # 실행 인자로 바꿀 수 있음
ROUND_SEC = 10
ADMIN_PW = 'admin1234'

log = logging.getLogger('sbp')

# ── 공유 데이터 (반드시 lock 안에서만 읽고 바꾼다) ──
lock = Lock()
clients = {}         # 플레이어 {ID: 소켓} — 들어온 순서를 기억한다
admin_sock = None    # 관리자 소켓 (한 명)
hello_ok = set()     # 버전 확인(HELLO)을 마친 소켓
host_id = None       # 방장 ID
game = Game()        # 계좌·시세·게임 상태


# ── 보내기 ──────────────────────────────────────────

def name_of(cs):
    # 소켓 → 이름 (플레이어 ID, 'admin', 등록 전이면 '?')  (lock 안에서 호출)
    if cs is admin_sock:
        return 'admin'
    for cid, s in clients.items():
        if s is cs:
            return cid
    return '?'


def send(cs, *fields):
    # 한 소켓에 한 줄 보내고 로그에 남긴다.
    line = make_line(*fields)
    try:
        cs.sendall(line)
    except OSError:
        return
    log.info('SEND %-8s %s', who_cache.get(cs, '?'), line.decode().rstrip())


def broadcast(targets, *fields):
    # targets = [(이름, 소켓), ...] — 공지도 시세도 소켓마다 하나씩 보낸다.
    line = make_line(*fields)
    for _, s in targets:
        try:
            s.sendall(line)
        except OSError:
            pass                     # 한 명이 실패해도 나머지에게는 계속 보낸다
    if targets:
        names = ','.join(n for n, _ in targets)
        log.info('SEND %-8s %s', names, line.decode().rstrip())


who_cache = {}       # 소켓 → 이름 (로그 출력용, lock 없이 읽기 위해 따로 둔다)


def everyone(exclude=None):
    # 플레이어 전원 + 관리자 (lock 안에서 호출)
    out = [(n, s) for n, s in clients.items() if s is not exclude]
    if admin_sock is not None and admin_sock is not exclude:
        out.append(('admin', admin_sock))
    return out


# ── 접속·등록 ───────────────────────────────────────

def handle_hello(cs, tokens):
    # HELLO:SBP/1.0 — 버전이 다르면 연결을 끊는다(False).
    if len(tokens) == 2 and tokens[1] == VERSION:
        with lock:
            hello_ok.add(cs)
        send(cs, 'Success', 'HELLO', VERSION)
        return True
    send(cs, 'Fail', 'HELLO', 'Version_Mismatch')
    return False


def handle_id(cs, tokens):
    global host_id
    if len(tokens) != 2 or not tokens[1] or ' ' in tokens[1] or ',' in tokens[1] or tokens[1] == 'admin':
        send(cs, 'Fail', 'ID', 'Bad_Format')
        return
    name = tokens[1]
    with lock:
        if name_of(cs) != '?':
            reason = 'Already_Reg'
        elif game.state != 'WAITING':
            reason = 'Game_Running'
        elif name in clients:
            reason = 'ID_Taken'
        else:
            reason = None
            clients[name] = cs
            who_cache[cs] = name
            game.add_player(name)
            if host_id is None:
                host_id = name
            is_host = host_id == name
            count = len(clients)
            targets = everyone(exclude=cs)
    if reason:
        send(cs, 'Fail', 'ID', reason)
        return
    send(cs, 'Success', 'ID', name, INIT_CASH)
    if is_host:
        send(cs, 'PLAYER', 'HOST', name)
    broadcast(targets, 'PLAYER', 'JOIN', name, count)


def handle_admin(cs, tokens):
    global admin_sock
    with lock:
        if len(tokens) != 2 or tokens[1] != ADMIN_PW:
            reason = 'Wrong_Password'
        elif name_of(cs) != '?':
            reason = 'Already_Reg'
        elif admin_sock is not None:
            reason = 'Already_Admin'
        else:
            reason = None
            admin_sock = cs
            who_cache[cs] = 'admin'
    if reason:
        send(cs, 'Fail', 'ADMIN', reason)
    else:
        send(cs, 'Success', 'ADMIN')


def remove_client(cs):
    # 어떻게 끝나든 정리는 여기 한 곳에서 한다.
    global host_id, admin_sock
    name, new_host, targets, count = None, None, [], 0
    with lock:
        hello_ok.discard(cs)
        who_cache.pop(cs, None)
        if cs is admin_sock:
            admin_sock = None
            name = 'admin'
        else:
            for cid, s in list(clients.items()):
                if s is cs:
                    name = cid
                    del clients[cid]
                    if game.state == 'WAITING':          # 시작 전이면 계좌도 지운다
                        game.accounts.pop(cid, None)
                    if cid == host_id:                   # 방장이 나가면 다음 사람에게 위임
                        host_id = next(iter(clients), None)
                        new_host = host_id
            targets = everyone()
            count = len(clients)
    try:
        cs.close()
    except OSError:
        pass
    log.info('퇴장 %s', name or '(미등록)')
    if name and name != 'admin':
        broadcast(targets, 'PLAYER', 'LEFT', name, count)
        if new_host:
            broadcast(targets, 'PLAYER', 'HOST', new_host)


# ── 게임 ────────────────────────────────────────────

def handle_start(cs, me):
    with lock:
        if me != host_id:
            reason = 'Not_Host'
        elif game.state != 'WAITING':
            reason = 'Game_Running'
        elif len(clients) < MIN_PLAYERS:
            reason = 'Not_Enough_Players'
        else:
            reason = None
            game.state = 'RUNNING'
    if reason:
        send(cs, 'Fail', 'START', reason)
        return
    send(cs, 'Success', 'START')
    Thread(target=game_loop, daemon=True).start()


def game_loop():
    # 게임 스레드: 장 열림 → sleep → (lock 안에서) 장 마감 + 시세 계산 → 발표 → 반복
    with lock:
        targets = everyone()
        prices = game.market.price_text()
    broadcast(targets, 'GAME', 'START', ROUNDS, ROUND_SEC, prices)

    for n in range(1, ROUNDS + 1):
        with lock:
            game.round_no = n
            game.market_open = True
            targets = everyone()
        broadcast(targets, 'ROUND', 'OPEN', n, ROUND_SEC)

        time.sleep(ROUND_SEC)

        with lock:                                # 마감과 시세 계산을 한 번에 → 경계가 정확해진다
            game.market_open = False
            rates, halted = game.market.next_prices()
            tick = game.market.price_text()
            top3 = game.ranking_text(top=3)
            targets = everyone()
        broadcast(targets, 'ROUND', 'CLOSE', n)
        broadcast(targets, 'TICK', n, tick)
        for code in sorted(halted):
            broadcast(targets, 'HALT', code, n + 1)
        broadcast(targets, 'RANK', n, top3)

    with lock:
        game.state = 'ENDED'
        final = game.ranking_text()
        targets = everyone()
    broadcast(targets, 'GAME', 'END', final)      # 정산(SETTLE)은 다음 단계에서 추가


def handle_order(cs, me, code, tokens):
    # BUY:HANB:10 / SELL:HANB:5
    if len(tokens) != 3:
        send(cs, 'Fail', code, 'Bad_Format')
        return
    stock = tokens[1].upper()
    try:
        qty = int(tokens[2])
    except ValueError:
        send(cs, 'Fail', code, 'Bad_Format')
        return
    with lock:
        if code == 'BUY':
            ok, result = game.buy(me, stock, qty)
        else:
            ok, result = game.sell(me, stock, qty)
        targets = everyone(exclude=cs)
    if not ok:
        send(cs, 'Fail', code, result)
        return
    price, cash = result
    send(cs, 'Success', code, stock, qty, price, cash)
    broadcast(targets, 'TRADE', me, code, stock, qty, price)


def handle_query(cs, me, code):
    # PRICE / ME / RANK — 조회만 한다.
    with lock:
        if code == 'PRICE':
            fields = (game.round_no, game.market.price_text())
        elif code == 'ME':
            acc = game.accounts[me]
            fields = (acc.cash, acc.holdings_text(), acc.value(game.market.prices))
        else:
            fields = (game.ranking_text(),)
    send(cs, 'Success', code, *fields)


# ── 통신 (귓속말·채팅·공지·강퇴) ─────────────────────

def handle_to(cs, me, line):
    # TO:lee:내용  /  TO:lee,park:내용 — 지정한 사람들 소켓에 하나씩 보낸다.
    parts = line.split(SEP, 2)                     # 내용에 ':'가 있어도 되도록 두 번만 자른다
    if len(parts) != 3 or not parts[1] or not parts[2]:
        send(cs, 'Fail', 'TO', 'Bad_Format')
        return
    names = list(dict.fromkeys(n for n in parts[1].split(',') if n))   # 중복 제거, 순서 유지
    with lock:
        missing = [n for n in names if n not in clients]
        targets = [(n, clients[n]) for n in names if n in clients]
    if missing or not names:
        send(cs, 'Fail', 'TO', 'No_Such_User')     # 한 명이라도 없으면 아무에게도 안 보낸다
        return
    broadcast(targets, 'TO', me, ','.join(names), parts[2])
    send(cs, 'Success', 'TO', len(targets))


def handle_chat(cs, me, line):
    parts = line.split(SEP, 1)
    if len(parts) != 2 or not parts[1]:
        send(cs, 'Fail', 'CHAT', 'Bad_Format')
        return
    with lock:
        targets = everyone(exclude=cs)
    broadcast(targets, 'CHAT', me, parts[1])
    send(cs, 'Success', 'CHAT')


def handle_notice(cs, line):
    parts = line.split(SEP, 1)
    if len(parts) != 2 or not parts[1]:
        send(cs, 'Fail', 'NOTICE', 'Bad_Format')
        return
    with lock:
        targets = list(clients.items())
    broadcast(targets, 'NOTICE', parts[1])
    send(cs, 'Success', 'NOTICE', len(targets))


def handle_kick(cs, tokens):
    if len(tokens) != 2:
        send(cs, 'Fail', 'KICK', 'Bad_Format')
        return
    with lock:
        target = clients.get(tokens[1])
    if target is None:
        send(cs, 'Fail', 'KICK', 'No_Such_User')
        return
    send(target, 'KICKED', '관리자에 의해 퇴장')
    try:
        target.shutdown(SHUT_RDWR)                 # 그 사람 스레드의 recv가 끝나며 remove_client가 정리
    except OSError:
        pass
    send(cs, 'Success', 'KICK', tokens[1])


# ── 메시지 처리 ─────────────────────────────────────

PLAYER_CMDS = {'START', 'BUY', 'SELL', 'PRICE', 'ME', 'RANK'}
ADMIN_CMDS = {'NOTICE', 'KICK'}
COMMON_CMDS = {'TO', 'CHAT'}


def msg_proc(cs, line):
    # 한 줄을 처리한다. False를 돌려주면 이 클라이언트와의 통신을 끝낸다.
    if not line:
        return True
    log.info('RECV %-8s %s', who_cache.get(cs, '?'), line)
    tokens = line.split(SEP)
    code = tokens[0].upper()

    if code == 'HELLO':
        return handle_hello(cs, tokens)
    with lock:
        hello = cs in hello_ok
        me = name_of(cs)
    if not hello:
        send(cs, 'Fail', code, 'Need_Hello')
    elif code == 'ID':
        handle_id(cs, tokens)
    elif code == 'ADMIN':
        handle_admin(cs, tokens)
    elif code == 'QUIT':
        return False                              # 실제 정리는 remove_client
    elif code not in PLAYER_CMDS | ADMIN_CMDS | COMMON_CMDS:
        send(cs, 'Fail', code, 'Unknown_Command')
    elif me == '?':
        send(cs, 'Fail', code, 'Need_ID')
    elif code in ADMIN_CMDS and me != 'admin':
        send(cs, 'Fail', code, 'Not_Admin')
    elif code in PLAYER_CMDS and me == 'admin':
        send(cs, 'Fail', code, 'Not_Player')
    elif code == 'START':
        handle_start(cs, me)
    elif code in ('BUY', 'SELL'):
        handle_order(cs, me, code, tokens)
    elif code in ('PRICE', 'ME', 'RANK'):
        handle_query(cs, me, code)
    elif code == 'TO':
        handle_to(cs, me, line)
    elif code == 'CHAT':
        handle_chat(cs, me, line)
    elif code == 'NOTICE':
        handle_notice(cs, line)
    elif code == 'KICK':
        handle_kick(cs, tokens)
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
                log.info('비정상 데이터로 연결 종료')
                break
            running = True
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1)
                if not msg_proc(cs, line.decode().strip()):
                    running = False
                    break
            if not running:
                break
    except (OSError, UnicodeDecodeError) as e:
        log.info('연결 오류: %s', e)
    finally:
        remove_client(cs)


def client_acpt(server_sock):
    while True:
        try:
            cs, addr = server_sock.accept()
        except OSError:
            break
        log.info('연결 수락 %s:%s', *addr)
        Thread(target=client_com, args=(cs,), daemon=True).start()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='StockBattle 서버')
    ap.add_argument('--rounds', type=int, default=ROUNDS, help='라운드 수 (기본 12)')
    ap.add_argument('--sec', type=int, default=ROUND_SEC, help='라운드 길이 초 (기본 10)')
    ap.add_argument('--admin-pw', default=ADMIN_PW, help='관리자 비밀번호 (기본 admin1234)')
    args = ap.parse_args()
    ROUNDS, ROUND_SEC, ADMIN_PW = args.rounds, args.sec, args.admin_pw

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', datefmt='%H:%M:%S',
                        handlers=[logging.FileHandler('server.log', encoding='utf-8'),
                                  logging.StreamHandler()])

    server_sock = socket(AF_INET, SOCK_STREAM)
    server_sock.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    server_sock.bind(('', PORT))
    server_sock.listen(10)
    log.info('StockBattle 서버 시작 (포트 %d, %s, %d라운드 x %d초) — 엔터를 누르면 종료',
             PORT, VERSION, ROUNDS, ROUND_SEC)

    Thread(target=client_acpt, args=(server_sock,), daemon=True).start()
    input()

    with lock:
        socks = [s for _, s in everyone()]
    for s in socks:
        try:
            s.shutdown(SHUT_RDWR)
            s.close()
        except OSError:
            pass
    server_sock.close()
    log.info('서버 종료')
