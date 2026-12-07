# client.py — StockBattle 클라이언트 (플레이어·관리자 공용)
# 실행: python client.py [서버IP] [-v] [--no-color] [--no-board] [--plain]
#        -v         : 받은 프로토콜 원문도 함께 표시
#        --no-color : 색 끄기 (색이 깨져 보이는 터미널용)
#        --no-board : 상단 상태판 끄기 → 라운드 결과를 카드로 출력
#        --plain    : 화면 제어 모두 끄기 (상태판·입력 줄 고정 없음, 화면이 깨지는 터미널용)
#
# 화면 구성 (창이 20줄·60칸 이상이면)
#   ┌ 1~10줄  상단 상태판: 라운드·남은 시간·시세표·내 자산·보유 주식 — 그 자리에서 갱신
#   ├ 11줄~   메시지 영역: 뉴스·체결·힌트·채팅만 흘러감
#   └ 마지막  입력 줄 '> '
#
# 구조: 메인 스레드(입력 → 프로토콜 메시지로 변환 → 전송) + 수신 스레드(받은 줄 → 화면 표시)
#
# 사용 편의 기능
#   ① 한글 명령어 (매수 HANB 10, 시세, 귓 lee 안녕 …)    ② 전량 매도·최대 매수 (sell HANB all / buy HANB max)
#   ③ 보내기 전 입력 검사 (없는 종목·잘못된 수량은 바로 안내)  ④ 남은 시간 확인 (time)
#   ⑤ 색 표시 (상승 빨강·하락 파랑·속보 노랑·실패 빨강)     ⑥ 역할별 도움말 (플레이어 / 관리자)
#   ⑦ ID가 겹치면 접속을 끊지 않고 다른 ID로 다시 등록 (id 새이름)
#   ⑧ 입력 줄 고정: 맨 아랫줄은 입력 전용, 받은 메시지는 그 위에만 찍힌다 → 치던 글자가 섞이지 않음
#   ⑨ 라운드 결과 카드: 장 마감 때 오는 시세·속보·뉴스·시황·순위를 모았다가 한 덩어리로 출력
#   ⑩ 상단 상태판: 시세·내 자산·보유 주식·남은 시간을 고정 위치에서 갱신 (창이 작으면 ⑨로 자동 전환)

import os
import re
import shutil
import sys
import time
import unicodedata
from socket import *
from threading import Thread, Event, Lock
from protocol import HOST, PORT, SEP, BUFSIZE, VERSION, MAX_ID, MAX_TEXT, ID_BANNED, STOCK_NAMES, send_line

stop = Event()
SHOW_RAW = '-v' in sys.argv
COLOR = '--no-color' not in sys.argv
if COLOR and os.name == 'nt':
    os.system('')                    # Windows 명령 프롬프트에서 색(ANSI) 표시를 켠다

BOARD_ROWS = 10      # 상단 상태판 줄 수
MIN_H, MIN_W = 20, 60   # 이보다 작은 창이면 상태판을 끄고 카드 방식으로
ANSI = re.compile(r'\033\[[0-9;]*m')


def clip(text, w):
    # 색 코드는 빼고 화면 칸 수(한글 2칸)로 w칸까지만 남긴다 — 상태판 줄이 꺾이지 않게
    out, used, i = [], 0, 0
    while i < len(text):
        m = ANSI.match(text, i)
        if m:
            out.append(m.group()); i = m.end(); continue
        cw = 2 if unicodedata.east_asian_width(text[i]) in 'WF' else 1
        if used + cw > w:
            break
        out.append(text[i]); used += cw; i += 1
    return ''.join(out) + ('\033[0m' if COLOR else '')


class Screen:
    # ANSI 스크롤 영역으로 화면을 세 부분으로 나눈다.
    #   1 ~ 10줄         : 상단 상태판 (board_on일 때) — 커서를 옮겨 그 자리만 다시 그린다
    #   그 아래 ~ (높이-1): 받은 메시지가 쌓이며 위로 밀려 올라가는 영역
    #   마지막 줄         : '> ' 입력 줄 — 메시지가 와도 치던 글자가 그대로 남는다
    def __init__(self, enabled, board=True):
        self.enabled = enabled
        self.want_board = board
        self.board_on = False
        self.lock = Lock()           # 수신 스레드 · 타이머 스레드 · 메인 스레드가 동시에 화면에 쓰지 않도록
        self.height = self.width = 0

    def _fit(self):
        size = shutil.get_terminal_size()
        if (size.lines, size.columns) == (self.height, self.width):
            return
        self.height, self.width = size.lines, size.columns   # 처음이거나 창 크기가 바뀜 → 다시 배치
        self.board_on = self.want_board and size.lines >= MIN_H and size.columns >= MIN_W
        top = BOARD_ROWS + 1 if self.board_on else 1
        sys.stdout.write(f'\033[2J\033[{top};{self.height - 1}r')   # 화면 지우고 메시지 영역 지정
        self._draw_board()
        sys.stdout.write(f'\033[{self.height};1H\033[2K> ')        # 영역 지정은 커서를 옮기므로 입력 줄로

    def _draw_board(self, rows=None):
        if not self.board_on:
            return
        lines = board_lines(self.width - 1)
        sys.stdout.write('\0337')
        for i, line in enumerate(lines[:BOARD_ROWS]):
            if rows is None or i in rows:
                sys.stdout.write(f'\033[{i + 1};1H\033[2K{clip(line, self.width - 1)}')
        sys.stdout.write('\0338')

    def start(self):
        if self.enabled:
            with self.lock:
                self._fit()
                sys.stdout.flush()

    def out(self, text):
        with self.lock:
            if not self.enabled:
                print(text, flush=True)
                return
            self._fit()
            # 커서 저장 → 메시지 영역 마지막 줄로 → 한 줄 올리고 출력 → 커서를 입력 줄로 되돌림
            sys.stdout.write(f'\0337\033[{self.height - 1};1H\n{text}\0338')
            sys.stdout.flush()

    def board(self, rows=None):
        # 상태판 다시 그리기 (rows를 주면 그 줄만 — 타이머는 첫 줄만)
        if self.enabled:
            with self.lock:
                self._fit()
                self._draw_board(rows)
                sys.stdout.flush()

    def prompt(self):
        if self.enabled:
            with self.lock:
                self._fit()
                sys.stdout.write(f'\033[{self.height};1H\033[2K> ')
                sys.stdout.flush()

    def stop(self):
        if self.enabled:
            sys.stdout.write(f'\033[r\033[{self.height};1H\n')
            sys.stdout.flush()


screen = Screen(enabled=False)       # 실행할 때 켠다 (main)


def say(text):
    screen.out(text)


BOARD = {            # 상단 상태판에 보여 줄 내용 (받은 메시지로 갱신)
    'state': '대기 중', 'round': 0, 'rounds': 0, 'host': '',
    'prices': {}, 'rates': {}, 'marks': {},
    'cash': None, 'hold': '-', 'value': None, 'frozen_round': None,
}


def board_lines(w):
    # 상태판 10줄을 만든다
    b = BOARD
    line = '─' * min(w, 60)
    if b['state'] == '장 열림' and round_info['end']:
        left = max(0, int(round_info['end'] - time.time() + 0.5))
        clock = paint(f'남은 {left:2d}초', 'red' if left <= 5 else 'yellow')
        status = f'{b["round"]}/{b["rounds"]}라운드 · 장 열림 · {clock}'
    elif b['state'] == '대기 중':
        status = f'대기 중 · 방장 {b["host"] or "-"} 이 start 하면 시작'
    else:
        status = f'{b["round"]}/{b["rounds"]}라운드 · {b["state"]}'
    who = '관리자' if MY_ID == 'admin' else (MY_ID or '')
    rows = [paint(' StockBattle', 'cyan') + f' │ {status} │ {who}', paint(line, 'cyan')]
    codes = list(b['prices']) or list(STOCK_NAMES)
    for code in codes[:4]:
        name = pad(f' {code} {STOCK_NAMES.get(code, "")}', 18)
        p = b['prices'].get(code)
        rate = b['rates'].get(code)
        if p == 0:
            price, change = ' ' * 8, paint('상장폐지', 'magenta')
        elif p is None:
            price, change = '       -', ''
        else:
            price = f'{won(p):>8}'
            change = ('' if rate is None else paint(f'▲{rate:.1f}%', 'red') if rate > 0 else
                      paint(f'▼{-rate:.1f}%', 'blue') if rate < 0 else ' 0.0%')
        mark = b['marks'].get(code, '')
        rows.append(f'{name}{price}  {pad_ansi(change, 8)}{mark}')
    rows.append(paint(line, 'cyan'))
    if MY_ID == 'admin':
        rows.append(' 관리자 모드 │ 공지 · 강퇴 · 뉴스 지정')
        rows.append(' 명령: 공지 내용 · 강퇴 이름 · 뉴스 HANB -12 내용 · help')
    elif b['value'] is None:
        rows.append(' 내 자산 1,000,000원 │ 현금 1,000,000원')
        rows.append(' 보유 없음 · 매수 HANB 10 으로 주문')
    else:
        rows.append(f' 내 자산 {won(b["value"])}원 ({signed(b["value"] - 1_000_000)}) │ 현금 {won(b["cash"])}원')
        frozen = paint('  ⚠ 이번 라운드 주문 금지', 'magenta') if b['frozen_round'] == b['round'] and b['state'] == '장 열림' else ''
        rows.append(f' 보유 {holdings_text(b["hold"])}{frozen}')
    rows.append(paint('═' * min(w, 60), 'cyan'))
    return rows


def holdings_text(hold):
    # 'BADA*10,HANB*10' → 'BADA 10주 · HANB 10주'
    items = [h.split('*') for h in hold.split(',') if '*' in h]
    return ' · '.join(f'{code} {qty}주' for code, qty in items) if items else '없음'


def pad_ansi(s, w):
    # 색 코드가 섞인 글자를 화면 칸 수 기준으로 맞춘다
    return s + ' ' * max(0, w - width(ANSI.sub('', s)))


def timer_loop():
    # 장이 열려 있는 동안 1초마다 상태판 첫 줄(남은 시간)만 다시 그린다
    while not stop.is_set():
        time.sleep(1)
        if screen.board_on and BOARD['state'] == '장 열림':
            screen.board(rows={0})


SOCK = None          # 서버 소켓 (main에서 정함)
send_lock = Lock()   # 입력 스레드와 수신 스레드(자동 계좌 조회)가 동시에 보내지 않도록
silent_me = [0]      # 자동으로 보낸 계좌 조회 수 → 그 응답은 화면에 찍지 않고 상태판에만


def request(*fields):
    with send_lock:
        send_line(SOCK, *fields)


def refresh_me():
    # 내 자산 줄을 채우려고 계좌를 조용히 조회한다 (플레이어만)
    if screen.board_on and MY_ID and MY_ID != 'admin' and SOCK:
        silent_me[0] += 1
        try:
            request('TRADE', 'ME')
        except OSError:
            pass


MY_ID = None         # 내 ID ('admin'이면 관리자)
LOGIN = {'mode': '1', 'done': False}   # 접속 방식(1 플레이어 / 2 관리자)과 등록 완료 여부
last_prices = {}     # 등락률 표시용 직전 시세
known_codes = set()  # 게임 시작 때 받은 종목 코드 (입력 검사용)
round_info = {'no': 0, 'end': None}   # 현재 라운드와 마감 시각 (남은 시간 표시용)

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
    'Too_Long': f'본문은 {MAX_TEXT}자까지 보낼 수 있습니다',
    'Delisted': '상장폐지된 종목입니다', 'Bad_Rate': '변동률은 -50~50 사이 정수(0 제외) 또는 DELIST입니다',
}

NEXT_STEP = {        # 실패했을 때 다음에 할 일 안내 — (명령, 이유) 또는 이유만
    (('CONN', 'ID'), 'ID_Taken'): '다른 ID를 입력하고 엔터를 누르세요',
    (('CONN', 'ID'), 'Bad_Format'): f'ID를 다시 입력하세요 ({MAX_ID}자 이하, 공백과 {ID_BANNED.strip()} 제외)',
    (('CONN', 'ID'), 'Game_Running'): '게임이 끝나면 ID를 다시 입력하고 엔터를 누르세요',
    (('CONN', 'ADMIN'), 'Wrong_Password'): '비밀번호를 다시 입력하고 엔터를 누르세요',
    (('CONN', 'ADMIN'), 'Already_Admin'): '플레이어로 참가합니다. ID를 입력하고 엔터를 누르세요',
    'Need_ID': '등록이 먼저입니다. ID(관리자는 비밀번호)를 입력하고 엔터를 누르세요',
    'Not_Host': '방장이 start 를 입력해야 시작됩니다',
}

SHORT_HELP = '명령: 매수 HANB 10 · 매도 HANB all · 계좌 · 방해 lee · 귓 lee 내용 · 그냥 입력=채팅 · help 전체'
SHORT_HELP_ADMIN = '명령: 공지 내용 · 강퇴 lee · 뉴스 HANB -12 내용 · help 전체'

HELP_PLAYER = """───────── 명령어 (한글로 써도 됩니다) ─────────
  start   | 시작              게임 시작 (방장)
  buy HANB 10   | 매수 HANB 10    매수   (수량 자리에 max → 살 수 있는 만큼)
  sell HANB 5   | 매도 HANB 5     매도   (수량 자리에 all → 전부)
  me      | 계좌              내 현금 · 보유 종목 · 평가 자산
  price   | 시세    rank | 순위    time | 시간 (남은 시간)
  freeze lee    | 방해 lee        lee의 다음 라운드 주문 막기 (게임 중 1번)
  to lee 내용   | 귓 lee 내용     귓속말  (to lee,park 내용 → 여러 명)
  그냥 입력  (또는 chat 내용)     방 채팅
  help | 도움말    q | 종료
  종목: HANB 한빛전자 · NURI 누리바이오 · STAR 별빛게임즈 · BADA 바다해운
─────────────────────────────────────────────"""

HELP_ADMIN = """───────── 관리자 명령어 (한글로 써도 됩니다) ─────────
  notice 내용   | 공지 내용        플레이어 전원에게 공지
  kick lee      | 강퇴 lee         강제 퇴장
  event HANB -12 공장 화재 | 뉴스 HANB -12 공장 화재
                                  이번 라운드 뉴스 지정 (변동률 % 또는 DELIST)
  price | 시세    rank | 순위    time | 시간
  to lee 내용 | 귓 lee 내용    그냥 입력 → 방 채팅
  help | 도움말    q | 종료
───────────────────────────────────────────────"""

ALIASES = {          # 한글 명령어 → 영문 명령어
    '시작': 'start', '매수': 'buy', '매도': 'sell', '계좌': 'me', '내계좌': 'me',
    '시세': 'price', '순위': 'rank', '시간': 'time', '방해': 'freeze',
    '귓': 'to', '귓속말': 'to', '공지': 'notice', '강퇴': 'kick', '뉴스': 'event',
    '도움말': 'help', '종료': 'q',
}


# ── 화면 표시 도우미 ─────────────────────────────────

COLORS = {'red': '31', 'blue': '34', 'yellow': '33', 'green': '32', 'magenta': '35', 'cyan': '36', 'gray': '90'}


def paint(text, color):
    return f'\033[{COLORS[color]}m{text}\033[0m' if COLOR else text


def won(x):
    return f'{int(x):,}'


def signed(x):
    # +3,550 은 빨강, -15,000 은 파랑
    v = int(x)
    return paint(f'{v:+,}', 'red' if v > 0 else 'blue') if v else '0'


def arrow(rate_text):
    # '+1.8' → ▲1.8% (빨강),  '-1.2' → ▼1.2% (파랑)
    v = float(rate_text)
    return paint(f'▲{v:.1f}%', 'red') if v > 0 else paint(f'▼{-v:.1f}%', 'blue')


def parse_prices(text):
    # 'HANB=70500,NURI=31800' → {'HANB': 70500, ...}
    out = {}
    for item in text.split(','):
        if '=' in item:
            k, v = item.split('=', 1)
            out[k] = int(v)
    return out


def width(s):
    # 화면에서 차지하는 칸 수 (한글은 2칸)
    return sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in s)


def pad(s, w):
    return s + ' ' * max(0, w - width(s))


def price_rows(prices, marks=None, update=True):
    # 세로 시세표 한 줄씩:  HANB 한빛전자    70,260  ▲1.8%  속보
    # update=False → 등락 기준(last_prices)을 바꾸지 않는다 (시세 '조회'는 라운드 결과가 아니므로)
    marks = marks or {}
    rows = []
    for code, p in prices.items():
        name = pad(f'{code} {STOCK_NAMES.get(code, "")}', 17)
        prev = last_prices.get(code)
        if p == 0:
            change = paint('상장폐지', 'magenta')
        elif prev:
            rate = round((p - prev) / prev * 100, 1)        # 반올림 후 0.0이면 화살표 없이
            change = (paint(f'▲{rate:.1f}%', 'red') if rate > 0 else
                      paint(f'▼{-rate:.1f}%', 'blue') if rate < 0 else '  0.0%')
        else:
            change = ''
        price = f'{won(p):>8}' if p else ' ' * 8
        tag = f'  {marks[code]}' if code in marks else ''
        rows.append(f'{name}{price}  {change}{tag}')
    if update:
        last_prices.update(prices)
    return rows


def ranking(text):
    rows = [r.split('=') for r in text.split(',') if '=' in r]
    return '  '.join(f'{i}. {n} {won(v)}' for i, (n, v) in enumerate(rows, 1))


card = None         # 장 마감 ~ 중간 순위 사이에 오는 메시지를 모으는 곳


def line_width():
    # 상태판과 같은 폭 (60칸, 창이 더 좁으면 창 폭)
    return min(60, (screen.width or 61) - 1)


def card_lines(title, body):
    # 상태판과 같은 모양: ═ 제목 줄 / 내용 / ─ 마감 줄 (옆 테두리 없음 → 글꼴이 달라도 안 깨짐)
    w = line_width()
    head = f'══ {title} '
    top = paint(head + '═' * max(3, w - width(head)), 'cyan')
    return '\n'.join([top] + [f' {line}' for line in body] + [paint('─' * w, 'cyan')])


def board_round_result(k):
    # 상태판 모드: 시세·표시·순위는 상태판에 반영하고, 메시지 영역에는 뉴스만 짧게
    prev = BOARD['prices']
    if k['prices']:
        BOARD['rates'] = {c: round((p - prev[c]) / prev[c] * 100, 1) for c, p in k['prices'].items()
                          if prev.get(c)}
        BOARD['prices'] = dict(k['prices'])
        last_prices.update(k['prices'])
    marks = {}
    if k['break']:
        marks[k['break'][0]] = paint('속보', 'yellow')
    for code in k['halt']:
        marks[code] = paint('다음 라운드 정지', 'magenta')
    BOARD['marks'] = marks
    screen.board()
    if int(k['n']) < BOARD['rounds']:                   # 마지막 라운드 뒤에는 정산 결과(SETTLE)로 채운다
        refresh_me()
    lines = [paint(f'── {k["n"]}라운드 마감 ' + '─' * 20, 'cyan')]
    if k['break']:
        code, rate, text = k['break']
        tail = '상장폐지' if rate == 'DELIST' else f'{rate}%'
        lines.append(paint(f' 속보 {text} ({code} {tail})', 'yellow'))
    for code, why in k['delist']:
        lines.append(paint(f' 상폐 {code} {why} — 보유 주식 소멸', 'magenta'))
    for code in k['halt']:
        lines.append(paint(f' 정지 {code} 다음 라운드 거래 정지', 'magenta'))
    if k['reason']:
        code, rate, text = k['reason']
        lines.append(f' 뉴스 {text} ({code} {arrow(rate)})')
    if k['brief']:
        lines.append(' 시황 ' + k['brief'])
    if len(lines) == 1:
        lines.append(paint(' 큰 움직임 없음', 'gray'))
    if k['rank'] is not None:
        lines.append(f' 순위 {ranking(k["rank"])}')
    return '\n'.join(lines)


def render_card():
    # 모아 둔 라운드 결과를 카드 하나로 (상태판이 있으면 뉴스만)
    global card
    k, card = card, None
    if screen.board_on:
        return board_round_result(k)
    marks = {}
    if k['break']:
        marks[k['break'][0]] = paint('속보', 'yellow')
    for code in k['halt']:
        marks[code] = paint('다음 라운드 정지', 'magenta')
    body = price_rows(k['prices'], marks) if k['prices'] else []
    if k['break']:
        code, rate, text = k['break']
        tail = '상장폐지' if rate == 'DELIST' else f'{rate}%'
        body.append(paint(f'속보 {text} ({code} {tail})', 'yellow'))
    for code, why in k['delist']:
        body.append(paint(f'상폐 {code} {why} — 보유 주식 소멸', 'magenta'))
    if k['reason']:
        code, rate, text = k['reason']
        body.append(f'뉴스 {text} ({code} {arrow(rate)})')
    if k['brief']:
        body.append('시황 ' + k['brief'])
    if k['rank'] is not None:
        body.append(f'순위 {ranking(k["rank"])}')
    return card_lines(f'{k["n"]}라운드 결과', body)


def flush_card():
    # 카드가 덜 찼는데 다음 단계로 넘어가면(예외 상황) 그때까지 모은 것이라도 출력
    if card:
        say(render_card())


def remaining():
    if round_info['end'] is None:
        return '지금은 장이 열려 있지 않습니다'
    left = max(0, int(round_info['end'] - time.time() + 0.5))
    return f'{round_info["no"]}라운드 · 장 마감까지 {left}초'


# ── 받은 메시지 표시 ─────────────────────────────────

# 받은 메시지 표시: 서버의 HANDLERS처럼 (카테고리, 동작) → 표시 함수 표로 찾는다.
#   응답 함수 fn(r, act)  : r = 결과 필드들, act = 동작 (BUY/SELL처럼 한 함수가 둘을 맡을 때)
#   푸시 함수 fn(d, line) : d = 데이터 필드들, line = 원문 (본문 속 ':'를 살리려고 원문에서 잘라 쓴다)
#   돌려주는 값: 보여 줄 글 / '' = 보여 줄 것 없음 / None = 모르는 메시지(원문 그대로)
REPLY = {}
PUSH = {}


def on_reply(cat, *acts):
    def register(fn):
        for act in acts:
            REPLY[(cat, act)] = fn
        return fn
    return register


def on_push(cat, act):
    def register(fn):
        PUSH[(cat, act)] = fn
        return fn
    return register


def body(line, n):
    # 앞의 n개 필드를 뺀 나머지 = 자유 텍스트 (본문에 ':'가 있어도 그대로)
    return line.split(SEP, n)[n]


def collecting():
    # 장 마감 ~ 중간 순위 사이면 카드에 모은다
    return card is not None


def show_reply(line, f):
    # 응답: Success|Fail:카테고리:동작:...
    key, r = (f[1], f[2]), f[3:]
    if f[0] == 'Fail':
        return fail_text(key, r[0])
    fn = REPLY.get(key)
    return fn(r, f[2]) if fn else None


def show_push(line, f):
    # 푸시: 카테고리:동작:...
    fn = PUSH.get((f[0], f[1]))
    return fn(f[2:], line) if fn else None


def fail_text(key, reason):
    if key == ('CONN', 'ADMIN') and reason == 'Already_Admin':
        LOGIN['mode'] = '1'
    text = paint(f'[실패] {key[0]}:{key[1]} — {REASONS.get(reason, reason)}', 'red')
    tip = NEXT_STEP.get((key, reason)) or NEXT_STEP.get(reason)
    return text + (f'\n       → {tip}' if tip else '')


# ── 응답 ── CONN ─────────────────────────────────────
@on_reply('CONN', 'HELLO')
def r_hello(r, act):
    return f'[접속] 프로토콜 {r[0]} 확인'


@on_reply('CONN', 'ID')
def r_id(r, act):
    global MY_ID
    MY_ID = r[0]
    LOGIN['done'] = True
    screen.board()
    tip = paint(SHORT_HELP, 'gray') if screen.board_on else HELP_PLAYER
    return paint(f'[등록] {r[0]} 님, 초기 자금 {won(r[1])}원', 'green') + '\n' + tip


@on_reply('CONN', 'ADMIN')
def r_admin(r, act):
    global MY_ID
    MY_ID = 'admin'
    LOGIN['done'] = True
    screen.board()
    tip = paint(SHORT_HELP_ADMIN, 'gray') if screen.board_on else HELP_ADMIN
    return paint('[관리자] 관리자 모드로 접속했습니다', 'green') + '\n' + tip


@on_reply('CONN', 'KICK')
def r_kick(r, act):
    return f'[강퇴] {r[0]} 님을 내보냈습니다'


# ── 응답 ── GAME · TRADE ─────────────────────────────
@on_reply('GAME', 'START')
def r_start(r, act):
    return '[시작] 게임을 시작합니다'


@on_reply('TRADE', 'BUY', 'SELL')
def r_order(r, act):
    refresh_me()                                        # 상태판의 내 자산 줄 갱신
    kind = paint('매수', 'red') if act == 'BUY' else paint('매도', 'blue')
    return f'[체결] {r[0]} {r[1]}주 {kind} @{won(r[2])}원 · 남은 현금 {won(r[3])}원'


@on_reply('TRADE', 'FREEZE')
def r_freeze(r, act):
    return f'[방해] {r[0]} 님의 {r[1]}라운드 주문을 막았습니다 (아이템 소진)'


@on_reply('TRADE', 'ME')
def r_me(r, act):
    silent = silent_me[0] > 0                           # 자동 조회 응답은 상태판에만
    if silent:
        silent_me[0] -= 1
    if not (silent and '게임 종료' in BOARD['state']):  # 종료 뒤 늦게 온 자동 조회는 정산 결과를 덮지 않게
        BOARD.update(cash=int(r[0]), hold=r[1], value=int(r[2]))
        screen.board()
    if silent:
        return ''
    profit = int(r[2]) - 1_000_000
    return f'[내 계좌] 현금 {won(r[0])}원 · 보유 {r[1]} · 평가 자산 {won(r[2])}원 ({signed(profit)}원)'


# ── 응답 ── MARKET · NEWS · MSG ──────────────────────
@on_reply('MARKET', 'PRICE')
def r_price(r, act):
    prices = parse_prices(r[1])
    if screen.board_on:
        BOARD['prices'].update(prices)
        screen.board()
        return '[시세] 위 상태판을 갱신했습니다'
    return f'[시세 · {r[0]}라운드]\n' + '\n'.join(price_rows(prices, update=False))


@on_reply('MARKET', 'RANK')
def r_rank(r, act):
    return f'[순위] {ranking(r[0])}'


@on_reply('NEWS', 'EVENT')
def r_event(r, act):
    return f'[뉴스 예약] {r[0]}라운드 장 마감 때 속보로 발표됩니다'


@on_reply('MSG', 'TO')
def r_to(r, act):
    return f'[귓속말] {r[0]}명에게 보냈습니다'


@on_reply('MSG', 'NOTICE')
def r_notice(r, act):
    return f'[공지] {r[0]}명에게 보냈습니다'


@on_reply('MSG', 'ALL')
def r_all(r, act):
    return ''                                           # 내 채팅은 이미 화면에 쳤으니 표시하지 않는다


# ── 푸시 ── CONN ─────────────────────────────────────
@on_push('CONN', 'JOIN')
def p_join(d, line):
    return f'[입장] {d[0]} 님 (현재 {d[1]}명)'


@on_push('CONN', 'LEFT')
def p_left(d, line):
    return f'[퇴장] {d[0]} 님 (현재 {d[1]}명)'


@on_push('CONN', 'HOST')
def p_host(d, line):
    BOARD['host'] = d[0]
    screen.board()
    tip = ' — 모두 모이면 start 로 시작하세요' if d[0] == MY_ID else ''
    return f'[방장] {d[0]} 님이 방장입니다{tip}'


@on_push('CONN', 'KICKED')
def p_kicked(d, line):
    return paint(f'[강퇴] {body(line, 2)}', 'red')


# ── 푸시 ── GAME ─────────────────────────────────────
@on_push('GAME', 'START')
def p_start(d, line):
    last_prices.clear()
    prices = parse_prices(d[2])
    known_codes.clear()
    known_codes.update(prices)
    BOARD.update(state='시작', round=0, rounds=int(d[0]), prices=dict(prices), rates={}, marks={},
                 cash=None, hold='-', value=None, frozen_round=None)
    if screen.board_on:
        last_prices.update(prices)
        screen.board()
        return paint(f'━━ 게임 시작 · {d[0]}라운드 × {d[1]}초 ━━', 'cyan')
    return card_lines(f'게임 시작 · {d[0]}라운드 × {d[1]}초', ['시작가'] + price_rows(prices))


@on_push('GAME', 'OPEN')
def p_open(d, line):
    flush_card()
    round_info['no'], round_info['end'] = int(d[0]), time.time() + int(d[1])
    BOARD.update(state='장 열림', round=int(d[0]))
    BOARD['marks'] = {code: paint('거래 정지', 'magenta') for code, m in BOARD['marks'].items() if '정지' in m}
    screen.board()
    tail = '' if MY_ID == 'admin' else ' 주문하세요'
    return paint(f'── {d[0]}라운드 장 열림 · {d[1]}초 ──{tail}', 'cyan')


@on_push('GAME', 'CLOSE')
def p_close(d, line):
    global card
    round_info['end'] = None
    BOARD['state'] = '장 마감'
    screen.board(rows={0})
    card = {'n': d[0], 'prices': None, 'break': None, 'reason': None, 'brief': None,
            'delist': [], 'halt': [], 'rank': None}
    return ''                                           # 카드에 모았다가 중간 순위 때 한 번에 출력


@on_push('GAME', 'SETTLE')
def p_settle(d, line):
    flush_card()
    BOARD.update(state='게임 종료', value=int(d[3]), cash=int(d[3]), hold='-')
    screen.board()
    rows = [('보유 주식 매도', d[0]), ('수수료 0.1%', d[1]), ('세금 수익의 10%', d[2]), ('최종 자산', d[3])]
    lines = [f'{pad(label, 16)}{won(v):>10}원' for label, v in rows]
    lines[-1] += f'  (수익 {signed(d[4])}원)'
    return card_lines('내 정산', lines)


@on_push('GAME', 'END')
def p_end(d, line):
    flush_card()
    round_info['end'] = None
    BOARD['state'] = '게임 종료 · 방장이 start 하면 새 게임'
    screen.board()
    rows = [r.split('=') for r in d[0].split(',') if '=' in r]
    lines = [f'{i}. {pad(n, 12)} {won(v.split("/")[0]):>10}원  (수익 {signed(v.split("/")[1])}원)'
             + (paint('  ← 나', 'yellow') if n == MY_ID else '')
             for i, (n, v) in enumerate(rows, 1)]
    if MY_ID != 'admin':
        lines.append('방장이 start 를 입력하면 새 게임을 시작합니다')
    return card_lines('게임 종료 · 최종 순위', lines)


# ── 푸시 ── TRADE ────────────────────────────────────
@on_push('TRADE', 'FROZEN')
def p_frozen(d, line):
    if d[1] == MY_ID:
        BOARD['frozen_round'] = int(d[2])
        return paint(f'[방해] {d[0]} 님이 나를 묶었습니다 — {d[2]}라운드에는 주문할 수 없습니다', 'magenta')
    return f'[방해] {d[0]} 님이 {d[1]} 님을 묶었습니다 ({d[2]}라운드 주문 금지)'


# ── 푸시 ── MARKET · NEWS (장 마감 중이면 카드에 모은다) ──
@on_push('MARKET', 'TICK')
def p_tick(d, line):
    if collecting():
        card['prices'] = parse_prices(d[1])
        return ''
    return f'[시세 #{d[0]}]\n' + '\n'.join(price_rows(parse_prices(d[1])))


@on_push('MARKET', 'RANK')
def p_rank(d, line):
    if collecting():
        card['rank'] = d[1]
        return render_card()
    return f'[중간 순위] {ranking(d[1])}'


@on_push('MARKET', 'DELIST')
def p_delist(d, line):
    if collecting():
        card['delist'].append((d[0], body(line, 3)))
        return ''
    return paint(f'[상장폐지] {d[0]} — {body(line, 3)} · 보유 주식은 모두 사라집니다', 'magenta')


@on_push('MARKET', 'HALT')
def p_halt(d, line):
    if collecting():
        card['halt'].append(d[0])
        return ''
    return paint(f'[거래 정지] {d[0]} — {d[1]}라운드에는 거래할 수 없습니다', 'magenta')


@on_push('NEWS', 'BREAK')
def p_break(d, line):
    if collecting():
        card['break'] = (d[0], d[1], body(line, 4))
        return ''
    rate = '상장폐지' if d[1] == 'DELIST' else f'{d[1]}%'
    return paint(f'[속보] {body(line, 4)} → {d[0]} {rate}', 'yellow')


@on_push('NEWS', 'HINT')
def p_hint(d, line):
    return paint(f'[힌트] {body(line, 4)} (나에게만 온 정보)', 'yellow')


@on_push('NEWS', 'REASON')
def p_reason(d, line):
    if collecting():
        card['reason'] = (d[0], d[1], body(line, 4))
        return ''
    return f'[뉴스] {body(line, 4)} ({d[0]} {arrow(d[1])})'


@on_push('NEWS', 'BRIEF')
def p_brief(d, line):
    items = []
    for item in d[0].split(','):
        code, rest = item.split('=', 1)
        rate, keyword = rest.split('/', 1)
        items.append(f'{code} {arrow(rate)} {keyword}')
    if collecting():
        card['brief'] = ' · '.join(items)
        return ''
    return '[시황] ' + ' · '.join(items)


# ── 푸시 ── MSG ──────────────────────────────────────
@on_push('MSG', 'TO')
def p_to(d, line):
    return paint(f'[귓속말] {d[0]} → {d[1]}: {body(line, 4)}', 'magenta')


@on_push('MSG', 'ALL')
def p_all(d, line):
    return f'[채팅] {d[0]}: {body(line, 3)}'


@on_push('MSG', 'NOTICE')
def p_notice(d, line):
    return paint(f'[공지] {body(line, 2)}', 'green')


def show(line):
    # 첫 단어가 Success/Fail이면 응답, 아니면 푸시. 모르는 메시지는 원문 그대로.
    f = line.split(SEP)
    text = show_reply(line, f) if f[0] in ('Success', 'Fail') else show_push(line, f)
    if text:
        say(text)
    elif text is None:
        say(line)
    if SHOW_RAW and text is not None:
        say(paint(f'   < {line}', 'gray'))


def receiver(sock):
    buf = b''
    try:
        while not stop.is_set():
            data = sock.recv(BUFSIZE)
            if not data:
                say('서버와 연결이 끊어졌습니다. 엔터를 누르면 종료됩니다.')
                break
            buf += data
            while b'\n' in buf:                 # 서버와 같은 방식으로 줄 단위 분리
                line, buf = buf.split(b'\n', 1)
                try:
                    show(line.decode().strip())
                except (IndexError, ValueError):
                    say(line.decode().strip())
                if line.startswith(b'CONN:KICKED'):     # 강퇴되면 바로 연결을 닫는다
                    say('엔터를 누르면 종료됩니다.')
                    stop.set()
                    sock.close()
                    return
    except OSError:
        if not stop.is_set():
            say('수신 오류. 엔터를 누르면 종료됩니다.')
    stop.set()


# ── 입력 → 프로토콜 ─────────────────────────────────

def warn(msg):
    say(paint(f'[안내] {msg}', 'yellow'))
    return None


def check_order(words):
    # 주문을 보내기 전에 검사 → [종목, 수량] 또는 None
    if len(words) != 3:
        return warn(f'형식: {words[0]} HANB 10   (도움말: help)')
    code, qty = words[1].upper(), words[2].upper()
    if known_codes and code not in known_codes:
        return warn(f'없는 종목입니다. 종목: {", ".join(sorted(known_codes))}')
    if last_prices.get(code) == 0:
        return warn(f'{code}는 상장폐지된 종목입니다')
    special = 'MAX' if words[0] == 'buy' else 'ALL'
    if qty != special and not (qty.isdigit() and int(qty) > 0):
        return warn(f'수량은 1 이상의 숫자 또는 {special.lower()} 입니다')
    return [code, qty]


def login_retry(msg):
    # 등록 전에 입력한 줄은 채팅이 아니라 로그인 재시도로 본다 (관리자면 비밀번호, 플레이어면 ID)
    if LOGIN['mode'] == '2':
        if SEP in msg or ' ' in msg:
            return warn('비밀번호에는 공백과 ":"를 쓸 수 없습니다')
        return ['CONN', 'ADMIN', msg]
    if not (0 < len(msg) <= MAX_ID) or any(ch in msg for ch in ID_BANNED) or msg.lower() == 'admin':
        return warn(f'ID는 {MAX_ID}자 이하, 공백과 {ID_BANNED.strip()} 는 쓸 수 없습니다. 다시 입력하세요')
    return ['CONN', 'ID', msg]


def to_protocol(msg):
    # 사용자 입력 → 프로토콜 필드 목록 [카테고리, 동작, 인자...]. 보낼 게 없으면 None.
    words = msg.split()
    cmd = ALIASES.get(words[0], words[0].lower())
    words[0] = cmd
    simple = {'start': ['GAME', 'START'], 'me': ['TRADE', 'ME'],
              'price': ['MARKET', 'PRICE'], 'rank': ['MARKET', 'RANK']}
    if cmd in simple:
        return simple[cmd] if len(words) == 1 else warn(f'{cmd} 는 뒤에 아무것도 붙이지 않습니다')
    if cmd in ('to', 'notice', 'event', 'chat') and len(msg) > MAX_TEXT + 30:
        return warn(f'본문은 {MAX_TEXT}자까지 보낼 수 있습니다')
    if cmd == 'admin':
        LOGIN['mode'] = '2'
        return ['CONN', 'ADMIN', words[1]] if len(words) == 2 else warn('형식: admin 비밀번호')
    if cmd in ('buy', 'sell'):
        order = check_order(words)
        return ['TRADE', cmd.upper()] + order if order else None
    if cmd == 'time':
        return warn(remaining()) if len(words) == 1 else warn('time 은 뒤에 아무것도 붙이지 않습니다')
    if cmd == 'id':
        LOGIN['mode'] = '1'
        return ['CONN', 'ID', words[1]] if len(words) == 2 else warn('형식: id 새이름')
    if cmd == 'freeze':
        return ['TRADE', 'FREEZE', words[1]] if len(words) == 2 else warn('형식: freeze lee')
    if cmd == 'to':
        return ['MSG', 'TO', words[1], msg.split(None, 2)[2]] if len(words) >= 3 else warn('형식: to lee 내용')
    if cmd == 'notice':
        return ['MSG', 'NOTICE', msg.split(None, 1)[1]] if len(words) >= 2 else warn('형식: notice 내용')
    if cmd == 'kick':
        return ['CONN', 'KICK', words[1]] if len(words) == 2 else warn('형식: kick lee')
    if cmd == 'event':
        if len(words) < 4:
            return warn('형식: event HANB -12 공장 화재   (변동률 % 또는 DELIST)')
        return ['NEWS', 'EVENT', words[1].upper(), words[2].upper(), msg.split(None, 3)[3]]
    if cmd in ('chat', '채팅'):                    # 명령처럼 보이는 글도 채팅으로 보내고 싶을 때
        return ['MSG', 'ALL', msg.split(None, 1)[1]] if len(words) >= 2 else warn('형식: chat 내용')
    if any(k in cmd for k in ('매수', '매도')) or cmd.upper() in known_codes:
        return warn('명령 형식이 아닌 것 같아요. 예) 매수 STAR 10   (채팅으로 보내려면: chat 내용)')
    if len(msg) > MAX_TEXT:
        return warn(f'채팅은 {MAX_TEXT}자까지 보낼 수 있습니다')
    return ['MSG', 'ALL', msg]                    # 그 외 입력은 방 채팅


def ask_login():
    # 접속 방식 선택 + 관리자 비밀번호 또는 플레이어 ID 입력
    mode = input('1) 플레이어  2) 관리자 : ').strip()
    while mode not in ('1', '2'):
        mode = input('1 또는 2를 입력하세요 : ').strip()
    secret = my_id = None
    if mode == '2':
        secret = input('관리자 비밀번호: ').strip()
        while not secret or SEP in secret:
            secret = input('비밀번호를 입력하세요 (":" 제외): ').strip()
    else:
        my_id = input('내 ID 입력: ').strip()
        while not (0 < len(my_id) <= MAX_ID) or any(ch in my_id for ch in ID_BANNED) or my_id.lower() == 'admin':
            my_id = input(f'ID는 {MAX_ID}자 이하, 공백과 {ID_BANNED.strip()} 는 쓸 수 없습니다. 다시 입력: ').strip()
    return mode, secret, my_id


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('-')]
    server_host = args[0] if args else HOST

    print(paint('===== StockBattle =====', 'cyan'))
    try:
        mode, secret, my_id = ask_login()
    except (KeyboardInterrupt, EOFError):
        sys.exit()

    sock = socket(AF_INET, SOCK_STREAM)
    sock.settimeout(5)                                   # 잘못된 IP면 5초 안에 포기
    try:
        sock.connect((server_host, PORT))
        sock.settimeout(None)
    except OSError:
        print(f'서버({server_host}:{PORT})에 연결할 수 없습니다. 서버를 먼저 켰는지 확인하세요.')
        sys.exit()

    screen.enabled = '--plain' not in sys.argv and sys.stdout.isatty()
    screen.want_board = '--no-board' not in sys.argv
    SOCK = sock
    screen.start()
    Thread(target=timer_loop, daemon=True).start()
    LOGIN['mode'] = mode
    send_line(sock, 'CONN', 'HELLO', VERSION)              # 1) 버전 확인
    if mode == '2':
        send_line(sock, 'CONN', 'ADMIN', secret)           # 2) 관리자 등록
    else:
        send_line(sock, 'CONN', 'ID', my_id)               # 2) 플레이어 등록
    Thread(target=receiver, args=(sock,), daemon=True).start()

    while not stop.is_set():
        screen.prompt()
        try:
            msg = input().strip()
        except (EOFError, KeyboardInterrupt):
            break
        if stop.is_set():
            break
        if not msg:
            continue
        if screen.enabled:                                  # 입력 줄은 지워지므로 친 내용을 기록에 남긴다
            say(paint(f'> {msg}', 'gray'))
        word = ALIASES.get(msg, msg.lower())                # 한 단어로만 친 경우의 명령
        if word == 'q':
            request('CONN', 'QUIT')
            break
        if word == 'help':
            say(HELP_ADMIN if MY_ID == 'admin' else HELP_PLAYER)
            continue
        if msg.startswith('raw '):                          # 테스트용: 프로토콜 원문 그대로
            with send_lock:
                sock.sendall((msg[4:] + '\n').encode())
            continue
        first = msg.split()[0].lower()
        if not LOGIN['done'] and first not in ('id', 'admin'):
            fields = login_retry(msg)                       # 등록 전 → 로그인 다시 시도
        else:
            fields = to_protocol(msg)
        if fields:
            try:
                request(*fields)
            except OSError:
                break

    stop.set()
    sock.close()
    screen.stop()
    print('종료')
