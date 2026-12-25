"""Start Derby Deck on this PC and open it in its own Chrome (or Edge) window.

The app itself listens on 127.0.0.1 only, so nothing else on the network can reach it. It stops a few seconds after its
last window closes (each page says goodbye as it closes), or 3 minutes after the last ping if a window vanished without one. Your eHorseRacing login stays in memory, or, if you tick Remember, in barn_login.dat in
Derby Deck's own data folder (next to this file), encrypted for your Windows user.

The Windows release (Derby Deck.exe) is this same program packed with its own Python. It keeps the data folder in the
Windows user's own app-data folder instead (see data_folder), so a newer release unzipped anywhere finds the same login.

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
FROZEN = bool(getattr(sys, 'frozen', False))    # True inside Derby Deck.exe (the Windows release), False from source


def data_folder():
    """Where Derby Deck keeps what it saves. From source: the data folder next to this file, as always.
    As Derby Deck.exe: Derby Deck\\data in this Windows user's own app-data folder; next to the exe if Windows names none.
    Derby Deck.pyw works out the same folder for its log: change both together."""
    if not FROZEN:
        return os.path.join(HERE, 'data')
    base = os.environ.get('LOCALAPPDATA') or ''
    if base and os.path.isdir(base):
        return os.path.join(base, 'Derby Deck', 'data')
    return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), 'data')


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


# ---- the taskbar button (Windows). The Derby Deck window is a Chrome or Edge app window, so on its own Windows treats
# it as the browser: pin it and you get a browser icon that opens a dead page, because nothing starts Derby Deck. Windows
# lets a window name the app it stands for: its own id, a command that starts it, a name and an icon. With those set,
# the window's taskbar button wears the horseshoe, and Pin to taskbar makes a pin that starts Derby Deck.
WIN_APP_ID = 'DerbyDeck.Desktop'
WIN_TITLE = 'Derby Deck'            # the page title, which is the app window's title
WIN_CLASS = 'Chrome_WidgetWin_1'    # Chrome and Edge windows


def relaunch_command():
    """What the pin runs: pythonw with Derby Deck.pyw (no command box), or Derby Deck.exe itself in the Windows release.
    '' when there is no pythonw to run it with."""
    if FROZEN:
        return '"%s"' % os.path.abspath(sys.executable)
    for exe in (os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'), shutil.which('pythonw'), shutil.which('pyw')):
        if exe and os.path.isfile(exe):
            return '"%s" "%s"' % (exe, os.path.join(HERE, 'Derby Deck.pyw'))
    return ''


def _deck_windows():
    """The handles of the visible browser app windows titled Derby Deck. Windows only."""
    import ctypes
    from ctypes import wintypes
    user32, found = ctypes.windll.user32, []

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buf, 256)
            if buf.value == WIN_CLASS:
                user32.GetWindowTextW(hwnd, buf, 256)
                if buf.value == WIN_TITLE:
                    found.append(hwnd)
        return True
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each)
    user32.EnumWindows(proc, 0)
    return found


def _prop_types():
    import ctypes

    class GUID(ctypes.Structure):
        _fields_ = [('d1', ctypes.c_uint32), ('d2', ctypes.c_uint16), ('d3', ctypes.c_uint16), ('d4', ctypes.c_ubyte * 8)]

    class PKEY(ctypes.Structure):
        _fields_ = [('fmtid', GUID), ('pid', ctypes.c_uint32)]

    class PROPVARIANT(ctypes.Structure):       # only the string kind (VT_LPWSTR) is used here
        _fields_ = [('vt', ctypes.c_uint16), ('r1', ctypes.c_uint16), ('r2', ctypes.c_uint16), ('r3', ctypes.c_uint16),
                    ('p', ctypes.c_void_p), ('pad', ctypes.c_void_p)]
    return GUID, PKEY, PROPVARIANT


def _guid(GUID, text):
    import uuid
    return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


def label_window(hwnd, command, icon):
    """Tell Windows this window is Derby Deck: its id, the command that starts it, its name and its icon. True if set."""
    import ctypes
    from ctypes import wintypes
    GUID, PKEY, PROPVARIANT = _prop_types()
    fmt = '9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3'                      # System.AppUserModel.*
    store = ctypes.c_void_p()
    get = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    get.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    get.restype = ctypes.c_long
    iid = _guid(GUID, '886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99')         # IPropertyStore
    if get(hwnd, ctypes.byref(iid), ctypes.byref(store)) != 0 or not store.value:
        return False
    vt = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PKEY), ctypes.POINTER(PROPVARIANT))(vt[6])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
    ok = True
    try:
        # the id first, then the three that say how a pin starts it (the command and the name only count together)
        for pid, text in ((5, WIN_APP_ID), (3, icon + ',0'), (2, command), (4, WIN_TITLE)):
            buf = ctypes.create_unicode_buffer(text)
            key = PKEY(_guid(GUID, fmt), pid)
            val = PROPVARIANT(31, 0, 0, 0, ctypes.addressof(buf), None)     # 31 = VT_LPWSTR
            ok = set_value(store, ctypes.byref(key), ctypes.byref(val)) == 0 and ok
    finally:
        release(store)
    return ok


def _com(on):
    import ctypes
    if on:
        ctypes.windll.ole32.CoInitializeEx(None, 2)
    else:
        ctypes.windll.ole32.CoUninitialize()


LABEL_AT = (0, 3, 8, 20)            # seconds after a window is first seen: the browser writes its own labels as it comes up


def label_new_windows(before, wait=28.0):
    """Label each Derby Deck window that was not there before the browser was started, then again a few times in its
    first seconds so the browser's own labels do not win. Returns how many windows were labelled."""
    command, icon = relaunch_command(), os.path.join(HERE, 'barn', 'static', 'barn.ico')
    if not command or not os.path.isfile(icon):
        return 0
    _com(True)
    seen, done, end = {}, {}, time.time() + wait
    try:
        while time.time() < end:
            now = time.time()
            for hwnd in _deck_windows():
                if hwnd in before:
                    continue
                first = seen.setdefault(hwnd, now)
                n = done.get(hwnd, 0)
                if n < len(LABEL_AT) and now - first >= LABEL_AT[n] and label_window(hwnd, command, icon):
                    done[hwnd] = n + 1
            time.sleep(1.0)
    finally:
        _com(False)
    return len(done)


def open_window(url):
    """Open the app window. Returns the thread that labels it for the taskbar (Windows), or None."""
    b = find_browser()
    if not b:
        import webbrowser
        webbrowser.open(url)
        return None
    before = set()
    if os.name == 'nt':
        try:
            before = set(_deck_windows())
        except Exception:
            before = None                                   # could not look: leave the windows alone
    subprocess.Popen([b, '--app=' + url, '--window-size=1600,1000'])
    if os.name != 'nt' or before is None:
        return None

    def run():
        try:
            label_new_windows(before)
        except Exception:
            pass                                            # the window still works; only its taskbar button is plain
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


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
    if FROZEN:                                           # Derby Deck.exe has no set-phone-password.bat beside it
        off['note'] = 'Phone on your home network is off. Derby Deck.exe has no way to set the phone password yet: the README says how the Python copy does it.'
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
    folder = data_folder()
    os.makedirs(folder, exist_ok=True)
    stop = os.path.join(folder, STOP_FILE)
    if already_running():                                    # started twice: show the one that is running, start nothing new
        print('Derby Deck is already running. Opening its window.', flush=True)
        t = open_window('http://127.0.0.1:%d/' % PORT)
        if t:
            t.join(30)                                       # stay just long enough to label the new window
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
    if os.environ.get('DERBY_DECK_NO_WINDOW') == '1':    # the release check starts it this way: no browser window
        print('No window opened (DERBY_DECK_NO_WINDOW is set).', flush=True)
    else:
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
