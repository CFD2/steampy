from dataclasses import replace
from unittest import TestCase

from steampy.price_math import Fee, PriceMath, WalletPriceValues

ONE_CENT_WALLET = WalletPriceValues(currency=1, market_minimum=1, price_step=1)
ONE_CENT = PriceMath(wallet=ONE_CENT_WALLET, game_fee=Fee(0.10, 0), steam_fee=Fee(0.05, 0))
STEP_5 = replace(ONE_CENT, wallet=WalletPriceValues(currency=1, market_minimum=1, price_step=5))
STEP_100 = replace(ONE_CENT, wallet=WalletPriceValues(currency=1, market_minimum=100, price_step=100))
GAME_CAP = replace(ONE_CENT, game_fee=Fee(0.10, 50))
BOTH_CAPS = replace(ONE_CENT, game_fee=Fee(0.10, 50), steam_fee=Fee(0.05, 20))


class TestPriceMath(TestCase):
    def test_valid_price_rounds_and_keeps_the_market_minimum(self):
        self.assertEqual(ONE_CENT.valid_price(22), 22)
        self.assertEqual(STEP_100.valid_price(349), 300)
        self.assertEqual(STEP_100.valid_price(350), 400)
        self.assertEqual(STEP_100.valid_price(50), 100)

    def test_buyer_price_and_amount_received(self):
        self.assertEqual(ONE_CENT.buyer_price(1), 3)
        self.assertEqual(ONE_CENT.buyer_price(9), 11)
        self.assertEqual(ONE_CENT.buyer_price(88), 100)
        self.assertEqual(ONE_CENT.amount_received(100), 88)
        self.assertEqual(ONE_CENT.amount_received(3), 1)
        self.assertEqual(ONE_CENT.amount_received(2), 1)
        for buyer, received in ((10, 8), (50, 44), (200, 175), (22, 19)):
            self.assertEqual(ONE_CENT.amount_received(buyer), received, f'buyer={buyer}')
        self.assertEqual(STEP_100.buyer_price(100), 300)
        self.assertEqual(STEP_100.buyer_price(3000), 3500)
        self.assertEqual(STEP_100.amount_received(300), 100)
        self.assertEqual(STEP_100.amount_received(1200), 1000)
        self.assertEqual(STEP_100.amount_received(1250), 1000)

    def test_fee_caps_and_no_game_fee(self):
        self.assertEqual(GAME_CAP.buyer_price(400), 460)
        self.assertEqual(GAME_CAP.buyer_price(500), 575)
        self.assertEqual(GAME_CAP.buyer_price(1000), 1100)
        self.assertEqual(GAME_CAP.amount_received(1100), 1000)
        self.assertEqual(GAME_CAP.amount_received(575), 500)
        no_game_fee = replace(ONE_CENT, game_fee=Fee(0.0, 0))
        self.assertEqual(no_game_fee.buyer_price(100), 105)
        self.assertEqual(no_game_fee.amount_received(105), 100)

    def test_amount_received_round_trips_to_the_same_price(self):
        cases = ((ONE_CENT, 1), (ONE_CENT, 8), (ONE_CENT, 88), (STEP_100, 100), (STEP_100, 1000))
        for price_math, received in cases:
            self.assertEqual(
                price_math.amount_received(price_math.buyer_price(received)),
                received,
                f'received={received}',
            )
        for received in range(1, 20000):
            self.assertEqual(
                BOTH_CAPS.amount_received(BOTH_CAPS.buyer_price(received)),
                received,
                f'received={received}',
            )

    def test_buyer_price_stays_within_the_buyer_amount(self):
        cases = (
            (ONE_CENT, 3),
            (ONE_CENT, 11),
            (ONE_CENT, 100),
            (ONE_CENT, 10),
            (ONE_CENT, 50),
            (ONE_CENT, 200),
            (STEP_100, 300),
            (STEP_100, 1200),
        )
        for price_math, buyer in cases:
            self.assertLessEqual(
                price_math.buyer_price(price_math.amount_received(buyer)),
                buyer,
                f'buyer={buyer}',
            )
        for price_math, top in ((STEP_5, 4999), (STEP_100, 20000), (BOTH_CAPS, 20000)):
            for buyer in range(price_math.min_buyer_price, top + 1):
                self.assertLessEqual(
                    price_math.buyer_price(price_math.amount_received(buyer)),
                    buyer,
                    f'buyer={buyer}',
                )
