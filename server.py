# server.py — StockBattle 서버 (테스트 버전)
# 실행: python server.py [--rounds 12] [--sec 10] [--admin-pw admin1234]
#
# 구조: accept 스레드 + 클라이언트마다 스레드 1개 + 라운드를 진행하는 게임 스레드 1개.
# 공유 데이터는 lock 하나로 보호하고, 전송은 항상 lock 밖에서 한다.
#
# 요청 처리 순서 (msg_proc)
#   ① 문법 해석: 카테고리:동작:인자 → protocol.parse_request
#   ② 버전 확인 여부 → ③ 형식 오류 → ④ 권한(누가 보낼 수 있는지) → ⑤ HANDLERS 표에서 처리 함수 실행

import argparse
import logging
import sys
import news as newsmod
import time
from socket import *
from threading import Thread, Lock

from protocol import PORT, MAX_LINE, BUFSIZE, VERSION, REQUESTS, MAX_ID, ID_BANNED, make_line, parse_request
from game import Game, INIT_CASH

MIN_PLAYERS = 2
ROUNDS = 12          # 실행 인자로 바꿀 수 있음
ROUND_SEC = 10
ADMIN_PW = 'admin1234'
SEED = None          # --seed 로 정하면 뉴스 순서가 매번 같다 (시연 연습용)

log = logging.getLogger('sbp')

# ── 공유 데이터 (반드시 lock 안에서만 읽고 바꾼다) ──
lock = Lock()
clients = {}         # 플레이어 {ID: 소켓} — 들어온 순서를 기억한다
admin_sock = None    # 관리자 소켓 (한 명)
hello_ok = set()     # 버전 확인(CONN:HELLO)을 마친 소켓
host_id = None       # 방장 ID
game = None          # 계좌·시세·게임 상태 (main에서 만든다)
who_cache = {}       # 소켓 → 이름 (로그 출력용)
alive = set()        # 접속 중인 소켓 (정리를 한 번만 하기 위해)
kicked = set()       # 강퇴 처리 중인 소켓 (로그에 '강퇴'로 남기기 위해)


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
    # 한 소켓에 한 줄 보내고 로그에 남긴다. (1:1 전송)
    line = make_line(*fields)
    try:
        cs.sendall(line)
    except OSError:
        return
    log.info('SEND %-8s %s', who_cache.get(cs, '?'), line.decode().rstrip())


def ok(cs, cat, act, *results):
    send(cs, 'Success', cat, act, *results)


def fail(cs, cat, act, reason):
    send(cs, 'Fail', cat, act, reason)


def broadcast(targets, *fields):
    # targets = [(이름, 소켓), ...] — 여러 명·전체 전송도 소켓마다 하나씩 보낸다.
    line = make_line(*fields)
    for _, s in targets:
        try:
            s.sendall(line)
        except OSError:
            pass                     # 한 명이 실패해도 나머지에게는 계속 보낸다
    if targets:
        names = ','.join(n for n, _ in targets)
        log.info('SEND %-8s %s', names, line.decode().rstrip())


def everyone(exclude=None):
    # 플레이어 전원 + 관리자 (lock 안에서 호출)
    out = [(n, s) for n, s in clients.items() if s is not exclude]
    if admin_sock is not None and admin_sock is not exclude:
        out.append(('admin', admin_sock))
    return out


# ═══ CONN 접속·등록 ══════════════════════════════════

def conn_hello(cs, me, args):
    # CONN:HELLO:SBP/1.0 — 버전이 다르면 연결을 끊는다(False).
    if args == [VERSION]:
        with lock:
            hello_ok.add(cs)
        ok(cs, 'CONN', 'HELLO', VERSION)
        return True
    fail(cs, 'CONN', 'HELLO', 'Version_Mismatch')
    return False


def valid_id(name):
    # ID는 순위표(kim=1000000/+0) 같은 필드 안에 들어가므로 구분자를 쓸 수 없다.
    return 0 < len(name) <= MAX_ID and not any(ch in name for ch in ID_BANNED) and name.lower() != 'admin'


def conn_id(cs, me, args):
    # CONN:ID:kim — 플레이어 등록. 첫 등록자가 방장.
    global host_id
    name = args[0]
    if not valid_id(name):
        return fail(cs, 'CONN', 'ID', 'Bad_Format')
    with lock:
        if game.state != 'WAITING':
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
        return fail(cs, 'CONN', 'ID', reason)
    ok(cs, 'CONN', 'ID', name, INIT_CASH)
    if is_host:
        send(cs, 'CONN', 'HOST', name)
    broadcast(targets, 'CONN', 'JOIN', name, count)


def conn_admin(cs, me, args):
    # CONN:ADMIN:비밀번호 — 관리자 등록 (한 명만)
    global admin_sock
    with lock:
        if args[0] != ADMIN_PW:
            reason = 'Wrong_Password'
        elif admin_sock is not None:
            reason = 'Already_Admin'
        else:
            reason = None
            admin_sock = cs
            who_cache[cs] = 'admin'
    if reason:
        return fail(cs, 'CONN', 'ADMIN', reason)
    ok(cs, 'CONN', 'ADMIN')


def conn_quit(cs, me, args):
    # CONN:QUIT — 응답 없이 연결 종료. 실제 정리는 remove_client.
    return False


def conn_kick(cs, me, args):
    # CONN:KICK:lee — (관리자) 강퇴 대상에게 사유를 보내고 그 자리에서 바로 정리한다.
    # 대상 스레드가 깨어나길 기다리지 않는다 → 강퇴 즉시 ID가 비고 방장도 바로 넘어간다.
    with lock:
        target = clients.get(args[0])
    if target is None:
        return fail(cs, 'CONN', 'KICK', 'No_Such_User')
    with lock:
        kicked.add(target)
    send(target, 'CONN', 'KICKED', '관리자에 의해 퇴장')
    remove_client(target)
    ok(cs, 'CONN', 'KICK', args[0])


def remove_client(cs):
    # 어떻게 끝나든(QUIT·강퇴·끊김) 정리는 여기 한 곳에서 한다. 여러 번 불려도 한 번만 정리한다.
    global host_id, admin_sock
    name, new_host, targets, count = None, None, [], 0
    with lock:
        if cs not in alive:                              # 이미 정리됨 (예: 강퇴 후 그 사람 스레드가 끝날 때)
            return
        alive.discard(cs)
        why = '강퇴' if cs in kicked else '퇴장'
        kicked.discard(cs)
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
                    game.accounts.pop(cid, None)         # 나간 사람은 게임에서 뺀다 → 순위·방해·힌트 대상 아님
                    if cid == host_id:                   # 방장이 나가면 다음 사람에게 위임
                        host_id = next(iter(clients), None)
                        new_host = host_id
            targets = everyone()
            count = len(clients)
    close_socket(cs)
    log.info('%s %s', why, name or '(미등록)')
    if name and name != 'admin':
        broadcast(targets, 'CONN', 'LEFT', name, count)
        if new_host:
            broadcast(targets, 'CONN', 'HOST', new_host)


def close_socket(cs):
    # shutdown은 리눅스에서, close는 윈도우에서 다른 스레드의 recv를 깨운다 → 둘 다 한다.
    for step in (lambda: cs.shutdown(SHUT_RDWR), cs.close):
        try:
            step()
        except OSError:
            pass


# ═══ GAME 게임 진행 ══════════════════════════════════

def game_start(cs, me, args):
    # GAME:START — 방장만, 2명 이상일 때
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
            game.rounds = ROUNDS
    if reason:
        return fail(cs, 'GAME', 'START', reason)
    ok(cs, 'GAME', 'START')
    Thread(target=game_loop, daemon=True).start()


def game_loop():
    global game
    # 게임 스레드: 장 열림(+힌트) → sleep → (lock 안에서) 장 마감·시세·뉴스·상장폐지 계산 → 발표 → 반복
    with lock:
        targets = everyone()
        prices = game.market.price_text()
    broadcast(targets, 'GAME', 'START', ROUNDS, ROUND_SEC, prices)

    for n in range(1, ROUNDS + 1):
        with lock:
            hint_to = game.open_round(n)               # 이번 라운드 뉴스를 미리 정한다
            hint_news = game.news
            hint_sock = clients.get(hint_to)
            targets = everyone()
        broadcast(targets, 'GAME', 'OPEN', n, ROUND_SEC)
        if hint_sock:                                   # 3·6·9라운드: 무작위 한 명에게만 힌트 (1:1)
            direction, text = newsmod.hint(hint_news)
            send(hint_sock, 'NEWS', 'HINT', hint_news.code, direction, text)

        time.sleep(ROUND_SEC)

        with lock:                                     # 마감과 계산을 한 번에 → 경계가 정확해진다
            result = game.close_round()
            tick = game.market.price_text()
            top3 = game.ranking_text(top=3)
            targets = everyone()
        announce_close(targets, n, result, tick, top3)

    with lock:                                     # 종료 정산: 자동 매도 → 수수료 → 세금
        game.state = 'ENDED'
        rows = game.settle()
        socks = dict(clients)
        targets = everyone()
    for name, sold, fee, tax, final, profit in rows:  # 각자 정산서는 본인에게만 (1:1)
        if name in socks:
            send(socks[name], 'GAME', 'SETTLE', sold, fee, tax, final, f'{profit:+d}')
    final_text = ','.join(f'{n}={final}/{profit:+d}' for n, _, _, _, final, profit in rows)
    broadcast(targets, 'GAME', 'END', final_text or '-')

    with lock:                                     # 새 판 준비: 지금 접속한 사람으로 대기실 상태로 되돌린다
        game = Game(seed=SEED)
        for name in clients:
            game.add_player(name)
    log.info('게임 종료 → 대기 상태 (방장이 GAME:START 하면 새 게임)')


def announce_close(targets, n, result, tick, top3):
    # 장 마감 발표 순서: 마감 → 속보 → 시세 → 등락 뉴스 → 시황 → 상장폐지 → 거래 정지 → 중간 순위
    broadcast(targets, 'GAME', 'CLOSE', n)
    news = result['news']
    if news:
        broadcast(targets, 'NEWS', 'BREAK', news.code, newsmod.rate_text(news), news.text)
    broadcast(targets, 'MARKET', 'TICK', n, tick)
    if result['top']:                               # 가장 크게 움직인 종목 → 기사 한 줄
        code, rate, text = result['top']
        broadcast(targets, 'NEWS', 'REASON', code, f'{rate * 100:+.1f}', text)
    if result['brief']:                             # 그다음 종목들 → 시황 한 줄
        brief = ','.join(f'{c}={r * 100:+.1f}/{kw}' for c, r, kw in result['brief'])
        broadcast(targets, 'NEWS', 'BRIEF', brief)
    for code, why in result['delisted']:
        broadcast(targets, 'MARKET', 'DELIST', code, why)
    for code in result['halted'] if n < ROUNDS else []:   # 마지막 라운드 뒤에는 정지할 라운드가 없다
        broadcast(targets, 'MARKET', 'HALT', code, n + 1)
    broadcast(targets, 'MARKET', 'RANK', n, top3)


# ═══ TRADE 매매·내 계좌 ══════════════════════════════

def trade_order(cs, me, args, act):
    # TRADE:BUY:HANB:10 / TRADE:SELL:HANB:5
    # 수량 자리에 MAX(살 수 있는 만큼 매수) · ALL(가진 만큼 전부 매도)도 쓸 수 있다.
    stock, qty_text = args[0].upper(), args[1].upper()
    special = 'MAX' if act == 'BUY' else 'ALL'
    if qty_text != special:
        try:
            qty = int(qty_text)
        except ValueError:
            return fail(cs, 'TRADE', act, 'Bad_Format')
    with lock:
        if qty_text == special:                        # 수량 계산과 주문을 같은 lock 안에서 → 그사이 값이 안 바뀐다
            qty = game.max_qty(me, stock, act)
        if qty_text == special and qty == 0:            # 살 돈·팔 주식이 없음 (다른 문제가 먼저면 그 이유)
            success = False
            result = game._check_order(me, stock, 1) or ('No_Cash' if act == 'BUY' else 'No_Stock')
        elif act == 'BUY':
            success, result = game.buy(me, stock, qty)
        else:
            success, result = game.sell(me, stock, qty)
    if not success:
        return fail(cs, 'TRADE', act, result)
    price, cash = result
    ok(cs, 'TRADE', act, stock, qty, price, cash)     # 체결 결과는 본인에게만 — 남의 매매는 알려 주지 않는다


def trade_buy(cs, me, args):
    return trade_order(cs, me, args, 'BUY')


def trade_sell(cs, me, args):
    return trade_order(cs, me, args, 'SELL')


def trade_freeze(cs, me, args):
    # TRADE:FREEZE:lee — 방해 아이템. 대상의 다음 라운드 주문을 막는다. 본인 외 전원에게 알림.
    target = args[0]
    with lock:
        success, result = game.freeze(me, target)
        targets = everyone(exclude=cs)
    if not success:
        return fail(cs, 'TRADE', 'FREEZE', result)
    ok(cs, 'TRADE', 'FREEZE', target, result)
    broadcast(targets, 'TRADE', 'FROZEN', me, target, result)


def trade_me(cs, me, args):
    # TRADE:ME — 현금 · 보유 종목 · 평가 자산
    with lock:
        acc = game.accounts[me]
        fields = (acc.cash, acc.holdings_text(), acc.value(game.market.prices))
    ok(cs, 'TRADE', 'ME', *fields)


# ═══ MARKET 시세·순위 ════════════════════════════════

def market_price(cs, me, args):
    with lock:
        fields = (game.round_no, game.market.price_text())
    ok(cs, 'MARKET', 'PRICE', *fields)


def market_rank(cs, me, args):
    with lock:
        text = game.ranking_text()
    ok(cs, 'MARKET', 'RANK', text)


# ═══ NEWS 뉴스 ══════════════════════════════════════

def news_event(cs, me, args):
    # NEWS:EVENT:HANB:-12:공장 화재 — (관리자) 이번 라운드 뉴스를 직접 정한다. 장 마감 때 속보로 발표.
    with lock:
        success, result = game.set_event(args[0].upper(), args[1], args[2])
    if not success:
        return fail(cs, 'NEWS', 'EVENT', result)
    ok(cs, 'NEWS', 'EVENT', result)


# ═══ MSG 메시지 (1:1 · 여러 명 · 전체 · 공지) ═══════════

def msg_to(cs, me, args):
    # MSG:TO:lee:본문 / MSG:TO:lee,park:본문 — 지정한 사람들 소켓에 하나씩 보낸다.
    names = list(dict.fromkeys(n for n in args[0].split(',') if n))   # 중복 제거, 순서 유지
    with lock:
        missing = [n for n in names if n not in clients]
        targets = [(n, clients[n]) for n in names if n in clients]
    if missing or not names:
        return fail(cs, 'MSG', 'TO', 'No_Such_User')   # 한 명이라도 없으면 아무에게도 안 보낸다
    broadcast(targets, 'MSG', 'TO', me, ','.join(names), args[1])
    ok(cs, 'MSG', 'TO', len(targets))


def msg_all(cs, me, args):
    # MSG:ALL:본문 — 방 채팅, 본인 외 전원(관리자 포함)
    with lock:
        targets = everyone(exclude=cs)
    broadcast(targets, 'MSG', 'ALL', me, args[0])
    ok(cs, 'MSG', 'ALL')


def msg_notice(cs, me, args):
    # MSG:NOTICE:본문 — (관리자) 플레이어 전원에게 공지
    with lock:
        targets = list(clients.items())
    broadcast(targets, 'MSG', 'NOTICE', args[0])
    ok(cs, 'MSG', 'NOTICE', len(targets))


# ═══ 요청 처리 ═══════════════════════════════════════

# (카테고리, 동작) → 처리 함수.  protocol.REQUESTS 와 같은 목록이어야 한다.
HANDLERS = {
    ('CONN', 'HELLO'): conn_hello, ('CONN', 'ID'): conn_id, ('CONN', 'ADMIN'): conn_admin,
    ('CONN', 'QUIT'): conn_quit, ('CONN', 'KICK'): conn_kick,
    ('GAME', 'START'): game_start,
    ('TRADE', 'BUY'): trade_buy, ('TRADE', 'SELL'): trade_sell, ('TRADE', 'ME'): trade_me,
    ('TRADE', 'FREEZE'): trade_freeze,
    ('MARKET', 'PRICE'): market_price, ('MARKET', 'RANK'): market_rank,
    ('NEWS', 'EVENT'): news_event,
    ('MSG', 'TO'): msg_to, ('MSG', 'ALL'): msg_all, ('MSG', 'NOTICE'): msg_notice,
}
assert HANDLERS.keys() == REQUESTS.keys(), '명세(REQUESTS)와 처리 함수(HANDLERS)가 다릅니다'


def role_error(role, me):
    # 보낼 수 있는 사람인지 확인. 문제 없으면 None.
    if role in ('hello', 'any'):
        return None
    if role == 'guest':
        return 'Already_Reg' if me != '?' else None
    if me == '?':
        return 'Need_ID'
    if role == 'admin' and me != 'admin':
        return 'Not_Admin'
    if role == 'player' and me == 'admin':
        return 'Not_Player'
    return None


def msg_proc(cs, line):
    # 한 줄을 처리한다. False를 돌려주면 이 클라이언트와의 통신을 끝낸다.
    if not line:
        return True
    log.info('RECV %-8s %s', who_cache.get(cs, '?'), line)
    cat, act, args, err = parse_request(line)                 # ① 문법 해석

    if (cat, act) == ('CONN', 'HELLO'):
        return conn_hello(cs, None, [] if err else args)
    with lock:
        hello = cs in hello_ok
        me = name_of(cs)
    if not hello:                                              # ② 버전 확인이 먼저
        reason = 'Need_Hello'
    elif err:                                                  # ③ 없는 명령 · 형식 오류
        reason = err
    else:                                                      # ④ 권한
        reason = role_error(REQUESTS[(cat, act)][0], me)
    if reason:
        fail(cs, cat, act, reason)
        return True
    return HANDLERS[(cat, act)](cs, me, args) is not False     # ⑤ 처리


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
                if not msg_proc(cs, line.decode('utf-8', errors='replace').strip()):   # 깨진 바이트도 끊지 않고 형식 오류로 응답
                    running = False
                    break
            if not running:
                break
    except (OSError, UnicodeDecodeError) as e:
        with lock:
            closed_by_us = cs not in alive               # 강퇴 등으로 서버가 먼저 닫은 소켓 → 오류 아님
        if not closed_by_us:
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
        with lock:
            alive.add(cs)
        Thread(target=client_com, args=(cs,), daemon=True).start()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='StockBattle 서버')
    ap.add_argument('--rounds', type=int, default=ROUNDS, help='라운드 수 (기본 12)')
    ap.add_argument('--sec', type=int, default=ROUND_SEC, help='라운드 길이 초 (기본 10)')
    ap.add_argument('--admin-pw', default=ADMIN_PW, help='관리자 비밀번호 (기본 admin1234)')
    ap.add_argument('--seed', type=int, default=None, help='무작위 고정 (같은 값이면 뉴스 순서가 같음)')
    args = ap.parse_args()
    if args.rounds < 1 or args.sec < 1:
        ap.error('--rounds 와 --sec 는 1 이상이어야 합니다')
    ROUNDS, ROUND_SEC, ADMIN_PW, SEED = args.rounds, args.sec, args.admin_pw, args.seed
    game = Game(seed=SEED)

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', datefmt='%H:%M:%S',
                        handlers=[logging.FileHandler('server.log', encoding='utf-8'),
                                  logging.StreamHandler()])

    server_sock = socket(AF_INET, SOCK_STREAM)
    server_sock.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    try:
        server_sock.bind(('', PORT))
    except OSError:
        print(f'포트 {PORT}을 쓸 수 없습니다. 이미 켜진 서버 창이 있는지 확인하세요.')
        sys.exit(1)
    server_sock.listen(10)
    log.info('StockBattle 서버 시작 (포트 %d, %s, %d라운드 x %d초%s) — 엔터를 누르면 종료',
             PORT, VERSION, ROUNDS, ROUND_SEC, f', seed {SEED}' if SEED is not None else '')

    Thread(target=client_acpt, args=(server_sock,), daemon=True).start()
    try:
        input()
    except (KeyboardInterrupt, EOFError):      # Ctrl+C 로 꺼도 정리하고 끝낸다
        pass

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
