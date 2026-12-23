import os
import copy
import json
import logging
import struct
import time
from functools import wraps
from typing import List
from urllib.parse import urlparse, parse_qs

import requests
from bs4 import BeautifulSoup
from requests.exceptions import RequestException
from requests.structures import CaseInsensitiveDict

from steampy.models import DEFAULT_USER_AGENT, GameOptions, SteamUrl
from steampy.exceptions import ApiException, ProxyConnectionError, LoginRequired

logger = logging.getLogger(__name__)

NETWORK_ATTEMPTS = 3


def login_required(func):
    @wraps(func)
    def func_wrapper(self, *args, **kwargs):
        if not self.was_login_executed:
            raise LoginRequired('Use login method first')
        else:
            return func(self, *args, **kwargs)

    return func_wrapper


def text_between(text: str, begin: str, end: str) -> str:
    start = text.index(begin) + len(begin)
    end = text.index(end, start)
    return text[start:end]


def texts_between(text: str, begin: str, end: str):
    stop = 0
    while True:
        try:
            start = text.index(begin, stop) + len(begin)
            stop = text.index(end, start)
            yield text[start:stop]
        except ValueError:
            return


def account_id_to_steam_id(account_id: str) -> str:
    first_bytes = int(account_id).to_bytes(4, byteorder='big')
    last_bytes = 0x1100001.to_bytes(4, byteorder='big')
    return str(struct.unpack('>Q', last_bytes + first_bytes)[0])


def steam_id_to_account_id(steam_id: str) -> str:
    return str(struct.unpack('>L', int(steam_id).to_bytes(8, byteorder='big')[4:])[0])


def merge_items_with_descriptions_from_inventory(inventory_response: dict, game: GameOptions) -> dict:
    inventory = inventory_response.get('assets', [])
    if not inventory:
        return {}
    descriptions = {get_description_key(description): description for description in inventory_response['descriptions']}
    return merge_items(inventory, descriptions, context_id=game.context_id)


def merge_items_with_descriptions_from_offers(offers_response: dict) -> dict:
    descriptions = {get_description_key(offer): offer for offer in offers_response['response'].get('descriptions', [])}
    received_offers = offers_response['response'].get('trade_offers_received', [])
    sent_offers = offers_response['response'].get('trade_offers_sent', [])
    offers_response['response']['trade_offers_received'] = list(
        map(lambda offer: merge_items_with_descriptions_from_offer(offer, descriptions), received_offers)
    )
    offers_response['response']['trade_offers_sent'] = list(
        map(lambda offer: merge_items_with_descriptions_from_offer(offer, descriptions), sent_offers)
    )
    return offers_response


def merge_items_with_descriptions_from_offer(offer: dict, descriptions: dict) -> dict:
    merged_items_to_give = merge_items(offer.get('items_to_give', []), descriptions)
    merged_items_to_receive = merge_items(offer.get('items_to_receive', []), descriptions)
    offer['items_to_give'] = merged_items_to_give
    offer['items_to_receive'] = merged_items_to_receive
    return offer


def merge_items(items: List[dict], descriptions: dict, **kwargs) -> dict:
    merged_items = {}

    for item in items:
        description_key = get_description_key(item)
        description = copy.copy(descriptions[description_key])
        item_id = item.get('id') or item['assetid']
        description['contextid'] = item.get('contextid') or kwargs['context_id']
        description['id'] = item_id
        description['amount'] = item['amount']
        merged_items[item_id] = description

    return merged_items


def get_wallet_details_from_html(html: str) -> dict:
    document = BeautifulSoup(html, 'html.parser')
    script = document.find('script', id='valve-ssr-data')
    if script is None:
        raise ApiException('Unable to find valve-ssr-data script on market page')

    try:
        ssr_data = json.loads(script.string or '')
    except json.JSONDecodeError as exc:
        raise ApiException('Unable to parse valve-ssr-data JSON from market page') from exc

    render_context = ssr_data.get('renderContext') if isinstance(ssr_data, dict) else None
    query_data_raw = render_context.get('queryData') if isinstance(render_context, dict) else None
    if not isinstance(query_data_raw, str):
        raise ApiException('Unable to find renderContext.queryData on market page')

    try:
        query_data = json.loads(query_data_raw)
    except json.JSONDecodeError as exc:
        raise ApiException('Unable to parse renderContext.queryData JSON from market page') from exc

    queries = query_data.get('queries') if isinstance(query_data, dict) else None
    if not isinstance(queries, list):
        raise ApiException('Unable to find queries in market page data')

    for query in queries:
        if not isinstance(query, dict):
            continue
        query_key = query.get('queryKey')
        if isinstance(query_key, list) and query_key and query_key[0] == 'CurrentUserWalletDetails':
            state = query.get('state')
            data = state.get('data') if isinstance(state, dict) else None
            if not isinstance(data, dict):
                raise ApiException('Wallet details data is missing on market page')
            return data

    raise ApiException('Unable to find wallet details in market page data')


def get_description_key(item: dict) -> str:
    return f'{item["classid"]}_{item["instanceid"]}'


def get_key_value_from_url(url: str, key: str, case_sensitive: bool = True) -> str:
    params = urlparse(url).query
    return parse_qs(params)[key][0] if case_sensitive else CaseInsensitiveDict(parse_qs(params))[key][0]


def load_credentials():
    dirname = os.path.dirname(os.path.abspath(__file__))
    with open(f'{dirname}/../secrets/credentials.pwd', 'r') as f:
        return [Credentials(line.split()[0], line.split()[1], line.split()[2]) for line in f]


class Credentials:
    def __init__(self, login: str, password: str, api_key: str):
        self.login = login
        self.password = password
        self.api_key = api_key


def request_with_retries(
    session: requests.Session,
    method: str,
    url: str,
    attempts: int = NETWORK_ATTEMPTS,
    error_class: type = ApiException,
    **kwargs,
) -> requests.Response:
    method = method.upper()
    kwargs.setdefault('timeout', 20)
    error_name = None
    for attempt in range(1, attempts + 1):
        try:
            return session.request(method=method, url=url, **kwargs)
        except RequestException as exc:
            error_name = type(exc).__name__
        if attempt < attempts:
            logger.warning(
                'Network error for %s (attempt %s/%s): %s. Retrying in %ss', method, attempt, attempts, error_name, attempt
            )
            time.sleep(attempt)
    raise error_class(f'Network error for {method} after {attempts} attempt(s): {error_name}')


def ping_proxy(proxies: dict):
    attempts = 3
    error_name = None
    for attempt in range(1, attempts + 1):
        try:
            requests.get(
                f'{SteamUrl.COMMUNITY_URL}/',
                proxies=proxies,
                timeout=10,
                headers={'User-Agent': DEFAULT_USER_AGENT},
            )
            return True
        except (RequestException, ValueError) as exc:
            error_name = type(exc).__name__
            if attempt == attempts:
                break
            time.sleep(attempt)
    raise ProxyConnectionError(f'Proxy not working for steamcommunity.com after {attempts} attempts: {error_name}')


def create_cookie(name: str, cookie: str, domain: str) -> dict:
    return {'name': name, 'value': cookie, 'domain': domain}
