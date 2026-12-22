from unittest import TestCase
from unittest.mock import MagicMock, patch

import requests
from steampy.confirmation import Confirmation, ConfirmationExecutor
from steampy.exceptions import ConfirmationExpected
from steampy.models import GameOptions


class TestConfirmationExecutorUnit(TestCase):
    def test_confirm_by_id_returns_true_for_matching_confirmation(self):
        session = MagicMock()
        executor = ConfirmationExecutor('identity', 'steamid', session)
        executor._get_confirmations = MagicMock(
            return_value=[Confirmation('cid-1', 'nonce-1', '123'), Confirmation('cid-2', 'nonce-2', '456')]
        )
        executor._send_confirmation = MagicMock(return_value={'success': True})

        result = executor.confirm_by_id('456')

        self.assertTrue(result)
        executor._send_confirmation.assert_called_once()

    def test_confirm_by_id_returns_false_when_not_found(self):
        session = MagicMock()
        executor = ConfirmationExecutor('identity', 'steamid', session)
        executor._get_confirmations = MagicMock(return_value=[Confirmation('cid-1', 'nonce-1', '123')])
        executor._send_confirmation = MagicMock(return_value={'success': True})

        result = executor.confirm_by_id('999')

        self.assertFalse(result)
        executor._send_confirmation.assert_not_called()


def make_executor(conf_list, reply=None, status_code=200):
    session = MagicMock()
    response = MagicMock(status_code=status_code)
    response.json.return_value = reply if reply is not None else {'success': True}
    session.request.return_value = response
    executor = ConfirmationExecutor('aWRlbnRpdHk=', '76561190000000000', session)
    executor._fetch_confirmations_page = MagicMock(return_value={'conf': conf_list})
    return executor, session


class TestAcceptMarketListingsUnit(TestCase):
    def test_accepts_only_type_3_in_order(self):
        conf_list = [
            {'type': 2, 'id': '1', 'nonce': 'n1'},
            {'type': 3, 'id': '2', 'nonce': 'n2'},
            {'type': 1, 'id': '3', 'nonce': 'n3'},
            {'type': '3', 'id': '4', 'nonce': 'n4'},
        ]
        executor, session = make_executor(conf_list)

        self.assertTrue(executor.accept_market_listing_confirmations())

        executor._fetch_confirmations_page.assert_called_once_with('conf', attempts=1)
        session.request.assert_called_once()
        kwargs = session.request.call_args.kwargs
        self.assertEqual(kwargs['method'], 'POST')
        self.assertEqual(kwargs['url'], 'https://steamcommunity.com/mobileconf/multiajaxop')
        data = kwargs['data']
        fields = dict(data)
        self.assertEqual((fields['op'], fields['m'], fields['tag']), ('allow', 'react', 'conf'))
        self.assertEqual([v for k, v in data if k == 'cid[]'], ['2', '4'])
        self.assertEqual([v for k, v in data if k == 'ck[]'], ['n2', 'n4'])

    def test_no_type_3_sends_nothing(self):
        executor, session = make_executor([{'type': 2, 'id': '1', 'nonce': 'n1'}])

        self.assertTrue(executor.accept_market_listing_confirmations())
        session.request.assert_not_called()

    def test_returns_false_when_success_false(self):
        executor, _ = make_executor([{'type': 3, 'id': '2', 'nonce': 'n2'}], reply={'success': False})

        self.assertFalse(executor.accept_market_listing_confirmations())

    def test_check_confirmation_auth_propagates_error(self):
        executor, _ = make_executor([])
        executor._fetch_confirmations_page.side_effect = ConfirmationExpected('bad')

        with self.assertRaises(ConfirmationExpected):
            executor.check_confirmation_auth()

    def test_network_error_on_post_raises_after_one_call(self):
        executor, session = make_executor([{'type': 3, 'id': '2', 'nonce': 'n2'}])
        session.request.side_effect = requests.ConnectionError('boom')

        with patch('steampy.confirmation.time.sleep') as sleep, self.assertRaises(ConfirmationExpected):
            executor.accept_market_listing_confirmations()
        self.assertEqual(session.request.call_count, 1)
        sleep.assert_not_called()

    def test_check_confirmation_auth_success_fetches_once(self):
        executor, _ = make_executor([])

        self.assertIsNone(executor.check_confirmation_auth())
        executor._fetch_confirmations_page.assert_called_once_with('conf', attempts=1)

    def test_check_confirmation_auth_network_error_raises_after_one_request(self):
        session = MagicMock()
        session.request.side_effect = requests.ConnectionError('boom')
        executor = ConfirmationExecutor('aWRlbnRpdHk=', '76561190000000000', session)

        with patch('steampy.confirmation.time.sleep') as sleep, self.assertRaises(ConfirmationExpected):
            executor.check_confirmation_auth()
        self.assertEqual(session.request.call_count, 1)
        sleep.assert_not_called()

    def test_fetch_confirmations_page_default_makes_three_attempts(self):
        session = MagicMock()
        session.request.side_effect = requests.ConnectionError('boom')
        executor = ConfirmationExecutor('aWRlbnRpdHk=', '76561190000000000', session)

        with patch('steampy.confirmation.time.sleep'), self.assertRaises(ConfirmationExpected):
            executor._fetch_confirmations_page('conf')
        self.assertEqual(session.request.call_count, 3)

    def test_non_200_reply_raises(self):
        executor, _ = make_executor([{'type': 3, 'id': '2', 'nonce': 'n2'}], status_code=500)

        with self.assertRaises(ConfirmationExpected):
            executor.accept_market_listing_confirmations()


class TestSellListingMatch(TestCase):
    def test_matches_asset_app_and_context_ids(self):
        for app_id in ('730', 730):
            details = {'id': '10', 'appid': app_id, 'contextid': '2'}
            self.assertTrue(ConfirmationExecutor._details_match_sell_listing(details, '10', GameOptions.CS))

    def test_rejects_any_other_id(self):
        details = {'id': '10', 'appid': 730, 'contextid': '2'}
        for other in ({'id': '11'}, {'appid': 753}, {'contextid': '6'}):
            self.assertFalse(
                ConfirmationExecutor._details_match_sell_listing({**details, **other}, '10', GameOptions.CS)
            )
        self.assertFalse(ConfirmationExecutor._details_match_sell_listing({}, '10', GameOptions.CS))
