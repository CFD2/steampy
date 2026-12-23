import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

from steampy.exceptions import ApiException, LoginRequired, TooManyRequests
from steampy.market import SteamMarket
from steampy.models import Currency, GameOptions
from steampy.price_math import Fee, WalletPriceValues


class DummyResponse:
    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text

    def json(self):
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data


MISSING = object()


def make_order_row(buy_orderid='1001', recent_price=15, recent_price_currency=20, **order_overrides):
    order = {
        'appid': 730,
        'hash_name': 'Item',
        'wallet_currency': 20,
        'price': 12,
        'quantity': '2',
        'quantity_remaining': '2',
        'buy_orderid': str(buy_orderid),
        'time_created': 1764000000,
    }
    order.update(order_overrides)
    row = {
        'order': order,
        'description': {'appid': 730, 'market_hash_name': 'Item'},
    }
    if recent_price is not MISSING:
        row['recent_price'] = recent_price
    if recent_price_currency is not MISSING:
        row['recent_price_currency'] = recent_price_currency
    return row


def make_listing_row(
    listingid='5001', market_hash_name='Item', recent_price=5, recent_price_currency=20, market_low=5
):
    row = {
        'listing': {
            'listingid': str(listingid),
            'asset': {
                'appid': 730,
                'contextid': '2',
                'id': '7001',
                'classid': '100',
                'instanceid': '0',
                'amount': '1',
                'status': 2,
            },
            'price': '8697',
            'fee': '1303',
            'status': 1,
            'active': True,
            'time_created': 1764000000,
            'time_finish_hold': 0,
        },
        'description': {'appid': 730, 'market_hash_name': market_hash_name},
        'asset': {},
    }
    if recent_price is not MISSING:
        row['recent_price'] = recent_price
    if recent_price_currency is not MISSING:
        row['recent_price_currency'] = recent_price_currency
    if market_low is not MISSING:
        row['market_low'] = market_low
    return row


def make_query_reply(rows=None, **data):
    rows = [] if rows is None else rows
    reply = {'eResult': 1, 'cTotal': len(rows), 'rgItems': rows}
    reply.update(data)
    for key, value in list(reply.items()):
        if value is MISSING:
            del reply[key]
    return {'data': reply}


def make_billing_reply(**wallet):
    wallet_info = {
        'success': 1,
        'wallet_currency': 20,
        'wallet_market_minimum': '1',
        'wallet_currency_increment': '1',
    }
    wallet_info.update(wallet)
    for key, value in list(wallet_info.items()):
        if value is MISSING:
            del wallet_info[key]
    return {'data': {'success': True, 'wallet_info': wallet_info}}


def make_fee_reply(**changes):
    reply = {
        'success': 1,
        'publisher_fee': {'fee_rate': '0.0700000001234', 'fee_cap': '0'},
        'steam_fee': {'fee_rate': '0.0300000000000000056', 'fee_cap': '0'},
    }
    reply.update(changes)
    for key, value in list(reply.items()):
        if value is MISSING:
            del reply[key]
    return reply


MARKET_QUERY_METHODS = (
    'get_my_buy_orders',
    'get_my_active_listings',
    'get_my_pending_listings',
    'get_my_wallet_price_values',
)


def invalid_action_replies():
    return [
        ('status 302', DummyResponse(status_code=302)),
        ('status 500', DummyResponse(status_code=500)),
        ('not json', DummyResponse(json_data=json.JSONDecodeError('bad', 'doc', 0))),
        ('null body', DummyResponse(json_data=None)),
        ('list body', DummyResponse(json_data=[])),
        ('no data', DummyResponse(json_data={})),
        ('data not dict', DummyResponse(json_data={'data': []})),
    ]


def invalid_query_replies():
    return [
        *invalid_action_replies(),
        ('eResult 2', DummyResponse(json_data=make_query_reply(eResult=2))),
        ('eResult missing', DummyResponse(json_data=make_query_reply(eResult=MISSING))),
        ('rgItems missing', DummyResponse(json_data=make_query_reply(rgItems=MISSING))),
        ('rgItems null', DummyResponse(json_data=make_query_reply(rgItems=None))),
        ('rgItems dict', DummyResponse(json_data=make_query_reply(rgItems={}))),
        ('rgItems string', DummyResponse(json_data=make_query_reply(rgItems='x'))),
        ('cTotal missing', DummyResponse(json_data=make_query_reply(cTotal=MISSING))),
        ('cTotal string', DummyResponse(json_data=make_query_reply(cTotal='1'))),
        ('cTotal float', DummyResponse(json_data=make_query_reply(cTotal=1.0))),
        ('cTotal bool', DummyResponse(json_data=make_query_reply(cTotal=True))),
        ('cTotal negative', DummyResponse(json_data=make_query_reply(cTotal=-1))),
    ]


def make_market(*responses):
    market = SteamMarket(MagicMock())
    market.was_login_executed = True
    market._request = MagicMock(side_effect=list(responses))
    return market


def make_sell_market(reply):
    market = make_market(DummyResponse(json_data=reply))
    market._session_id = 'sid'
    market._steam_guard = {'steamid': '1', 'identity_secret': 'aWRlbnRpdHk='}
    return market


def sent_qps(market):
    return [call.kwargs['params']['qp'] for call in market._request.call_args_list]


class TestSteamMarketUnit(TestCase):
    def test_create_buy_order_raises_when_failed_without_confirmation(self):
        market = SteamMarket(MagicMock())
        market.was_login_executed = True
        market._session_id = 'sid'
        market._request = MagicMock(return_value=DummyResponse(json_data={'success': 0, 'message': 'failed'}))

        with self.assertRaises(ApiException):
            market.create_buy_order('AK-47', '10.00', 2, GameOptions.CS, Currency.USD)

    def test_buy_item_raises_on_non_success_wallet_info(self):
        market = SteamMarket(MagicMock())
        market.was_login_executed = True
        market._session_id = 'sid'
        market._request = MagicMock(return_value=DummyResponse(json_data={'wallet_info': {'success': 0}}))

        with self.assertRaises(ApiException):
            market.buy_item('AK-47', '1', 100, 10, GameOptions.CS, Currency.USD)

    def test_get_my_buy_orders_makes_one_request_with_expected_url_and_params(self):
        market = make_market(DummyResponse(json_data=make_query_reply()))

        market.get_my_buy_orders()

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/actions',
            params={'q': 'QueryMyBuyOrders', 'qp': '[0,50,true]'},
            headers={'x-valve-request-type': 'queryAction'},
            allow_redirects=False,
        )

    def test_get_my_wallet_price_values_makes_one_request_with_expected_url_and_params(self):
        market = make_market(DummyResponse(json_data=make_billing_reply()))

        market.get_my_wallet_price_values()

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/actions',
            params={'q': 'QueryUserBillingInfo', 'qp': '[]'},
            headers={'x-valve-request-type': 'queryAction'},
            allow_redirects=False,
        )

    def test_get_my_wallet_price_values_returns_values(self):
        reply = make_billing_reply(wallet_market_minimum='3', wallet_currency_increment='5')
        market = make_market(DummyResponse(json_data=reply))

        self.assertEqual(
            market.get_my_wallet_price_values(),
            WalletPriceValues(currency=20, market_minimum=3, price_step=5),
        )

    def test_get_my_wallet_price_values_raises_for_bad_reply(self):
        outer_success_false = make_billing_reply()
        outer_success_false['data']['success'] = False
        cases = [
            ("isn't successful", {'data': {'success': False}}),
            ("isn't successful", {'data': {'success': True}}),
            ("isn't successful", make_billing_reply(success=0)),
            ("isn't successful", outer_success_false),
            ('no valid wallet price value', make_billing_reply(wallet_currency=MISSING)),
            ('no valid wallet price value', make_billing_reply(wallet_market_minimum=MISSING)),
            ('no valid wallet price value', make_billing_reply(wallet_currency_increment=MISSING)),
            ('no valid wallet price value', make_billing_reply(wallet_market_minimum='abc')),
            ('no valid wallet price value', make_billing_reply(wallet_currency_increment='abc')),
            ('no valid wallet price value', make_billing_reply(wallet_market_minimum=None)),
            ("aren't valid", make_billing_reply(wallet_market_minimum='0')),
            ("aren't valid", make_billing_reply(wallet_currency_increment='0')),
            ("aren't valid", make_billing_reply(wallet_market_minimum='-1')),
        ]
        for message, reply in cases:
            with self.subTest(f'{message}: {reply}'):
                market = make_market(DummyResponse(json_data=reply))
                with self.assertRaises(ApiException) as context:
                    market.get_my_wallet_price_values()
                self.assertIn(message, str(context.exception))

    def test_get_price_math_makes_one_request_with_expected_url_and_params(self):
        wallet = WalletPriceValues(currency=20, market_minimum=1, price_step=1)
        market = make_market(DummyResponse(json_data=make_fee_reply()))

        market.get_price_math(GameOptions.CS, wallet)

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/ajaxfeestructure/',
            params={'appid': 730},
        )

    def test_get_price_math_returns_fees(self):
        wallet = WalletPriceValues(currency=20, market_minimum=1, price_step=1)
        market = make_market(DummyResponse(json_data=make_fee_reply()))

        price_math = market.get_price_math(GameOptions.CS, wallet)

        self.assertEqual(price_math.wallet, wallet)
        self.assertEqual(price_math.game_fee, Fee(0.0700000001234, 0))
        self.assertEqual(price_math.steam_fee, Fee(0.0300000000000000056, 0))

    def test_get_price_math_reads_fee_caps(self):
        wallet = WalletPriceValues(currency=20, market_minimum=1, price_step=1)
        reply = make_fee_reply(
            publisher_fee={'fee_rate': '0.0700000001234', 'fee_cap': '50'},
            steam_fee={'fee_rate': '0.0300000000000000056', 'fee_cap': '20'},
        )
        market = make_market(DummyResponse(json_data=reply))

        price_math = market.get_price_math(GameOptions.CS, wallet)

        self.assertEqual(price_math.game_fee.cap, 50)
        self.assertEqual(price_math.steam_fee.cap, 20)

    def test_get_price_math_raises_on_429(self):
        wallet = WalletPriceValues(currency=20, market_minimum=1, price_step=1)
        market = make_market(DummyResponse(status_code=429))

        with self.assertRaises(TooManyRequests):
            market.get_price_math(GameOptions.CS, wallet)

    def test_get_price_math_raises_for_bad_reply(self):
        wallet = WalletPriceValues(currency=20, market_minimum=1, price_step=1)
        cases = [
            ('status 500', DummyResponse(status_code=500), 'HTTP 500'),
            ('not JSON', DummyResponse(json_data=json.JSONDecodeError('bad', 'doc', 0)), 'not JSON'),
            ('list body', DummyResponse(json_data=[]), "isn't successful"),
            ('success 0', DummyResponse(json_data=make_fee_reply(success=0)), "isn't successful"),
            (
                'publisher_fee missing',
                DummyResponse(json_data=make_fee_reply(publisher_fee=MISSING)),
                'publisher_fee',
            ),
            (
                'steam_fee missing',
                DummyResponse(json_data=make_fee_reply(steam_fee=MISSING)),
                'steam_fee',
            ),
            (
                'publisher_fee not dict',
                DummyResponse(json_data=make_fee_reply(publisher_fee='x')),
                'publisher_fee',
            ),
            (
                'fee_rate invalid',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': 'x'})),
                'fee_rate',
            ),
            (
                'fee_cap invalid',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': '0.10', 'fee_cap': 'x'})),
                'fee_cap',
            ),
            (
                'fee_cap not integer',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': '0.10', 'fee_cap': '12.5'})),
                'fee_cap',
            ),
            (
                'fee_rate too high',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': '1'})),
                'fee_rate',
            ),
            (
                'fee_rate negative',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': '-0.1'})),
                'fee_rate',
            ),
            (
                'fee_rate nan',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': 'nan'})),
                'fee_rate',
            ),
            (
                'fee_cap negative',
                DummyResponse(json_data=make_fee_reply(publisher_fee={'fee_rate': '0.10', 'fee_cap': '-1'})),
                'fee_cap',
            ),
        ]
        for name, response, message in cases:
            with self.subTest(name):
                market = make_market(response)
                with self.assertRaises(ApiException) as context:
                    market.get_price_math(GameOptions.CS, wallet)
                self.assertIn(message, str(context.exception))

    def test_get_price_math_requires_login(self):
        wallet = WalletPriceValues(currency=20, market_minimum=1, price_step=1)
        market = SteamMarket(MagicMock())
        market._request = MagicMock()

        with self.assertRaises(LoginRequired):
            market.get_price_math(GameOptions.CS, wallet)

        market._request.assert_not_called()

    def test_get_my_active_listings_makes_one_request_with_expected_url_and_params(self):
        market = make_market(DummyResponse(json_data=make_query_reply()))

        market.get_my_active_listings()

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/actions',
            params={'q': 'QueryMyListings', 'qp': '[0,50,{"bGetAllData":true,"category":"active"}]'},
            headers={'x-valve-request-type': 'queryAction'},
            allow_redirects=False,
        )

    def test_get_my_pending_listings_makes_one_request_with_expected_url_and_params(self):
        market = make_market(DummyResponse(json_data=make_query_reply()))

        market.get_my_pending_listings()

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/actions',
            params={'q': 'QueryMyListings', 'qp': '[0,50,{"bGetAllData":true,"category":"pendingconfirmation"}]'},
            headers={'x-valve-request-type': 'queryAction'},
            allow_redirects=False,
        )

    def test_get_my_buy_orders_returns_order_dicts(self):
        rows = [make_order_row('1001'), make_order_row('1002'), make_order_row('1003')]
        market = make_market(DummyResponse(json_data=make_query_reply(rows)))

        result = market.get_my_buy_orders()

        expected_order = {
            'appid': 730,
            'hash_name': 'Item',
            'wallet_currency': 20,
            'price': 12,
            'quantity': '2',
            'quantity_remaining': '2',
            'time_created': 1764000000,
            'recent_price': 15,
            'recent_price_currency': 20,
        }
        expected = [
            {**expected_order, 'buy_orderid': '1001'},
            {**expected_order, 'buy_orderid': '1002'},
            {**expected_order, 'buy_orderid': '1003'},
        ]
        self.assertEqual(result, expected)

    def test_get_my_buy_orders_copies_recent_price_from_the_row(self):
        rows = [
            make_order_row('1001', recent_price=15, recent_price_currency=20),
            make_order_row('1002', recent_price=35, recent_price_currency=3),
        ]
        market = make_market(DummyResponse(json_data=make_query_reply(rows)))

        result = market.get_my_buy_orders()

        self.assertEqual(
            [(order['recent_price'], order['recent_price_currency']) for order in result],
            [(15, 20), (35, 3)],
        )

    def test_get_my_buy_orders_reads_rows_without_recent_price(self):
        rows = [
            make_order_row('1001', recent_price=MISSING, recent_price_currency=MISSING),
            make_order_row('1002', recent_price=MISSING, recent_price_currency=MISSING),
        ]
        market = make_market(DummyResponse(json_data=make_query_reply(rows)))

        result = market.get_my_buy_orders()

        self.assertEqual([order['buy_orderid'] for order in result], ['1001', '1002'])
        for order in result:
            for key in ('recent_price', 'recent_price_currency'):
                self.assertNotIn(key, order)

    def test_market_query_copies_recent_price_and_market_low_into_listing(self):
        for method in ('get_my_active_listings', 'get_my_pending_listings'):
            with self.subTest(method):
                rows = [
                    make_listing_row('5001', recent_price=7, recent_price_currency=20, market_low=3),
                    make_listing_row('5002', recent_price=11, recent_price_currency=3, market_low=9),
                ]
                market = make_market(DummyResponse(json_data=make_query_reply(rows)))

                result = getattr(market, method)()

                self.assertEqual(
                    [(listing['recent_price'], listing['recent_price_currency'], listing['market_low']) for listing in result],
                    [(7, 20, 3), (11, 3, 9)],
                )
                self.assertEqual([listing['listingid'] for listing in result], ['5001', '5002'])

    def test_market_query_reads_listing_rows_without_recent_price(self):
        for method in ('get_my_active_listings', 'get_my_pending_listings'):
            with self.subTest(method):
                rows = [
                    make_listing_row('5001', recent_price=MISSING, recent_price_currency=MISSING, market_low=MISSING),
                    make_listing_row('5002', recent_price=MISSING, recent_price_currency=MISSING, market_low=MISSING),
                ]
                market = make_market(DummyResponse(json_data=make_query_reply(rows)))

                result = getattr(market, method)()

                self.assertEqual([listing['listingid'] for listing in result], ['5001', '5002'])
                for listing in result:
                    for key in ('recent_price', 'recent_price_currency', 'market_low'):
                        self.assertNotIn(key, listing)

    def test_get_my_active_listings_reads_rows_without_market_low(self):
        row = make_listing_row('5001', market_low=MISSING)
        market = make_market(DummyResponse(json_data=make_query_reply([row])))

        result = market.get_my_active_listings()

        self.assertEqual(
            [(listing['recent_price'], listing['recent_price_currency']) for listing in result],
            [(5, 20)],
        )
        self.assertNotIn('market_low', result[0])

    def test_get_my_buy_orders_keeps_partly_filled_quantities(self):
        row = make_order_row(quantity='10', quantity_remaining='4')
        market = make_market(DummyResponse(json_data=make_query_reply([row])))

        result = market.get_my_buy_orders()

        self.assertEqual(result[0]['quantity'], '10')
        self.assertEqual(result[0]['quantity_remaining'], '4')

    def test_market_query_returns_empty_list(self):
        cases = [
            ('buy orders', 'get_my_buy_orders', '[0,50,true]'),
            ('active listings', 'get_my_active_listings', '[0,50,{"bGetAllData":true,"category":"active"}]'),
            (
                'pending listings',
                'get_my_pending_listings',
                '[0,50,{"bGetAllData":true,"category":"pendingconfirmation"}]',
            ),
        ]
        for name, method, qp in cases:
            with self.subTest(name):
                market = make_market(DummyResponse(json_data=make_query_reply()))
                self.assertEqual(getattr(market, method)(), [])
                self.assertEqual(sent_qps(market), [qp])

    def test_market_query_copies_market_hash_name_into_asset(self):
        for method in ('get_my_active_listings', 'get_my_pending_listings'):
            with self.subTest(method):
                rows = [make_listing_row('5001', 'Alpha Item'), make_listing_row('5002', 'Beta Item')]
                market = make_market(DummyResponse(json_data=make_query_reply(rows)))

                result = getattr(market, method)()

                self.assertEqual(
                    [listing['asset']['market_hash_name'] for listing in result],
                    ['Alpha Item', 'Beta Item'],
                )
                self.assertEqual([listing['listingid'] for listing in result], ['5001', '5002'])
                for listing in result:
                    self.assertIsInstance(listing['price'], str)
                    self.assertIsInstance(listing['fee'], str)

    def test_get_my_buy_orders_reads_one_page(self):
        for count in (50, 3):
            with self.subTest(count):
                rows = [make_order_row(i) for i in range(count)]
                market = make_market(DummyResponse(json_data=make_query_reply(rows)))

                result = market.get_my_buy_orders()

                self.assertEqual(sent_qps(market), ['[0,50,true]'])
                self.assertEqual(result, [row['order'] for row in rows])

    def test_get_my_buy_orders_pages_through_all_orders(self):
        rows = [make_order_row(i) for i in range(66)]
        pages = [
            make_query_reply(rows[:50], cTotal=66),
            make_query_reply(rows[50:], cTotal=66),
        ]
        market = make_market(*[DummyResponse(json_data=page) for page in pages])

        result = market.get_my_buy_orders()

        self.assertEqual(sent_qps(market), ['[0,50,true]', '[50,50,true]'])
        self.assertEqual(result, [row['order'] for row in rows])

    def test_market_query_pages_through_all_listings(self):
        for method, category in (
            ('get_my_active_listings', 'active'),
            ('get_my_pending_listings', 'pendingconfirmation'),
        ):
            with self.subTest(category):
                rows = [make_listing_row(i) for i in range(52)]
                pages = [
                    make_query_reply(rows[:50], cTotal=52),
                    make_query_reply(rows[50:], cTotal=52),
                ]
                market = make_market(*[DummyResponse(json_data=page) for page in pages])

                result = getattr(market, method)()

                qp_options = f'{{"bGetAllData":true,"category":"{category}"}}'
                self.assertEqual(sent_qps(market), [f'[0,50,{qp_options}]', f'[50,50,{qp_options}]'])
                self.assertEqual([listing['listingid'] for listing in result], [str(i) for i in range(52)])

    def test_get_my_buy_orders_raises_when_later_page_fails(self):
        rows = [make_order_row(i) for i in range(50)]
        first_page = DummyResponse(json_data=make_query_reply(rows, cTotal=51))
        cases = [
            ('status 500', DummyResponse(status_code=500)),
            ('not json', DummyResponse(json_data=json.JSONDecodeError('bad', 'doc', 0))),
            ('eResult 2', DummyResponse(json_data=make_query_reply(eResult=2))),
        ]
        for name, response in cases:
            with self.subTest(name):
                market = make_market(first_page, response)
                with self.assertRaises(ApiException):
                    market.get_my_buy_orders()

    def test_market_query_raises_for_invalid_reply(self):
        methods = [
            ('buy orders', 'get_my_buy_orders'),
            ('active listings', 'get_my_active_listings'),
            ('pending listings', 'get_my_pending_listings'),
        ]
        for label, method in methods:
            for name, response in invalid_query_replies():
                with self.subTest(f'{label}: {name}'):
                    market = make_market(response)
                    with self.assertRaises(ApiException):
                        getattr(market, method)()
        for name, response in invalid_action_replies():
            with self.subTest(f'wallet price values: {name}'):
                market = make_market(response)
                with self.assertRaises(ApiException):
                    market.get_my_wallet_price_values()

    def test_market_query_raises_logged_out_on_redirect(self):
        for method in MARKET_QUERY_METHODS:
            with self.subTest(method):
                market = make_market(DummyResponse(status_code=302))
                with self.assertRaises(ApiException) as context:
                    getattr(market, method)()

                self.assertIn('logged out', str(context.exception))

    def test_market_query_raises_on_429(self):
        for method in MARKET_QUERY_METHODS:
            with self.subTest(method):
                market = make_market(DummyResponse(status_code=429))
                with self.assertRaises(TooManyRequests):
                    getattr(market, method)()

        rows = [make_order_row(i) for i in range(50)]
        market = make_market(
            DummyResponse(json_data=make_query_reply(rows, cTotal=51)),
            DummyResponse(status_code=429),
        )
        with self.assertRaises(TooManyRequests):
            market.get_my_buy_orders()

    def test_get_my_buy_orders_raises_when_later_page_has_no_total(self):
        rows = [make_order_row(i) for i in range(51)]
        market = make_market(
            DummyResponse(json_data=make_query_reply(rows[:50], cTotal=51)),
            DummyResponse(json_data=make_query_reply(rows[50:], cTotal=MISSING)),
        )

        with self.assertRaises(ApiException):
            market.get_my_buy_orders()

    def test_get_my_buy_orders_raises_when_later_page_total_differs(self):
        rows = [make_order_row(i) for i in range(66)]
        market = make_market(
            DummyResponse(json_data=make_query_reply(rows[:50], cTotal=66)),
            DummyResponse(json_data=make_query_reply(rows[50:], cTotal=67)),
        )

        with self.assertRaises(ApiException):
            market.get_my_buy_orders()

    def test_get_my_buy_orders_raises_when_a_page_is_short(self):
        rows = [make_order_row(i) for i in range(150)]
        market = make_market(
            DummyResponse(json_data=make_query_reply(rows[:50], cTotal=150)),
            DummyResponse(json_data=make_query_reply([], cTotal=150)),
            DummyResponse(json_data=make_query_reply(rows[100:], cTotal=150)),
        )

        with self.assertRaises(ApiException):
            market.get_my_buy_orders()

        self.assertEqual(sent_qps(market), ['[0,50,true]', '[50,50,true]'])

    def test_market_query_raises_when_row_count_differs_from_total(self):
        for method, make_row in (
            ('get_my_buy_orders', make_order_row),
            ('get_my_active_listings', make_listing_row),
        ):
            for name, pages in (
                (
                    'one page with too many rows',
                    [make_query_reply([make_row(i) for i in range(3)], cTotal=2)],
                ),
                (
                    'one page with too few rows',
                    [make_query_reply([make_row(i) for i in range(2)], cTotal=3)],
                ),
                (
                    'two pages with too few rows',
                    [
                        make_query_reply([make_row(i) for i in range(50)], cTotal=66),
                        make_query_reply([make_row(i) for i in range(50, 60)], cTotal=66),
                    ],
                ),
                (
                    'two pages with too many rows',
                    [
                        make_query_reply([make_row(i) for i in range(50)], cTotal=60),
                        make_query_reply([make_row(i) for i in range(50, 61)], cTotal=60),
                    ],
                ),
            ):
                with self.subTest(f'{method}: {name}'):
                    market = make_market(*[DummyResponse(json_data=page) for page in pages])
                    with self.assertRaises(ApiException):
                        getattr(market, method)()

    def test_get_my_buy_orders_raises_for_invalid_order_rows(self):
        row = make_order_row()
        cases = [
            ('row not dict', 'x'),
            ('no order', {key: value for key, value in row.items() if key != 'order'}),
            ('order not dict', {**row, 'order': 'x'}),
        ]
        for name, order_row in cases:
            with self.subTest(name):
                market = make_market(DummyResponse(json_data=make_query_reply([order_row])))
                with self.assertRaises(ApiException):
                    market.get_my_buy_orders()

    def test_market_query_raises_for_invalid_listing_rows(self):
        row = make_listing_row()
        cases = [
            ('row not dict', 'x'),
            ('no listing', {key: value for key, value in row.items() if key != 'listing'}),
            ('listing not dict', {**row, 'listing': 'x'}),
            ('no asset', {**row, 'listing': {key: value for key, value in row['listing'].items() if key != 'asset'}}),
            ('asset not dict', {**row, 'listing': {**row['listing'], 'asset': []}}),
            ('no description', {key: value for key, value in row.items() if key != 'description'}),
            ('no market_hash_name', {**row, 'description': {}}),
            ('market_hash_name not str', {**row, 'description': {'market_hash_name': 5}}),
        ]
        for method in ('get_my_active_listings', 'get_my_pending_listings'):
            for name, listing_row in cases:
                with self.subTest(f'{method}: {name}'):
                    market = make_market(DummyResponse(json_data=make_query_reply([listing_row])))
                    with self.assertRaises(ApiException):
                        getattr(market, method)()

    def test_market_query_errors_do_not_include_the_reply(self):
        marker = 'made-up-marker-4c1f'
        row = make_listing_row()
        cases = [
            (
                'not json',
                'get_my_active_listings',
                DummyResponse(json_data=json.JSONDecodeError('bad', 'doc', 0), text=marker),
            ),
            ('status 500', 'get_my_active_listings', DummyResponse(status_code=500, text=marker)),
            ('data is marker', 'get_my_active_listings', DummyResponse(json_data={'data': marker})),
            (
                'eResult 2 with message',
                'get_my_active_listings',
                DummyResponse(json_data=make_query_reply(eResult=2, message=marker)),
            ),
            (
                'order is marker',
                'get_my_buy_orders',
                DummyResponse(json_data=make_query_reply([{'order': marker}])),
            ),
            (
                'description note',
                'get_my_pending_listings',
                DummyResponse(
                    json_data=make_query_reply(
                        [{**row, 'description': {'market_hash_name': None, 'note': marker}}]
                    )
                ),
            ),
        ]
        for name, method, response in cases:
            with self.subTest(name):
                market = make_market(response)
                with self.assertRaises(ApiException) as context:
                    getattr(market, method)()

                message = str(context.exception)
                self.assertNotIn(marker, message)
                self.assertLess(len(message), 500)

    def test_market_query_requires_login(self):
        for method in MARKET_QUERY_METHODS:
            with self.subTest(method):
                market = SteamMarket(MagicMock())
                market._request = MagicMock()
                with self.assertRaises(LoginRequired):
                    getattr(market, method)()
                market._request.assert_not_called()

    def test_create_buy_order_raises_with_steam_message_and_single_request(self):
        market = SteamMarket(MagicMock())
        market.was_login_executed = True
        market._session_id = 'sid'
        market._request = MagicMock(
            return_value=DummyResponse(json_data={'success': 25, 'message': 'There was a problem with your order'})
        )

        with self.assertRaises(ApiException) as context:
            market.create_buy_order('AK-47', '10.00', 2, GameOptions.CS, Currency.USD)

        self.assertIn('There was a problem with your order', str(context.exception))
        self.assertEqual(market._request.call_count, 1)

    def test_create_sell_order_confirms_the_listing_of_the_same_game(self):
        market = make_sell_market({'success': True, 'needs_mobile_confirmation': True})
        conf = [{'id': '5', 'nonce': 'n5'}, {'id': '6', 'nonce': 'n6'}]
        app_ids = {'5': 440, '6': 730}

        def reply(method, url, **kwargs):
            if url.endswith('/getlist'):
                return DummyResponse(json_data={'success': 1, 'conf': conf})
            if url.endswith('/ajaxop'):
                return DummyResponse(json_data={'success': True})
            details = {'id': '10', 'appid': app_ids[url.rsplit('/', 1)[1]], 'contextid': '2'}
            return DummyResponse(json_data={'html': f"'confiteminfo', {json.dumps(details)}, UserYou"})

        market._session.request = MagicMock(side_effect=reply)

        with patch('steampy.confirmation.time.sleep'):
            result = market.create_sell_order('10', GameOptions.CS, '100')

        self.assertEqual(result, {'success': True})
        params = market._session.request.call_args.kwargs['params']
        self.assertEqual((params['cid'], params['ck']), ('6', 'n6'))

    def test_create_sell_order_without_confirm_returns_reply_and_skips_confirmation(self):
        reply = {'success': True, 'needs_mobile_confirmation': True}
        market = make_sell_market(reply)
        market._confirm_sell_listing = MagicMock()

        result = market.create_sell_order('10', GameOptions.CS, '100', confirm=False)

        self.assertEqual(result, reply)
        self.assertEqual(market._request.call_count, 1)
        market._confirm_sell_listing.assert_not_called()

    def test_create_sell_order_without_confirm_treats_pending_confirmation_as_success(self):
        reply = {'success': False, 'message': 'The listing is pending confirmation'}
        market = make_sell_market(reply)
        market._confirm_sell_listing = MagicMock()

        result = market.create_sell_order('10', GameOptions.CS, '100', confirm=False)

        self.assertIs(result['success'], True)
        self.assertEqual(market._request.call_count, 1)
        market._confirm_sell_listing.assert_not_called()

    def test_create_sell_order_without_confirm_keeps_plain_failure(self):
        reply = {'success': False, 'message': 'Some other error'}
        market = make_sell_market(reply)

        result = market.create_sell_order('10', GameOptions.CS, '100', confirm=False)

        self.assertIs(result['success'], False)
