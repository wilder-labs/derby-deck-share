"""Derby Deck's connection to the new eHorseRacing site (rc.derbyfever.com).

- Logs in the way the site's own login form (#loginform) does: user name and password in a form POST to the front
  page, over the site's https connection.
- The password stays in memory. On Windows it can be remembered in a file encrypted for this Windows user (DPAPI).
  It is sent only to the game site, never logged, never printed, never put in a URL and never sent back to the page.
- Requests are paced (GAP seconds apart) and run one at a time.
- When the session ends, it logs in again once from the remembered login and repeats the request.
"""
import base64, http.cookiejar, json, os, re, ssl, sys, threading, time
import urllib.parse, urllib.request

BUILD = '11-25c'
BASE = os.environ.get('EHR_BASE', 'https://rc.derbyfever.com/').rstrip('/') + '/'
INC = 'python/_incFiles/'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
GAP = 0.8                     # seconds between requests to the site
FILE = 'barn_login.dat'


HERE = os.path.dirname(os.path.abspath(__file__))


def tls_context():
    """Certificate checks stay on. Windows only gives Python the root certificates it has already downloaded, so a site
    whose root isn't among them fails with 'certificate has expired' even though Chrome is happy. Derby Deck adds the
    standard Mozilla list of trusted roots (cacert.pem, from the certifi project) to what Windows provides."""
    ctx = ssl.create_default_context()
    bundle = os.path.join(HERE, 'cacert.pem')
    if os.path.isfile(bundle):
        try:
            ctx.load_verify_locations(cafile=bundle)
        except (OSError, ssl.SSLError):
            pass
    return ctx


TLS = tls_context()


class LoginNeeded(Exception):
    """No usable login: the page should ask for one."""


class Busy(Exception):
    """Another request to the site is still running."""


def walled(page):
    """True when the site answered with its login page instead of what was asked for."""
    low = (page or '').lower()
    if 'id="loginform"' in low or 'name="loginform"' in low or 'id="loginpage"' in low or 'id="prehashpass"' in low:
        return True
    # a short "please log in" note in place of a page fragment
    return len(low) < 4000 and ('please log in' in low or 'please login' in low or 'must log in' in low or 'session expired' in low)


def lockout_minutes(page):
    """How long the site says to wait when it answers a login with its "Too many login attempts" page (seen Nov 25, 2026:
    "Too many login attempts. Please wait 15 minutes and try again"). 0 for any other page."""
    low = re.sub(r'\s+', ' ', re.sub(r'(?s)<[^>]*>', ' ', page or '')).lower()
    if 'too many login attempts' not in low:
        return 0
    m = re.search(r'wait (\d{1,3}) minutes?', low)
    return max(1, min(int(m.group(1)), 120)) if m else 15


def stable_name(page):
    """The player's stable name as the site writes it in its own links (masterstable=...), or ''. Since Nov 30 the site
    answers 403 when masterstable is not the logged-in player's exact name, and a player may log in with other capitals or
    another spelling than the one the site uses (one player's horse pages failed this way)."""
    found = re.findall(r'masterstable=([A-Za-z0-9_.\-]{1,40})', page or '')
    return max(set(found), key=found.count) if found else ''


def logged_in_page(page):
    low = (page or '').lower()
    return not walled(page) and ('logout' in low or 'ehr-sidebar' in low or 'main_contain' in low)


_NOTE_WORDS = ('invalid', 'incorrect', 'wrong', 'not found', 'locked', 'activate', 'disabled', 'suspended', 'banned', 'captcha',
               'too many', 'try again', 'verify', 'confirm your', 'maintenance', 'unavailable', 'expired', 'agree')


def _repeats(text, secret):
    """True when text holds any 6 characters in a row of the secret (the whole of it when shorter), whatever the case."""
    t, k = text.lower(), secret.lower()
    n = min(6, len(k))
    return n >= 3 and any(k[i:i + n] in t for i in range(len(k) - n + 1))


def answer_note(page, secret=''):
    """What a page the site sent says, in a few plain words, for when a login answer could not be read: the page's title
    and up to two messages on it. Text only (scripts, styles and tags are dropped), short, and the password is cut out
    if the page repeats it. Nothing here is a cookie, an address or a form value."""
    page = page or ''
    if secret and len(secret) >= 3:
        page = page.replace(secret, '')                 # before anything else, so no piece of it can be picked up
        page = page.replace(urllib.parse.quote_plus(secret), '').replace(urllib.parse.quote(secret), '')
    body = re.sub(r'(?is)<(script|style|noscript|title)\b.*?</\1\s*>', ' ', page)
    plain = lambda v: re.sub(r'[^\x20-\x7e]', '', re.sub(r'\s+', ' ', re.sub(r'(?s)<[^>]*>', ' ', v))).strip()
    t = re.search(r'(?is)<title[^>]*>(.*?)</title>', page)
    title = plain(t.group(1))[:80] if t else ''
    if secret and _repeats(title, secret):
        title = ''
    msgs = [plain(m) for m in re.findall(r'(?is)<[a-z0-9]+\b[^>]*(?:class|id)="[^"]*(?:error|alert|msg|message|warn|notice)[^"]*"[^>]*>(.*?)</', body)]
    text = plain(body)
    low = text.lower()
    for k in _NOTE_WORDS:
        i = low.find(k)
        if i >= 0:
            j = text.rfind('. ', 0, i)                   # from the start of its sentence when that is near, else 70 characters back
            a = j + 2 if j >= 0 and i - j <= 90 else max(0, i - 70)
            if a and j + 2 != a:
                a = text.find(' ', a) + 1                 # do not start in the middle of a word
            e = text.find('. ', i)                       # to the end of its sentence when that is near, else 90 characters on
            msgs.append(text[a:e + 1 if 0 <= e - i <= 110 else i + 90].strip())
    out = []
    for m in msgs:
        m = m[:140]
        if secret and _repeats(m, secret):
            continue                                    # the page repeats the password in some other spelling: leave the line out
        if len(m) > 3 and not any(m in x or x in m for x in out):
            out.append(m)
    if not out and text and not (secret and _repeats(text[:120], secret)):
        out.append(text[:120])                          # no message found: how the page starts
    return {'title': title, 'says': out[:2], 'size': len(page)}


def why(e):
    """A short, safe reason for a connection failure (no URLs with data, no passwords: the request never holds one in its URL)."""
    r = getattr(e, 'reason', None)
    code = getattr(e, 'code', None)
    if code:
        return 'the site answered %s' % code
    text = str(r if r is not None else e)
    low = text.lower()
    if 'certificate' in low:
        return 'its security certificate could not be checked on this PC'
    if 'getaddrinfo' in low or 'name or service' in low or 'nodename' in low:
        return 'this PC could not look up the site name'
    if 'timed out' in low or isinstance(r, TimeoutError) or isinstance(e, TimeoutError):
        return 'the site took too long to answer'
    if 'refused' in low:
        return 'the connection was refused'
    return '%s: %s' % (type(r if r is not None else e).__name__, text[:120])


# ---- remembered login (Windows only)
def _blob(data):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    return BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def protect(data):
    import ctypes
    src, _keep = _blob(data)
    out = type(src)()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), 'TheBarn', None, None, None, 0, ctypes.byref(out)):
        raise OSError('Windows could not protect the login')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def unprotect(data):
    import ctypes
    src, _keep = _blob(data)
    out = type(src)()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError('Windows could not read the saved login')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


class Site:
    def __init__(self, folder=None, env=None, base=None):
        self.base = (base or BASE)
        self.path = os.path.join(folder, FILE) if folder else None
        self.lock = threading.Lock()
        self.op = None                    # opener holding the session cookies (memory only)
        self.user = None
        self.last = 0.0
        self.off = False                  # signed out in the app: stop using the saved or variable login
        self.login_note = None            # what the site sent the last time a login answer could not be read (see answer_note)
        self.lock_until = 0.0             # the site said "too many login attempts": no login is sent before this time
        env = os.environ if env is None else env
        self._env = ({'user': env['EHR_USER'], 'password': env['EHR_PASSWORD']}
                     if env.get('EHR_USER') and env.get('EHR_PASSWORD') else None)
        self._protect, self._unprotect = protect, unprotect   # tests swap these

    # ---- remembered login
    def can_save(self):
        return sys.platform == 'win32' and self.path is not None

    def _load(self):
        if self.off:
            return None
        if self._env:
            return dict(self._env)
        if not self.path:
            return None
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                j = json.load(f)
            d = json.loads(self._unprotect(base64.b64decode(j['blob'])).decode('utf-8'))
            if d.get('user') and d.get('password'):
                return {'user': d['user'], 'password': d['password']}
        except Exception:
            pass
        return None

    def _save(self, user, password):
        if not self.path or (not self.can_save() and self._protect is protect):
            return False
        try:
            blob = self._protect(json.dumps({'user': user, 'password': password}).encode('utf-8'))
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'mode': 'dpapi', 'blob': base64.b64encode(blob).decode()}, f)
            os.replace(tmp, self.path)
            return True
        except Exception:
            return False

    def saved_user(self):
        return (self._load() or {}).get('user')

    def status(self):
        return {'user': self.ms() or self.user, 'active': self.op is not None, 'saved': self.saved_user(),
                'can_save': self.can_save(), 'from_settings': bool(self._env)}

    def sign_out(self, forget=False):
        with self.lock:
            self.op, self.user, self.master = None, None, ''
            self.off = True
            if forget and self.path:
                try:
                    os.remove(self.path)
                except OSError:
                    pass

    # ---- talking to the site
    def _new(self):
        op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TLS),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        op.addheaders = [('User-Agent', UA), ('Accept-Language', 'en-US,en;q=0.9'),
                         ('Accept', 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8')]
        return op

    def _pace(self, gap=GAP):
        wait = self.last + gap - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, gap))
        self.last = time.monotonic()

    def _open(self, op, url, data=None, timeout=40, headers=None, seen=None):
        self._pace()
        req = urllib.request.Request(url, data=data, headers=headers or {})
        with op.open(req, timeout=timeout) as r:
            raw = r.read()
            charset = r.headers.get_content_charset() or 'utf-8'
            if seen is not None:                        # where the answer came from: the path only, never the rest of the address
                seen['path'] = (urllib.parse.urlparse(r.geturl()).path or '/')[:60]
        return raw.decode(charset, 'replace')

    def _login_with(self, op, user, password):
        self._open(op, self.base)                                  # the login page sets the first cookies
        data = urllib.parse.urlencode({'username': user, 'password': password}).encode()
        seen = {}
        page = self._open(op, self.base, data, headers={'Content-Type': 'application/x-www-form-urlencoded',
                                                         'Origin': self.base.rstrip('/'), 'Referer': self.base}, seen=seen)
        if logged_in_page(page):
            self.found_ms = stable_name(page)
            return 'ok'
        mins = lockout_minutes(page)
        if mins:                                                       # the site has locked logins: send no more until the time is up
            self.lock_until = time.time() + mins * 60 + 30
            return 'locked'
        if walled(page):
            return 'refused'                                           # the login form came back: not accepted
        front = self._open(op, self.base)                              # other answer: check the front page
        if logged_in_page(front):
            self.found_ms = stable_name(front)
            return 'ok'
        # Neither: keep a few plain words of what the site sent, so the person can be told (never the password).
        note = answer_note(page, password)
        note['path'] = seen.get('path', '')
        note['front'] = 'the login form again' if walled(front) else 'a page Derby Deck does not know (%s)' % (answer_note(front, password)['title'] or 'no title')
        self.login_note = note
        return 'unknown'

    def locked_note(self):
        """The words to show while the site's login lock is on, or '' when it is not. Nothing is sent to the site."""
        left = self.lock_until - time.time()
        if left <= 0:
            return ''
        mins = int(left // 60) + 1
        return ('eHorseRacing has locked logins for now: it says there were too many login attempts. You can log in again in about '
                '%d minute%s. Derby Deck is not sending any login until then, because another try could make the wait longer.'
                % (mins, '' if mins == 1 else 's'))

    def login(self, user, password, remember=False):
        """-> (ok, message)."""
        user, password = (user or '').strip(), password or ''
        if not user or not password:
            return False, 'Enter your eHorseRacing user name and password.'
        with self.lock:
            if self.locked_note():
                return False, self.locked_note()
            op = self._new()
            try:
                ok = self._login_with(op, user, password)
            except Exception as e:
                return False, 'Could not reach eHorseRacing (%s). Run check-connection.bat and send what it says to the developer.' % why(e)
            if ok == 'locked':
                print('Game login locked by the site (build %s): too many login attempts. No login is sent for %d minutes.'
                      % (BUILD, int((self.lock_until - time.time()) // 60) + 1), flush=True)   # for the server's log: no name, no password
                return False, self.locked_note()
            if ok == 'refused':
                # on the VPS two passwords are asked for in a row, and a player typed the first one here until the site locked logins
                hint = '' if self.path else (' Use the password you log in to the game with at rc.derbyfever.com, not the password that opened '
                                             'this page. Too many wrong tries make the site lock logins for 15 minutes.')
                return False, 'eHorseRacing did not accept that user name and password.%s (build %s)' % (hint, BUILD)
            if ok != 'ok':
                n = self.login_note or {}
                sent = 'The site sent a page titled "%s"' % n['title'] if n.get('title') else 'The site sent a page with no title'
                sent += ' (%d characters)' % n.get('size', 0)
                if n.get('path') not in (None, '', '/'):
                    sent += ' at %s' % n['path']
                says = ' It says: %s.' % ' / '.join('"%s"' % m.rstrip('.') for m in n['says']) if n.get('says') else ''
                front = ' After that its front page showed %s.' % n['front'] if n.get('front') else ''
                # the copy on the VPS has no .bat files and nobody there should hand a password to anyone
                todo = ('Run check-login.bat and send what it says to the developer.' if self.path else
                        'Log in at rc.derbyfever.com in your browser to see what the site wants, then try here again. '
                        'If it still fails, send a screenshot of this box to whoever runs this copy.')
                msg = 'eHorseRacing answered, but Derby Deck could not tell if you are logged in (build %s). %s.%s%s %s' % (BUILD, sent, says, front, todo)
                print('Game login not understood (build %s). %s.%s%s' % (BUILD, sent, says, front), flush=True)   # for the server's log: no name, no password
                return False, msg
            self.op, self.user, self.off = op, user, False
            self.master = getattr(self, 'found_ms', '') or ''
            if remember and not self._save(user, password):
                return True, 'Logged in. The login could not be saved securely on this computer, so it was not saved.'
            return True, None

    def request(self, path, data=None, query=None, wait=30):
        """One page of the site as the logged-in player. path is relative to the site, e.g. 'python/_incFiles/...'.
        data (a dict) makes it a form POST. Logs in again once if the session ended."""
        if not self.lock.acquire(timeout=wait):
            raise Busy('Another request to eHorseRacing is still running. Try again in a few seconds.')
        try:
            url = self.base + path.lstrip('/')
            if query:
                url += ('&' if '?' in url else '?') + urllib.parse.urlencode(query)
            body = urllib.parse.urlencode(data).encode() if data is not None else None
            heads = {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest',
                     'Origin': self.base.rstrip('/'), 'Referer': self.base} if body is not None else {'Referer': self.base}
            for attempt in (0, 1):
                if self.op is None:
                    cred = self._load()
                    if not cred:
                        raise LoginNeeded('Log in to eHorseRacing first.')
                    if self.locked_note():                 # the site's login lock is on: do not try the saved login either
                        raise LoginNeeded(self.locked_note())
                    op = self._new()
                    try:
                        ok = self._login_with(op, cred['user'], cred['password'])
                    except Exception as e:
                        raise LoginNeeded('Could not reach eHorseRacing to log in (%s).' % why(e))
                    if ok == 'locked':
                        raise LoginNeeded(self.locked_note())
                    if ok != 'ok':
                        raise LoginNeeded('eHorseRacing did not accept the saved login. Log in again.')
                    self.op, self.user = op, cred['user']
                    self.master = getattr(self, 'found_ms', '') or ''
                page = self._open(self.op, url, body, headers=heads)
                if walled(page):
                    self.op = None
                    if attempt == 0 and self._load():
                        continue
                    raise LoginNeeded('The eHorseRacing session ended. Log in again.')
                return page
        finally:
            self.lock.release()

    def inc(self, rel, data=None, query=None):
        """A call to one of the site's python/_incFiles pages."""
        return self.request(INC + rel, data=data, query=query)

    def ms(self):
        """The masterstable value the site's own pages send (the player's user name)."""
        return getattr(self, 'master', '') or self.user or ''
