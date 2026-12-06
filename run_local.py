"""Start Derby Deck on this PC and open it in its own Chrome (or Edge) window.

The app itself listens on 127.0.0.1 only, so nothing else on the network can reach it. It stops a few seconds after its
last window closes (each page says goodbye as it closes), or 3 minutes after the last ping if a window vanished without one. Your eHorseRacing login stays in memory, or, if you tick Remember, in barn_login.dat in
Derby Deck's own data folder (next to this file), encrypted for your Windows user.

Phone on your home network (off until you turn it on): run set-phone-password.bat once and choose a password. From then
on, starting Derby Deck also opens a password door on this PC's home-network address, port 8040, the same front door the
hosted copies use. A phone on the same Wi-Fi opens http://<this PC's address>:8040 and types that password. The door is
the only thing that faces the network; the app behind it stays on 127.0.0.1. The game password is never taken through
the door: log in to the game on the PC. With the door on, an open phone page keeps Derby Deck up too.
If Tailscale is running on this PC, the same door also opens on its Tailscale address, so a phone signed in to
your tailnet reaches it from anywhere: http://<this PC's Tailscale name or 100.x address>:8040.
"""
import ipaddress, json, os, re, shutil, socket, subprocess, sys, threading, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from barn import server as BS
from barn import site as SITE

PORT = 8793                 # fixed, so the window remembers its size and what you flipped; a free port is used if it is taken
IDLE_EXIT = 180             # seconds after the last ping from the page
CLOSE_WAIT = 6              # seconds after a page says goodbye before checking whether any other page is still open
PAGE_LIVE = 75              # a page that pinged this recently is open (a minimized window pings only once a minute)
PHONE_PORT = 8040           # the phone door on the home network
PHONE_IDLE = 2 * 3600       # with the phone door on: seconds after the last ping from any page, PC or phone
PHONE_FILE = 'phone_door.dat'   # the phone password, encrypted for this Windows user; empty means the door is off
STOP_FILE = 'stop.flag'     # stop-derby-deck.bat makes it; Derby Deck sees it within 5 seconds and stops


def find_browser():
    names = [r'Google\Chrome\Application\chrome.exe', r'Microsoft\Edge\Application\msedge.exe']
    roots = [os.environ.get(k) for k in ('ProgramFiles', 'ProgramFiles(x86)', 'LocalAppData')]
    for n in names:
        for r in roots:
            if r and os.path.isfile(os.path.join(r, n)):
                return os.path.join(r, n)
    for n in ('chrome', 'google-chrome', 'msedge', 'chromium'):
        p = shutil.which(n)
        if p:
            return p
    return None


def open_window(url):
    b = find_browser()
    if b:
        subprocess.Popen([b, '--app=' + url, '--window-size=1600,1000'])
    else:
        import webbrowser
        webbrowser.open(url)


def already_running(port=PORT):
    """True when a Derby Deck is already answering on this PC's own port (a second double-click)."""
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/api/ping' % port, timeout=1.5) as r:
            return r.status == 200 and json.loads(r.read().decode('utf-8', 'replace')) == {'ok': True}
    except Exception:
        return False


def lan_ip():
    """This PC's address on the home network, or '' when it has none that is private (10.x, 172.16-31.x, 192.168.x).
    Nothing is sent: a UDP socket is only pointed at an address to learn which of the PC's own addresses it would use."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        ip = s.getsockname()[0]
    except OSError:
        return ''
    finally:
        s.close()
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ''
    return ip if a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local else ''


def tailscale_exe():
    p = shutil.which('tailscale')
    if p:
        return p
    for r in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)')):
        if r and os.path.isfile(os.path.join(r, 'Tailscale', 'tailscale.exe')):
            return os.path.join(r, 'Tailscale', 'tailscale.exe')
    return None


def tailscale_self(run=None):
    """(this PC's Tailscale 100.x address, its MagicDNS name), or ('', '') when Tailscale is not running here."""
    exe = tailscale_exe() if run is None else 'tailscale'
    if not exe:
        return '', ''
    try:
        out = (run or (lambda args: subprocess.run(args, capture_output=True, timeout=8, check=True).stdout))([exe, 'status', '--json'])
        me = json.loads(out).get('Self') or {}
    except Exception:
        return '', ''
    ip = next((a for a in me.get('TailscaleIPs') or [] if isinstance(a, str) and _is_tailnet(a)), '')
    name = str(me.get('DNSName') or '').strip().rstrip('.').lower()
    return ip, (name if re.fullmatch(r'[a-z0-9-]+(\.[a-z0-9-]+)+', name) else '')


def _is_tailnet(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a in ipaddress.ip_network('100.64.0.0/10')


def phone_password(folder):
    """The phone password set with set-phone-password.bat, or None when the door is off. Never printed or returned to a page."""
    try:
        with open(os.path.join(folder, PHONE_FILE), 'rb') as f:
            raw = f.read()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return SITE.unprotect(raw).decode('utf-8')
    except Exception:
        return None


def start_phone_door(app, folder, ip=None, port=PHONE_PORT, names_extra=(), where='home network'):
    """Opens the password door on the home network (or, with ip and names_extra, on the Tailscale address) if a phone password
    is set. Returns (gate server or None, what to tell the PC's Menu)."""
    off = {'url': '', 'note': 'Phone on your home network is off. To turn it on, run set-phone-password.bat in the Derby Deck folder, then start Derby Deck again.'}
    pw = phone_password(folder)
    if not pw:
        return None, off
    ip = ip if ip is not None else lan_ip()
    if not ip:
        return None, {'url': '', 'note': 'Phone on your %s is off: this PC has no address there right now.' % where}
    from barn import gate as G
    names = {'%s:%d' % (ip, port)} | {'%s:%d' % (n, port) for n in names_extra if n}
    if where == 'home network':
        try:
            names.add('%s:%d' % (socket.gethostname().lower(), port))      # http://<pc name>:8040 works on most home networks too
        except OSError:
            pass
    try:
        cfg = G.Config(env={'BARN_PASSWORD': pw, 'BARN_HOSTS': ','.join(sorted(names)), 'PORT': str(port), 'BARN_BIND': ip,
                            'BARN_HTTPS': '0', 'BARN_PROXIED': '0', 'BARN_NO_GAME_LOGIN': '1',
                            'BARN_OWN_PASSWORD': '0'})        # the owner typed it in set-phone-password.bat
    except SystemExit:
        return None, {'url': '', 'note': 'Phone on your home network is off: the phone password is too short. Run set-phone-password.bat again.'}
    try:
        gate, gsrv = G.serve(cfg, app.port, folder)
    except OSError:
        return None, {'url': '', 'note': 'Phone on your home network is off: port %d on this PC is in use by something else.' % port}
    threading.Thread(target=gsrv.serve_forever, daemon=True).start()
    return gsrv, {'url': 'http://%s:%d' % ((sorted(n for n in names_extra if n) or [ip])[0], port), 'note': ''}


def all_closed(app, now=None):
    """True once a page has said goodbye and no page has pinged since, so the last Derby Deck window is closed.
    A reload says goodbye too, but its new page pings within a second or two, before CLOSE_WAIT is up."""
    now = time.time() if now is None else now
    bye = getattr(app, 'bye_at', 0)
    if not bye or now - bye < CLOSE_WAIT:
        return False
    return not any(now - t < PAGE_LIVE for t in list(getattr(app, 'pages', {}).values()))


def desktop_extras(app, folder):
    """Optional add-ons for one desktop, kept in local_extras.py beside this file when that desktop has them.
    Returns (server or None, note). Without the file there is nothing to start."""
    try:
        import local_extras
    except ImportError:
        return None, ''
    return local_extras.start(app, folder)


def main():
    folder = os.path.join(HERE, 'data')
    os.makedirs(folder, exist_ok=True)
    stop = os.path.join(folder, STOP_FILE)
    if already_running():                                    # started twice: show the one that is running, start nothing new
        print('Derby Deck is already running. Opening its window.', flush=True)
        open_window('http://127.0.0.1:%d/' % PORT)
        return
    try:
        app, srv = BS.start(folder, port=PORT)
    except OSError:
        app, srv = BS.start(folder, port=0)
    url = 'http://127.0.0.1:%d/' % app.port
    try:
        os.remove(stop)                                  # a stop asked for before this start does not count
    except OSError:
        pass
    app.last_ping = time.time()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print('Derby Deck is running at %s' % url, flush=True)
    door, app.phone = start_phone_door(app, folder)
    print(('Phone on your home network: %s' % app.phone['url']) if door else app.phone['note'], flush=True)
    ts_ip, ts_name = tailscale_self()
    tdoor = None
    if door and ts_ip:                                  # the same door on Tailscale: the phone from anywhere on your tailnet
        tdoor, tnote = start_phone_door(app, folder, ip=ts_ip, names_extra=(ts_name,), where='tailnet')
        app.phone['tailscale'] = tnote.get('url', '')
        print(('Phone through Tailscale: %s' % tnote['url']) if tdoor else tnote['note'], flush=True)
    xdoor, xnote = desktop_extras(app, folder)
    if xnote:
        if isinstance(app.phone, dict):
            app.phone['more'] = xnote                    # the Menu shows it beside the phone lines
        print(xnote, flush=True)
    idle = PHONE_IDLE if door else IDLE_EXIT
    open_window(url)
    print('Derby Deck stops a few seconds after its last window closes.', flush=True)
    why = 'idle'
    try:
        while time.time() - app.last_ping < idle:
            if os.path.exists(stop):
                why = 'stop'
                break
            if all_closed(app):
                why = 'closed'
                break
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    print({'stop': 'Stopping (stop-derby-deck.bat).', 'closed': 'The Derby Deck window was closed. Stopping.'}.get(
        why, 'No Derby Deck page has been open for a while. Stopping.'), flush=True)
    try:
        os.remove(stop)
    except OSError:
        pass
    for d in (xdoor, tdoor, door):
        if d:
            d.shutdown()
    srv.shutdown()


if __name__ == '__main__':
    main()
