# tests/test_game.py — game.py 단위 테스트 (서버 없이 실행)
# 실행: stockbattle 폴더에서  python -m unittest tests.test_game -v

import random
import unittest

from game import Game, INIT_CASH
from news import News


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

    def test_max_qty(self):
        g = running_game()
        self.assertEqual(g.max_qty('kim', 'BADA', 'BUY'), 125)          # 1,000,000 // 8,000
        g.buy('kim', 'STAR', 7)
        self.assertEqual(g.max_qty('kim', 'STAR', 'SELL'), 7)
        self.assertEqual(g.max_qty('kim', 'HANB', 'SELL'), 0)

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


class TestNews(unittest.TestCase):
    def test_news_every_block_of_3(self):
        # 무작위 시드 200개 × 9라운드: 1~3, 4~6, 7~9 묶음마다 긴급 뉴스가 최소 1번
        for seed in range(200):
            g = Game(rng=random.Random(seed))
            g.add_player('kim')
            g.add_player('lee')
            g.state, g.rounds = 'RUNNING', 9
            news_rounds = []
            for n in range(1, 10):
                g.open_round(n)
                if g.news:
                    news_rounds.append(n)
                g.close_round()
            for block in ((1, 2, 3), (4, 5, 6), (7, 8, 9)):
                self.assertTrue(any(n in block for n in news_rounds), (seed, news_rounds))

    def test_short_game_last_round_forced(self):
        # 2라운드짜리 게임도 마지막 라운드까지 없으면 강제
        for seed in range(50):
            g = Game(rng=random.Random(seed))
            g.add_player('kim')
            g.state, g.rounds = 'RUNNING', 2
            got = []
            for n in (1, 2):
                g.open_round(n)
                got.append(g.news is not None)
                g.close_round()
            self.assertTrue(any(got), seed)

    def test_seed_fixes_news_schedule(self):
        # 같은 seed면 거래를 다르게 해도 긴급 뉴스 라운드·종목이 같다 (시연 연습용)
        def play(seed, trade):
            g = Game(seed=seed)
            g.add_player('kim')
            g.add_player('lee')
            g.state, g.rounds = 'RUNNING', 6
            out = []
            for n in range(1, 7):
                hint_to = g.open_round(n)
                if trade:
                    g.buy('kim', 'BADA', 50)
                out.append((n, g.news.code if g.news else None, hint_to))
                g.close_round()
            return out
        self.assertEqual(play(7, trade=False), play(7, trade=True))
        self.assertNotEqual(play(7, False), play(8, False))

    def test_hint_whenever_news(self):
        g = running_game()
        for n in range(1, 10):
            hint_to = g.open_round(n)
            self.assertEqual(hint_to is not None, g.news is not None)   # 긴급 뉴스가 있으면 힌트도 있다
            g.close_round()

    def test_admin_event_counts_for_block(self):
        # 관리자 뉴스도 묶음의 1번으로 친다 → 3라운드에 강제하지 않는다
        g = running_game()
        g.rounds = 9
        g.open_round(1)
        g.set_event('HANB', '10', '수주')
        self.assertTrue(g.block_has_news)

    def test_news_applied_at_close(self):
        g = running_game()
        g.news = News('HANB', 'GOOD', 0.10, '한빛전자 수주')
        result = g.close_round()
        self.assertEqual(g.market.prices['HANB'], 77_000)
        self.assertEqual(result['news'].code, 'HANB')
        self.assertIsNone(g.news)                                      # 한 번 쓰면 사라짐

    def test_delist_news_wipes_holdings(self):
        g = running_game()
        g.buy('kim', 'STAR', 10)
        g.news = News('STAR', 'DELIST', -1.0, '별빛게임즈 감사의견 거절')
        result = g.close_round()
        self.assertEqual(result['delisted'], [('STAR', '상장폐지 사유 발생')])
        self.assertEqual(g.market.prices['STAR'], 0)
        self.assertNotIn('STAR', g.accounts['kim'].holdings)          # 보유 주식 소멸
        self.assertNotIn('STAR', result['halted'])                      # 정지가 아니라 폐지
        g.market_open = True
        self.assertEqual(g.buy('kim', 'STAR', 1), (False, 'Delisted'))

    def test_delist_below_half(self):
        g = running_game()
        g.market.prices['BADA'] = 4_200                                 # 시작가 8,000의 52.5%
        g.news = News('BADA', 'BAD', -0.10, '바다해운 좌초')            # → 3,780 (50% 미만)
        result = g.close_round()
        self.assertIn(('BADA', '주가가 시작가의 50% 미만으로 하락'), result['delisted'])

    def test_move_news_top_and_brief(self):
        # 1% 이상 움직인 종목: 가장 큰 1개는 기사(top), 그다음은 시황(brief)
        g = running_game()
        g.news = None
        g.market.rng = random.Random(1)
        g.buy('kim', 'BADA', 100)                                       # BADA 순매수 → +3% 이상
        result = g.close_round()
        code, rate, text = result['top']
        self.assertEqual(code, 'BADA')
        self.assertIn('플레이어 순매수 100주', text)
        for c, r, kw in result['brief']:
            self.assertNotEqual(c, 'BADA')
            self.assertGreaterEqual(abs(r), 0.01)
            self.assertLessEqual(abs(r), abs(rate))
            self.assertFalse(any(ch in kw for ch in ':,=/'))           # 프로토콜 구분자 없음

    def test_small_move_not_reported(self):
        g = running_game()
        for code in g.market.prices:
            g.market.net_volume[code] = 0
        g.market.rng = random.Random(0)
        g.market.next_prices = lambda news=None: ({c: 0.005 for c in g.market.prices}, set())
        result = g.close_round()
        self.assertIsNone(result['top'])
        self.assertEqual(result['brief'], [])

    def test_words_never_repeat_before_deck_empty(self):
        from news import NewsWriter, WORDS
        w = NewsWriter(random.Random(3))
        words = WORDS['HANB']['good_small']
        picked = [w.small_reason('HANB', 0.02, 0) for _ in words]
        self.assertEqual(sorted(picked), sorted(words))

    def test_no_separator_in_words(self):
        from news import WORDS, REACTIONS
        for stock in WORDS.values():
            for words in stock.values():
                for word in words:
                    self.assertFalse(any(ch in word for ch in ':,=/'), word)

    def test_admin_event(self):
        g = running_game()
        self.assertEqual(g.set_event('HANB', '-12', '공장 화재'), (True, 1))
        self.assertEqual(g.news.rate, -0.12)
        self.assertEqual(g.news.text, '한빛전자 공장 화재')
        self.assertEqual(g.set_event('HANB', '0', 'x'), (False, 'Bad_Rate'))
        self.assertEqual(g.set_event('HANB', '99', 'x'), (False, 'Bad_Rate'))
        self.assertEqual(g.set_event('HANB', 'abc', 'x'), (False, 'Bad_Rate'))
        self.assertEqual(g.set_event('ABCD', '10', 'x'), (False, 'No_Such_Stock'))
        self.assertTrue(g.set_event('STAR', 'delist', '감사의견 거절')[0])
        g.market_open = False
        self.assertEqual(g.set_event('HANB', '10', 'x'), (False, 'Not_Running'))


class TestFreezeAndSettle(unittest.TestCase):
    def test_freeze_blocks_next_round(self):
        g = running_game()
        self.assertEqual(g.freeze('kim', 'lee'), (True, 2))
        self.assertTrue(g.buy('lee', 'HANB', 1)[0])                    # 이번 라운드는 아직 가능
        g.close_round()
        g.open_round(2)
        self.assertEqual(g.buy('lee', 'HANB', 1), (False, 'Frozen'))   # 다음 라운드 금지
        g.close_round()
        g.open_round(4)
        self.assertTrue(g.buy('lee', 'HANB', 1)[0])                    # 그다음 라운드는 풀림

    def test_freeze_errors(self):
        g = running_game()
        self.assertEqual(g.freeze('kim', 'kim'), (False, 'Self_Target'))
        self.assertEqual(g.freeze('kim', 'nobody'), (False, 'No_Such_User'))
        g.freeze('kim', 'lee')
        self.assertEqual(g.freeze('kim', 'lee'), (False, 'Item_Used'))       # 1번만
        g.add_player('park')
        self.assertEqual(g.freeze('park', 'lee'), (False, 'Already_Frozen'))
        g.rounds = 1
        self.assertEqual(g.freeze('lee', 'kim'), (False, 'Last_Round'))

    def test_settle_fee_and_tax(self):
        # kim: HANB 10주(70,000) → 80,000으로 올라 정산
        g = running_game()
        g.buy('kim', 'HANB', 10)
        g.market.prices['HANB'] = 80_000
        rows = g.settle()
        # 매도 800,000 · 수수료 800 → 현금 1,099,200 · 수익 99,200의 10% = 9,920 세금
        self.assertEqual(rows[0], ('kim', 800_000, 800, 9_920, 1_089_280, 89_280))
        self.assertEqual(rows[1], ('lee', 0, 0, 0, 1_000_000, 0))
        self.assertEqual(g.accounts['kim'].holdings, {})

    def test_settle_loss_no_tax(self):
        g = running_game()
        g.buy('kim', 'HANB', 10)
        g.market.prices['HANB'] = 60_000
        name, sold, fee, tax, final, profit = g.settle()[1]
        self.assertEqual((name, sold, fee, tax), ('kim', 600_000, 600, 0))
        self.assertEqual(profit, -100_600)


if __name__ == '__main__':
    unittest.main()
