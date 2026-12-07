import json
from functools import partial
from unittest import TestCase
from unittest.mock import MagicMock

from steampy.exceptions import ApiException, LoginRequired, TooManyRequests
from steampy.market import SteamMarket
from steampy.models import Currency, GameOptions


class DummyResponse:
    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text

    def json(self):
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data


def make_order_row(buy_orderid='1001', **order_overrides):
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
    return {
        'order': order,
        'description': {'appid': 730, 'market_hash_name': 'Item'},
        'recent_price': 15,
        'recent_price_currency': 20,
    }


def make_listing_row(listingid='5001', market_hash_name='Item'):
    return {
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
        'recent_price': 5,
        'recent_price_currency': 20,
        'market_low': 5,
    }


MISSING = object()


def make_query_reply(rows=None, *, rows_key, total_key, **data):
    rows = [] if rows is None else rows
    reply = {'eResult': 1, 'bMore': False, total_key: len(rows), rows_key: rows}
    reply.update(data)
    for key, value in list(reply.items()):
        if value is MISSING:
            del reply[key]
    return {'data': reply}


make_buy_orders_reply = partial(make_query_reply, rows_key='rgBuyOrders', total_key='cTotalBuyOrders')
make_listings_reply = partial(make_query_reply, rows_key='rgListings', total_key='cTotalListings')

MARKET_QUERY_METHODS = ('get_my_buy_orders', 'get_my_active_listings', 'get_my_pending_listings')


def invalid_query_replies(make_reply, rows_key, total_key):
    return [
        ('status 302', DummyResponse(status_code=302)),
        ('status 500', DummyResponse(status_code=500)),
        ('not json', DummyResponse(json_data=json.JSONDecodeError('bad', 'doc', 0))),
        ('null body', DummyResponse(json_data=None)),
        ('list body', DummyResponse(json_data=[])),
        ('no data', DummyResponse(json_data={})),
        ('data not dict', DummyResponse(json_data={'data': []})),
        ('eResult 2', DummyResponse(json_data=make_reply(eResult=2))),
        ('eResult missing', DummyResponse(json_data=make_reply(eResult=MISSING))),
        ('bMore missing', DummyResponse(json_data=make_reply(bMore=MISSING))),
        ('bMore string', DummyResponse(json_data=make_reply(bMore='true'))),
        ('bMore int', DummyResponse(json_data=make_reply(bMore=1))),
        (f'{rows_key} missing', DummyResponse(json_data=make_reply(**{rows_key: MISSING}))),
        (f'{rows_key} null', DummyResponse(json_data=make_reply(**{rows_key: None}))),
        (f'{total_key} missing', DummyResponse(json_data=make_reply(**{total_key: MISSING}))),
        (f'{total_key} string', DummyResponse(json_data=make_reply(**{total_key: '1'}))),
        (f'{total_key} bool', DummyResponse(json_data=make_reply(**{total_key: True}))),
    ]


def make_market(*responses):
    market = SteamMarket(MagicMock())
    market.was_login_executed = True
    market._request = MagicMock(side_effect=list(responses))
    return market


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
        market = make_market(DummyResponse(json_data=make_buy_orders_reply()))

        market.get_my_buy_orders()

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/actions',
            params={'q': 'QueryMyBuyOrders', 'qp': '[0,50,true]'},
            headers={'x-valve-request-type': 'queryAction'},
            allow_redirects=False,
        )

    def test_get_my_active_listings_makes_one_request_with_expected_url_and_params(self):
        market = make_market(DummyResponse(json_data=make_listings_reply()))

        market.get_my_active_listings()

        market._request.assert_called_once_with(
            'GET',
            'https://steamcommunity.com/market/actions',
            params={'q': 'QueryMyListings', 'qp': '[0,50,{"bGetAllData":true,"category":"active"}]'},
            headers={'x-valve-request-type': 'queryAction'},
            allow_redirects=False,
        )

    def test_get_my_pending_listings_makes_one_request_with_expected_url_and_params(self):
        market = make_market(DummyResponse(json_data=make_listings_reply()))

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
        market = make_market(DummyResponse(json_data=make_buy_orders_reply(rows)))

        result = market.get_my_buy_orders()

        self.assertEqual(result, [row['order'] for row in rows])

    def test_get_my_buy_orders_keeps_partly_filled_quantities(self):
        row = make_order_row(quantity='10', quantity_remaining='4')
        market = make_market(DummyResponse(json_data=make_buy_orders_reply([row])))

        result = market.get_my_buy_orders()

        self.assertEqual(result[0]['quantity'], '10')
        self.assertEqual(result[0]['quantity_remaining'], '4')

    def test_market_query_returns_empty_list(self):
        cases = [
            ('buy orders', 'get_my_buy_orders', make_buy_orders_reply()),
            ('active listings', 'get_my_active_listings', make_listings_reply()),
            ('pending listings', 'get_my_pending_listings', make_listings_reply()),
        ]
        for name, method, reply in cases:
            with self.subTest(name):
                market = make_market(DummyResponse(json_data=reply))
                self.assertEqual(getattr(market, method)(), [])
                self.assertEqual(market._request.call_count, 1)

    def test_market_query_copies_market_hash_name_into_asset(self):
        rows = [make_listing_row('5001', 'Alpha Item'), make_listing_row('5002', 'Beta Item')]
        for method in ('get_my_active_listings', 'get_my_pending_listings'):
            with self.subTest(method):
                market = make_market(DummyResponse(json_data=make_listings_reply(rows)))

                result = getattr(market, method)()

                self.assertEqual(
                    [listing['asset']['market_hash_name'] for listing in result],
                    ['Alpha Item', 'Beta Item'],
                )
                self.assertEqual([listing['listingid'] for listing in result], ['5001', '5002'])
                for listing in result:
                    self.assertIsInstance(listing['price'], str)
                    self.assertIsInstance(listing['fee'], str)

    def test_get_my_buy_orders_pages_through_all_orders(self):
        rows = [make_order_row(i) for i in range(78)]
        pages = [
            make_buy_orders_reply(rows[:50], bMore=True, cTotalBuyOrders=78),
            make_buy_orders_reply(rows[50:75], bMore=True, cTotalBuyOrders=78),
            make_buy_orders_reply(rows[75:], cTotalBuyOrders=78),
        ]
        market = make_market(*[DummyResponse(json_data=page) for page in pages])

        result = market.get_my_buy_orders()

        self.assertEqual(
            [call.kwargs['params']['qp'] for call in market._request.call_args_list],
            ['[0,50,true]', '[50,25,true]', '[75,25,true]'],
        )
        self.assertEqual(result, [row['order'] for row in rows])

    def test_market_query_pages_through_all_listings(self):
        rows = [make_listing_row(i) for i in range(52)]
        pages = [
            make_listings_reply(rows[:50], bMore=True, cTotalListings=52),
            make_listings_reply(rows[50:], cTotalListings=52),
        ]
        for method, category in (
            ('get_my_active_listings', 'active'),
            ('get_my_pending_listings', 'pendingconfirmation'),
        ):
            with self.subTest(category):
                market = make_market(*[DummyResponse(json_data=page) for page in pages])

                result = getattr(market, method)()

                qp_options = f'{{"bGetAllData":true,"category":"{category}"}}'
                self.assertEqual(
                    [call.kwargs['params']['qp'] for call in market._request.call_args_list],
                    [f'[0,50,{qp_options}]', f'[50,25,{qp_options}]'],
                )
                self.assertEqual([listing['listingid'] for listing in result], [str(i) for i in range(52)])

    def test_get_my_buy_orders_stops_on_b_more_false(self):
        rows = [make_order_row(i) for i in range(50)]
        market = make_market(DummyResponse(json_data=make_buy_orders_reply(rows)))

        result = market.get_my_buy_orders()

        self.assertEqual(len(result), 50)
        self.assertEqual(market._request.call_count, 1)

    def test_get_my_buy_orders_raises_on_empty_page_while_b_more_true(self):
        cases = [
            ('first page', [make_buy_orders_reply([], bMore=True)]),
            (
                'later page',
                [
                    make_buy_orders_reply([make_order_row(0)], bMore=True),
                    make_buy_orders_reply([], bMore=True),
                ],
            ),
        ]
        for name, pages in cases:
            with self.subTest(name):
                market = make_market(*[DummyResponse(json_data=page) for page in pages])
                with self.assertRaises(ApiException):
                    market.get_my_buy_orders()

    def test_get_my_buy_orders_raises_when_later_page_fails(self):
        first_page = DummyResponse(json_data=make_buy_orders_reply([make_order_row(0)], bMore=True))
        cases = [
            ('status 500', DummyResponse(status_code=500)),
            ('not json', DummyResponse(json_data=json.JSONDecodeError('bad', 'doc', 0))),
            ('eResult 2', DummyResponse(json_data=make_buy_orders_reply(eResult=2))),
        ]
        for name, response in cases:
            with self.subTest(name):
                market = make_market(first_page, response)
                with self.assertRaises(ApiException):
                    market.get_my_buy_orders()

    def test_market_query_raises_for_invalid_reply(self):
        methods = [
            ('buy orders', 'get_my_buy_orders', make_buy_orders_reply, 'rgBuyOrders', 'cTotalBuyOrders'),
            ('active listings', 'get_my_active_listings', make_listings_reply, 'rgListings', 'cTotalListings'),
            ('pending listings', 'get_my_pending_listings', make_listings_reply, 'rgListings', 'cTotalListings'),
        ]
        for label, method, make_reply, rows_key, total_key in methods:
            for name, response in invalid_query_replies(make_reply, rows_key, total_key):
                with self.subTest(f'{label}: {name}'):
                    market = make_market(response)
                    with self.assertRaises(ApiException):
                        getattr(market, method)()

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

        market = make_market(
            DummyResponse(json_data=make_buy_orders_reply([make_order_row(0)], bMore=True)),
            DummyResponse(status_code=429),
        )
        with self.assertRaises(TooManyRequests):
            market.get_my_buy_orders()

    def test_get_my_buy_orders_reads_later_page_without_total(self):
        rows = [make_order_row(i) for i in range(51)]
        market = make_market(
            DummyResponse(json_data=make_buy_orders_reply(rows[:50], bMore=True, cTotalBuyOrders=51)),
            DummyResponse(json_data=make_buy_orders_reply(rows[50:], cTotalBuyOrders=MISSING)),
        )

        result = market.get_my_buy_orders()

        self.assertEqual(len(result), 51)

    def test_market_query_raises_when_row_count_differs_from_total(self):
        for label, method, make_reply, make_row, total_key in (
            ('buy orders', 'get_my_buy_orders', make_buy_orders_reply, make_order_row, 'cTotalBuyOrders'),
            ('active listings', 'get_my_active_listings', make_listings_reply, make_listing_row, 'cTotalListings'),
        ):
            for name, first_count, first_total, second_count, second_total in (
                ('row skipped', 50, 60, 9, 59),
                ('row repeated', 50, 60, 11, 61),
            ):
                with self.subTest(f'{label}: {name}'):
                    rows = [make_row(i) for i in range(first_count + second_count)]
                    responses = [
                        DummyResponse(json_data=make_reply(rows[:first_count], bMore=True, **{total_key: first_total})),
                        DummyResponse(json_data=make_reply(rows[first_count:], **{total_key: second_total})),
                    ]
                    market = make_market(*responses)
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
                market = make_market(DummyResponse(json_data=make_buy_orders_reply([order_row])))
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
                    market = make_market(DummyResponse(json_data=make_listings_reply([listing_row])))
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
                DummyResponse(json_data=make_listings_reply(eResult=2, message=marker)),
            ),
            (
                'order is marker',
                'get_my_buy_orders',
                DummyResponse(json_data=make_buy_orders_reply([{'order': marker}])),
            ),
            (
                'description note',
                'get_my_pending_listings',
                DummyResponse(
                    json_data=make_listings_reply(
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

    def test_create_sell_order_without_confirm_returns_reply_and_skips_confirmation(self):
        reply = {'success': True, 'needs_mobile_confirmation': True}
        market = make_market(DummyResponse(json_data=reply))
        market._session_id = 'sid'
        market._steam_guard = {'steamid': '1', 'identity_secret': 'x'}
        market._confirm_sell_listing = MagicMock()

        result = market.create_sell_order('10', GameOptions.CS, '100', confirm=False)

        self.assertEqual(result, reply)
        self.assertEqual(market._request.call_count, 1)
        market._confirm_sell_listing.assert_not_called()

    def test_create_sell_order_without_confirm_treats_pending_confirmation_as_success(self):
        reply = {'success': False, 'message': 'The listing is pending confirmation'}
        market = make_market(DummyResponse(json_data=reply))
        market._session_id = 'sid'
        market._steam_guard = {'steamid': '1', 'identity_secret': 'x'}
        market._confirm_sell_listing = MagicMock()

        result = market.create_sell_order('10', GameOptions.CS, '100', confirm=False)

        self.assertIs(result['success'], True)
        self.assertEqual(market._request.call_count, 1)
        market._confirm_sell_listing.assert_not_called()

    def test_create_sell_order_without_confirm_keeps_plain_failure(self):
        reply = {'success': False, 'message': 'Some other error'}
        market = make_market(DummyResponse(json_data=reply))
        market._session_id = 'sid'
        market._steam_guard = {'steamid': '1', 'identity_secret': 'x'}

        result = market.create_sell_order('10', GameOptions.CS, '100', confirm=False)

        self.assertIs(result['success'], False)
