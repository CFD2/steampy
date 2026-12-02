from unittest import TestCase
from unittest.mock import MagicMock

from steampy.confirmation import Confirmation, ConfirmationExecutor
from steampy.exceptions import ConfirmationExpected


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

        self.assertTrue(executor.accept_market_listings())

        executor._fetch_confirmations_page.assert_called_once_with('conf')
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

        self.assertTrue(executor.accept_market_listings())
        session.request.assert_not_called()

    def test_returns_false_when_success_false(self):
        executor, _ = make_executor([{'type': 3, 'id': '2', 'nonce': 'n2'}], reply={'success': False})

        self.assertFalse(executor.accept_market_listings())

    def test_check_confirmations_propagates_error(self):
        executor, _ = make_executor([])
        executor._fetch_confirmations_page.side_effect = ConfirmationExpected('bad')

        with self.assertRaises(ConfirmationExpected):
            executor.check_confirmations()
