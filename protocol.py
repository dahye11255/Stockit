# protocol.py — SBP/1.0 (StockBattle Protocol) 공용 정의
# 서버와 클라이언트가 같은 약속을 쓰도록 문법·명세·전송 함수를 한 곳에 모은다.
#
# ■ 메시지 문법 (모든 메시지 공통, 한 줄 = 메시지 하나)
#     요청   카테고리:동작[:인자...]\n
#     응답   Success:카테고리:동작[:결과...]\n
#            Fail:카테고리:동작:이유\n
#     푸시   카테고리:동작[:데이터...]\n          (서버가 먼저 보내는 알림)
#
# ■ 규칙
#   1) '\n'이 메시지의 끝이다. '\n'이 오기 전까지는 아직 안 끝난 메시지로 보고 기다린다.
#   2) 첫 단어가 Success / Fail 이면 내 요청의 응답, 카테고리 이름이면 서버 푸시다.
#   3) 필드 안 구분자: ','(목록) '='(이름=값) '*'(종목*수량) '/'(값이 여러 개)
#      예) HANB=70000,NURI=32000    kim=1047600/+47600
#   4) 자유 텍스트(귓속말·채팅·공지 본문)는 항상 마지막 필드 → 본문에 ':'가 있어도 된다.
#   5) 순서: CONN:HELLO(버전 확인) → CONN:ID 또는 CONN:ADMIN(등록) → 나머지 요청
#
# ■ 카테고리
#   CONN   접속·등록      GAME   게임 진행      TRADE  매매·내 계좌
#   MARKET 시세·순위      NEWS   뉴스·힌트      MSG    메시지

VERSION = 'SBP/1.0'  # 프로토콜 버전 — 접속 첫 메시지 CONN:HELLO:SBP/1.0 으로 확인한다
HOST = '127.0.0.1'   # 클라이언트가 접속할 서버 주소 (같은 컴퓨터)
PORT = 5000
SEP = ':'            # 필드 구분자
BUFSIZE = 1024       # recv 한 번에 받을 최대 바이트
MAX_LINE = 4096      # '\n' 없이 이만큼 쌓이면 비정상 데이터로 보고 연결을 끊는다
MAX_ID = 12          # ID 최대 길이
MAX_TEXT = 200       # 채팅·귓속말·공지·뉴스 본문 최대 길이
STOCK_NAMES = {'HANB': '한빛전자', 'NURI': '누리바이오', 'STAR': '별빛게임즈', 'BADA': '바다해운'}
ID_BANNED = ' :,=/*' # ID에 쓸 수 없는 글자 (공백과 프로토콜 구분자)

# ── 요청 명세 ─────────────────────────────────────────
# (카테고리, 동작) → (보낼 수 있는 사람, 인자 수, 마지막에 자유 텍스트가 붙는지)
#   hello  : 누구나 (접속 첫 메시지)       guest  : 등록 전에만
#   any    : 등록 여부와 상관없이          user   : 등록한 사람(플레이어·관리자)
#   player : 플레이어만                    admin  : 관리자만
REQUESTS = {
    # CONN 접속·등록
    ('CONN', 'HELLO'):   ('hello',  1, False),   # CONN:HELLO:SBP/1.0
    ('CONN', 'ID'):      ('guest',  1, False),   # CONN:ID:kim
    ('CONN', 'ADMIN'):   ('guest',  1, False),   # CONN:ADMIN:admin1234
    ('CONN', 'QUIT'):    ('any',    0, False),   # CONN:QUIT
    ('CONN', 'KICK'):    ('admin',  1, False),   # CONN:KICK:lee
    # GAME 게임 진행
    ('GAME', 'START'):   ('player', 0, False),   # GAME:START  (방장만 성공)
    # TRADE 매매·내 계좌
    ('TRADE', 'BUY'):    ('player', 2, False),   # TRADE:BUY:HANB:10   (수량 MAX → 살 수 있는 만큼)
    ('TRADE', 'SELL'):   ('player', 2, False),   # TRADE:SELL:HANB:5   (수량 ALL → 전부)
    ('TRADE', 'ME'):     ('player', 0, False),   # TRADE:ME
    ('TRADE', 'FREEZE'): ('player', 1, False),   # TRADE:FREEZE:lee  (게임 중 1번, lee의 다음 라운드 주문 금지)
    # MARKET 시세·순위
    ('MARKET', 'PRICE'): ('user',   0, False),   # MARKET:PRICE
    ('MARKET', 'RANK'):  ('user',   0, False),   # MARKET:RANK
    # NEWS 뉴스
    ('NEWS', 'EVENT'):   ('admin',  2, True),    # NEWS:EVENT:HANB:-12:공장 화재  (변동률 % 또는 DELIST)
    # MSG 메시지
    ('MSG', 'TO'):       ('user',   1, True),    # MSG:TO:lee,park:본문
    ('MSG', 'ALL'):      ('user',   0, True),    # MSG:ALL:본문
    ('MSG', 'NOTICE'):   ('admin',  0, True),    # MSG:NOTICE:본문
}

# ── 푸시 목록 (서버 → 클라이언트, 참고용) ─────────────
#   CONN   JOIN:이름:인원  LEFT:이름:인원  HOST:이름  KICKED:사유
#   GAME   START:라운드수:초:시작가  OPEN:회차:초  CLOSE:회차
#          SETTLE:매도금액:수수료:세금:최종자산:수익(본인에게만)  END:이름=최종자산/수익,...
#   TRADE  FROZEN:건사람:대상:회차            (남의 체결은 알리지 않는다 — 각자 뉴스·시세만 보고 판단)
#   MARKET TICK:회차:시세  RANK:회차:상위3  HALT:종목:정지회차  DELIST:종목:사유
#   NEWS   BREAK:종목:변동률|DELIST:기사   HINT:종목:UP|DOWN|DELIST:소문(1명)
#          REASON:종목:변동률:기사(가장 크게 움직인 1종목)   BRIEF:종목=변동률/키워드,...(그다음 종목들)
#   MSG    TO:보낸이:받는이들:본문  ALL:보낸이:본문  NOTICE:본문


def parse_request(line):
    # 한 줄 → (카테고리, 동작, 인자 목록, 오류코드 또는 None)
    head = line.split(SEP, 2)
    cat = head[0].strip().upper() or '-'
    act = head[1].strip().upper() if len(head) > 1 and head[1].strip() else '-'
    spec = REQUESTS.get((cat, act))
    if spec is None:
        return cat, act, [], 'Unknown_Command'
    _, nargs, has_text = spec
    if has_text:                                   # 본문 앞까지만 자른다 → 본문 속 ':' 보존
        args = line.split(SEP, 2 + nargs)[2:]
        need = nargs + 1
    else:
        args = line.split(SEP)[2:]
        need = nargs
    if len(args) != need or not all(args):
        return cat, act, args, 'Bad_Format'
    if has_text and len(args[-1]) > MAX_TEXT:
        return cat, act, args, 'Too_Long'
    return cat, act, args, None


def make_line(*fields):
    # 필드들을 ':'로 잇고 끝에 '\n'을 붙인 바이트로 만든다.  예) TRADE:BUY:HANB:10\n
    return (SEP.join(str(f) for f in fields) + '\n').encode()


def send_line(sock, *fields):
    # 한 줄(메시지 하나)을 끝까지 보낸다.
    sock.sendall(make_line(*fields))
