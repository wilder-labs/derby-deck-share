"""The front door of the hosted Derby Deck.

The only part of the program that faces the internet. It asks for the app password, keeps a signed session cookie,
and passes signed-in requests to Derby Deck, which listens on 127.0.0.1 only.
- Host must be one of this site's own names (stops DNS rebinding).
- A POST must come from this site's own pages (Origin check), and the session cookie is SameSite=Strict.
- Wrong passwords are slowed down and limited.
- BARN_PASSWORD is only a starter password. The first sign-in with it must choose the player's own password, which is
  kept as a salted hash in app-password.json on the data volume. From then on the starter password no longer opens the
  copy, so whoever set the copy up cannot get in with it. Changing BARN_PASSWORD on the server is the reset: the saved
  password is dropped and the player is asked to choose a new one, so a reset is never silent.
- Nothing here logs a password, a cookie or a request body."""
import hashlib, hmac, html, http.client, json, os, secrets, sys, threading, time
from collections import deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

COOKIE = 'deck_s'
DAYS = 7
MAX_BODY = 256 * 1024
TRY_WINDOW = 15 * 60          # seconds
TRY_PER_IP = 5                # wrong passwords per address in that window
TRY_ALL = 30                  # wrong passwords from everyone in that window; past it every check waits its turn
SLOW_GAP = 1.0                # seconds between password checks once TRY_ALL is reached
OWN_MIN = 12                  # the player's own password: characters at least
OWN_MAX = 200
OWN_ROUNDS = 200_000
OWN_FILE = 'app-password.json'
HOP = {'host', 'origin', 'cookie', 'connection', 'keep-alive', 'proxy-authorization', 'proxy-authenticate', 'te', 'trailer',
       'transfer-encoding', 'upgrade', 'forwarded', 'referer', 'content-length'}
DROP_OUT = {'connection', 'keep-alive', 'transfer-encoding', 'set-cookie', 'content-length', 'server', 'date', 'x-frame-options'}


class Config:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.password = env.get('BARN_PASSWORD') or ''
        if len(self.password) < 16:
            raise SystemExit('Set BARN_PASSWORD (16 characters or more) before starting Derby Deck.')
        hosts = [h.strip().lower() for h in (env.get('BARN_HOSTS') or '').split(',') if h.strip()]
        if env.get('RAILWAY_PUBLIC_DOMAIN'):   # still works if it ever runs on Railway again
            hosts.append(env['RAILWAY_PUBLIC_DOMAIN'].strip().lower())
        self.https = (env.get('BARN_HTTPS') or ('1' if env.get('RAILWAY_ENVIRONMENT') else '0')) == '1'
        if not hosts:
            raise SystemExit('Set BARN_HOSTS to the site name (for example deck.wilderlabs.cloud) before starting Derby Deck.')
        self.hosts = set(hosts)
        self.port = int(env.get('PORT') or 8080)
        self.bind = env.get('BARN_BIND') or '0.0.0.0'
        # A hosted copy sits behind the VPS's proxy, which says who is calling. On a home network there is no proxy, so
        # those headers could be made up by the caller: BARN_PROXIED=0 makes the door go by the connection alone.
        self.proxied = (env.get('BARN_PROXIED') or '1') == '1'
        # On a home network the page arrives over plain http, so the door does not take the game password there:
        # BARN_NO_GAME_LOGIN=1 turns /api/login away. The game is logged in on the PC itself.
        self.no_game_login = env.get('BARN_NO_GAME_LOGIN') == '1'
        # BARN_OWN_PASSWORD=0 keeps the old one-password door. Only the PC's home-network phone door uses it: there the
        # password was typed by the player himself in set-phone-password.bat, so there is nobody else to keep out.
        self.own = (env.get('BARN_OWN_PASSWORD') or '1') == '1'
        # The cookie key comes from the password, so changing the password signs everyone out.
        self.key = hashlib.pbkdf2_hmac('sha256', self.password.encode(), b'the-barn-session-v1', 200_000)
        self.pw_hash = hashlib.sha256(self.password.encode()).digest()


class Gate:
    def __init__(self, cfg, barn_port, folder=None):
        self.cfg = cfg
        self.barn = barn_port
        self.fails = {}               # address -> deque of times
        self.all_fails = deque()
        self.lock = threading.Lock()
        self.check_lock = threading.Lock()
        self.last_check = 0.0
        self.out_path = os.path.join(folder, 'signed-out.json') if folder else None
        self.signed_out = {}          # cookie id -> expiry, for cookies signed out before they ran out
        try:
            with open(self.out_path, encoding='utf-8') as f:
                self.signed_out = {k: int(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        # the starter password's fingerprint: tells whether the saved own password belongs to this BARN_PASSWORD
        self.fp = hmac.new(cfg.key, b'starter-fingerprint-v1', hashlib.sha256).hexdigest()
        # Every start of the copy (a redeploy, a restart) gets a new launch secret, and every sign-in cookie is made with
        # it: a redeploy signs every browser out of Derby Deck, and an open page out of date goes back to the sign-in page
        #. The PC's home phone door (own password off) keeps its 7 days across restarts.
        self.launch = secrets.token_hex(16) if cfg.own else ''
        self.setup_key = hmac.new(cfg.key, ('setup-session-v1|' + self.launch).encode(), hashlib.sha256).digest()
        self.own_path = os.path.join(folder, OWN_FILE) if folder else None
        self.own = None               # {'salt','hash','n'} once the player has chosen a password
        self.full_key = cfg.key
        if cfg.own:
            self._load_own()

    # ---- the player's own password
    def _load_own(self):
        rec = None
        try:
            with open(self.own_path, encoding='utf-8') as f:
                rec = json.load(f)
        except (OSError, ValueError, TypeError):
            rec = None
        ok = (isinstance(rec, dict) and rec.get('starter') == self.fp and isinstance(rec.get('salt'), str)
              and isinstance(rec.get('hash'), str) and isinstance(rec.get('n'), int) and 1000 <= rec['n'] <= 5_000_000)
        self._use_own(rec if ok else None)      # a file made for another BARN_PASSWORD is the reset: ignored

    def _use_own(self, rec):
        self.own = rec
        if rec:     # the cookie key follows the password, so every change signs everyone out
            self.full_key = hmac.new(self.cfg.key, ('own-session-v1|' + rec['hash'] + '|' + self.launch).encode(), hashlib.sha256).digest()
        else:
            self.full_key = None

    def needs_own(self):
        """True while this copy still opens with the starter password and the player has not chosen one."""
        return self.cfg.own and not self.own

    def own_ok(self, pw):
        rec = self.own
        if not rec:
            return False
        got = hashlib.pbkdf2_hmac('sha256', (pw or '').encode(), bytes.fromhex(rec['salt']), rec['n'])
        return hmac.compare_digest(got.hex(), rec['hash'])

    def starter_ok(self, pw):
        return hmac.compare_digest(hashlib.sha256((pw or '').encode()).digest(), self.cfg.pw_hash)

    def set_password(self, pw):
        """Save the player's own password (salted hash only). Signs every browser out. Returns '' or a problem to show."""
        pw = pw or ''
        if len(pw) < OWN_MIN:
            return 'Use %d characters or more. A few words in a row is easy to remember.' % OWN_MIN
        if len(pw) > OWN_MAX:
            return 'That is too long.'
        if self.starter_ok(pw):
            return 'Choose a password that is not the starter password.'
        salt = secrets.token_bytes(16)
        rec = {'v': 1, 'starter': self.fp, 'salt': salt.hex(), 'n': OWN_ROUNDS,
               'hash': hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, OWN_ROUNDS).hex(),
               'set': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
        with self.lock:
            if self.own_path:
                tmp = self.own_path + '.tmp'
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(rec, f)
                os.replace(tmp, self.own_path)
            self._use_own(rec)
        return ''

    # ---- sessions
    def make_cookie(self, setup=False):
        """A signed-in cookie. setup=True: one that only reaches the choose-a-password page."""
        key = self.setup_key if setup else (self.full_key if self.cfg.own else self.cfg.key)
        if key is None:
            raise ValueError('No own password yet: only a setup cookie can be made.')
        exp = int(time.time()) + (3600 if setup else DAYS * 86400)
        body = '%d.%s' % (exp, secrets.token_urlsafe(18))
        sig = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
        return body + '.' + sig

    def cookie_kind(self, value):
        """'full', 'setup' or '' for a cookie that does not let anyone in."""
        try:
            exp, nonce, sig = value.split('.')
            if int(exp) <= time.time() or nonce in self.signed_out:
                return ''
            msg = ('%s.%s' % (exp, nonce)).encode()
            full = self.full_key if self.cfg.own else self.cfg.key
            if full is not None and hmac.compare_digest(sig, hmac.new(full, msg, hashlib.sha256).hexdigest()):
                return 'full'
            if self.needs_own() and hmac.compare_digest(sig, hmac.new(self.setup_key, msg, hashlib.sha256).hexdigest()):
                return 'setup'
        except (ValueError, AttributeError, TypeError):
            pass
        return ''

    def cookie_ok(self, value):
        return self.cookie_kind(value) == 'full'

    def sign_out(self, value):
        """Remember a cookie as signed out until it would have run out anyway."""
        if not self.cookie_kind(value):
            return
        exp, nonce, _ = value.split('.')
        now = time.time()
        with self.lock:
            self.signed_out = {k: v for k, v in self.signed_out.items() if v > now}
            self.signed_out[nonce] = int(exp)
            if self.out_path:
                try:
                    with open(self.out_path + '.tmp', 'w', encoding='utf-8') as f:
                        json.dump(self.signed_out, f)
                    os.replace(self.out_path + '.tmp', self.out_path)
                except OSError:
                    pass

    # ---- wrong-password limits
    def _trim(self, q, now):
        while q and now - q[0] > TRY_WINDOW:
            q.popleft()

    def locked(self, who):
        now = time.time()
        with self.lock:
            self._trim(self.all_fails, now)
            q = self.fails.get(who)
            if q is not None:
                self._trim(q, now)
            return q is not None and len(q) >= TRY_PER_IP

    def busy(self):
        """True when many wrong passwords came in lately, from anyone: then checks go one at a time, SLOW_GAP apart."""
        with self.lock:
            self._trim(self.all_fails, time.time())
            return len(self.all_fails) >= TRY_ALL

    def check(self, pw):
        """The password check. Under attack it waits its turn, so guessing stays slow without locking the owner out."""
        if not self.busy():
            return self.password_ok(pw)
        with self.check_lock:
            wait = self.last_check + SLOW_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last_check = time.monotonic()
            return self.password_ok(pw)

    def failed(self, who):
        now = time.time()
        with self.lock:
            self.all_fails.append(now)
            self.fails.setdefault(who, deque()).append(now)
            if len(self.fails) > 5000:                    # keep memory small
                self.fails = {k: v for k, v in self.fails.items() if v and now - v[-1] < TRY_WINDOW}

    def password_ok(self, pw):
        """Which kind of sign-in this password gives: 'full', 'setup' or ''."""
        if not self.cfg.own:
            return 'full' if self.starter_ok(pw) else ''
        if self.own:
            return 'full' if self.own_ok(pw) else ''        # the starter password no longer opens this copy
        return 'setup' if self.starter_ok(pw) else ''


# What a phone or a Windows taskbar needs to show Derby Deck as its own app: the install files (phone and desktop),
# the app's icons and the tab icon. Chrome fetches these from outside the signed-in browser, so they are handed out
# without the password; without them a pinned deck shows a plain Chrome icon. They hold the app's name, its colours
# and a horseshoe; nothing about any player. Exact names only.
OPEN_STATIC = frozenset(('/static/manifest.webmanifest', '/static/manifest-desk.webmanifest', '/favicon.ico',
                         '/static/icon-192.png', '/static/icon-512.png', '/static/icon-maskable-512.png'))
LOGIN_CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"


PAGE_STYLE = '''
:root{--bg:#e8ecee;--panel:#fff;--ink:#1d2428;--mute:#5d6b72;--line:#cfd8dc;--accent:#14786f;--accent-ink:#fff;--bad:#b3261e;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#14191c;--panel:#1f272b;--ink:#e7eef0;--mute:#9aa9b0;--line:#33414a;--accent:#3fb3a6;--accent-ink:#0d1a19;--bad:#ff8a80;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);
font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:max(16px,env(safe-area-inset-left)) max(16px,env(safe-area-inset-right))}
.card{width:min(380px,100%);background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:28px 24px;
box-shadow:0 1px 0 rgba(255,255,255,.6) inset,0 2px 4px rgba(0,0,0,.08),0 18px 40px rgba(0,0,0,.14)}
h1{margin:0 0 4px;font-size:28px;letter-spacing:-.01em}p{margin:0 0 18px;color:var(--mute)}
label{display:block;font-weight:600;margin:0 0 6px}input{width:100%;font:inherit;font-size:17px;padding:12px 14px;border-radius:12px;
border:1px solid var(--line);background:var(--bg);color:var(--ink);box-shadow:0 2px 3px rgba(0,0,0,.08) inset}
button{margin-top:16px;width:100%;min-height:50px;font:inherit;font-weight:700;border:0;border-radius:12px;background:var(--accent);color:var(--accent-ink);
box-shadow:0 1px 0 rgba(255,255,255,.35) inset,0 4px 0 rgba(0,0,0,.22),0 10px 18px rgba(0,0,0,.16);cursor:pointer}
button:active{transform:translateY(2px);box-shadow:0 1px 0 rgba(255,255,255,.35) inset,0 2px 0 rgba(0,0,0,.22)}
.msg{color:var(--bad);margin:12px 0 0}.ok{color:var(--mute);font-size:14px;margin:14px 0 0}input+label{margin-top:14px}'''


def _page(title, lead, form, msg=''):
    note = '<p class="msg" role="alert">%s</p>' % html.escape(msg) if msg else ''
    return ('''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex"><title>Derby Deck</title><style>''' + PAGE_STYLE + '''</style></head><body><main class="card">
<h1>''' + html.escape(title) + '</h1><p>' + html.escape(lead) + '</p>' + form + note + '</main></body></html>').encode()


def login_page(msg='', starter=False):
    lead = 'Enter the starter password you were given.' if starter else 'Enter your app password.'
    form = ('''<form method="post" action="/login"><label for="pw">Password</label>
<input id="pw" name="password" type="password" autocomplete="current-password" required autofocus>
<button type="submit">Open Derby Deck</button></form>''')
    return _page('Derby Deck', lead, form, msg)


def password_page(first, msg=''):
    """first=True: choosing a password after signing in with the starter one. Otherwise changing it."""
    if first:
        title, lead = 'Choose your password', ('You opened this copy with a starter password. Choose your own now. '
                                               'After that the starter password stops working, so only you can open it.')
        cur = ''
    else:
        title, lead = 'Change your password', 'Every browser signed in to this copy is signed out when it changes, this one included.'
        cur = ('<label for="cur">Current password</label><input id="cur" name="current" type="password" '
               'autocomplete="current-password" required autofocus>')
    form = ('<form method="post" action="/password">' + cur +
            '<label for="n1">New password (%d characters or more)</label>'
            '<input id="n1" name="new" type="password" autocomplete="new-password" minlength="%d" maxlength="%d" required%s>'
            '<label for="n2">New password again</label>'
            '<input id="n2" name="again" type="password" autocomplete="new-password" required>'
            '<button type="submit">Save my password</button></form>'
            '<p class="ok">If you forget it, ask whoever gave you this link to reset this copy. A reset brings back this page, '
            'so you always know it happened.</p>') % (OWN_MIN, OWN_MIN, OWN_MAX, '' if cur else ' autofocus')
    return _page(title, lead, form, msg)


def make_handler(gate):
    cfg = gate.cfg

    class H(BaseHTTPRequestHandler):
        timeout = 20                  # a client that sends half a request is dropped
        server_version = 'DerbyDeck'
        sys_version = ''

        def log_message(self, *a):
            pass

        # ---- small helpers
        def _who(self):
            if not cfg.proxied:
                return str(self.client_address[0])[:64]
            ip = (self.headers.get('X-Real-IP') or '').strip()
            if not ip:
                xf = [p.strip() for p in (self.headers.get('X-Forwarded-For') or '').split(',') if p.strip()]
                ip = xf[-1] if xf else self.client_address[0]
            return ip[:64]

        def _scheme(self):
            return 'https' if cfg.https else 'http'

        def _host(self):
            return (self.headers.get('Host') or '').strip().lower()

        def _common(self, cache='no-store'):
            self.send_header('Cache-Control', cache)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'same-origin')      # no-referrer would make the browser send Origin: null on the login form
            self.send_header('X-Robots-Tag', 'noindex, nofollow')
            self.send_header('X-Frame-Options', 'SAMEORIGIN')
            if cfg.https:
                self.send_header('Strict-Transport-Security', 'max-age=31536000')

        def _plain(self, code, body=b'', ctype='text/plain; charset=utf-8', headers=(), csp=None):
            self.send_response(code)
            self._common()
            for k, v in headers:
                self.send_header(k, v)
            if csp:
                self.send_header('Content-Security-Policy', csp)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _kind(self):
            """'full', 'setup' or '' for this request's cookie."""
            for part in (self.headers.get('Cookie') or '').split(';'):
                k, _, v = part.strip().partition('=')
                if k == COOKIE:
                    kind = gate.cookie_kind(v)
                    if kind:
                        return kind
            return ''

        def _signed_in(self):
            return self._kind() == 'full'

        def _html(self, code, page, headers=()):
            return self._plain(code, page, 'text/html; charset=utf-8', headers=headers, csp=LOGIN_CSP)

        def _cookie(self, value, age):
            return ('%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s'
                    % (COOKIE, value, age, '; Secure' if cfg.https else ''))

        def _same_origin_post(self):
            if (self.headers.get('Origin') or '') != '%s://%s' % (self._scheme(), self._host()):
                return False
            sfs = self.headers.get('Sec-Fetch-Site')
            return sfs in (None, 'same-origin')

        def _front(self):
            """Checks every request must pass. False when an answer was already sent."""
            if self._host() not in cfg.hosts:
                self._plain(421, b'Unknown site name.')
                return False
            if cfg.https and (self.headers.get('X-Forwarded-Proto') or '').lower() != 'https':
                p = self.path if self.path.startswith('/') and not self.path.startswith('//') else '/'
                self._plain(308, b'', headers=[('Location', 'https://%s%s' % (self._host(), p))])
                return False
            return True

        # ---- verbs
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if urlparse(self.path).path == '/healthz':     # for Railway's health check; says nothing else
                return self._plain(200, b'ok')
            if not self._front():
                return
            path = urlparse(self.path).path
            kind = self._kind()
            if path == '/login':
                if kind:
                    return self._plain(303, headers=[('Location', '/' if kind == 'full' else '/password')])
                return self._html(200, login_page(starter=gate.needs_own()))
            if path in OPEN_STATIC and not urlparse(self.path).query:
                return self._pass()
            if path == '/password' and gate.cfg.own and kind:
                return self._html(200, password_page(kind == 'setup'))
            if kind == 'setup':
                return self._to_password(path)
            if kind != 'full':
                return self._to_login(path)
            self._pass()

        def do_POST(self):
            if not self._front():
                return
            path = urlparse(self.path).path
            if not self._same_origin_post():
                return self._plain(403, b'forbidden')
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                return self._plain(413, b'too large')
            body = self.rfile.read(n) if n else b''
            if path == '/login':
                return self._login(body)
            if path == '/logout':
                for part in (self.headers.get('Cookie') or '').split(';'):
                    k, _, v = part.strip().partition('=')
                    if k == COOKIE:
                        gate.sign_out(v)
                return self._plain(303, headers=[('Location', '/login'), ('Set-Cookie', self._cookie('', 0))])
            kind = self._kind()
            if path == '/password' and cfg.own and kind:
                return self._password(body, kind == 'setup')
            if kind == 'setup':
                return self._to_password(path)
            if kind != 'full':
                return self._to_login(path)
            if cfg.no_game_login and path == '/api/login':
                return self._plain(400, b'{"error":"Log in to eHorseRacing in Derby Deck on the PC. The phone on your home network uses that login and never takes the game password."}', 'application/json')
            self._pass(body)

        def _to_password(self, path):
            if path.startswith('/api/'):
                return self._plain(401, b'{"error":"Choose your own Derby Deck password first."}', 'application/json')
            return self._plain(303, headers=[('Location', '/password')])

        def _to_login(self, path):
            if path.startswith('/api/'):
                return self._plain(401, b'{"error":"Sign in to Derby Deck again."}', 'application/json')
            return self._plain(303, headers=[('Location', '/login')])

        def _login(self, body):
            who = self._who()
            starter = gate.needs_own()
            if gate.locked(who):
                return self._html(429, login_page('Too many wrong passwords. Wait 15 minutes and try again.', starter))
            pw = (parse_qs(body.decode('utf-8', 'replace')).get('password') or [''])[0]
            kind = gate.check(pw)
            if not kind:
                gate.failed(who)
                time.sleep(1.0)                           # slows guessing
                return self._html(401, login_page('That is not the password.', starter))
            if kind == 'setup':
                return self._plain(303, headers=[('Location', '/password'), ('Set-Cookie', self._cookie(gate.make_cookie(setup=True), 3600))])
            return self._plain(303, headers=[('Location', '/'), ('Set-Cookie', self._cookie(gate.make_cookie(), DAYS * 86400))])

        def _password(self, body, first):
            who = self._who()
            if gate.locked(who):
                return self._html(429, password_page(first, 'Too many wrong passwords. Wait 15 minutes and try again.'))
            f = parse_qs(body.decode('utf-8', 'replace'))
            new, again = (f.get('new') or [''])[0], (f.get('again') or [''])[0]
            if not first:
                if not gate.own_ok((f.get('current') or [''])[0]):
                    gate.failed(who)
                    time.sleep(1.0)
                    return self._html(401, password_page(False, 'The current password is not right.'))
            if new != again:
                return self._html(400, password_page(first, 'The two new passwords are not the same.'))
            if not first and gate.own_ok(new):
                return self._html(400, password_page(False, 'That is the password you have now.'))
            problem = gate.set_password(new)
            if problem:
                return self._html(400, password_page(first, problem))
            return self._plain(303, headers=[('Location', '/'), ('Set-Cookie', self._cookie(gate.make_cookie(), DAYS * 86400))])

        # ---- passing a signed-in request inside
        def _pass(self, body=None):
            port = gate.barn
            hdr = {k: v for k, v in self.headers.items() if k.lower() not in HOP and not k.lower().startswith('x-forwarded')
                   and k.lower() not in ('x-real-ip',)}
            hdr['Host'] = '127.0.0.1:%d' % port
            if self.command == 'POST':
                hdr['Origin'] = 'http://127.0.0.1:%d' % port      # the outer Origin was checked above
                hdr['Content-Length'] = str(len(body or b''))
            try:
                c = http.client.HTTPConnection('127.0.0.1', port, timeout=300)
                c.request(self.command if self.command != 'HEAD' else 'GET', self.path, body=body, headers=hdr)
                r = c.getresponse()
                data = r.read()
                heads = [(k, v) for k, v in r.getheaders() if k.lower() not in DROP_OUT and k.lower() not in
                         ('cache-control', 'x-content-type-options', 'referrer-policy')]
                status = r.status
                c.close()
            except Exception as e:
                return self._plain(502, ('Derby Deck did not answer (%s).' % type(e).__name__).encode())
            self.send_response(status)
            # pictures, fonts and other files under /static/ may be kept by the browser for a day (they hold nothing private);
            # everything else, the page and every /api/ answer, is never stored
            keep = status == 200 and urlparse(self.path).path.startswith('/static/') and '..' not in self.path
            self._common('private, max-age=86400' if keep else 'no-store')
            for k, v in heads:
                self.send_header(k, v)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)
    return H


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        print('A request failed: %s' % sys.exc_info()[0].__name__, flush=True)     # one line, no addresses or paths


def serve(cfg, barn_port, folder=None):
    gate = Gate(cfg, barn_port, folder)
    srv = QuietServer((cfg.bind, cfg.port), make_handler(gate))
    srv.daemon_threads = True
    return gate, srv
