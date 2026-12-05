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
MY_ID = None         # 내 ID (방해 알림에서 '나'인지 구분)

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
    'Frozen': '방해 아이템에 걸려 이번 라운드는 주문할 수 없습니다', 'Item_Used': '방해 아이템은 한 번만 쓸 수 있습니다',
    'Self_Target': '자기 자신에게는 쓸 수 없습니다', 'Already_Frozen': '이미 다음 라운드에 묶인 사람입니다',
    'Last_Round': '마지막 라운드에는 쓸 수 없습니다',
    'Delisted': '상장폐지된 종목입니다', 'Bad_Rate': '변동률은 -50~50 사이 정수(0 제외) 또는 DELIST입니다',
}

HELP = """명령어
  [게임]  start                    게임 시작(방장)
  [매매]  buy HANB 10 / sell HANB 5  매수 · 매도      me   내 계좌
          freeze lee               방해 아이템: lee의 다음 라운드 주문 금지 (게임 중 1번)
  [시세]  price / rank              시세 · 순위
  [메시지] to lee 내용 / to lee,park 내용   귓속말(1명 · 여러 명)
          그냥 입력                  방 채팅
  [관리자] notice 내용 / kick lee     공지 · 강퇴
          event HANB -12 공장 화재     이번 라운드 뉴스 지정 (변동률 % 또는 DELIST)
  raw TRADE:BUY:HANB:10   프로토콜 원문 그대로 전송(테스트용)
  help / q                도움말 · 종료"""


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
        if p == 0:
            parts.append(f'{code} 상장폐지')
        elif prev:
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


def show_reply(line, f):
    # 응답: Success|Fail:카테고리:동작:...  → 카테고리별로 표시
    status, key, r = f[0], (f[1], f[2]), f[3:]
    if status == 'Fail':
        return f'[실패] {f[1]}:{f[2]} — {REASONS.get(r[0], r[0])}'
    # CONN
    if key == ('CONN', 'HELLO'):
        return f'[접속] 프로토콜 {r[0]} 확인'
    if key == ('CONN', 'ID'):
        return f'[등록] {r[0]} 님, 초기 자금 {won(r[1])}원'
    if key == ('CONN', 'ADMIN'):
        return '[관리자] 관리자 모드로 접속했습니다'
    if key == ('CONN', 'KICK'):
        return f'[강퇴] {r[0]} 님을 내보냈습니다'
    # GAME
    if key == ('GAME', 'START'):
        return '[시작] 게임을 시작합니다'
    # TRADE
    if key in (('TRADE', 'BUY'), ('TRADE', 'SELL')):
        kind = '매수' if f[2] == 'BUY' else '매도'
        return f'[체결] {r[0]} {r[1]}주 {kind} @{won(r[2])}원 · 남은 현금 {won(r[3])}원'
    if key == ('TRADE', 'FREEZE'):
        return f'[방해] {r[0]} 님의 {r[1]}라운드 주문을 막았습니다 (아이템 소진)'
    if key == ('TRADE', 'ME'):
        return f'[내 계좌] 현금 {won(r[0])}원 · 보유 {r[1]} · 평가 자산 {won(r[2])}원'
    # MARKET
    if key == ('MARKET', 'PRICE'):
        return f'[시세 #{r[0]}] ' + ' | '.join(f'{k} {won(v) if v else "상장폐지"}' for k, v in parse_prices(r[1]).items())
    if key == ('MARKET', 'RANK'):
        return f'[순위] {ranking(r[0])}'
    # NEWS
    if key == ('NEWS', 'EVENT'):
        return f'[뉴스 예약] {r[0]}라운드 장 마감 때 속보로 발표됩니다'
    # MSG
    if key == ('MSG', 'TO'):
        return f'[귓속말] {r[0]}명에게 보냈습니다'
    if key == ('MSG', 'NOTICE'):
        return f'[공지] {r[0]}명에게 보냈습니다'
    if key == ('MSG', 'ALL'):
        return ''                                # 내 채팅은 이미 화면에 쳤으니 표시하지 않는다
    return None


def show_push(line, f):
    # 푸시: 카테고리:동작:...  → 카테고리별로 표시
    key, d = (f[0], f[1]), f[2:]
    # CONN
    if key == ('CONN', 'JOIN'):
        return f'[입장] {d[0]} 님 (현재 {d[1]}명)'
    if key == ('CONN', 'LEFT'):
        return f'[퇴장] {d[0]} 님 (현재 {d[1]}명)'
    if key == ('CONN', 'HOST'):
        return f'[방장] {d[0]} 님이 방장입니다'
    if key == ('CONN', 'KICKED'):
        return f'[강퇴] {line.split(SEP, 2)[2]}'
    # GAME
    if key == ('GAME', 'START'):
        last_prices.clear()
        return f'===== 게임 시작: {d[0]}라운드 x {d[1]}초 =====\n[시작가] ' + price_board(parse_prices(d[2]))
    if key == ('GAME', 'OPEN'):
        return f'--- {d[0]}라운드 장 열림 ({d[1]}초) ---'
    if key == ('GAME', 'CLOSE'):
        return f'--- {d[0]}라운드 장 마감 ---'
    if key == ('GAME', 'SETTLE'):
        return (f'===== 내 정산 =====\n보유 주식 매도 {won(d[0])}원 · 수수료 {won(d[1])}원 · 세금 {won(d[2])}원\n'
                f'최종 자산 {won(d[3])}원 (수익 {int(d[4]):+,}원)')
    if key == ('GAME', 'END'):
        rows = [r.split('=') for r in d[0].split(',') if '=' in r]
        board = '\n'.join(f'  {i}. {n} {won(v.split("/")[0])}원 (수익 {int(v.split("/")[1]):+,}원)'
                          for i, (n, v) in enumerate(rows, 1))
        return f'===== 게임 종료 · 최종 순위 =====\n{board}'
    # TRADE
    if key == ('TRADE', 'FROZEN'):
        if d[1] == MY_ID:
            return f'[방해] {d[0]} 님이 나를 묶었습니다 — {d[2]}라운드에는 주문할 수 없습니다'
        return f'[방해] {d[0]} 님이 {d[1]} 님을 묶었습니다 ({d[2]}라운드 주문 금지)'
    if key == ('TRADE', 'FILL'):
        kind = '매수' if d[1] == 'BUY' else '매도'
        return f'[알림] {d[0]} 님이 {d[2]} {d[3]}주 {kind} @{won(d[4])}원'
    # MARKET
    if key == ('MARKET', 'TICK'):
        return f'[시세 #{d[0]}] ' + price_board(parse_prices(d[1]))
    if key == ('MARKET', 'RANK'):
        return f'[중간 순위] {ranking(d[1])}'
    if key == ('MARKET', 'DELIST'):
        return f'[상장폐지] {d[0]} — {line.split(SEP, 3)[3]} · 보유 주식은 모두 사라집니다'
    if key == ('MARKET', 'HALT'):
        return f'[거래 정지] {d[0]} — {d[1]}라운드에는 거래할 수 없습니다'
    # NEWS
    if key == ('NEWS', 'BREAK'):
        rate = '상장폐지' if d[1] == 'DELIST' else f'{d[1]}%'
        return f'[속보] {line.split(SEP, 4)[4]} → {d[0]} {rate}'
    if key == ('NEWS', 'HINT'):
        return f'[힌트] {line.split(SEP, 4)[4]} (나에게만 온 정보)'
    if key == ('NEWS', 'REASON'):
        return f'[이유] {d[0]} {d[1]}% — {line.split(SEP, 4)[4]}'
    # MSG
    if key == ('MSG', 'TO'):
        return f'[귓속말] {d[0]} → {d[1]}: {line.split(SEP, 4)[4]}'
    if key == ('MSG', 'ALL'):
        return f'[채팅] {d[0]}: {line.split(SEP, 3)[3]}'
    if key == ('MSG', 'NOTICE'):
        return f'[공지] {line.split(SEP, 2)[2]}'
    return None


def show(line):
    # 첫 단어가 Success/Fail이면 응답, 아니면 푸시. 모르는 메시지는 원문 그대로.
    f = line.split(SEP)
    text = show_reply(line, f) if f[0] in ('Success', 'Fail') else show_push(line, f)
    if text:
        print(text)
    elif text is None:
        print(line)
    if SHOW_RAW and text is not None:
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


def to_protocol(msg):
    # 사용자 입력 → 프로토콜 필드 목록 [카테고리, 동작, 인자...]. 보낼 게 없으면 None.
    words = msg.split()
    cmd = words[0].lower()
    simple = {'start': ['GAME', 'START'], 'me': ['TRADE', 'ME'],
              'price': ['MARKET', 'PRICE'], 'rank': ['MARKET', 'RANK']}
    if cmd in simple and len(words) == 1:
        return simple[cmd]
    if cmd in ('buy', 'sell') and len(words) == 3:
        return ['TRADE', cmd.upper(), words[1].upper(), words[2]]
    if cmd == 'to' and len(words) >= 3:
        return ['MSG', 'TO', words[1], msg.split(None, 2)[2]]
    if cmd == 'notice' and len(words) >= 2:
        return ['MSG', 'NOTICE', msg.split(None, 1)[1]]
    if cmd == 'freeze' and len(words) == 2:
        return ['TRADE', 'FREEZE', words[1]]
    if cmd == 'kick' and len(words) == 2:
        return ['CONN', 'KICK', words[1]]
    if cmd == 'event' and len(words) >= 4:
        return ['NEWS', 'EVENT', words[1].upper(), words[2].upper(), msg.split(None, 3)[3]]
    if cmd in ('buy', 'sell', 'to', 'kick', 'notice', 'event', 'freeze'):
        print('형식이 맞지 않습니다. help 를 입력해 보세요.')
        return None
    return ['MSG', 'ALL', msg]                    # 그 외 입력은 방 채팅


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
    MY_ID = my_id

    sock = socket(AF_INET, SOCK_STREAM)
    try:
        sock.connect((server_host, PORT))
    except OSError:
        print('서버에 연결할 수 없습니다.')
        sys.exit()

    send_line(sock, 'CONN', 'HELLO', VERSION)              # 1) 버전 확인
    if mode == '2':
        send_line(sock, 'CONN', 'ADMIN', secret)           # 2) 관리자 등록
    else:
        send_line(sock, 'CONN', 'ID', my_id)               # 2) 플레이어 등록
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
            send_line(sock, 'CONN', 'QUIT')
            break
        if msg == 'help':
            print(HELP)
            continue
        if msg.startswith('raw '):
            sock.sendall((msg[4:] + '\n').encode())
            continue
        fields = to_protocol(msg)
        if fields:
            try:
                send_line(sock, *fields)
            except OSError:
                break

    stop.set()
    sock.close()
    print('종료')
