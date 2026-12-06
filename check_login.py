"""Shows how rc.derbyfever.com answers a login, so Derby Deck can be matched to it.

Asks for your user name and password (the password is not shown as you type). Sends them only to rc.derbyfever.com,
the same way the site's login form does. Prints what came back: status, where it redirected, the NAMES of cookies set
(never their values), any message on the page, and whether the reply looks logged in. Never prints or saves the password.
"""
import getpass, http.cookiejar, os, re, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from barn.site import TLS, UA, walled, logged_in_page

BASE = 'https://rc.derbyfever.com/'


class Trace(urllib.request.HTTPRedirectHandler):
    hops = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        Trace.hops.append('%s -> %s' % (code, urllib.parse.urlparse(newurl).path or '/'))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def show(title, page, jar):
    low = page.lower()
    print(title)
    print('   bytes:', len(page), '| login form on page:', walled(page), '| looks logged in:', logged_in_page(page))
    print('   cookies now:', ', '.join(sorted({c.name for c in jar})) or 'none')
    t = re.search(r'<title>(.*?)</title>', page, re.S | re.I)
    print('   title:', (t.group(1).strip()[:80] if t else '-'))
    msgs = re.findall(r'(?i)(?:class|id)="[^"]*(?:error|alert|msg|message|warn|notice)[^"]*"[^>]*>(.*?)<', page)
    msgs = [re.sub(r'\s+', ' ', m).strip() for m in msgs if m.strip()]
    for k in ('invalid', 'incorrect', 'wrong', 'not found', 'locked', 'activate', 'disabled', 'captcha', 'too many', 'try again'):
        i = low.find(k)
        if i >= 0:
            msgs.append('...' + re.sub(r'<[^>]+>', ' ', re.sub(r'\s+', ' ', page[max(0, i - 80):i + 80])).strip() + '...')
    for m in msgs[:5]:
        print('   message:', m[:160])
    js = re.findall(r'(?i)(?:location(?:\.href)?\s*=|location\.replace\()\s*[\'"]([^\'"]{0,80})', page)
    if js:
        print('   page redirects itself to:', ', '.join(sorted(set(js)))[:160])


def main():
    user = input('eHorseRacing user name: ').strip()
    pw = getpass.getpass('Password (hidden): ')
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TLS), Trace(), urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [('User-Agent', UA), ('Accept-Language', 'en-US,en;q=0.9'),
                     ('Accept', 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8')]
    print()
    with op.open(BASE, timeout=30) as r:
        page = r.read().decode('utf-8', 'replace')
        print('A. Front page before login: status', r.status)
    show('', page, jar)
    form = re.search(r'(?is)<form[^>]*id="loginform"[^>]*>.*?</form>', page)
    if form:
        names = re.findall(r'(?i)<input[^>]*name="([^"]+)"', form.group(0))
        hidden = re.findall(r'(?i)<input[^>]*type="hidden"[^>]*name="([^"]+)"', form.group(0))
        print('   login form fields:', ', '.join(names), '| hidden fields:', ', '.join(hidden) or 'none')
    print()
    data = urllib.parse.urlencode({'username': user, 'password': pw}).encode()
    del pw
    Trace.hops = []
    req = urllib.request.Request(BASE, data=data, headers={'Content-Type': 'application/x-www-form-urlencoded',
                                                            'Origin': BASE.rstrip('/'), 'Referer': BASE})
    try:
        with op.open(req, timeout=30) as r:
            page = r.read().decode('utf-8', 'replace')
            print('B. Login sent: status', r.status, '| redirects:', ', '.join(Trace.hops) or 'none')
    except urllib.error.HTTPError as e:
        page = e.read().decode('utf-8', 'replace')
        print('B. Login sent: status', e.code, '| redirects:', ', '.join(Trace.hops) or 'none')
    data = None
    show('', page, jar)
    print()
    with op.open(BASE, timeout=30) as r:
        page = r.read().decode('utf-8', 'replace')
        print('C. Front page after login: status', r.status)
    show('', page, jar)
    print()
    print('Send a screenshot of this window to the developer. Your password was not printed or saved.')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print('Stopped:', type(e).__name__, getattr(e, 'reason', '') or e)
