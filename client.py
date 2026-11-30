# client.py — StockBattle 클라이언트 (플레이어·관리자 공용, 테스트 버전)
# 실행: python client.py [서버IP] [-v]      (-v: 받은 프로토콜 원문도 함께 표시)
#
# 구조: 메인 스레드(입력 → 프로토콜 메시지로 변환 → 전송) + 수신 스레드(받은 줄 → 화면 표시)

import sys
from socket import *
from threading import Thread, Event
from protocol import HOST, PORT, SEP, BUFSIZE, VERSION, send_line

stop = Event()
SHOW_RAW = '-v' in sys.argv
last_prices = {}     # 등락률 표시용 직전 시세

REASONS = {          # 오류 코드 → 사용자에게 보여줄 설명
    'Bad_Format': '형식이 잘못됐습니다', 'Unknown_Command': '없는 명령입니다',
    'Need_Hello': '버전 확인이 먼저입니다', 'Version_Mismatch': '서버와 프로토콜 버전이 다릅니다',
    'Need_ID': 'ID 등록이 먼저입니다', 'ID_Taken': '이미 쓰는 ID입니다', 'Already_Reg': '이미 등록했습니다',
    'Game_Running': '게임이 이미 진행 중입니다', 'Not_Host': '방장만 시작할 수 있습니다',
    'Not_Enough_Players': '2명 이상이어야 시작할 수 있습니다', 'Wrong_Password': '관리자 비밀번호가 틀렸습니다',
    'Already_Admin': '관리자가 이미 있습니다', 'Not_Admin': '관리자 명령입니다', 'Not_Player': '플레이어 명령입니다',
    'Not_Running': '게임이 시작되지 않았습니다', 'Market_Closed': '장이 마감됐습니다',
    'No_Such_Stock': '없는 종목입니다', 'Bad_Qty': '수량은 1 이상이어야 합니다', 'No_Cash': '현금이 부족합니다',
    'No_Stock': '보유 수량이 부족합니다', 'Halted': '거래 정지된 종목입니다', 'No_Such_User': '없는 사용자가 있습니다',
}

HELP = '''명령어
  start                  게임 시작(방장)
  buy HANB 10            매수        sell HANB 5   매도
  price / me / rank      시세 · 내 계좌 · 순위
  to lee 내용            귓속말       to lee,park 내용   여러 명에게
  그냥 입력               방 채팅
  notice 내용 / kick lee  (관리자) 공지 · 강퇴
  raw BUY:HANB:10        프로토콜 원문 그대로 전송(테스트용)
  help / q               도움말 · 종료'''


def won(x):
    return f'{int(x):,}'


def parse_prices(text):
    # 'HANB=70500,NURI=31800' → {'HANB': 70500, ...}
    out = {}
    for item in text.split(','):
        if '=' in item:
            k, v = item.split('=', 1)
            out[k] = int(v)
    return out


def price_board(prices):
    parts = []
    for code, p in prices.items():
        prev = last_prices.get(code)
        if prev:
            rate = (p - prev) / prev * 100
            mark = '▲' if rate > 0 else ('▼' if rate < 0 else '')
            parts.append(f'{code} {won(p)}({mark}{abs(rate):.1f}%)')
        else:
            parts.append(f'{code} {won(p)}')
    last_prices.update(prices)
    return ' | '.join(parts)


def ranking(text):
    rows = [r.split('=') for r in text.split(',') if '=' in r]
    return '  '.join(f'{i}. {n} {won(v)}' for i, (n, v) in enumerate(rows, 1))


def show(line):
    # 서버 메시지를 종류별로 보기 좋게 표시한다. 모르는 메시지는 원문 그대로.
    f = line.split(SEP)
    c = f[0]
    text = None
    if c == 'Success':
        cmd = f[1]
        if cmd == 'HELLO':
            text = f'[접속] 프로토콜 {f[2]} 확인'
        elif cmd == 'ID':
            text = f'[등록] {f[2]} 님, 초기 자금 {won(f[3])}원'
        elif cmd == 'ADMIN':
            text = '[관리자] 관리자 모드로 접속했습니다'
        elif cmd in ('BUY', 'SELL'):
            kind = '매수' if cmd == 'BUY' else '매도'
            text = f'[체결] {f[2]} {f[3]}주 {kind} @{won(f[4])}원 · 남은 현금 {won(f[5])}원'
        elif cmd == 'PRICE':
            text = f'[시세 #{f[2]}] ' + ' | '.join(f'{k} {won(v)}' for k, v in parse_prices(f[3]).items())
        elif cmd == 'ME':
            text = f'[내 계좌] 현금 {won(f[2])}원 · 보유 {f[3]} · 평가 자산 {won(f[4])}원'
        elif cmd == 'RANK':
            text = f'[순위] {ranking(f[2])}'
        elif cmd == 'TO':
            text = f'[귓속말] {f[2]}명에게 보냈습니다'
        elif cmd == 'NOTICE':
            text = f'[공지] {f[2]}명에게 보냈습니다'
        elif cmd == 'START':
            text = '[시작] 게임을 시작합니다'
        elif cmd == 'KICK':
            text = f'[강퇴] {f[2]} 님을 내보냈습니다'
        elif cmd == 'CHAT':
            if SHOW_RAW:
                print('   <', line)
            return                               # 내 채팅은 이미 화면에 쳤으니 따로 표시하지 않는다
    elif c == 'Fail':
        text = f'[실패] {f[1]}: {REASONS.get(f[2], f[2])}'
    elif c == 'PLAYER':
        if f[1] == 'JOIN':
            text = f'[입장] {f[2]} 님 (현재 {f[3]}명)'
        elif f[1] == 'LEFT':
            text = f'[퇴장] {f[2]} 님 (현재 {f[3]}명)'
        elif f[1] == 'HOST':
            text = f'[방장] {f[2]} 님이 방장입니다'
    elif c == 'GAME' and f[1] == 'START':
        last_prices.clear()
        text = f'===== 게임 시작: {f[2]}라운드 x {f[3]}초 =====\n[시작가] ' + price_board(parse_prices(f[4]))
    elif c == 'GAME' and f[1] == 'END':
        text = f'===== 게임 종료 =====\n[최종 순위] {ranking(f[2])}'
    elif c == 'ROUND':
        text = f'--- {f[2]}라운드 장 열림 ({f[3]}초) ---' if f[1] == 'OPEN' else f'--- {f[2]}라운드 장 마감 ---'
    elif c == 'TICK':
        text = f'[시세 #{f[1]}] ' + price_board(parse_prices(f[2]))
    elif c == 'RANK':
        text = f'[중간 순위] {ranking(f[2])}'
    elif c == 'HALT':
        text = f'[거래 정지] {f[1]} — {f[2]}라운드 동안 거래할 수 없습니다'
    elif c == 'TRADE':
        kind = '매수' if f[2] == 'BUY' else '매도'
        text = f'[알림] {f[1]} 님이 {f[3]} {f[4]}주 {kind} @{won(f[5])}원'
    elif c == 'TO':
        msg = line.split(SEP, 3)[3]
        text = f'[귓속말] {f[1]} → {f[2]}: {msg}'
    elif c == 'CHAT':
        text = f'[채팅] {f[1]}: {line.split(SEP, 2)[2]}'
    elif c == 'NOTICE':
        text = f'[공지] {line.split(SEP, 1)[1]}'
    elif c == 'KICKED':
        text = f'[강퇴] {f[1]}'
    print(text or line)
    if SHOW_RAW and text:
        print('   <', line)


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
                try:
                    show(line.decode().strip())
                except (IndexError, ValueError):
                    print(line.decode().strip())
    except OSError:
        if not stop.is_set():
            print('\n수신 오류. 엔터를 누르면 종료됩니다.')
    stop.set()


def to_protocol(msg, my_id):
    # 사용자 입력 → 프로토콜 필드 목록. 보낼 게 없으면 None.
    words = msg.split()
    cmd = words[0].lower()
    if cmd in ('start', 'price', 'me', 'rank') and len(words) == 1:
        return [cmd.upper()]
    if cmd in ('buy', 'sell') and len(words) == 3:
        return [cmd.upper(), words[1].upper(), words[2]]
    if cmd == 'to' and len(words) >= 3:
        return ['TO', words[1], msg.split(None, 2)[2]]
    if cmd == 'notice' and len(words) >= 2:
        return ['NOTICE', msg.split(None, 1)[1]]
    if cmd == 'kick' and len(words) == 2:
        return ['KICK', words[1]]
    if cmd in ('buy', 'sell', 'to', 'kick', 'notice'):
        print('형식이 맞지 않습니다. help 를 입력해 보세요.')
        return None
    return ['CHAT', msg]                         # 그 외 입력은 방 채팅


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '-v']
    server_host = args[0] if args else HOST

    mode = input('1) 플레이어  2) 관리자 : ').strip()
    if mode == '2':
        my_id = 'admin'
        secret = input('관리자 비밀번호: ').strip()
    else:
        my_id = input('내 ID 입력: ').strip()
        while not my_id or any(ch in my_id for ch in ': ,') or my_id == 'admin':
            my_id = input('ID에는 공백 · ":" · ","를 쓸 수 없습니다. 다시 입력: ').strip()

    sock = socket(AF_INET, SOCK_STREAM)
    try:
        sock.connect((server_host, PORT))
    except OSError:
        print('서버에 연결할 수 없습니다.')
        sys.exit()

    send_line(sock, 'HELLO', VERSION)              # 1) 버전 확인
    if mode == '2':
        send_line(sock, 'ADMIN', secret)           # 2) 관리자 등록
    else:
        send_line(sock, 'ID', my_id)               # 2) 플레이어 등록
    Thread(target=receiver, args=(sock,), daemon=True).start()
    print(HELP)

    while not stop.is_set():
        try:
            msg = input().strip()
        except EOFError:
            break
        if stop.is_set():
            break
        if not msg:
            continue
        if msg in ('q', 'Q'):
            send_line(sock, 'QUIT', my_id)
            break
        if msg == 'help':
            print(HELP)
            continue
        if msg.startswith('raw '):
            sock.sendall((msg[4:] + '\n').encode())
            continue
        fields = to_protocol(msg, my_id)
        if fields:
            try:
                send_line(sock, *fields)
            except OSError:
                break

    stop.set()
    sock.close()
    print('종료')
