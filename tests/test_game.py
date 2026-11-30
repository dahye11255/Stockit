# tests/test_game.py — game.py 단위 테스트 (서버 없이 실행)
# 실행: stockbattle 폴더에서  python -m unittest tests.test_game -v

import random
import unittest

from game import Game, INIT_CASH


def running_game():
    # kim, lee가 들어와 1라운드 장이 열린 상태의 게임
    g = Game(rng=random.Random(42))
    g.add_player('kim')
    g.add_player('lee')
    g.state = 'RUNNING'
    g.round_no = 1
    g.market_open = True
    return g


class TestOrders(unittest.TestCase):
    def test_buy_success(self):
        g = running_game()
        ok, (price, cash) = g.buy('kim', 'HANB', 10)
        self.assertTrue(ok)
        self.assertEqual(price, 70_000)
        self.assertEqual(cash, INIT_CASH - 700_000)
        self.assertEqual(g.accounts['kim'].holdings, {'HANB': 10})

    def test_buy_no_cash(self):
        g = running_game()
        self.assertEqual(g.buy('kim', 'HANB', 15), (False, 'No_Cash'))   # 1,050,000원 필요
        self.assertEqual(g.accounts['kim'].cash, INIT_CASH)              # 상태 변화 없음

    def test_sell(self):
        g = running_game()
        g.buy('kim', 'STAR', 10)
        ok, (price, cash) = g.sell('kim', 'STAR', 4)
        self.assertTrue(ok)
        self.assertEqual(g.accounts['kim'].holdings, {'STAR': 6})
        self.assertEqual(cash, INIT_CASH - 150_000 + 60_000)

    def test_sell_no_stock(self):
        g = running_game()
        self.assertEqual(g.sell('kim', 'STAR', 1), (False, 'No_Stock'))

    def test_order_errors(self):
        g = running_game()
        self.assertEqual(g.buy('kim', 'ABCD', 1), (False, 'No_Such_Stock'))
        self.assertEqual(g.buy('kim', 'HANB', 0), (False, 'Bad_Qty'))
        g.market_open = False
        self.assertEqual(g.buy('kim', 'HANB', 1), (False, 'Market_Closed'))
        g.state = 'WAITING'
        self.assertEqual(g.buy('kim', 'HANB', 1), (False, 'Not_Running'))


class TestMarket(unittest.TestCase):
    def test_price_change_within_limit(self):
        g = running_game()
        before = dict(g.market.prices)
        rates, _ = g.market.next_prices()
        for code, rate in rates.items():
            self.assertLessEqual(abs(rate), 0.05)
            self.assertEqual(g.market.prices[code] % 10, 0)            # 10원 단위
            self.assertAlmostEqual(g.market.prices[code], before[code] * (1 + rate), delta=5)

    def test_volume_pushes_price_up(self):
        # 순매수 100주 → +5% 효과. 무작위 ±2%가 더해지니 최소 +3%, 최대 +5%(한도)
        g = running_game()
        g.buy('kim', 'BADA', 100)
        rates, _ = g.market.next_prices()
        self.assertTrue(0.03 <= rates['BADA'] <= 0.05)
        self.assertEqual(g.market.net_volume['BADA'], 0)               # 초기화됨

    def test_news_rate(self):
        # 뉴스 종목은 뉴스 변동률을 그대로 쓴다 (한도 ±5%를 넘을 수 있음)
        g = running_game()
        rates, _ = g.market.next_prices(news=('STAR', 0.12))
        self.assertEqual(rates['STAR'], 0.12)
        self.assertEqual(g.market.prices['STAR'], 16_800)

    def test_volume_alone_never_halts(self):
        # 거래량만으로는 −5%까지만 떨어지므로 거래 정지(−10%)가 되지 않는다
        g = running_game()
        g.market.net_volume['BADA'] = -200
        _, halted = g.market.next_prices()
        self.assertNotIn('BADA', halted)

    def test_halt_after_crash(self):
        # 악재 뉴스 −12% → 다음 라운드 거래 정지
        g = running_game()
        _, halted = g.market.next_prices(news=('BADA', -0.12))
        self.assertIn('BADA', halted)
        self.assertEqual(g.buy('lee', 'BADA', 1), (False, 'Halted'))

    def test_ranking(self):
        g = running_game()
        g.buy('kim', 'HANB', 10)
        g.market.prices['HANB'] = 80_000
        self.assertEqual(g.ranking(), [('kim', 1_100_000), ('lee', 1_000_000)])


if __name__ == '__main__':
    unittest.main()
