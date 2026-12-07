# tests/test_client.py — 클라이언트 표시 표가 프로토콜 명세와 맞는지 (서버 필요 없음)
#   python -m unittest tests.test_client

import sys
import unittest

sys.argv = sys.argv[:1]                      # client.py가 실행 인자를 읽으므로 비워 둔다
import client                                # noqa: E402
from protocol import REQUESTS                # noqa: E402


class TestDisplayTables(unittest.TestCase):
    def test_every_request_has_reply_display(self):
        # 응답이 오는 요청(QUIT 제외)마다 표시 함수가 있다
        expected = set(REQUESTS) - {('CONN', 'QUIT')}
        self.assertEqual(set(client.REPLY), expected)

    def test_push_display_count(self):
        # 푸시 21종 (protocol.py 맨 위 푸시 목록)
        self.assertEqual(len(client.PUSH), 21)

    def test_price_lookup_keeps_baseline(self):
        # 시세 '조회'는 등락 기준(last_prices)을 바꾸지 않는다
        client.screen.board_on = False
        client.last_prices.clear()
        client.last_prices.update({'HANB': 70000})
        client.show_reply('', ['Success', 'MARKET', 'PRICE', '1', 'HANB=71400'])
        self.assertEqual(client.last_prices, {'HANB': 70000})


if __name__ == '__main__':
    unittest.main()
