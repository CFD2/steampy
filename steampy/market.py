import json
import logging
import math
import random
import time
import urllib.parse
from decimal import Decimal
from http import HTTPStatus
from typing import Union

from requests import Response, Session

from steampy.confirmation import ConfirmationExecutor
from steampy.exceptions import ApiException, TooManyRequests
from steampy.models import DEFAULT_USER_AGENT, Currency, GameOptions, SteamUrl
from steampy.price_math import Fee, PriceMath, WalletPriceValues
from steampy.utils import login_required, request_with_retries

logger = logging.getLogger(__name__)


def _parse_fee(data: dict, name: str) -> Fee:
    raw = data.get(name)
    fields = raw if isinstance(raw, dict) else {}
    try:
        rate = float(fields['fee_rate'])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiException(f'{name} has no valid fee_rate: {exc!r}') from exc
    try:
        cap = int(str(fields.get('fee_cap', 0)))
    except (TypeError, ValueError) as exc:
        raise ApiException(f'{name} has no valid fee_cap: {exc!r}') from exc
    if not 0 <= rate < 1:
        raise ApiException(f'{name} fee_rate {rate} is outside 0 <= rate < 1')
    if cap < 0:
        raise ApiException(f'{name} fee_cap {cap} is below 0')
    return Fee(rate, cap)


class SteamMarket:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._session.headers['User-Agent'] = DEFAULT_USER_AGENT
        self._steam_guard = None
        self._session_id = None
        self.was_login_executed = False

    def _set_login_executed(self, steamguard: dict, session_id: str) -> None:
        self._steam_guard = steamguard
        self._session_id = session_id
        self.was_login_executed = True

    def _request(self, method: str, url: str, **kwargs) -> Response:
        return request_with_retries(self._session, method, url, **kwargs)

    @staticmethod
    def _json_or_raise(response: Response, context: str) -> dict:
        try:
            return response.json()
        except json.JSONDecodeError as exc:
            body_preview = response.text[:300].replace('\n', ' ')
            raise ApiException(f'Failed to decode JSON for {context}. Status: {response.status_code}. Body: {body_preview}') from exc

    def fetch_price(
        self, item_hash_name: str, game: GameOptions, currency: Currency = Currency.USD, country: str = 'US'
    ) -> dict:
        url = f'{SteamUrl.COMMUNITY_URL}/market/priceoverview/'
        params = {
            'country': country,
            'currency': currency.value,
            'appid': game.app_id,
            'market_hash_name': item_hash_name,
        }

        response = self._request('GET', url, params=params)
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise TooManyRequests('You can fetch maximum 20 prices in 60s period')

        return self._json_or_raise(response, 'fetch_price')

    @login_required
    def fetch_price_history(self, item_hash_name: str, game: GameOptions, country: str = 'US') -> dict:
        url = f'{SteamUrl.COMMUNITY_URL}/market/pricehistory/'
        params = {'country': country, 'appid': game.app_id, 'market_hash_name': item_hash_name}

        response = self._request('GET', url, params=params)
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise TooManyRequests('You can fetch maximum 20 prices in 60s period')

        return self._json_or_raise(response, 'fetch_price_history')

    @login_required
    def get_my_buy_orders(self) -> list:
        rows = self._query_my_market_rows('QueryMyBuyOrders', qp_options=True)
        orders = []
        for row in rows:
            order = row.get('order') if isinstance(row, dict) else None
            if not isinstance(order, dict):
                raise ApiException('QueryMyBuyOrders row has no order dict')
            order.update({key: row[key] for key in ('recent_price', 'recent_price_currency') if key in row})
            orders.append(order)
        return orders

    @login_required
    def get_my_wallet_price_values(self) -> WalletPriceValues:
        data = self._query_market_action('QueryUserBillingInfo', [])
        wallet = data.get('wallet_info')
        if data.get('success') is not True or not isinstance(wallet, dict) or wallet.get('success') != 1:
            raise ApiException("QueryUserBillingInfo reply isn't successful")
        try:
            values = WalletPriceValues(
                currency=int(wallet['wallet_currency']),
                market_minimum=int(wallet['wallet_market_minimum']),
                price_step=int(wallet['wallet_currency_increment']),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ApiException(f'no valid wallet price value: {exc!r}') from exc
        if values.market_minimum <= 0 or values.price_step <= 0:
            raise ApiException(f"wallet price values aren't valid: {values}")
        return values

    @login_required
    def get_price_math(self, game: GameOptions, wallet: WalletPriceValues) -> PriceMath:
        url = f'{SteamUrl.COMMUNITY_URL}/market/ajaxfeestructure/'
        response = self._request('GET', url, params={'appid': game.app_id})
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise TooManyRequests('get_price_math failed: too many requests')
        if response.status_code != HTTPStatus.OK:
            raise ApiException(f'HTTP {response.status_code}')
        try:
            data = response.json()
        except ValueError:
            raise ApiException('fee reply is not JSON') from None
        if not isinstance(data, dict) or data.get('success') != 1:
            raise ApiException("fee reply isn't successful")
        return PriceMath(
            wallet=wallet,
            game_fee=_parse_fee(data, 'publisher_fee'),
            steam_fee=_parse_fee(data, 'steam_fee'),
        )

    @login_required
    def get_my_active_listings(self) -> list:
        return self._query_my_listings('active')

    @login_required
    def get_my_pending_listings(self) -> list:
        return self._query_my_listings('pendingconfirmation')

    def _query_my_listings(self, category: str) -> list:
        qp_options = {'bGetAllData': True, 'category': category}
        rows = self._query_my_market_rows('QueryMyListings', qp_options=qp_options)
        listings = []
        for row in rows:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get('listing'), dict)
                or not isinstance(row['listing'].get('asset'), dict)
            ):
                raise ApiException('QueryMyListings row has no listing dict with an asset dict')
            listing = row['listing']
            asset = listing['asset']
            description = row.get('description')
            if not isinstance(description, dict) or not isinstance(description.get('market_hash_name'), str):
                raise ApiException('QueryMyListings row has no market_hash_name string in description')
            asset['market_hash_name'] = description['market_hash_name']
            listing.update(
                {key: row[key] for key in ('recent_price', 'recent_price_currency', 'market_low') if key in row}
            )
            listings.append(listing)
        return listings

    def _query_my_market_rows(self, action: str, qp_options: Union[bool, dict]) -> list:
        page_size = 50
        rows = []
        total = None
        pages = 1
        page = 0
        while page < pages:
            data = self._query_market_action(action, [page * page_size, page_size, qp_options])
            if data.get('eResult') != 1:
                raise ApiException(f'{action} failed: eResult is not 1')
            if not isinstance(data.get('rgItems'), list):
                raise ApiException(f'{action} reply has no rgItems list')
            if type(data.get('cTotal')) is not int or data['cTotal'] < 0:
                raise ApiException(f'{action} reply has no non-negative int cTotal')
            if total is None:
                total = data['cTotal']
                pages = math.ceil(total / page_size)
            elif data['cTotal'] != total:
                raise ApiException(f'{action} returned a cTotal that differs from the first page')
            if len(data['rgItems']) != min(page_size, total - page * page_size):
                raise ApiException(f'{action} returned a page whose row count does not match cTotal')
            rows.extend(data['rgItems'])
            page += 1
        return rows

    def _query_market_action(self, action: str, qp: list) -> dict:
        url = f'{SteamUrl.COMMUNITY_URL}/market/actions'
        headers = {'x-valve-request-type': 'queryAction'}
        params = {'q': action, 'qp': json.dumps(qp, separators=(',', ':'))}
        response = self._request('GET', url, params=params, headers=headers, allow_redirects=False)
        if 300 <= response.status_code < 400:
            raise ApiException(f'{action} failed: logged out (HTTP code {response.status_code})')
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise TooManyRequests(f'{action} failed: too many requests')
        if response.status_code != HTTPStatus.OK:
            raise ApiException(f'{action} failed: HTTP code {response.status_code}')
        try:
            body = response.json()
        except ValueError:
            raise ApiException(f'{action} reply is not JSON') from None
        if not isinstance(body, dict) or not isinstance(body.get('data'), dict):
            raise ApiException(f'{action} reply has no data dict')
        return body['data']

    @login_required
    def create_sell_order(self, assetid: str, game: GameOptions, money_to_receive: str, confirm: bool = True) -> dict:
        if not self._steam_guard or not self._steam_guard.get('steamid'):
            raise ApiException('steam_id is required for creating sell orders')

        data = {
            'assetid': assetid,
            'sessionid': self._session_id,
            'contextid': game.context_id,
            'appid': game.app_id,
            'amount': 1,
            'price': money_to_receive,
        }
        headers = {'Referer': f'{SteamUrl.COMMUNITY_URL}/profiles/{self._steam_guard["steamid"]}/inventory'}

        response = self._request('POST', f'{SteamUrl.COMMUNITY_URL}/market/sellitem/', data=data, headers=headers)
        response_json = self._json_or_raise(response, 'create_sell_order')
        has_pending_confirmation = 'pending confirmation' in response_json.get('message', '').lower()
        needs_confirmation = response_json.get('needs_mobile_confirmation') or (
            not response_json.get('success') and has_pending_confirmation
        )
        if needs_confirmation and confirm:
            return self._confirm_sell_listing(assetid, game)
        if needs_confirmation:
            response_json['success'] = True  # the listing waits for confirmation, so the call succeeded

        return response_json

    @login_required
    def create_buy_order(
        self,
        market_name: str,
        price_single_item: str,
        quantity: int,
        game: GameOptions,
        currency: Currency = Currency.USD,
    ) -> dict:
        data = {
            'sessionid': self._session_id,
            'currency': currency.value,
            'appid': game.app_id,
            'market_hash_name': market_name,
            'price_total': str(Decimal(price_single_item) * Decimal(quantity)),
            'quantity': quantity,
            'confirmation': 0,
        }
        headers = {
            'Referer': f'{SteamUrl.COMMUNITY_URL}/market/listings/{game.app_id}/{urllib.parse.quote(market_name)}'
        }

        response = self._request('POST', f'{SteamUrl.COMMUNITY_URL}/market/createbuyorder/', data=data, headers=headers)
        response_json = self._json_or_raise(response, 'create_buy_order.initial')
        if response_json.get('success') == 1:
            return response_json

        if not response_json.get('need_confirmation'):
            raise ApiException(f'Order creation failed: {response_json}')

        confirmation_executor = self._confirmation_executor()

        confirmation_data = response_json.get('confirmation', {})
        confirmation_id = confirmation_data.get('confirmation_id')
        if not confirmation_id:
            raise ApiException(f'Order requires confirmation but no confirmation_id returned: {response_json}')

        time.sleep(random.uniform(1.0, 2.0))
        success = confirmation_executor.confirm_by_id(str(confirmation_id))
        if not success:
            raise ApiException(f'Mobile confirmation failed for confirmation_id={confirmation_id}')

        data['confirmation'] = confirmation_id
        time.sleep(random.uniform(1.0, 2.0))
        second_response = self._request('POST', f'{SteamUrl.COMMUNITY_URL}/market/createbuyorder/', data=data, headers=headers)
        second_response_json = self._json_or_raise(second_response, 'create_buy_order.confirmed')
        if second_response_json.get('success') != 1:
            raise ApiException(f'Order failed after confirmation: {second_response_json}')

        logger.info('Buy order created after mobile confirmation. confirmation_id=%s', confirmation_id)
        return second_response_json

    @login_required
    def buy_item(
        self,
        market_name: str,
        market_id: str,
        price: int,
        fee: int,
        game: GameOptions,
        currency: Currency = Currency.USD,
    ) -> dict:
        data = {
            'sessionid': self._session_id,
            'currency': currency.value,
            'subtotal': price - fee,
            'fee': fee,
            'total': price,
            'quantity': '1',
        }
        headers = {
            'Referer': f'{SteamUrl.COMMUNITY_URL}/market/listings/{game.app_id}/{urllib.parse.quote(market_name)}'
        }
        response = self._request('POST', f'{SteamUrl.COMMUNITY_URL}/market/buylisting/{market_id}', data=data, headers=headers)
        response_json = self._json_or_raise(response, 'buy_item')

        wallet_info = response_json.get('wallet_info', {})
        success = wallet_info.get('success')
        if success != 1:
            raise ApiException(
                f'There was a problem buying this item. success: {success}, message: {response_json.get("message")}'
            )

        return response_json

    @login_required
    def cancel_sell_order(self, sell_listing_id: str) -> None:
        data = {'sessionid': self._session_id}
        headers = {'Referer': f'{SteamUrl.COMMUNITY_URL}/market/'}
        url = f'{SteamUrl.COMMUNITY_URL}/market/removelisting/{sell_listing_id}'

        response = self._request('POST', url, data=data, headers=headers)
        if response.status_code != HTTPStatus.OK:
            raise ApiException(f'There was a problem removing the listing. HTTP code: {response.status_code}')

    @login_required
    def cancel_buy_order(self, buy_order_id: str) -> dict:
        data = {'sessionid': self._session_id, 'buy_orderid': buy_order_id}
        headers = {'Referer': f'{SteamUrl.COMMUNITY_URL}/market'}
        response = self._request('POST', f'{SteamUrl.COMMUNITY_URL}/market/cancelbuyorder/', data=data, headers=headers)
        response_json = self._json_or_raise(response, 'cancel_buy_order')

        if response_json.get('success') != 1:
            raise ApiException(f'There was a problem canceling the order. response: {response_json}')

        return response_json

    def _confirmation_executor(self) -> ConfirmationExecutor:
        if not self._steam_guard:
            raise ApiException('Auth secrets are required for mobile confirmations')
        if not self._steam_guard.get('identity_secret'):
            raise ApiException('identity_secret is required for mobile confirmations')
        if not self._steam_guard.get('steamid'):
            raise ApiException('steam_id is required for mobile confirmations')

        return ConfirmationExecutor(self._steam_guard['identity_secret'], self._steam_guard['steamid'], self._session)

    def _confirm_sell_listing(self, asset_id: str, game: GameOptions) -> dict:
        return self._confirmation_executor().confirm_sell_listing(asset_id, game)

    @login_required
    def accept_market_listing_confirmations(self) -> bool:
        return self._confirmation_executor().accept_market_listing_confirmations()

    @login_required
    def check_confirmation_auth(self) -> None:
        self._confirmation_executor().check_confirmation_auth()
