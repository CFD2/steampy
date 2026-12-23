import contextlib
import io
import logging
import traceback
from unittest import TestCase
from unittest.mock import MagicMock, patch

from requests import Session
from steampy.client import SteamClient
from steampy.confirmation import ConfirmationExecutor
from steampy.exceptions import ApiException, ConfirmationExpected, InvalidCredentials
from steampy.login import LoginExecutor
from steampy.market import SteamMarket
from steampy.models import GameOptions

STEAM_ID = '76561190000000000'
CLOSED_PORT = 'http://127.0.0.1:1'


class TestPrivateLog(TestCase):
    def setUp(self):
        self.output = io.StringIO()
        handler = logging.StreamHandler(self.output)
        steampy_logger = logging.getLogger('steampy')
        steampy_logger.addHandler(handler)
        self.addCleanup(steampy_logger.removeHandler, handler)
        self.addCleanup(steampy_logger.setLevel, steampy_logger.level)
        steampy_logger.setLevel(logging.DEBUG)

    @patch('steampy.utils.time.sleep')
    def test_network_errors_hide_the_address(self, _):
        client = SteamClient('api-key', steam_id=STEAM_ID)
        client.was_login_executed = True
        key = 'confirmation-key'
        calls = (
            (lambda: client.get_my_inventory(GameOptions.CS), ApiException, 'steampy.client.SteamUrl.COMMUNITY_URL'),
            (
                lambda: LoginExecutor('acct-name', 'p', 's', Session())._api_call(
                    'GET', 'I', 'E', params={'account_name': 'acct-name'}
                ),
                ApiException,
                'steampy.login.SteamUrl.API_URL',
            ),
            (
                lambda: SteamMarket(Session())._request('GET', f'{CLOSED_PORT}/{STEAM_ID}'),
                ApiException,
                'steampy.market.SteamUrl.COMMUNITY_URL',
            ),
            (
                lambda: ConfirmationExecutor('aWRlbnRpdHk=', STEAM_ID, Session())._get_confirmations(),
                ConfirmationExpected,
                'steampy.confirmation.ConfirmationExecutor.CONF_URL',
            ),
        )
        for call, error_class, address in calls:
            with self.subTest(address=address), patch(address, CLOSED_PORT), patch(
                'steampy.guard.generate_confirmation_key', return_value=key
            ):
                self.output.seek(0)
                self.output.truncate()
                with self.assertRaises(error_class) as raised:
                    call()
                text = self.output.getvalue() + ''.join(traceback.format_exception(None, raised.exception, None))
                self.assertIn('ConnectionError', text)
                for private in (STEAM_ID, key, 'acct-name', '127.0.0.1'):
                    self.assertNotIn(private, text)

    def test_login_output_hides_the_account(self):
        client = SteamClient('api-key', username='acct-name', refresh_token='rtok')
        client._session.cookies.set('sessionid', 'sid', domain='steamcommunity.com', path='/')
        client._fetch_steam_id_from_community_page = MagicMock(return_value=STEAM_ID)
        with contextlib.redirect_stdout(self.output), patch.object(
            LoginExecutor, '_finalize_login', side_effect=[ApiException('x'), MagicMock()]
        ), patch.object(LoginExecutor, '_perform_redirects'), patch.object(
            LoginExecutor, '_request'
        ), patch.object(LoginExecutor, '_check_steam_session', return_value=True):
            client.login()
        text = self.output.getvalue()
        self.assertIn('Session refresh failed', text)
        self.assertIn('access token is missing', text)
        self.assertNotIn('acct-name', text)
        self.assertNotIn(STEAM_ID, text)

    def test_login_errors_hide_the_reply(self):
        executor = LoginExecutor('acct-name', 'p', 's', Session())
        reply = MagicMock(status_code=200, text=f'{{"steamID":"{STEAM_ID}"')
        reply.json.side_effect = ValueError('bad JSON')
        with self.assertRaises(ApiException) as raised:
            executor._parse_json(reply, 'jwt/finalizelogin')
        self.assertNotIn(STEAM_ID, str(raised.exception))

        reply.json.side_effect = None
        reply.json.return_value = {'response': {'account_name': 'acct-name'}}
        executor._api_call = MagicMock(return_value=reply)
        with self.assertRaises(InvalidCredentials) as raised:
            executor._poll_session_status('client', 'request')
        self.assertNotIn('acct-name', str(raised.exception))
