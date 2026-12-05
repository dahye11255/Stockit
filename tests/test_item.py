# tests/test_item.py — 방해 아이템(FREEZE) · 종료 정산(SETTLE) 확인
# 서버를 짧은 설정으로 먼저 켜 두고 실행:
#   python server.py --rounds 3 --sec 4
#   python tests/test_item.py

from helper import TestClient, check, summary

kim = TestClient('kim')
lee = TestClient('lee')
park = TestClient('park')
for c in (kim, lee, park):
    c.lines()

kim.send('TRADE:FREEZE:lee')
check('게임 전 FREEZE 거절', kim.lines() == ['Fail:TRADE:FREEZE:Not_Running'])

kim.send('GAME:START')
kim.expect('Success:GAME:START')
for c in (kim, lee, park):
    c.expect('GAME:OPEN:1')

# 1라운드: kim → lee 방해
kim.send('TRADE:FREEZE:kim')
check('자기 자신 거절', kim.expect('Fail:TRADE:FREEZE') == 'Fail:TRADE:FREEZE:Self_Target')
kim.send('TRADE:FREEZE:lee')
check('방해 성공', kim.expect('Success:TRADE:FREEZE') == 'Success:TRADE:FREEZE:lee:2')
check('대상에게 알림', lee.expect('TRADE:FROZEN') == 'TRADE:FROZEN:kim:lee:2')
check('다른 사람도 알림', park.expect('TRADE:FROZEN') == 'TRADE:FROZEN:kim:lee:2')
kim.send('TRADE:FREEZE:park')
check('아이템은 1번만', kim.expect('Fail:TRADE:FREEZE') == 'Fail:TRADE:FREEZE:Item_Used')
lee.send('TRADE:BUY:HANB:1')
check('이번 라운드는 아직 주문 가능', lee.expect('Success:TRADE:BUY').startswith('Success:TRADE:BUY:HANB:1:'))
kim.send('TRADE:BUY:NURI:5')
kim.expect('Success:TRADE:BUY')

# 수량 MAX / ALL
park.send('TRADE:BUY:BADA:MAX')
check('MAX 매수 = 살 수 있는 만큼', park.expect('Success:TRADE:BUY') == 'Success:TRADE:BUY:BADA:125:8000:0')
park.send('TRADE:SELL:BADA:ALL')
check('ALL 매도 = 전부', park.expect('Success:TRADE:SELL').startswith('Success:TRADE:SELL:BADA:125:'))
park.send('TRADE:SELL:BADA:ALL')
check('팔 주식 없으면 No_Stock', park.expect('Fail:TRADE:SELL') == 'Fail:TRADE:SELL:No_Stock')

# 2라운드: lee 주문 금지
lee.expect('GAME:OPEN:2', wait=8)
lee.send('TRADE:BUY:HANB:1')
check('다음 라운드 주문 금지', lee.expect('Fail:TRADE:BUY') == 'Fail:TRADE:BUY:Frozen')

# 3라운드(마지막): 방해 불가, 다시 주문 가능
park.expect('GAME:OPEN:3', wait=8)
park.send('TRADE:FREEZE:kim')
check('마지막 라운드 방해 거절', park.expect('Fail:TRADE:FREEZE') == 'Fail:TRADE:FREEZE:Last_Round')
lee.expect('GAME:OPEN:3', wait=8)
lee.send('TRADE:BUY:HANB:1')
reply = [l for l in lee.lines(0.5) if ':TRADE:BUY' in l]
check('방해 풀림 (Frozen 아님)', reply and reply[0] != 'Fail:TRADE:BUY:Frozen', reply)   # 뉴스로 정지·폐지될 수는 있음

# 종료 정산
settle = kim.expect('GAME:SETTLE', wait=10).split(':')
sold, fee, tax, final, profit = int(settle[2]), int(settle[3]), int(settle[4]), int(settle[5]), int(settle[6])
check('수수료 = 매도금액의 0.1%', fee == int(sold * 0.001), settle)
check('세금 = 수익의 10% (손해면 0)', tax == (int((final + tax - 1_000_000) * 0.1) if profit > 0 else 0), settle)
check('최종자산 − 초기자금 = 수익', final - 1_000_000 == profit, settle)
end = kim.expect('GAME:END')
rows = end.split(':', 2)[2].split(',')
check('최종 순위에 수익 포함 (이름=자산/수익)', len(rows) == 3 and all('=' in r and '/' in r for r in rows), end)
check('내 정산과 순위표가 일치', f'kim={final}/{profit:+d}' in rows, (end, settle))

for c in (kim, lee, park):
    c.send('CONN:QUIT')
    c.close()
summary()
