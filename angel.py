"""Angel One SmartAPI adapter: Auth, Market Data, WebSocket 2.0, Orders, Portfolio & Greeks.
Unified with AlphaPulse Quant v6.0 environment variables (ANGELONE_* or ANGEL_*) and TokenBucketLimiter."""
import base64, hashlib, hmac, json, os, re, threading, time, urllib.request, urllib.error, struct
from datetime import datetime, timezone
from market import EXCHANGE_TYPE, decode_smart_packet

API = 'https://apiconnect.angelone.in'
WS_STREAM = 'wss://smartapisocket.angelone.in/smart-stream'
WS_ORDER = 'wss://smartapisocket.angelone.in/websocket-order-status'
SCRIP_MASTER_URL = 'https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json'

SESSION_FILE = os.path.join(os.path.dirname(__file__), 'data', 'angel_session.json')
SECRETS_FILE = os.path.join(os.path.dirname(__file__), 'broker_secrets.env')

class BrokerError(Exception): pass

def _is_pin_lockout(msg):
    text = str(msg or "").upper()
    return any(k in text for k in ("INVALID MPIN", "MPIN ATTEMPTS", "ATTEMPTS EXCEEDED", "TOO MANY", "LOCKED", "TRY AGAIN AFTER"))

def totp(secret, epoch=None):
    clean = secret.replace(' ', '').upper()
    pad = (-len(clean)) % 8
    key = base64.b32decode(clean + '=' * pad)
    count = int((epoch if epoch is not None else time.time()) // 30)
    digest = hmac.new(key, struct.pack('>Q', count), hashlib.sha1).digest()
    n = digest[-1] & 15
    code = (int.from_bytes(digest[n:n + 4], 'big') & 0x7fffffff) % 1000000
    return str(code).zfill(6)

def _env_any(*keys, default=''):
    for k in keys:
        v = os.environ.get(k, '').strip()
        if v:
            return v
    return default

class Angel:
    def __init__(self):
        self.jwt = _env_any('ANGEL_JWT', 'ANGELONE_JWT', default=None)
        self.feed = _env_any('ANGEL_FEED_TOKEN', 'ANGELONE_FEED_TOKEN', default=None)
        self.refresh = _env_any('ANGEL_REFRESH_TOKEN', 'ANGELONE_REFRESH_TOKEN', default=None)
        self.expires = (time.time() + 15 * 60) if self.jwt else 0
        self.lockout = False
        self.lockout_msg = ""
        self.lock = threading.RLock()
        self.rate_lock = threading.Lock()
        self.api_key = _env_any('ANGELONE_API_KEY', 'ANGEL_API_KEY')
        self.client_id = _env_any('ANGELONE_CLIENT_ID', 'ANGEL_CLIENT_ID')
        self.pin = _env_any('ANGELONE_PIN', 'ANGEL_PIN')
        self.totp_secret = _env_any('ANGELONE_TOTP_SECRET', 'ANGEL_TOTP_SECRET')
        self.public_ip = _env_any('ANGELONE_PUBLIC_IP', 'ANGEL_PUBLIC_IP', default='127.0.0.1')
        self.local_ip = _env_any('ANGELONE_LOCAL_IP', 'ANGEL_LOCAL_IP', default='127.0.0.1')
        self._last_request = {}
        self.scrip_master = []
        self._scrip_index = {}
        self.ws_order_supported = True
        self._restore_session()

    def _sync_env(self):
        if not self.api_key:
            self.api_key = _env_any('ANGELONE_API_KEY', 'ANGEL_API_KEY')
        if not self.client_id:
            self.client_id = _env_any('ANGELONE_CLIENT_ID', 'ANGEL_CLIENT_ID')
        if not self.pin:
            self.pin = _env_any('ANGELONE_PIN', 'ANGEL_PIN')
        if not self.totp_secret:
            self.totp_secret = _env_any('ANGELONE_TOTP_SECRET', 'ANGEL_TOTP_SECRET')
        if not self.jwt:
            self.jwt = _env_any('ANGEL_JWT', 'ANGELONE_JWT', default=None)

    def _restore_session(self):
        try:
            for env_path in (
                SECRETS_FILE,
                os.path.join(os.path.dirname(__file__), '.env')
            ):
                if os.path.exists(env_path):
                    with open(env_path, 'r', encoding='utf-8') as f:
                        for line in f:
                            line = line.strip()
                            if line and not line.startswith('#') and '=' in line:
                                k, v = line.split('=', 1)
                                k, v = k.strip(), v.strip().strip('"').strip("'")
                                if k and not os.environ.get(k):
                                    os.environ[k] = v
            self._sync_env()
            if os.path.exists(SESSION_FILE):
                with open(SESSION_FILE, 'r', encoding='utf-8') as f:
                    d = json.load(f)
                if isinstance(d, dict) and d:
                    if d.get('client_id'):
                        self.client_id = str(d['client_id']).strip()
                        os.environ['ANGEL_CLIENT_ID'] = self.client_id
                        os.environ['ANGELONE_CLIENT_ID'] = self.client_id
                    if d.get('api_key'):
                        self.api_key = str(d['api_key']).strip()
                        os.environ['ANGEL_API_KEY'] = self.api_key
                        os.environ['ANGELONE_API_KEY'] = self.api_key
                    if d.get('pin'):
                        self.pin = str(d['pin']).strip()
                        os.environ['ANGEL_PIN'] = self.pin
                        os.environ['ANGELONE_PIN'] = self.pin
                    if d.get('totp_secret'):
                        self.totp_secret = str(d['totp_secret']).strip()
                        os.environ['ANGEL_TOTP_SECRET'] = self.totp_secret
                        os.environ['ANGELONE_TOTP_SECRET'] = self.totp_secret
                    if d.get('public_ip'):
                        self.public_ip = str(d['public_ip']).strip()

                    saved_jwt = d.get('jwt')
                    saved_exp = float(d.get('expires', 0) or 0)
                    now = time.time()
                    if saved_jwt and (saved_exp > now or (now - float(d.get('saved_at', 0) or 0) < 6 * 3600)):
                        self.jwt = saved_jwt
                        self.expires = saved_exp if saved_exp > now else (now + 15 * 60)
                    self.feed = d.get('feed', self.feed)
                    self.refresh = d.get('refresh', self.refresh)
        except Exception:
            pass

    def _save_session(self):
        try:
            os.makedirs(os.path.dirname(SESSION_FILE), exist_ok=True)
            with open(SESSION_FILE, 'w', encoding='utf-8') as f:
                json.dump({
                    'client_id': self.client_id,
                    'api_key': self.api_key,
                    'pin': self.pin,
                    'totp_secret': self.totp_secret,
                    'public_ip': self.public_ip,
                    'jwt': self.jwt,
                    'feed': self.feed,
                    'refresh': self.refresh,
                    'expires': self.expires,
                    'saved_at': time.time()
                }, f, indent=2)
        except Exception:
            pass

    def reset_session(self):
        with self.lock:
            self.jwt = None
            self.feed = None
            self.refresh = None
            self.expires = 0
            self.client_id = ""
            self.pin = ""
            self.api_key = ""
            self.totp_secret = ""
            self.lockout = False
            self.lockout_msg = ""
            for k in ("ANGEL_CLIENT_ID", "ANGELONE_CLIENT_ID", "ANGEL_PIN", "ANGELONE_PIN",
                      "ANGEL_API_KEY", "ANGELONE_API_KEY", "ANGEL_TOTP_SECRET", "ANGELONE_TOTP_SECRET",
                      "ANGEL_JWT", "ANGELONE_JWT", "ANGEL_FEED_TOKEN", "ANGELONE_FEED_TOKEN",
                      "ANGEL_REFRESH_TOKEN", "ANGELONE_REFRESH_TOKEN"):
                os.environ.pop(k, None)
            try:
                if os.path.exists(SESSION_FILE):
                    with open(SESSION_FILE, 'w', encoding='utf-8') as f:
                        json.dump({}, f)
            except Exception:
                pass

    def update_credentials(self, client_id=None, pin=None, api_key=None, totp_secret=None, jwt=None):
        with self.lock:
            if client_id:
                self.client_id = client_id.strip()
                os.environ['ANGEL_CLIENT_ID'] = self.client_id
                os.environ['ANGELONE_CLIENT_ID'] = self.client_id
            if pin:
                self.pin = pin.strip()
                os.environ['ANGEL_PIN'] = self.pin
                os.environ['ANGELONE_PIN'] = self.pin
            if api_key:
                self.api_key = api_key.strip()
                os.environ['ANGEL_API_KEY'] = self.api_key
                os.environ['ANGELONE_API_KEY'] = self.api_key
            if totp_secret:
                self.totp_secret = totp_secret.strip()
                os.environ['ANGEL_TOTP_SECRET'] = self.totp_secret
                os.environ['ANGELONE_TOTP_SECRET'] = self.totp_secret
            if jwt:
                self.jwt = jwt.strip()
                self.expires = time.time() + 15 * 60
                os.environ['ANGEL_JWT'] = self.jwt
                os.environ['ANGELONE_JWT'] = self.jwt
            self.lockout = False
            self.lockout_msg = ""
            self._save_session()

    def configured(self):
        self._sync_env()
        return bool((self.api_key and self.client_id and self.pin and self.totp_secret) or (self.api_key and self.jwt))

    def _wait_rate_limit(self, category, min_interval):
        try:
            from swingscreener.ratelimit import get_limiter
            get_limiter("angelone", 0.95).acquire()
        except Exception:
            pass
        with self.rate_lock:
            now = time.monotonic()
            last = self._last_request.get(category, 0)
            elapsed = now - last
            delay = min_interval - elapsed
            if delay > 0:
                target = last + min_interval
                self._last_request[category] = target
                return delay
            self._last_request[category] = now
            return 0

    def _request(self, path, data=None, authenticated=True, min_interval=0.2, max_retries=3):
        # Defense-in-depth: even a direct call on the broker adapter cannot
        # transmit a live order, amend/cancel or change a real position.
        # Read-only portfolio, chart and quote endpoints remain available.
        lowered=str(path).lower()
        if any(fragment in lowered for fragment in
               ('placeorder', 'modifyorder', 'cancelorder', 'convertposition',
                '/gtt/', '/order/v2/place', '/order/v2/modify', '/order/v2/cancel')):
            raise RuntimeError('LIVE_BROKER_MUTATION_PERMANENTLY_DISABLED_IN_CASH_PAPER_RELEASE')
        # Unknown broker paths fail closed; a denylist cannot anticipate new
        # exchange order endpoints or a future basket/AMO mutation API.
        allowed_exact = frozenset({
            '/rest/auth/angelbroking/user/v1/loginByPassword',
            '/rest/auth/angelbroking/jwt/v1/generateTokens',
            '/rest/secure/angelbroking/user/v1/getProfile',
            '/rest/secure/angelbroking/user/v1/getRMS',
            '/rest/secure/angelbroking/user/v1/logout',
            '/rest/secure/angelbroking/order/v1/getOrderBook',
            '/rest/secure/angelbroking/order/v1/getTradeBook',
            '/rest/secure/angelbroking/order/v1/searchScrip',
            '/rest/secure/angelbroking/portfolio/v1/getPosition',
            '/rest/secure/angelbroking/portfolio/v1/getHolding',
            '/rest/secure/angelbroking/portfolio/v1/getAllHolding',
            '/rest/secure/angelbroking/historical/v1/getCandleData',
            '/rest/secure/angelbroking/market/v1/quote/',
            '/rest/secure/angelbroking/marketData/v1/topGainersLosers',
        })
        details_prefix='/rest/secure/angelbroking/order/v1/details/'
        details_id=str(path)[len(details_prefix):] if str(path).startswith(details_prefix) else ''
        is_safe_details = bool(re.fullmatch(r'[A-Za-z0-9_-]{1,100}',details_id))
        if path not in allowed_exact and not is_safe_details:
            raise RuntimeError('BROKER_ENDPOINT_NOT_ON_READ_ONLY_ALLOWLIST')
        category = path.split('/')[4] if len(path.split('/')) > 4 else path
        
        for attempt in range(max_retries):
            delay = self._wait_rate_limit(category, min_interval)
            if delay > 0:
                time.sleep(delay)

            if authenticated:
                self._ensure()
                with self.lock:
                    jwt = self.jwt
            else:
                jwt = None

            headers = {
                'Accept': 'application/json',
                'Content-Type': 'application/json',
                'X-PrivateKey': self.api_key,
                'X-UserType': 'USER',
                'X-SourceID': 'WEB',
                'X-ClientLocalIP': self.local_ip,
                'X-ClientPublicIP': self.public_ip,
                'X-MACAddress': '00:00:00:00:00:00'
            }
            if jwt:
                headers['Authorization'] = 'Bearer ' + str(jwt)

            payload = json.dumps(data).encode('utf-8') if data is not None else None
            req = urllib.request.Request(API + path, data=payload, headers=headers, method='POST' if data is not None else 'GET')
            
            try:
                with urllib.request.urlopen(req, timeout=18) as r:
                    raw = r.read()
                    if not raw or not raw.strip():
                        return {'status': True, 'data': None}
                    out = json.loads(raw.decode('utf-8'))
            except urllib.error.HTTPError as e:
                body = ''
                try:
                    body = e.read().decode('utf-8')
                except Exception:
                    pass
                msg = f'Angel One HTTP {e.code}'
                if body:
                    try:
                        err_json = json.loads(body)
                        msg += f": {err_json.get('message', body)}"
                    except Exception:
                        msg += f': {body[:150]}'
                
                if (e.code in (403, 429) or 'access rate' in body.lower()) and attempt < max_retries - 1:
                    try:
                        from swingscreener.ratelimit import get_limiter
                        get_limiter("angelone", 0.95).penalize_429(attempt=attempt)
                    except Exception:
                        pass
                    time.sleep(1.2 * (attempt + 1))
                    continue
                raise BrokerError(msg)
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < max_retries - 1:
                    time.sleep(1.0)
                    continue
                raise BrokerError(f'Angel One network failure: {e}')

            if not isinstance(out, dict) or out.get('status') is False:
                msg = out.get('message', 'Broker returned invalid response') if isinstance(out, dict) else 'Broker response invalid'
                raise BrokerError(str(msg))
            return out

    def _ensure(self):
        with self.lock:
            if self.jwt and time.time() < self.expires:
                return
            if self.refresh:
                try:
                    self.refresh_tokens()
                    if self.jwt and time.time() < self.expires:
                        return
                except Exception:
                    pass
            if self.lockout:
                raise BrokerError(f"Angel login blocked: {self.lockout_msg} (Update MPIN in Operations & Access to retry)")
            if not self.configured():
                raise BrokerError('Broker credentials missing in local .env; see .env.example')
            payload = {
                'clientcode': self.client_id,
                'password': self.pin,
                'totp': totp(self.totp_secret)
            }
            try:
                out = self._request('/rest/auth/angelbroking/user/v1/loginByPassword', payload, authenticated=False, min_interval=1.2)
            except BrokerError as err:
                if _is_pin_lockout(str(err)):
                    self.lockout = True
                    self.lockout_msg = str(err)
                raise
            d = out.get('data') or {}
            if not d.get('jwtToken') or not d.get('feedToken'):
                raise BrokerError('Login returned no JWT/feed token')
            self.jwt = d['jwtToken']
            self.feed = d['feedToken']
            self.refresh = d.get('refreshToken')
            self.expires = time.time() + 15 * 60
            self.lockout = False
            self.lockout_msg = ""
            self._save_session()

    def login(self, pin=None, force=False):
        with self.lock:
            if pin:
                self.pin = str(pin).strip()
                os.environ['ANGEL_PIN'] = self.pin
                os.environ['ANGELONE_PIN'] = self.pin
                self.lockout = False
                self.lockout_msg = ""
            if force:
                self.jwt = None
                self.refresh = None
                self.expires = 0
            self._ensure()
            self._save_session()
            return {
                "broker": "ANGELONE",
                "status": "CONNECTED",
                "client_id": self.client_id,
                "jwt_active": bool(self.jwt),
                "expires_in_sec": max(0, int(self.expires - time.time())) if self.expires else 0
            }

    @property
    def status(self):
        has_creds = self.configured()
        connected = bool(self.jwt and time.time() < self.expires)
        return {
            "broker": "ANGELONE",
            "credentials_configured": has_creds,
            "session_active": connected,
            "status": "CONNECTED" if connected else ("LOCKED" if self.lockout else ("CONFIGURED" if has_creds else "OFFLINE")),
            "last_error": self.lockout_msg or None,
            "has_jwt": bool(self.jwt),
            "has_feed_token": bool(self.feed),
        }

    def connect(self):
        self._ensure()
        return {'connected': True, 'readOnly': True, 'clientCodeSuffix': self.client_id[-3:], 'clientCode': self.client_id}

    def refresh_tokens(self):
        with self.lock:
            if not self.refresh:
                self._ensure()
                return
            out = self._request('/rest/auth/angelbroking/jwt/v1/generateTokens', {'refreshToken': self.refresh}, authenticated=False, min_interval=1.0)
            d = out.get('data') or {}
            if d.get('jwtToken'):
                self.jwt = d['jwtToken']
                self.feed = d.get('feedToken', self.feed)
                self.refresh = d.get('refreshToken', self.refresh)
                self.expires = time.time() + 15 * 60
                self._save_session()

    # ---- User & RMS ----
    def get_profile(self):
        return (self._request('/rest/secure/angelbroking/user/v1/getProfile', min_interval=0.5).get('data') or {})

    def get_rms(self):
        return (self._request('/rest/secure/angelbroking/user/v1/getRMS', min_interval=0.5).get('data') or {})

    def logout(self):
        with self.lock:
            if not self.jwt:
                return {'loggedOut': True}
            try:
                self._request('/rest/secure/angelbroking/user/v1/logout', {'clientcode': self.client_id}, min_interval=0.5)
            finally:
                self.jwt = None
                self.feed = None
                self.refresh = None
                self.expires = 0
            return {'loggedOut': True}

    # ---- Orders ----
    def place_order(self, variety, tradingsymbol, symboltoken, transactiontype, exchange,
                    ordertype, producttype, duration, price, quantity, triggerprice='0',
                    squareoff='0', stoploss='0'):
        data = {
            'variety': variety.upper(),
            'tradingsymbol': tradingsymbol.upper(),
            'symboltoken': str(symboltoken),
            'transactiontype': transactiontype.upper(),
            'exchange': exchange.upper(),
            'ordertype': ordertype.upper(),
            'producttype': producttype.upper(),
            'duration': duration.upper(),
            'price': str(price),
            'squareoff': str(squareoff),
            'stoploss': str(stoploss),
            'quantity': str(quantity),
            'triggerprice': str(triggerprice)
        }
        res = self._request('/rest/secure/angelbroking/order/v1/placeOrder', data, min_interval=0.1)
        return res.get('data') or res

    def modify_order(self, variety, orderid, ordertype, producttype, duration, price, quantity,
                     tradingsymbol, symboltoken, exchange):
        data = {
            'variety': variety.upper(),
            'orderid': str(orderid),
            'ordertype': ordertype.upper(),
            'producttype': producttype.upper(),
            'duration': duration.upper(),
            'price': str(price),
            'quantity': str(quantity),
            'tradingsymbol': tradingsymbol.upper(),
            'symboltoken': str(symboltoken),
            'exchange': exchange.upper()
        }
        res = self._request('/rest/secure/angelbroking/order/v1/modifyOrder', data, min_interval=0.1)
        return res.get('data') or res

    def cancel_order(self, orderid, variety='NORMAL'):
        data = {
            'variety': variety.upper(),
            'orderid': str(orderid)
        }
        res = self._request('/rest/secure/angelbroking/order/v1/cancelOrder', data, min_interval=0.1)
        return res.get('data') or res

    def order_book(self):
        return (self._request('/rest/secure/angelbroking/order/v1/getOrderBook', min_interval=0.2).get('data') or [])

    def trade_book(self):
        return (self._request('/rest/secure/angelbroking/order/v1/getTradeBook', min_interval=0.2).get('data') or [])

    def order_details(self, orderid):
        return (self._request(f'/rest/secure/angelbroking/order/v1/details/{orderid}', min_interval=0.2).get('data') or {})

    # ---- Portfolio ----
    def positions(self):
        return (self._request('/rest/secure/angelbroking/portfolio/v1/getPosition', min_interval=0.4).get('data') or [])

    def convert_position(self, exchange, oldproducttype, newproducttype, tradingsymbol,
                         symboltoken, transactiontype, quantity, type_='DAY'):
        data = {
            'exchange': exchange.upper(),
            'oldproducttype': oldproducttype.upper(),
            'newproducttype': newproducttype.upper(),
            'tradingsymbol': tradingsymbol.upper(),
            'symboltoken': str(symboltoken),
            'transactiontype': transactiontype.upper(),
            'quantity': int(quantity),
            'type': type_.upper()
        }
        res = self._request('/rest/secure/angelbroking/portfolio/v1/convertPosition', data, min_interval=0.4)
        return res.get('data') or res

    def holdings(self):
        return (self._request('/rest/secure/angelbroking/portfolio/v1/getHolding', min_interval=0.4).get('data') or [])

    def all_holdings(self):
        return (self._request('/rest/secure/angelbroking/portfolio/v1/getAllHolding', min_interval=0.4).get('data') or [])

    # ---- Market Data ----
    def historical(self, exchange, token, interval, fromdate, todate):
        payload = {
            'exchange': exchange,
            'symboltoken': str(token),
            'interval': interval,
            'fromdate': fromdate,
            'todate': todate
        }
        return (self._request('/rest/secure/angelbroking/historical/v1/getCandleData', payload, min_interval=0.35).get('data') or [])

    def quotes(self, exchange_tokens):
        if sum(map(len, exchange_tokens.values())) > 50:
            raise BrokerError('Maximum 50 tokens per snapshot')
        return (self._request('/rest/secure/angelbroking/market/v1/quote/', {'mode': 'FULL', 'exchangeTokens': exchange_tokens}, min_interval=0.5).get('data') or {})

    def ltp(self, exchange, tradingsymbol, symboltoken):
        payload = {
            'exchange': exchange,
            'tradingsymbol': tradingsymbol,
            'symboltoken': str(symboltoken)
        }
        return (self._request('/rest/secure/angelbroking/order/v1/searchScrip', payload, min_interval=0.5).get('data') or {})

    def search(self, exchange, term):
        if self._scrip_index:
            results = self.search_local_scrip(exchange, term)
            if results:
                return results
        return (self._request('/rest/secure/angelbroking/order/v1/searchScrip', {'exchange': exchange, 'searchscrip': term}, min_interval=0.5).get('data') or [])

    def option_greeks(self, name, expirydate):
        payload = {'name': name.upper(), 'expirydate': expirydate.upper()}
        return (self._request('/rest/secure/angelbroking/marketData/v1/optionGreek', payload, min_interval=0.5).get('data') or [])

    def top_gainers_losers(self, datatype='PercPriceBased', expirytype='NEAR'):
        payload = {
            'datatype': datatype,
            'expirytype': expirytype,
            'clientcode': self.client_id
        }
        return (self._request('/rest/secure/angelbroking/marketData/v1/topGainersLosers', payload, min_interval=0.5).get('data') or [])

    # ---- Instruments / Scrip Master ----
    def load_scrip_master(self, cache_path=None):
        if cache_path and os.path.exists(cache_path):
            with open(cache_path, 'r', encoding='utf-8') as f:
                self.scrip_master = json.load(f)
            self._build_scrip_index()
            return len(self.scrip_master)
        req = urllib.request.Request(SCRIP_MASTER_URL, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            self.scrip_master = json.loads(raw)
        if cache_path:
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(self.scrip_master, f)
        self._build_scrip_index()
        return len(self.scrip_master)

    def _build_scrip_index(self):
        index = {}
        for row in self.scrip_master:
            exch = row.get('exch_seg', '').upper()
            index.setdefault(exch, []).append(row)
        self._scrip_index = index

    def search_local_scrip(self, exchange, term, limit=50):
        exch = exchange.upper()
        t = term.upper()
        res = []
        for row in self._scrip_index.get(exch, []):
            if t in row.get('symbol', '').upper() or t in row.get('name', '').upper():
                res.append({
                    'tradingsymbol': row.get('symbol'),
                    'symboltoken': row.get('token'),
                    'name': row.get('name'),
                    'expiry': row.get('expiry'),
                    'strike': row.get('strike'),
                    'lotsize': row.get('lotsize'),
                    'instrumenttype': row.get('instrumenttype'),
                    'exch_seg': row.get('exch_seg')
                })
                if len(res) >= limit:
                    break
        return res

    # ---- SmartStream WebSocket ----
    def start_socket(self, instruments, on_tick, on_status, stopping):
        try:
            import websocket
        except ImportError:
            on_status('ERROR', 'websocket-client not installed')
            return
        backoff = 2
        while not stopping.is_set():
            try:
                self.connect()
                with self.lock:
                    jwt = self.jwt
                    feed = self.feed
                def opened(ws):
                    nonlocal backoff
                    backoff = 2
                    selected = [x for x in instruments() if str(x.get('token', '')).isdigit() and x.get('exchange') in ('NSE', 'NFO', 'BSE', 'BFO')]
                    grouped = {}
                    for item in selected:
                        grouped.setdefault(EXCHANGE_TYPE[item['exchange']], set()).add(str(item['token']))
                    if not grouped:
                        on_status('ERROR', 'No token-mapped symbols to subscribe')
                        ws.close()
                        return
                    on_status('LIVE', 'Smart Stream connected')
                    sub_msg = {
                        'correlationID': 'HAIKUTV2',
                        'action': 1,
                        'params': {
                            'mode': 2,
                            'tokenList': [{'exchangeType': exchange, 'tokens': sorted(tokens)} for exchange, tokens in grouped.items()]
                        }
                    }
                    ws.send(json.dumps(sub_msg))
                    def ping():
                        while not stopping.wait(30):
                            if not ws.sock or not ws.sock.connected:
                                break
                            try:
                                ws.send('ping')
                            except Exception:
                                break
                    threading.Thread(target=ping, daemon=True).start()

                def received(ws, payload):
                    if isinstance(payload, bytes):
                        try:
                            parsed = decode_smart_packet(payload)
                            if parsed:
                                on_tick(parsed)
                        except (ValueError, struct.error):
                            pass

                def err(ws, e):
                    on_status('ERROR', f'Smart Stream: {str(e)[:150]}')

                def closed(ws, code, message):
                    if not stopping.is_set():
                        on_status('RECONNECT', f'Smart Stream closed ({code})')

                headers = {
                    'Authorization': jwt,
                    'x-api-key': self.api_key,
                    'x-client-code': self.client_id,
                    'x-feed-token': feed
                }
                app = websocket.WebSocketApp(WS_STREAM, header=headers, on_open=opened,
                                             on_data=lambda ws, data, data_type, cont: received(ws, data),
                                             on_error=err, on_close=closed)
                def stopper():
                    stopping.wait()
                    try:
                        app.close()
                    except Exception:
                        pass
                threading.Thread(target=stopper, daemon=True).start()
                app.run_forever(ping_interval=0, ping_timeout=None)
            except Exception as e:
                on_status('ERROR', f'Broker socket error: {str(e)[:150]}')
            if stopping.wait(backoff):
                break
            backoff = min(30, backoff * 2)

    def start_order_socket(self, on_order_update, on_status, stopping):
        if not self.ws_order_supported:
            return
        try:
            import websocket
        except ImportError:
            return
        backoff = 5
        while not stopping.is_set() and self.ws_order_supported:
            try:
                self.connect()
                with self.lock:
                    jwt = self.jwt
                    feed = self.feed
                headers = {
                    'Authorization': f'Bearer {jwt}',
                    'x-api-key': self.api_key,
                    'x-client-code': self.client_id,
                    'x-feed-token': feed
                }
                def on_msg(ws, message):
                    try:
                        data = json.loads(message)
                        on_order_update(data)
                    except Exception:
                        pass
                def on_o_err(ws, error):
                    if '404' in str(error):
                        self.ws_order_supported = False
                app = websocket.WebSocketApp(WS_ORDER, header=headers, on_message=on_msg,
                                             on_error=on_o_err)
                def stopper():
                    stopping.wait()
                    try:
                        app.close()
                    except Exception:
                        pass
                threading.Thread(target=stopper, daemon=True).start()
                app.run_forever(ping_interval=25, ping_timeout=10)
            except Exception:
                pass
            if stopping.wait(backoff):
                break
            backoff = min(60, backoff * 2)
