"""Checks whether this PC's Python can reach rc.derbyfever.com, step by step. Sends no login and no password."""
import os, socket, ssl, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from barn.site import TLS

HOST = 'rc.derbyfever.com'
print('Python', sys.version.split()[0], 'on', sys.platform)
print('OpenSSL', ssl.OPENSSL_VERSION)
print()
try:
    addrs = sorted({a[4][0] for a in socket.getaddrinfo(HOST, 443)})
    print('1. Name lookup: OK', ', '.join(addrs))
except Exception as e:
    print('1. Name lookup FAILED:', type(e).__name__, e); sys.exit(1)
try:
    s = socket.create_connection((HOST, 443), timeout=15)
    print('2. Connect to port 443: OK')
except Exception as e:
    print('2. Connect FAILED:', type(e).__name__, e); sys.exit(1)
ctx = ssl.create_default_context()
print('   certificates Python trusts:', len(ctx.get_ca_certs()))
try:
    t = ctx.wrap_socket(s, server_hostname=HOST)
    c = t.getpeercert()
    print('3. Secure connection: OK,', t.version())
    print('   certificate for:', dict(x[0] for x in c.get('subject', ())).get('commonName'),
          '| issued by:', dict(x[0] for x in c.get('issuer', ())).get('organizationName'), '| until', c.get('notAfter'))
    t.close()
except ssl.SSLCertVerificationError as e:
    print('3. Secure connection with Windows certificates only: FAILED:', e.verify_message, '(code %s)' % e.verify_code)
    bundle = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'barn', 'cacert.pem')
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(cafile=bundle)
    try:
        t = ctx.wrap_socket(socket.create_connection((HOST, 443), timeout=15), server_hostname=HOST)
        c = t.getpeercert()
        print('3b. With Derby Deck\'s trusted-root list: OK,', t.version())
        print('   certificate for:', dict(x[0] for x in c.get('subject', ())).get('commonName'),
              '| issued by:', dict(x[0] for x in c.get('issuer', ())).get('organizationName'), '| until', c.get('notAfter'))
        t.close()
    except Exception as e2:
        print('3b. With Derby Deck\'s trusted-root list: FAILED too:', type(e2).__name__, e2); sys.exit(1)
except Exception as e:
    print('3. Secure connection FAILED:', type(e).__name__, e); sys.exit(1)
try:
    req = urllib.request.Request('https://%s/' % HOST, headers={'User-Agent': 'Mozilla/5.0 TheBarn-check'})
    with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
        body = r.read()
    print('4. Front page: OK, status %s, %d bytes' % (r.status, len(body)))
    print('   looks like the login page:', b'loginPage' in body or b'prehashpass' in body)
except Exception as e:
    print('4. Front page FAILED:', type(e).__name__, getattr(e, 'code', ''), getattr(e, 'reason', e)); sys.exit(1)
print()
print('All good: Derby Deck should be able to reach the site.')
