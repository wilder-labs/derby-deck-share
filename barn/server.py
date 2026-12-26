"""Derby Deck: the app itself. Serves the page and a small JSON API, and talks to the game site through site.Site.

Listens on 127.0.0.1 only. Checks on every request:
- Host must be this app's own address (stops DNS rebinding).
- Every /api call carries the per-launch key the page was given (X-Barn-Key header).
- A POST must come from this app's own page (Origin check).
Entering, scratching, farm moves, auction entries and retiring happen only from a request that says confirm: true,
which the page sends only from its confirm box, and the same action is never sent twice within a minute. Auction and
retire also need the horse's name typed, checked here against a fresh read of the horse list. Gelding needs a
colt or horse not entered to race and the confirm box ticked, and for one that has never raced a second box; the Deck
fills in the site's confirm code itself.
Flagging is one press with no box (a flag books nothing and comes off the same way), never sent for a horse on the farm.
One training date for every flagged horse is one request, sent only when the flagged horses on the site, read again just
before, are the ones the confirm box named.
Nothing here logs a password, a cookie or a request body.
"""
import datetime
import hashlib, json, os, re, secrets, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from . import readers as R
from .site import Site, LoginNeeded, Busy

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, 'static')
_STAMP = {}


def static_stamp(name):
    """A short stamp of a file in static/, made from its contents. The page puts it in the script's address, so a
    browser that kept yesterday's copy asks for the new one the moment the file changes."""
    path = os.path.join(STATIC, name)
    try:
        st = os.stat(path)
        k = (st.st_mtime_ns, st.st_size)
        if _STAMP.get(name, (None, ''))[0] != k:
            with open(path, 'rb') as f:
                _STAMP[name] = (k, hashlib.sha256(f.read()).hexdigest()[:12])
        return _STAMP[name][1]
    except OSError:
        return '0'
MAX_BODY = 64 * 1024
CACHE_SECS = {'horses': 120, 'horse': 300, 'entries': 120, 'race': 120, 'results': 120, 'pps': 600, 'last': 12 * 3600,
              'sires': 300, 'sire': 600, 'shares': 120, 'brecent': 60, 'mares': 900, 'auctions': 30, 'eoy': 6 * 3600, 'hsearch': 300, 'psearch': 300, 'pstable': 300, 'yaps': 110, 'rezlog': 110, 'watchsell': 600, 'acct': 120, 'acchist': 120,
              }
# The site's EOY Rating list takes sex|distance|surface|age in any mix (its own drop-down only offers some of them)
EOY_DIVS = frozenset('|'.join((sx, d, sf, a)) for sx in ('all', 'MG', 'F') for d in ('all', 'sprint', 'route', 'long') for sf in ('all', 'DP', 'T') for a in ('all', '2yo', '3yo', '4up'))
ROLES = ('A', 'S', '2', '3', 'D', 'G', 'N')
SIRE_SORTS = ('name', 'loc', 'sire_c', 'sire_p', 'dds_c', 'dds_p', 'seasons', '')
AUC_VIEWS = {'': '', 'L': 'L', 'B': 'B'}
AUC_PAGES = 30                     # the most pages of lots read (24 a page)
BID_MAX = 10000000
FLAGS_GO = 200                     # the most horses one "Unflag all" takes the flag off
FLAGS_MAX = 2000                   # the most flagged horses a confirm box may name
LAST_SECS = 12 * 3600                      # a horse's last-race line is read again after 12 hours
CHART_DAYS = 60                            # finished charts are kept on disk this long; they never change
STABLE_PAGES = 40                          # most pages of My Horses read for one stable (100 horses to a page)
CARD_PPS = 8                               # past races kept in a Derby Deck card row
CARD_SPLITS = ('Dirt', 'Turf', 'Poly', 'Sprint', 'Routes')
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
       "img-src 'self' data: https://rc.derbyfever.com; media-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")
ID = re.compile(r'^\d{9,12}$')
RACE = re.compile(r'^\d{4,9}$')
ID9 = re.compile(r'^\d{4,12}$')                # sire ids and share ids are shorter than horse ids
HEX = re.compile(r'^[0-9a-f]{16,64}$')
SEARCH_MODES = {'search': 'search', 'local': 'local', 'hot': 'hot'}
CONDS = ('A', 'Y', 'N', 'NP', 'EZ')
TYPES = ('A', 'C', 'O', 'S', 'G1', 'G2', 'G3', 'ST')
CARD_MAX, USD_MAX = 10000, 10000000


def same_name(typed, name):
    return ' '.join(str(typed or '').upper().split()) == ' '.join(str(name or '').upper().split()) != ''


def retire_points(m):
    """What the site charges to retire, the same rule as its own Management panel: a colt or gelding 4 or younger, or a
    filly 3 or younger, with fewer than 5 starts pays 30 points less 5 a start."""
    starts, age, sex = m.get('starts', 0), m.get('age', 0), m.get('sex', '')
    young = (sex in ('M', 'G') and age <= 4) or (sex == 'F' and age <= 3)
    return max(0, 30 - 5 * max(0, starts)) if starts < 5 and young else 0


def card_min(cpu):
    return max(1, int(cpu or 0) // 100)


def game_today():
    """The game's date: the site's own page reads it in New York time. Falls back to the computer's date."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo('America/New_York')).date().isoformat()
    except Exception:                       # no time zone data (Windows without tzdata): US Eastern by the US rule
        now = datetime.datetime.now(datetime.timezone.utc)
        y = now.year
        def sunday(month, nth):
            d = datetime.date(y, month, 1)
            return d + datetime.timedelta(days=(6 - d.weekday()) % 7 + 7 * (nth - 1))
        start = datetime.datetime.combine(sunday(3, 2), datetime.time(7), datetime.timezone.utc)
        end = datetime.datetime.combine(sunday(11, 1), datetime.time(6), datetime.timezone.utc)
        return (now - datetime.timedelta(hours=4 if start <= now < end else 5)).date().isoformat()


GELD_CHARS = 'acefhjkmnrstwxyz'      # the letters the site's own confirm codes use (shl_genConfCode, incJS_08)


def geld_code(unraced):
    """The confirm code the site's Geld box asks the player to type, made the way its own page makes it (incJS_09, GELDCONF):
    'geld', six random letters, ' unraced horse' when the horse has never raced, then the first 4 of the md5 of those words.
    The site's server checks the same rule. Derby Deck asks for its own confirm instead (a ticked box, and a second one for
    an unraced horse) and fills this code in for it."""
    words = 'geld ' + ''.join(secrets.choice(GELD_CHARS) for _ in range(6)) + (' unraced horse' if unraced else '')
    return words + ' ' + hashlib.md5(words.encode('utf-8')).hexdigest()[:4]


def site_json(page, fallback):
    try:
        j = json.loads(page)
    except ValueError:
        return {'ok': False, 'message': fallback}
    if not isinstance(j, dict):
        return {'ok': False, 'message': fallback}
    msg = str(j.get('message') or '')[:300]
    d = j.get('data') if isinstance(j.get('data'), dict) else {}
    if d.get('min_floor'):
        msg += ' Lowest allowed for this horse: %s.' % d.get('min_floor')
    if d.get('reason') == 'weekcap' and d.get('weekcap'):
        msg += ' (%s of %s this week.)' % (d.get('weekcount'), d.get('weekcap'))
    return {'ok': j.get('status') == 'success', 'message': msg.strip()}


def et_now():
    """The site's clock (US Eastern). Standard library only, so the daylight-saving rule is worked out here."""
    import datetime as dt
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    y = utc.year
    def nth_sunday(month, n):
        d = dt.datetime(y, month, 1)
        d += dt.timedelta(days=(6 - d.weekday()) % 7)
        return d + dt.timedelta(weeks=n - 1)
    start = nth_sunday(3, 2) + dt.timedelta(hours=7)      # 2 am EST = 07:00 UTC
    end = nth_sunday(11, 1) + dt.timedelta(hours=6)       # 2 am EDT = 06:00 UTC
    return utc + dt.timedelta(hours=-4 if start <= utc < end else -5)


def breed_refusal(msg, age=''):
    """The site's words when it refuses a breeding, marked as the site's. Dec 5: a foal name already in use came back
    as a message about the foal's age (the age was one the share allows; the same breeding with a new name went
    through). The age is checked here before sending, so an age refusal for an allowed age points at the name."""
    msg = str(msg or '').strip() or 'The breeding could not be completed.'
    if age and re.search(r'\bages?\b', msg, re.I) and not re.search(r'\bnames?\b', msg, re.I):
        msg += (' (The %s-year-old age you picked is one this sire share allows, so the name is the likely problem: '
                'it may already be in use. Try another name.)' % age)
    return 'eHorseRacing said: ' + msg


class App:
    def __init__(self, folder, site=None, hosted=False):
        self.folder = folder
        self.site = site or Site(folder)
        self.hosted = hosted
        # The Residency log: on in every copy; BARN_REZLOG=0 in a copy's settings turns it off there.
        self.rezlog_on = os.environ.get('BARN_REZLOG', '').strip() != '0'
        self.phone = None                 # on this PC: where the phone door on the home network is, or why it is off (set by run_local)
        self.sdc_page = ''                # desktop copy only: the Sim Data Center address for links (a sire's crops); set by run_local, never on a hosted copy
        self.key = secrets.token_urlsafe(24)       # per launch; the page gets it, other web pages can't
        self.cache = {}
        self.clock = threading.Lock()
        self.coatlock = threading.Lock()           # the coat book (coats.json): its own lock, never held during a site read
        self.piclock = threading.Lock()            # picture locks (pics.json): which picture each horse wears, for good
        self.recent = {}                           # (kind, horse, race) -> time, so a double click sends once
        self.port = 0
        self.last_ping = time.time()          # the PC starter closes the app a while after the page stops pinging
        self.pages, self.pages_gone, self.bye_at = {}, set(), 0.0   # open pages by their id; pages that said goodbye; when the last goodbye came

    # ---- small cache, so flipping between screens doesn't hit the site every time
    def cached(self, key, kind, fresh, fn):
        now = time.time()
        with self.clock:
            hit = self.cache.get(key)
            if hit and not fresh and now - hit[0] < CACHE_SECS[kind]:
                return hit[1]
        val = fn()
        with self.clock:
            self.cache[key] = (time.time(), val)
            if len(self.cache) > 300:
                for k in sorted(self.cache, key=lambda k: self.cache[k][0])[:100]:
                    self.cache.pop(k, None)
        return val

    def status(self):
        """The game login's state and, on this PC, where the phone door is (or why it is off)."""
        st = self.site.status()
        return dict(st, phone=self.phone) if self.phone else st

    def forget(self, *prefixes):
        with self.clock:
            for k in list(self.cache):
                if any(str(k).startswith(p) for p in prefixes):
                    self.cache.pop(k, None)

    def once(self, kind, hid, rid):
        """False if the same action went out in the last minute."""
        now = time.time()
        with self.clock:
            self.recent = {k: t for k, t in self.recent.items() if now - t < 60}
            k = (kind, hid, rid)
            if k in self.recent:
                return False
            self.recent[k] = now
            return True

    def once_done(self, kind, hid, rid=''):
        """Nothing was sent, or the answer is in and the held list says the same: the next press may go."""
        with self.clock:
            self.recent.pop((kind, hid, rid), None)

    # ---- the game site
    def horses(self, fresh=False):
        """The whole stable. The site sends My Horses 100 to a page and says how many there are in all (seen Nov 25, 2026:
        a 600-horse stable came back as its first 100, all two-year-olds). The first page is asked for as before; the
        others are asked for by number until the count is reached. The page's own stable_page field counts from 0, so
        the second page should be 1; if the answer to 1 brings nothing new (the site counting from 1 instead), 2 is
        tried once. After that a page that brings nothing new ends the reading. Each page is one paced read."""
        def get():
            ask = lambda pg: R.horse_list(self.site.inc('stable/incFunctions_stable_list.py',
                                                        {'hidefilter': 'filterme', 'lookstable': '', 'sort': '', 'page': pg, 'tags': ''}))
            d = ask('')
            total, seen, new = d.get('total'), {h['id'] for h in d['horses']}, len(d['horses'])
            first, n, reads = len(d['horses']), 1, 1
            while reads < STABLE_PAGES and ((len(d['horses']) < total) if total else new >= 100):
                more = [h for h in ask(str(n))['horses'] if h['id'] not in seen]
                n += 1
                reads += 1
                if not more:                           # nothing new: allowed once, straight after the first page; otherwise stop, never loop
                    if len(d['horses']) > first or n > 2:
                        break
                    continue
                new = len(more)
                d['horses'].extend(more)
                seen.update(h['id'] for h in more)
            d['pages'] = reads
            self.wallet_note(d.get('summary'))
            return d
        return dict(self.cached('horses', 'horses', fresh, get), wallet_log=self.wallet_log())

    def horse(self, hid, fresh=False):
        def get():
            page = self.site.inc('horsepage/incFunctions_horsepage_will.py', {'a': '', 'longid': hid},
                                 query={'longid': hid, 'masterstable': self.site.ms()})
            h = R.horse_page(page, hid)
            if h is None:
                raise ValueError('The site did not send a horse page for that horse.')
            self.note_coat(hid, h.get('color'))     # every horse page read fills the coat book for free
            return h
        return self.cached('horse:' + hid, 'horse', fresh, get)

    def entries(self, fresh=False, which='N'):
        """My Entries: N = pending, P = accepted (drawn)."""
        which = 'P' if which == 'P' else 'N'
        return self.cached('entries:' + which, 'entries', fresh, lambda: R.entries(
            self.site.inc('stable/incFunctions_stable_entries.py', {'option': which, 'page': '0'})))

    def pps(self, hid, rid):
        """Any horse's past races, as the site shows under a horse on a race chart."""
        return self.cached('pps:%s:%s' % (hid, rid), 'pps', False, lambda: R.pps(self.site.inc(
            'horsepage/horse_pps_get.py', {'longid': hid, 'raceid': rid}, query={'longid': hid, 'masterstable': self.site.ms()})))

    def results(self, fresh=False):
        """My recent results (the Results tab of My Entries), with the finish filled in from charts already read."""
        rows = self.cached('results', 'results', fresh, lambda: R.results_list(
            self.site.inc('stable/incFunctions_stable_entries.py', {'option': 'Y', 'page': '0'})))
        out = []
        for r in rows:
            # a horse scratched from a race is on the site's Results tab too (its name cell marked re_scratched, Scr
            # for the morning line). He did not run, so it is not a result: no face-down card, nothing to flip
            if r.get('scratched'):
                continue
            r = dict(r)
            c = self.chart_saved(r['raceid'])
            me = next((f for f in c['field'] if f['id'] == r['id']), None) if c else None
            r['chart'] = bool(c)
            if me:
                r.update(finish=me['finish'], sp=me['sp'], lb=me['lb'], odds=me['odds'], jockey=me['jockey'])
            out.append(r)
        return {'results': out}

    @staticmethod
    def _last_row(hid, pp):
        """The few numbers a list needs from a horse's past races (newest first)."""
        if not pp:
            return {'id': hid, 'starts': 0}
        p = pp[0]
        num = lambda x: float(x) if re.match(r'^\d+(\.\d+)?$', x or '') else None
        return {'id': hid, 'starts': len(pp), 'speed': p.get('speed', ''), 'date': p.get('Date', ''),
                'track': p.get('Trk', ''), 'dist': p.get('Dst', ''), 'surf': p.get('Surf', ''),
                'fin': (p.get('fin_split') or ['', ''])[0], 'beaten': (p.get('fin_split') or ['', ''])[1],
                'field': p.get('In', ''), 'race': p.get('Race', ''),
                'prev': num(pp[1].get('speed', '')) if len(pp) > 1 else None,
                'best': max((num(x.get('speed', '')) for x in pp[:5] if num(x.get('speed', '')) is not None), default=None)}

    def _lastfile(self):
        return os.path.join(self.folder, 'lastrun.json')

    def my_last(self, hid, last_date):
        """Last race for one of my horses, kept on disk. Read again only when the horse list shows a newer race."""
        with self.clock:
            if not hasattr(self, 'mylast'):
                try:
                    with open(self._lastfile(), encoding='utf-8') as f:
                        self.mylast = json.load(f)
                except (OSError, ValueError):
                    self.mylast = {}
            hit = self.mylast.get(hid)
        if hit and last_date and hit.get('date') == last_date:
            return hit
        row = self._last_row(hid, (self.horse(hid).get('pps') or []))
        with self.clock:
            self.mylast[hid] = row
            if len(self.mylast) > 600:
                for k in list(self.mylast)[:100]:
                    self.mylast.pop(k, None)
            try:
                tmp = self._lastfile() + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(self.mylast, f)
                os.replace(tmp, self._lastfile())
            except OSError:
                pass
        return row

    def _cardfile(self):
        return os.path.join(self.folder, 'cards.json')

    @staticmethod
    def _card_row(hid, h):
        """What a Derby Deck horse card needs from a horse page: coat, record by surface and trip, and the last few
        races (newest first). Nothing here is new to the page; it is the horse page cut down to a few short fields."""
        pp = h.get('pps') or []
        rec = {r.get('label'): [r.get('r', 0), r.get('w', 0), r.get('p', 0), r.get('s', 0)]
               for r in (h.get('record') or []) if r.get('label') in CARD_SPLITS}
        rows = [{'date': p.get('Date', ''), 'track': p.get('Trk', ''), 'surf': p.get('Surf', ''), 'dist': p.get('Dst', ''),
                 'race': p.get('Race', ''), 'tag': (p.get('detail') or {}).get('Claim Price', ''),
                 'fin': (p.get('fin_split') or ['', ''])[0], 'field': p.get('In', ''), 'speed': p.get('speed', '')}
                for p in pp[:CARD_PPS]]
        return {'id': hid, 'date': pp[0].get('Date', '') if pp else '', 'color': h.get('color', ''), 'rec': rec, 'pps': rows,
                'blood': {'sire_line': h.get('sire_line', ''), 'dam': h.get('dam', ''), 'wins_within': (h.get('stats') or {}).get('Wins Within', '')}}

    # ---- the owner's own notes on each horse (Derby Deck): kept only on this PC, never sent to the site
    def _notefile(self):
        return os.path.join(self.folder, 'notes.json')

    def notes(self):
        with self.clock:
            if not hasattr(self, 'mynotes'):
                try:
                    with open(self._notefile(), encoding='utf-8') as f:
                        self.mynotes = json.load(f)
                    if not isinstance(self.mynotes, dict):
                        self.mynotes = {}
                except (OSError, ValueError):
                    self.mynotes = {}
            return dict(self.mynotes)

    def save_note(self, hid, text):
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', str(text or ''))[:4000].strip()
        self.notes()
        with self.clock:
            if text:
                self.mynotes[hid] = {'text': text, 'at': time.strftime('%Y-%m-%d %H:%M')}
            else:
                self.mynotes.pop(hid, None)
            tmp = self._notefile() + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.mynotes, f)
            os.replace(tmp, self._notefile())
            return {'ok': True, 'note': self.mynotes.get(hid)}

    # ---- which results have been flipped (watched) and which were put face down again by hand. Kept in this copy's
    # data folder (seen.json) as race number -> [state, when], state 's' (flipped) or 'c' (covered again), so every
    # window of this copy agrees: the PC window, a phone through the door, a window that opened on another port.
    # Race numbers and times only; nothing is read from or sent to the site. The newest word on a race wins.
    SEEN_MAX = 1500

    def _seenfile(self):
        return os.path.join(self.folder, 'seen.json')

    def seen_merge(self, marks):
        with self.clock:
            if not hasattr(self, 'seenbook'):
                d = {}
                try:
                    with open(self._seenfile(), encoding='utf-8') as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    d = {}
                self.seenbook = {k: v for k, v in (d.items() if isinstance(d, dict) else [])
                                 if RACE.match(str(k)) and isinstance(v, list) and len(v) == 2 and v[0] in ('s', 'c') and isinstance(v[1], (int, float))}
            book, changed = self.seenbook, False
            for rid, v in list((marks or {}).items())[:self.SEEN_MAX]:
                rid = str(rid)
                if not RACE.match(rid) or not isinstance(v, list) or len(v) != 2 or v[0] not in ('s', 'c') or not isinstance(v[1], (int, float)) or isinstance(v[1], bool):
                    continue
                st, ts = v[0], float(v[1])
                old = book.get(rid)
                if old is None or ts > old[1] or (ts == old[1] and st == 's' and old[0] != 's'):
                    book[rid] = [st, ts]; changed = True
            if len(book) > self.SEEN_MAX:
                keep = sorted(book.items(), key=lambda kv: kv[1][1])[-self.SEEN_MAX:]
                self.seenbook = book = dict(keep); changed = True
            if changed:
                tmp = self._seenfile() + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(book, f)
                os.replace(tmp, self._seenfile())
            return {'ok': True, 'marks': dict(book)}

    # ---- balances over time. Each time My Horses is read, its credits, points and g-cards are noted with the site's
    # clock, one line per change, in this copy's data folder (wallet.json). While a result is face down the page shows
    # the balance from before that race went off, so a payout does not give the finish away. Ten days are kept.
    WALLET_MAX, WALLET_DAYS = 400, 10

    def _walletfile(self):
        return os.path.join(self.folder, 'wallet.json')

    def _wallet_load(self):
        if not hasattr(self, 'walletlog'):
            d = []
            try:
                with open(self._walletfile(), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = []
            self.walletlog = [r for r in (d if isinstance(d, list) else [])
                              if isinstance(r, list) and len(r) == 4 and all(isinstance(x, str) for x in r)
                              and re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d', r[0])]
        return self.walletlog

    def wallet_note(self, summary):
        sm = summary if isinstance(summary, dict) else {}
        val = [str(sm.get(k) or '')[:20] for k in ('Credits', 'Points', 'g-Cards')]
        if not any(val):
            return
        now = et_now()
        at = now.strftime('%Y-%m-%d %H:%M')
        cut = (now - __import__('datetime').timedelta(days=self.WALLET_DAYS)).strftime('%Y-%m-%d %H:%M')
        with self.clock:
            log = self._wallet_load()
            if log and log[-1][1:] == val:
                return
            log.append([at] + val)
            older = [r for r in log if r[0] < cut]
            keep = older[-1:] + [r for r in log if r[0] >= cut]       # the last line before the cut stays, so a long hold still has a figure
            keep = keep[-self.WALLET_MAX:]
            self.walletlog = keep
            tmp = self._walletfile() + '.tmp'
            try:
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(keep, f)
                os.replace(tmp, self._walletfile())
            except OSError:
                pass

    def wallet_log(self):
        with self.clock:
            return [list(r) for r in self._wallet_load()]

    # ---- race days. My Entries gives a pending entry only as the site's rounded close/run ("Th/1w"), so its day is
    # not known until the race's own page is read. Every race page read files its run day here (rundays.json in the
    # data folder, race number -> YYYY-MM-DD on the site's clock), and the entries go out with run_day filled from it,
    # so a day found from any window shows in every window. Race numbers and dates only.
    RUNDAY_MAX = 1500
    _MONTHS = {m: i + 1 for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                                'september', 'october', 'november', 'december'))}

    def _rundayfile(self):
        return os.path.join(self.folder, 'rundays.json')

    def _runday_load(self):
        if not hasattr(self, 'runbook'):
            d = {}
            try:
                with open(self._rundayfile(), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = {}
            self.runbook = {str(k): v for k, v in (d.items() if isinstance(d, dict) else [])
                            if RACE.match(str(k)) and isinstance(v, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', v)}
        return self.runbook

    def runday_note(self, rid, run_text):
        """'Thursday November 26th, 2026 12:50 ET' -> files 2026-11-26 for the race. Unreadable text files nothing."""
        m = re.search(r'([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})', str(run_text or ''))
        if not m or m.group(1).lower() not in self._MONTHS or not RACE.match(str(rid)):
            return
        day = '%s-%02d-%02d' % (m.group(3), self._MONTHS[m.group(1).lower()], int(m.group(2)))
        with self.clock:
            book = self._runday_load()
            if book.get(str(rid)) == day:
                return
            book[str(rid)] = day
            if len(book) > self.RUNDAY_MAX:
                self.runbook = book = dict(sorted(book.items(), key=lambda kv: kv[1])[-self.RUNDAY_MAX:])
            tmp = self._rundayfile() + '.tmp'
            try:
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(book, f)
                os.replace(tmp, self._rundayfile())
            except OSError:
                pass

    def with_rundays(self, entries):
        with self.clock:
            book = dict(self._runday_load())
        return [dict(e, run_day=book[str(e.get('raceid'))]) if str(e.get('raceid')) in book else e for e in (entries or [])]

    # ---- Skip for today: horses the player passed over on the mat. Kept in this copy's data folder (skip.json) as one
    # day and the horse numbers skipped on it, so every window of the copy agrees. A newer day starts the list again.
    # Horse numbers only; nothing is read from or sent to the site.
    SKIP_MAX = 600

    def skip_book(self, day, hid=None, on=True):
        day = str(day or '')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            raise ValueError('Bad day.')
        with self.clock:
            if not hasattr(self, 'skipbook'):
                d = {}
                try:
                    with open(os.path.join(self.folder, 'skip.json'), encoding='utf-8') as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    d = {}
                ok = isinstance(d, dict) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(d.get('day', ''))) and isinstance(d.get('ids'), list)
                self.skipbook = {'day': d['day'], 'ids': [x for x in d['ids'] if isinstance(x, str) and ID.match(x)][:self.SKIP_MAX]} if ok else {'day': '', 'ids': []}
            book, changed = self.skipbook, False
            if day > book['day']:                         # a new day: yesterday's skips are over
                book['day'], book['ids'], changed = day, [], bool(book['ids']) or hid is not None
            if hid is not None and day == book['day']:    # a window still on an older day changes nothing
                if on and hid not in book['ids'] and len(book['ids']) < self.SKIP_MAX:
                    book['ids'].append(hid); changed = True
                elif not on and hid in book['ids']:
                    book['ids'].remove(hid); changed = True
            if changed:
                tmp = os.path.join(self.folder, 'skip.json.tmp')
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(book, f)
                os.replace(tmp, os.path.join(self.folder, 'skip.json'))
            return {'ok': True, 'day': book['day'], 'ids': list(book['ids'])}

    # ---- custom stable lists: lists the player names and fills, to sort a stable into homebreds, keepers,
    # to sell and so on. Kept in this copy's data folder (lists.json): list names, colours and horse numbers only.
    # Nothing is read from or sent to the site. Capped so a copy's file stays small whatever a player does: 20 lists,
    # names of 24 characters, at most 2,000 horses changed in one request. A horse that has left the stable for 30 days
    # comes off every list.
    LISTS_MAX = 20
    LIST_NAME_MAX = 24
    LIST_IDS_MAX = 2000
    LIST_PER_HORSE = 3                              # A horse is on 3 lists at most
    LIST_COLORS = ('teal', 'blue', 'purple', 'coral', 'pink', 'amber', 'green', 'gray')
    LIST_GONE_DAYS = 30

    def _listfile(self):
        return os.path.join(self.folder, 'lists.json')

    def _listbook(self):                            # call with self.clock held
        if not hasattr(self, 'listbook'):
            d = {}
            try:
                with open(self._listfile(), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = {}
            d = d if isinstance(d, dict) else {}
            ls, seen = [], set()
            for x in d.get('lists') if isinstance(d.get('lists'), list) else []:
                if not isinstance(x, dict) or not re.fullmatch(r'L\d{1,6}', str(x.get('id', ''))) or x['id'] in seen:
                    continue
                seen.add(x['id'])
                ls.append({'id': x['id'], 'name': self._listname(x.get('name')) or 'List',
                           'color': x.get('color') if x.get('color') in self.LIST_COLORS else 'gray'})
            ls = ls[:self.LISTS_MAX]
            ok = {x['id'] for x in ls}
            mem = {}
            for k, v in (d.get('members') if isinstance(d.get('members'), dict) else {}).items():
                if ID.match(str(k)) and isinstance(v, list):
                    v = [x for x in dict.fromkeys(v) if x in ok][:self.LIST_PER_HORSE]
                    if v:
                        mem[k] = v
            gone = {k: v for k, v in (d.get('gone') if isinstance(d.get('gone'), dict) else {}).items() if k in mem and isinstance(v, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', v)}
            nxt = d.get('next') if isinstance(d.get('next'), int) and d.get('next') > 0 else 1
            nxt = max([nxt] + [int(x['id'][1:]) + 1 for x in ls])
            self.listbook = {'lists': ls, 'members': mem, 'gone': gone, 'next': nxt}
        return self.listbook

    def _listwrite(self):                           # call with self.clock held: written at most once a second
        now = time.time()
        if now - getattr(self, '_listat', 0) >= 1:
            self._listflush()
        elif not getattr(self, '_listtimer', None):
            def later():
                with self.clock:
                    self._listtimer = None
                    self._listflush()
            self._listtimer = threading.Timer(1.05 - (now - self._listat), later)
            self._listtimer.daemon = True
            self._listtimer.start()

    def _listflush(self):                           # call with self.clock held
        self._listat = time.time()
        tmp = self._listfile() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.listbook, f)
        os.replace(tmp, self._listfile())

    @staticmethod
    def _listname(name):
        name = re.sub(r'[\x00-\x1f\x7f]', '', str(name or ''))
        return re.sub(r'\s+', ' ', name).strip()[:App.LIST_NAME_MAX].strip()

    def _listout(self, b):
        return {'lists': [dict(x, count=sum(1 for v in b['members'].values() if x['id'] in v)) for x in b['lists']],
                'members': {k: list(v) for k, v in b['members'].items()}, 'max': self.LISTS_MAX, 'per_horse': self.LIST_PER_HORSE,
                'name_max': self.LIST_NAME_MAX, 'colors': list(self.LIST_COLORS)}

    def lists(self):
        """The lists, and which horses are on each. Horses gone from the stable (as last read, only when the whole
        stable was read) are marked; after 30 days gone they come off every list."""
        with self.clock:
            b = self._listbook()
            hit = self.cache.get('horses')
            d = hit[1] if hit and isinstance(hit[1], dict) else None
            whole = d and d.get('horses') and (not d.get('total') or len(d['horses']) >= int(d.get('total') or 0))
            if whole:
                have, today, changed = {h.get('id') for h in d['horses']}, time.strftime('%Y-%m-%d'), False
                for k in list(b['members']):
                    if k in have:
                        changed |= b['gone'].pop(k, None) is not None
                    elif k not in b['gone']:
                        b['gone'][k] = today; changed = True
                    elif (time.time() - time.mktime(time.strptime(b['gone'][k], '%Y-%m-%d'))) > self.LIST_GONE_DAYS * 86400:
                        b['members'].pop(k, None); b['gone'].pop(k, None); changed = True
                if changed:
                    self._listwrite()
            return self._listout(b)

    def list_make(self, name, color):
        name = self._listname(name)
        if not name:
            raise ValueError('Give the list a name.')
        with self.clock:
            b = self._listbook()
            if len(b['lists']) >= self.LISTS_MAX:
                raise ValueError('You have %d lists. Delete one to make another.' % self.LISTS_MAX)
            if any(x['name'].lower() == name.lower() for x in b['lists']):
                raise ValueError('You already have a list called %s.' % name)
            if color not in self.LIST_COLORS:
                used = [x['color'] for x in b['lists']]
                color = min(self.LIST_COLORS, key=lambda c: (used.count(c), self.LIST_COLORS.index(c)))
            x = {'id': 'L%d' % b['next'], 'name': name, 'color': color}
            b['next'] += 1
            b['lists'].append(x)
            self._listwrite()
            return dict(self._listout(b), made=x['id'])

    def list_edit(self, lid, name, color):
        with self.clock:
            b = self._listbook()
            x = next((x for x in b['lists'] if x['id'] == lid), None)
            if not x:
                raise ValueError('That list is gone. Read again.')
            if name is not None:
                name = self._listname(name)
                if not name:
                    raise ValueError('Give the list a name.')
                if any(y is not x and y['name'].lower() == name.lower() for y in b['lists']):
                    raise ValueError('You already have a list called %s.' % name)
                x['name'] = name
            if color is not None:
                if color not in self.LIST_COLORS:
                    raise ValueError('That is not one of the colours.')
                x['color'] = color
            self._listwrite()
            return self._listout(b)

    def list_drop(self, lid):
        """Delete a list. The horses stay in the stable and on their other lists."""
        with self.clock:
            b = self._listbook()
            if not any(x['id'] == lid for x in b['lists']):
                raise ValueError('That list is gone. Read again.')
            b['lists'] = [x for x in b['lists'] if x['id'] != lid]
            for k in list(b['members']):
                b['members'][k] = [y for y in b['members'][k] if y != lid]
                if not b['members'][k]:
                    b['members'].pop(k); b['gone'].pop(k, None)
            self._listwrite()
            return self._listout(b)

    def list_put(self, ids, lid, on):
        """Put horses on a list, or take them off. One horse from his card, many from Select. A horse already on 3
        lists is left as he is (one horse: refused with a reason; many: counted in 'full')."""
        with self.clock:
            b = self._listbook()
            if not any(x['id'] == lid for x in b['lists']):
                raise ValueError('That list is gone. Read again.')
            full = [k for k in ids if on and lid not in b['members'].get(k, []) and len(b['members'].get(k, [])) >= self.LIST_PER_HORSE]
            if full and len(ids) == 1:
                raise ValueError('That horse is on %d lists, the most a horse can be on. Take him off one first.' % self.LIST_PER_HORSE)
            for k in ids:
                v = b['members'].get(k, [])
                if k in full:
                    continue
                if on and lid not in v:
                    b['members'][k] = v + [lid]
                elif not on and lid in v:
                    v = [y for y in v if y != lid]
                    if v:
                        b['members'][k] = v
                    else:
                        b['members'].pop(k, None); b['gone'].pop(k, None)
            self._listwrite()
            return dict(self._listout(b), full=len(full))

    # ---- the Hall of Fame binder: cards the player chose to keep, from the site's Horse Search. A saved card is the
    # horse's page as it read on the day it was saved, kept in this copy's data folder for good (hall.json is the list,
    # hall/<number>.json the page). Saving reads the site at most twice (the page, and the search row for the awards);
    # opening the binder reads nothing from the site. Nothing here writes to the site.
    HALL_MAX = 500

    def _hallfile(self):
        return os.path.join(self.folder, 'hall.json')

    def _hallcard(self, hid):
        return os.path.join(self.folder, 'hall', hid + '.json')

    def _hallbook(self):                            # call with self.clock held
        if not hasattr(self, 'hallbook'):
            try:
                with open(self._hallfile(), encoding='utf-8') as f:
                    d = json.load(f)
                self.hallbook = {k: v for k, v in d.items() if ID.match(k) and isinstance(v, dict)} if isinstance(d, dict) else {}
            except (OSError, ValueError):
                self.hallbook = {}
        return self.hallbook

    def hall(self):
        with self.clock:
            cards = sorted(self._hallbook().values(), key=lambda c: (str(c.get('saved', '')), str(c.get('name', ''))), reverse=True)
        return {'cards': cards, 'max': self.HALL_MAX}

    def hall_card(self, hid):
        with self.clock:
            if hid not in self._hallbook():
                raise ValueError('That card is not in your Hall of Fame.')
        try:
            with open(self._hallcard(hid), encoding='utf-8') as f:
                page = json.load(f)
        except (OSError, ValueError):
            raise ValueError('The saved card could not be read from this copy\'s data folder.')
        return page

    def hall_save(self, hid):
        with self.clock:
            book = self._hallbook()
            if hid in book:
                return {'ok': True, 'already': True, 'card': book[hid], 'count': len(book)}
            if len(book) >= self.HALL_MAX:
                raise ValueError('The Hall of Fame holds %d cards. Take one out first.' % self.HALL_MAX)
        page = self.horse(hid)                      # the page already read for the card, or one read of the site
        if not isinstance(page, dict) or not str(page.get('name') or '').strip():
            raise ValueError('The site did not show that horse, so there is no card to save.')
        row = {}
        try:                                        # the search row carries the awards, the status and the owner
            row = next((x for x in self.horse_search(hid)['horses'] if x.get('id') == hid), {})
        except Exception:
            row = {}
        keep = ('name', 'sex', 'age', 'status', 'starts', 'wins', 'itm', 'usd', 'owner', 'sire', 'dam')
        card = {'id': hid, 'name': str(page.get('name')).strip(), 'saved': time.strftime('%Y-%m-%d'),
                'x': dict({k: row.get(k) for k in keep if k in row}, id=hid, badges=[{'title': str(b.get('title', ''))[:80]} for b in (row.get('badges') or [])[:20]])}
        with self.clock:
            book = self._hallbook()
            os.makedirs(os.path.dirname(self._hallcard(hid)), exist_ok=True)
            tmp = self._hallcard(hid) + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(page, f)
            os.replace(tmp, self._hallcard(hid))
            book[hid] = card
            self._hallwrite()
            return {'ok': True, 'card': card, 'count': len(book)}

    def hall_remove(self, hid, confirm):
        if confirm is not True:
            raise ValueError('Taking a card out needs a yes.')
        with self.clock:
            book = self._hallbook()
            if hid not in book:
                raise ValueError('That card is not in your Hall of Fame.')
            book.pop(hid)
            self._hallwrite()
            try:
                os.remove(self._hallcard(hid))
            except OSError:
                pass
            return {'ok': True, 'count': len(book)}

    # ---- the Watchlist binder: other players' horses to buy, claim, breed to, or keep an eye on. Kept in
    # this copy's data folder (watch.json): the horse's number, name, why, and the day. Live cards: the binder reads each
    # horse's page like any card (kept for hours, a few at a time). Watched trainers: their auction listings, one read per
    # trainer at most every 10 minutes, so the page can say when one lists a horse. Nothing
    # here writes to the site.
    WATCH_MAX = 100
    WATCH_WHY = ('buy', 'claim', 'breed', 'rival')
    WATCH_SELLERS_MAX = 10

    def _watchfile(self):
        return os.path.join(self.folder, 'watch.json')

    def _watchbook(self):                           # call with self.clock held
        if not hasattr(self, 'watchbook'):
            d = {}
            try:
                with open(self._watchfile(), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = {}
            d = d if isinstance(d, dict) else {}
            hs = d.get('horses') if isinstance(d.get('horses'), dict) else {}
            sel = d.get('sellers') if isinstance(d.get('sellers'), list) else ['tenpoint']
            ms = d.get('mares') if isinstance(d.get('mares'), dict) else {}
            self.watchbook = {'horses': {k: v for k, v in hs.items() if ID.match(k) and isinstance(v, dict)},
                              'mares': {k: v for k, v in ms.items() if ID.match(k) and isinstance(v, dict)},
                              'sellers': [x for x in sel if isinstance(x, str) and re.fullmatch(r'[A-Za-z0-9_.\-]{1,40}', x)][:self.WATCH_SELLERS_MAX]}
        return self.watchbook

    def _watchwrite(self):                          # call with self.clock held
        tmp = self._watchfile() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.watchbook, f)
        os.replace(tmp, self._watchfile())

    def watch(self):
        with self.clock:
            b = self._watchbook()
            hs = sorted(b['horses'].values(), key=lambda c: (str(c.get('added', '')), str(c.get('name', ''))), reverse=True)
            return {'horses': hs, 'sellers': list(b['sellers']), 'max': self.WATCH_MAX, 'whys': list(self.WATCH_WHY),
                    'mares': sorted(b['mares'].values(), key=lambda c: str(c.get('name', '')).lower()), 'mares_max': self.MARE_STAR_MAX}

    MARE_STAR_MAX = 300

    def watch_mare(self, hid, name, on):
        """Starred mares: your own mares you mean to use, kept in watch.json beside the Watchlist. Names and
        numbers only; nothing is read from or sent to the site."""
        name = re.sub(r'\s+', ' ', str(name or '')).strip()[:60]
        with self.clock:
            b = self._watchbook()
            if on:
                if hid not in b['mares'] and len(b['mares']) >= self.MARE_STAR_MAX:
                    raise ValueError('You can star up to %d mares. Unstar one first.' % self.MARE_STAR_MAX)
                old = b['mares'].get(hid) or {}
                b['mares'][hid] = {'id': hid, 'name': name or old.get('name', ''), 'added': old.get('added') or time.strftime('%Y-%m-%d')}
            else:
                b['mares'].pop(hid, None)
            self._watchwrite()
            return {'ok': True, 'on': hid in b['mares'], 'count': len(b['mares'])}

    def watch_save(self, hid, name, why):
        why = why if why in self.WATCH_WHY else 'buy'
        name = re.sub(r'\s+', ' ', str(name or '')).strip()[:60]
        with self.clock:
            b = self._watchbook()
            if hid not in b['horses'] and len(b['horses']) >= self.WATCH_MAX:
                raise ValueError('The Watchlist holds %d horses. Take one out first.' % self.WATCH_MAX)
            old = b['horses'].get(hid) or {}
            b['horses'][hid] = {'id': hid, 'name': name or old.get('name', ''), 'why': why, 'added': old.get('added') or time.strftime('%Y-%m-%d')}
            self._watchwrite()
            return {'ok': True, 'horse': b['horses'][hid], 'count': len(b['horses'])}

    def watch_remove(self, hid):
        with self.clock:
            b = self._watchbook()
            b['horses'].pop(hid, None)
            self._watchwrite()
            return {'ok': True, 'count': len(b['horses'])}

    def watch_sellers(self, names):
        if not isinstance(names, list):
            raise ValueError('Send a list of trainer names.')
        clean = []
        for x in names:
            x = str(x or '').strip()
            if not x:
                continue
            if not re.fullmatch(r'[A-Za-z0-9_.\-]{1,40}', x):
                raise ValueError('"%s" is not a trainer name the site uses.' % x[:40])
            if x.lower() not in [c.lower() for c in clean]:
                clean.append(x)
        with self.clock:
            b = self._watchbook()
            b['sellers'] = clean[:self.WATCH_SELLERS_MAX]
            self._watchwrite()
            return {'ok': True, 'sellers': list(b['sellers'])}

    def watch_listings(self, fresh=False):
        """The open auction lots of each watched trainer: the site's own My listings view for that trainer's stable,
        one read per trainer, kept 10 minutes (fresh=True only after that)."""
        with self.clock:
            sellers = list(self._watchbook()['sellers'])
        out = []
        for name in sellers:
            body = {'curr': 'cards', 'lookstable': name, 'auctype': '', 'page': '0', 'view': 'L'}
            got = self.cached('watchsell:' + name.lower(), 'watchsell', fresh,
                              lambda body=body: R.auctions(self.site.inc('auction/auc.py', body, query={'masterstable': self.site.ms()})))
            for a in got.get('auctions') or []:
                out.append(dict(a, seller=name))        # the trainer's own listings view leaves the seller column empty
        return {'sellers': sellers, 'lots': out}

    def _hallwrite(self):                           # call with self.clock held
        tmp = self._hallfile() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.hallbook, f)
        os.replace(tmp, self._hallfile())

    # ---- the coat book: horse id -> coat color, kept on this PC for good. A coat never changes, so a horse's page
    # is read for its coat once, ever. Nothing here asks the site for anything; it only keeps what pages already said.
    def _coatfile(self):
        return os.path.join(self.folder, 'coats.json')

    def _coatbook(self):                            # call with self.coatlock held
        if not hasattr(self, 'coatbook'):
            book = {}
            try:
                with open(self._coatfile(), encoding='utf-8') as f:
                    book = json.load(f)
                if not isinstance(book, dict):
                    book = {}
            except (OSError, ValueError):
                book = {}
            try:                                    # first run: take the coats the card file already holds
                with open(self._cardfile(), encoding='utf-8') as f:
                    cards = json.load(f)
                for k, v in (cards.items() if isinstance(cards, dict) else ()):
                    if isinstance(v, dict) and isinstance(v.get('color'), str) and v['color'].strip():
                        book.setdefault(k, v['color'].strip()[:40])
            except (OSError, ValueError):
                pass
            self.coatbook = book
        return self.coatbook

    def note_coat(self, hid, color):
        color = color.strip()[:40] if isinstance(color, str) else ''
        if not color or not ID.match(str(hid)):
            return
        with self.coatlock:
            book = self._coatbook()
            if book.get(hid) == color:
                return
            book[hid] = color
            try:
                tmp = self._coatfile() + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(book, f)
                os.replace(tmp, self._coatfile())
            except OSError:
                pass

    def coats(self, ids):
        with self.coatlock:
            book = self._coatbook()
            return {i: book[i] for i in ids if i in book}

    def coat_book(self):
        with self.coatlock:
            return dict(self._coatbook())

    # ---- picture locks: horse id -> 'coat:n', the picture a horse was first shown with. Adding pictures to a coat's
    # pool then only changes what new horses get; a horse you know keeps its look. Only this PC; nothing goes to the site.
    def _picfile(self):
        return os.path.join(self.folder, 'pics.json')

    def _pics(self):                                # call with self.piclock held
        if not hasattr(self, 'picbook'):
            d = {}
            try:
                with open(self._picfile(), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = {}
            if not isinstance(d, dict) or not isinstance(d.get('locks'), dict):
                d = {'locks': {}, 'migrated': False}
            self.picbook = d
        return self.picbook

    def _shared(self):
        # The shared picture book: barn/picbook.json, shipped with the app (a copy of the desktop's data/pics.json).
        # Every copy of Derby Deck reads it first, so a horse wears the same picture for everyone.
        if not hasattr(self, 'sharedbook'):
            d = {}
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'picbook.json'), encoding='utf-8') as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = {}
            locks = d.get('locks') if isinstance(d, dict) else None
            self.sharedbook = {str(k): v for k, v in (locks or {}).items()
                               if ID.match(str(k)) and isinstance(v, str) and re.match(r'^[a-z ]{3,10}:\d{1,3}$', v)}
        return self.sharedbook

    def pics(self):
        with self.piclock:
            d = self._pics()
            locks = dict(d['locks']); locks.update(self._shared())       # the shared book wins over this copy's own locks
            return {'locks': locks, 'migrated': bool(d.get('migrated'))}

    def save_pics(self, locks, migrated=False):
        if not isinstance(locks, dict) or len(locks) > 20000:
            raise ValueError('Bad picture list.')
        good = {}
        for k, v in locks.items():
            if not ID.match(str(k)) or not isinstance(v, str) or not re.match(r'^[a-z ]{3,10}:\d{1,3}$', v):
                continue                                # not a horse or not a picture: skipped, never stored
            good[str(k)] = v
        with self.piclock:
            shared = self._shared()
            good = {k: v for k, v in good.items() if k not in shared}   # the shared book already has these
            d = self._pics()
            for k, v in good.items():
                if len(d['locks']) >= 50000:
                    break
                d['locks'].setdefault(k, v)             # a lock never changes once set
            if migrated:
                d['migrated'] = True
            try:
                tmp = self._picfile() + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(d, f)
                os.replace(tmp, self._picfile())
            except OSError:
                pass
            return {'ok': True, 'count': len(d['locks'])}

    def my_card(self, hid, last_date, keep=False):
        """The card row for one of my horses, kept on disk. Read again only when the horse list shows a newer race."""
        with self.clock:
            if not hasattr(self, 'mycards'):
                try:
                    with open(self._cardfile(), encoding='utf-8') as f:
                        self.mycards = json.load(f)
                    if not isinstance(self.mycards, dict):
                        self.mycards = {}
                except (OSError, ValueError):
                    self.mycards = {}
            hit = self.mycards.get(hid)
        if isinstance(hit, dict) and ((last_date and hit.get('date') == last_date) or (keep and 'blood' in hit)):
            return hit                              # keep: a mare's card for the binder, read once and kept
        row = self._card_row(hid, self.horse(hid))
        with self.clock:
            self.mycards[hid] = row
            if len(self.mycards) > 600:
                for k in list(self.mycards)[:100]:
                    self.mycards.pop(k, None)
            try:
                tmp = self._cardfile() + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(self.mycards, f)
                os.replace(tmp, self._cardfile())
            except OSError:
                pass
        return row

    # ---- breeding
    def sires(self, q):
        role = q.get('role') if q.get('role') in ROLES else '2'
        body = {'page': str(max(0, min(500, int(q.get('page') or 0)))) if str(q.get('page', '0')).isdigit() else '0',
                'name': str(q.get('name', ''))[:40], 'genx': q.get('genx') if q.get('genx') in ('1', '2', '3') else '1',
                'location': re.sub(r'[^A-Za-z]', '', str(q.get('location', 'all')))[:6] or 'all', 'role': role,
                'cost': q.get('cost') if q.get('cost') in ('0', '50', '100', '250', '500', '1000') else '0',
                'pay': 'P' if q.get('pay') == 'P' else 'C', 'listonly': '1'}
        if q.get('sort') in SIRE_SORTS and q.get('sort'):
            body['sort'] = q['sort']
            body['dir'] = 'd' if q.get('dir') == 'd' else 'a'
        lo, hi = self._price_range(q)
        if lo is not None:
            return self._sires_window(body, q, lo, hi)
        return self._sire_page(body)

    def _sire_page(self, body):
        key = 'sires:' + '&'.join('%s=%s' % kv for kv in sorted(body.items()))
        return self.cached(key, 'sires', False, lambda: R.find_sires(self.site.inc('breeding/findsire.py', body, query={'masterstable': self.site.ms()})))

    @staticmethod
    def _price_range(q):
        """lo, hi from the query (whole numbers, either may be blank), or None, None when no range is asked for."""
        def n(k):
            v = str(q.get(k, '')).replace(',', '').strip()
            return int(v) if re.fullmatch(r'\d{1,7}', v) else None
        lo, hi = n('lo'), n('hi')
        if lo is None and hi is None:
            return None, None
        lo, hi = lo or 0, hi if hi is not None else 10 ** 7
        return (lo, hi) if lo <= hi else (hi, lo)

    def _sires_window(self, body, q, lo, hi):
        """Sires priced lo..hi. The list is read sorted by the price being shown (the DDS price for Dam's damsire),
        so only the pages around the range are read; "Show more" carries on from where this stopped."""
        col = ('dds_' if body['role'] == 'G' else 'sire_') + body['pay'].lower()
        body = dict(body, sort=col, dir='a' if q.get('dir') == 'a' else 'd')
        first = self._sire_page(dict(body, page='0'))
        pages = max(1, -(-int(first.get('total') or 0) // 50))
        read = lambda p: (first if p == 0 else self._sire_page(dict(body, page=str(p)))).get('sires') or []
        start = q.get('page')
        start = int(start) if str(start or '').isdigit() and 0 < int(start) < pages else None
        got = R.price_window(read, pages, lambda x: x.get(col), lo, hi, desc=body['dir'] == 'd', start=start)
        return {'sires': got['sires'], 'next': got['next'], 'prev': None, 'total': len(got['sires']), 'range': [lo, hi],
                'all': first.get('total')}

    def sire(self, sid, line):
        line = line if line in ('S', 'D', 'G') else 'S'
        return self.cached('sire:%s:%s' % (sid, line), 'sire', False, lambda: R.sire_detail(
            self.site.inc('breeding/sire_detail.py', {'sireid': sid, 'line': line}, query={'masterstable': self.site.ms()})))

    def shares(self, fresh=False):
        return self.cached('shares', 'shares', fresh, lambda: {'shares': R.my_shares(self.site.inc('breeding/breeding_shares.py', {}, query={'masterstable': self.site.ms()}))})

    def breedings(self, fresh=False):
        """The site's Recent Breedings: the last 7 days, plus any still waiting. Read only."""
        return self.cached('brecent', 'brecent', fresh, lambda: R.recent_breedings(
            self.site.inc('breeding/breeding_recent.py', {}, query={'masterstable': self.site.ms()})))

    def mares(self, status='O', fresh=False, page=0):
        status = status if status in ('O', 'H', 'A', 'M') else 'O'   # the site's own Status box: unhidden (its default), hidden, all, leased to me
        page = page if isinstance(page, int) and 0 <= page < R.MARE_PAGES else 0
        body = {'page': str(page), 'status': status, 'name': '', 'sirename': '', 'days': '', 'hpot': '', 'drt': '', 'cur': '',
                'sort': '', 'mom': '', 'bred': '', 'lease': ''}
        def read():
            got = self.site.inc('breeding/mare_list.py', body, query={'masterstable': self.site.ms()})
            ms, texts = R.my_mares(got), []
            for m in ms:                               # the site's Disassociate warning is one of a few wordings: send each once
                t = m.pop('drop_text', '')
                if t and t not in texts:
                    texts.append(t)
                m['drop'] = texts.index(t) if t else None
            return dict(R.mare_pages(got), mares=ms, drop_texts=texts, page=page, status=status)
        if fresh:                                      # Read again: the other lists (hidden, all) are asked afresh too, the next time they are shown
            self.forget(*['mares:%s:' % s for s in ('O', 'H', 'A', 'M') if s != status])
        return self.cached('mares:%s:%d' % (status, page), 'mares', fresh, read)

    def mare_action(self, mid, what, a):
        """Hide, unhide or disassociate a mare. She is read afresh from the site's list first: the page she was shown on,
        then the page either side (mares move up a page when others leave the list)."""
        status = a.get('status') if a.get('status') in ('O', 'H', 'A') else 'A'
        try:
            page = max(0, min(int(a.get('page', 0)), R.MARE_PAGES - 1))
        except (TypeError, ValueError):
            page = 0
        m, pages = None, None
        for pg in (page, page - 1, page + 1):
            if pg < 0 or pg >= R.MARE_PAGES or (pages is not None and pg >= max(1, pages)):
                continue
            got = self.mares(status, fresh=True, page=pg)
            pages = got.get('pages') if isinstance(got.get('pages'), int) else pages
            m = next((x for x in got['mares'] if x['id'] == mid), None)
            if m is not None:
                break
        if m is None:
            return {'ok': False, 'message': 'She is not where she was on your mare list. Read the list again.'}
        if what in ('hide', 'unhide'):
            if not m.get('can_hide'):
                return {'ok': False, 'message': 'The site does not offer that for %s right now.' % m['name']}
            if what == 'hide' and m.get('hidden'):
                return {'ok': False, 'message': '%s is already hidden.' % m['name']}
            if what == 'unhide' and not m.get('hidden'):
                return {'ok': False, 'message': '%s is not hidden.' % m['name']}
            if not self.once('mare-' + what, mid, ''):
                return {'ok': False, 'message': 'Already sent a moment ago. Read the list again before trying again.'}
            # the site's own call (its ml_hide): longid and hide 1 or 0; it answers {"ok": 1, "message": ...}
            page_ = self.site.inc('breeding/mare_hide_save.py', {'longid': mid, 'hide': '1' if what == 'hide' else '0'})
            lost = 'The site sent an answer the app could not read. Read the mare list again to see where she is.'
        elif what == 'drop':
            if not m.get('can_drop'):
                return {'ok': False, 'message': 'The site does not offer Disassociate for %s right now.' % m['name']}
            if not same_name(a.get('name'), m['name']):
                raise ValueError('Type the mare\'s name exactly to confirm.')
            if not self.once('mare-drop', mid, ''):
                return {'ok': False, 'message': 'Already sent a moment ago. Read the list again before trying again.'}
            # the site's own call (its ml_disaGo): longid and confirm=1. The site calls this permanent.
            page_ = self.site.inc('breeding/mare_disassociate_save.py', {'longid': mid, 'confirm': '1'})
            lost = 'The site sent an answer the app could not read. Read the mare list again to see if she is still yours before trying again.'
        else:
            raise ValueError('Unknown action.')
        self.forget('mares:')
        try:
            j = json.loads(page_)
        except ValueError:
            return {'ok': False, 'message': lost}
        if not isinstance(j, dict):
            return {'ok': False, 'message': lost}
        return {'ok': j.get('ok') == 1, 'message': str(j.get('message') or ('Done.' if j.get('ok') == 1 else 'The site said that could not be done.'))[:300]}

    def eoy(self, div, year, region, fresh=False):
        """One division of the site's EOY Rating (top 50 by stakes money): one read, kept six hours."""
        if div not in EOY_DIVS:
            raise ValueError('That is not one of the site\'s divisions.')
        if not re.match(r'^20\d\d$', year or ''):
            raise ValueError('That is not a season.')
        region = region if region in ('all', '1', '100') else 'all'
        sx, d, sf, a = div.split('|')
        body = {'sex': sx, 'dist': d, 'surf': sf, 'age': a, 'year': year, 'region': region, 'listonly': '1'}
        return self.cached('eoy:%s:%s:%s' % (div, year, region), 'eoy', fresh, lambda: dict(R.eoy_list(self.site.inc('ratings/eoy.py', body)), div=div, year=year, region=region))

    @staticmethod
    def _stable_name(q, least):
        """A stable name, or the start of one, as the site's Player Search takes it: letters, digits, space, _ . ' -"""
        q = re.sub(r'\s+', ' ', str(q or '')).strip()
        if not least <= len(q) <= 50 or not re.match(r"^[A-Za-z0-9 _'.\-]+$", q):
            raise ValueError('Type at least 2 letters of the stable name.')
        return q

    def yaps(self):
        """The site's Yaps list. The pages ask for it every two minutes while one is open; however many pages and phones
        ask, the site is read about once in that time (kept 110 seconds). Read only."""
        return self.cached('yaps', 'yaps', False, lambda: {'yaps': R.yaps(self.site.inc('yaps/yaps.py', {})), 'read': int(time.time())})

    def rez_log(self, days='7'):
        """The site's Residency log: every move every residency makes. The pages ask every 3 minutes while
        one is open; however many ask, the site is read about once in 110 seconds per window. Read only."""
        days = days if days in ('7', '30') else '7'
        return self.cached('rezlog:' + days, 'rezlog', False, lambda: dict(R.residency_log(self.site.inc(
            'residency/residency_log.py', {'rez': '0', 'stable': '', 'days': days, 'renames': ''}, query={'masterstable': self.site.ms()})),
            days=int(days), read=int(time.time())))

    # The account page: the sire cards by tier and the History tabs Cards, Credits and Points, 30 or 90 days.
    # Read only, kept two minutes. History's Horses tab is left out (it takes a long time on the site), and so is a year.
    ACC_TABS = ('cards', 'credits', 'points')
    ACC_DAYS = ('30', '90')

    def account(self, fresh=False):
        return self.cached('acct', 'acct', fresh, lambda: {'tiers': R.account_tiers(self.site.inc('account/acc.py')), 'read': int(time.time())})

    # Sire cards waiting to be redeemed: cards won racing wait on Breeding > My Sire Cards and are gone for
    # good 35 days after the award. Reading is one page; Redeem all is the site's own one button (tier 0), sent only from
    # the confirm box, after reading the page fresh, and at most once a minute.
    def sire_cards(self, fresh=False):
        got = self.cached('scards', 'acct', fresh, lambda: R.sire_cards_waiting(
            self.site.inc('breeding/sire_cards.py', {}, query={'masterstable': self.site.ms()})))
        if got is None:
            raise ValueError('My Sire Cards did not read as expected. The site may have changed it.')
        return got

    def sire_cards_redeem(self):
        now = self.sire_cards(fresh=True)
        if not now['can']:
            return {'ok': False, 'message': 'No cards are waiting to be redeemed.', 'waiting': now}
        if not self.once('redeem', 'all', ''):
            return {'ok': False, 'message': 'Redeem all was just sent. Read again in a minute to see your cards.'}
        out = R.sire_cards_reply(self.site.inc('breeding/sire_cards_claim.py', {'tier': '0'}, query={'masterstable': self.site.ms()}))
        self.forget('acct', 'scards', 'acchist')
        if not out['ok'] and not out.get('unclear'):
            out['message'] = 'eHorseRacing said: ' + (out['message'] or 'That did not go through.')
        return dict(out, count=now['total'])

    def account_history(self, tab, days, fresh=False):
        tab = tab if tab in self.ACC_TABS else 'cards'
        days = days if days in self.ACC_DAYS else '30'
        return self.cached('acchist:%s:%s' % (tab, days), 'acchist', fresh, lambda: dict(
            R.account_history(self.site.inc('account/acc_history.py', query={'tab': tab, 'days': days})), tab=tab, days=int(days), read=int(time.time())))

    def player_search(self, q, page=0):
        """The site's Player Search: master stables by the start of the name. Read only; kept five minutes."""
        q = self._stable_name(q, 2)
        page = page if isinstance(page, int) and 0 <= page < 50 else 0
        return self.cached('psearch:%s:%d' % (q.lower(), page), 'psearch', False, lambda: dict(R.stable_search(
            self.site.inc('ratings/stable_search.py', {'name': q, 'page': str(page), 'listonly': '1'})), q=q, page=page))

    def player_stable(self, name, page=0):
        """Another player's stable, as the site shows it to anyone: its record line and its horses, 100 to a page. One
        read of the site for a page, kept five minutes. Read only: the site's page has no buttons for another stable,
        and nothing here is passed on that could act on a horse."""
        name = self._stable_name(name, 1)
        page = page if isinstance(page, int) and 0 <= page < STABLE_PAGES else 0

        def get():
            d = R.horse_list(self.site.inc('stable/incFunctions_stable_list.py',
                                           {'hidefilter': 'filterme', 'lookstable': name, 'sort': '', 'page': '' if page == 0 else str(page), 'tags': ''}))
            keep = ('id', 'name', 'age', 'sex', 'sire', 'bred', 'last', 'last_ago', 'r', 'w', 'p', 's', 'usd', 'badges')
            return {'name': name, 'page': page, 'total': d.get('total'), 'summary': d.get('summary') or {},
                    'horses': [{k: h.get(k) for k in keep} for h in d['horses']]}
        return self.cached('pstable:%s:%d' % (name.lower(), page), 'pstable', False, get)

    def horse_search(self, q, page=0):
        """The site's Horse Search: by the start of a name, or a horse number. Read only."""
        q = re.sub(r'\s+', ' ', str(q or '')).strip()
        if not 2 <= len(q) <= 40 or not re.match(r"^[A-Za-z0-9 '.\-]+$", q):
            raise ValueError('Type at least 2 letters of the name, or the horse number.')
        page = page if isinstance(page, int) and 0 <= page < 50 else 0
        return self.cached('hsearch:%s:%d' % (q.lower(), page), 'hsearch', False, lambda: dict(R.horse_search(
            self.site.inc('horsesearch/horse_search.py', {'frag': '1', 'page': str(page), 'q': q}, query={'masterstable': self.site.ms()})), q=q, page=page))

    def breed_form(self, mare=None):
        # The site's form lists only the first 50 of your mares ("Showing 50 of 188 mares"). Asking for it with
        # mare=<id> (what the site's own Breed button on Find Mares does) adds that mare, with her fee.
        body = {'mare': mare} if mare and ID.match(str(mare)) else {}
        return R.breed_form(self.site.inc('breeding/breed.py', body, query={'masterstable': self.site.ms()}))

    def breed_preview(self, a):
        # s, ds and dds are the sires' own numbers (the form's data-sireid), as the site's own preview sends them
        # (bt_sireOf in its script). A share number here makes the site answer ???????? for that side.
        mare = str(a.get('mare', '0'))
        sid = str(a.get('s', ''))
        if not ID9.match(sid):
            raise ValueError('Choose a sire share first.')
        if mare != '0' and ID.match(mare):
            body = {'s': sid, 'mare': mare}
        else:
            ds, dds = str(a.get('ds', '')), str(a.get('dds', ''))
            if not ID9.match(ds) or not ID9.match(dds):
                raise ValueError('Choose a damsire and a dam\'s damsire, or pick a mare.')
            body = {'s': sid, 'ds': ds, 'dds': dds}
        return R.preview(self.site.inc('breeding/breeding_theoretical.py', body, query={'masterstable': self.site.ms()}))

    def breed_go(self, a):
        """Breeds one foal: only from the confirm button, after reading the form fresh, checking every choice against
        it, working out the cost the site's way and finding it equal to the cost the user saw; never twice."""
        mare = str(a.get('mareid', '0')) or '0'
        f = self.breed_form(mare if mare != '0' and ID.match(mare) else None)   # a mare past the first 50 is asked for by id
        sid, ds, dds = str(a.get('s', '')), str(a.get('ds', '0') or '0'), str(a.get('dds', '0') or '0')
        pc = 'C' if a.get('pc') == 'C' else 'P'
        sexpref = a.get('sexpref') if a.get('sexpref') in ('M', 'F') else ''
        male, female = re.sub(r'\s+', ' ', str(a.get('male', '')).strip()).upper(), re.sub(r'\s+', ' ', str(a.get('female', '')).strip()).upper()
        share = next((x for x in f['s'] if x['id'] == sid), None)
        if share is None:
            return {'ok': False, 'message': 'That sire share is not on the Breed a Foal form any more. Reload and choose again.'}
        tag = str(a.get('tag', ''))
        if tag not in [l[0] for l in share['locs']]:
            return {'ok': False, 'message': 'Choose a location this sire offers.'}
        age = ''
        if mare != '0':
            if not any(m['id'] == mare for m in f['mares']):
                return {'ok': False, 'message': 'That mare is not on the Breed a Foal form. Reload and choose again.'}
            ds = dds = '0'
            if sexpref:
                return {'ok': False, 'message': 'A mare decides her foal\'s sex; no preference can be bought.'}
        else:
            if not any(x['id'] == ds for x in f['ds']) or not any(x['id'] == dds for x in f['dds']):
                return {'ok': False, 'message': 'Choose a damsire and a dam\'s damsire share, or pick a mare.'}
            if len({sid, ds, dds}) < 3:
                return {'ok': False, 'message': 'The three lines must be three different shares.'}
            age = str(a.get('age', ''))
            if not age or age not in share['ages']:
                return {'ok': False, 'message': 'Choose an age this sire share allows.'}
        if sexpref != 'F' and not R.NAME_OK.match(male):
            return {'ok': False, 'message': 'Enter a valid colt name: 3-18 letters, spaces, apostrophes or periods, none doubled.'}
        if sexpref != 'M' and not R.NAME_OK.match(female):
            return {'ok': False, 'message': 'Enter a valid filly name: 3-18 letters, spaces, apostrophes or periods, none doubled.'}
        cost = R.breed_price(f, mare, sid, pc, sexpref)
        try:
            seen = int(a.get('cost'))
        except (TypeError, ValueError):
            seen = -1
        if cost is None or cost != seen:
            return {'ok': False, 'message': 'The cost is now %s (you saw %s). Nothing was bred. Close the box and look again.' % (cost, a.get('cost'))}
        if not self.once('breed', mare + ':' + sid, ds + ':' + dds):
            return {'ok': False, 'message': 'That breeding was just sent. Check Breeding Recent on the site.'}
        body = {'mareid': mare, 's_shareid': sid, 'ds_shareid': ds, 'dds_shareid': dds, 'agedigit': age, 'pc': pc,
                'sexpref': sexpref, 'malename': male if sexpref != 'F' else '', 'femalename': female if sexpref != 'M' else '',
                'tag': tag, 'cost': str(cost)}
        out = R.breed_reply(self.site.inc('breeding/breed_save.py', body, query={'masterstable': self.site.ms()}))
        self.forget('shares', 'mares', 'brecent')
        if not out.get('ok') and not out.get('unclear'):
            out = dict(out, message=breed_refusal(out.get('message'), age))
        return dict(out, cost=cost)

    # ---- auctions
    def auctions(self, view='', closed=False, fresh=False, page=0):
        view = AUC_VIEWS.get(view, '')
        page = page if isinstance(page, int) and 0 <= page < AUC_PAGES else 0
        body = {'curr': 'cards', 'lookstable': self.site.ms() if view == 'L' else '', 'auctype': 'closed' if closed else '',
                'page': str(page), 'view': view}
        out = self.cached('auctions:%s:%s:%d' % (view, closed, page), 'auctions', fresh,
                          lambda: R.auctions(self.site.inc('auction/auc.py', body, query={'masterstable': self.site.ms()})))
        # the site names the high bidder "You" when it is me (lot 311, Nov 30): read as my name, so the pages see it as mine
        for a in out.get('auctions') or []:
            if (a.get('high') or '').strip().lower() == 'you' and self.site.ms():
                a['high'] = self.site.ms()
        return out

    def auction_bid(self, aucid, proxy, page=0, seller=''):
        """One proxy bid in g-cards: only after re-reading the lot, for an open auction that is not mine, at or
        above the lowest next bid; once a minute per auction. The open list runs to several pages: the page the lot was
        shown on is read fresh, then the pages either side of it (lots move up as others close). A lot from the
        Watched trainers tab names its seller: that trainer's own listings are read fresh first (one read), and the
        open list only if the lot is not found there or the site shows no bid button on it."""
        page = page if isinstance(page, int) and 0 <= page < AUC_PAGES else 0
        a = live = None
        with self.clock:
            watched = [x for x in self._watchbook()['sellers'] if x.lower() == (seller or '').lower()]
        if watched:
            body = {'curr': 'cards', 'lookstable': watched[0], 'auctype': '', 'page': '0', 'view': 'L'}
            got = self.cached('watchsell:' + watched[0].lower(), 'watchsell', True,
                              lambda: R.auctions(self.site.inc('auction/auc.py', body, query={'masterstable': self.site.ms()})))
            for x in got.get('auctions') or []:
                if (x.get('high') or '').strip().lower() == 'you' and self.site.ms():
                    x['high'] = self.site.ms()
            hit = next((x for x in got.get('auctions') or [] if x['aucid'] == aucid), None)
            if hit is not None and hit['can_bid']:
                a, live = dict(hit, seller=watched[0]), got
        for p in ([] if a is not None else dict.fromkeys(x for x in (page, page - 1, page + 1) if 0 <= x < AUC_PAGES)):
            live = self.auctions('', False, fresh=True, page=p)
            a = next((x for x in live['auctions'] if x['aucid'] == aucid), None)
            if a is not None:
                break
        if a is None or not a['can_bid']:
            return {'ok': False, 'message': 'That auction is not open for bids any more. Refresh the list.'}
        if a['seller'] and a['seller'].lower() in ((self.site.user or '').lower(), (self.site.ms() or '').lower()):
            return {'ok': False, 'message': 'That is your own listing.'}
        if not 1 <= proxy <= BID_MAX:
            return {'ok': False, 'message': 'Enter a bid between 1 and 10,000,000 g-cards.'}
        if a['minnext'] and proxy < a['minnext']:
            return {'ok': False, 'message': 'The lowest next bid is now %s g-cards. Nothing was sent.' % a['minnext'], 'minnext': a['minnext']}
        mine = (a['high'] or '').lower() in ((self.site.user or '').lower(), (self.site.ms() or '').lower())
        if live.get('cards') is not None and proxy > live['cards'] and not mine:
            return {'ok': False, 'message': 'You have %s g-cards free. A maximum of %s needs that many. Nothing was sent.' % (live['cards'], proxy), 'reason': 'nocards'}
        if not self.once('bid', aucid, str(proxy)):
            return {'ok': False, 'message': 'That bid was just sent. Refresh the list.'}
        out = R.bid_reply(self.site.inc('auction/auction_cards_bid_save.py', {'auctionid': aucid, 'proxy': str(proxy)}))
        self.forget('auctions')
        self.forget('watchsell')
        return dict(out, horse=a['horse'])

    def _chart_file(self, rid):
        return os.path.join(self.folder, 'charts', rid + '.json')

    def chart_saved(self, rid):
        with self.clock:
            hit = self.cache.get('chart:' + rid)
        if hit:
            return hit[1]
        try:
            with open(self._chart_file(rid), encoding='utf-8') as f:
                c = json.load(f)
        except (OSError, ValueError):
            return None
        with self.clock:
            self.cache['chart:' + rid] = (time.time(), c)
        return c

    def chart(self, rid):
        """A finished race's chart. Read once from the site, then kept: a finished race never changes."""
        c = self.chart_saved(rid)
        if c:
            return c
        c = R.chart(self.site.inc('races/incFunctions_races_list.py', {'a': '', 'finished': 'Y', 'raceid': rid},
                                  query={'masterstable': self.site.ms()}))
        if not c.get('ok') or not c.get('field') or c.get('raceid') != rid:
            return dict(c, ok=False, message='The site has no finished chart for this race yet.')
        with self.clock:
            self.cache['chart:' + rid] = (time.time(), c)
        try:
            os.makedirs(os.path.dirname(self._chart_file(rid)), exist_ok=True)
            tmp = self._chart_file(rid) + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(c, f)
            os.replace(tmp, self._chart_file(rid))
        except OSError:
            pass                                   # kept in memory only
        return c

    def prune_charts(self):
        d = os.path.join(self.folder, 'charts')
        try:
            names = os.listdir(d)
        except OSError:
            return
        old = time.time() - CHART_DAYS * 86400
        for n in names:
            p = os.path.join(d, n)
            try:
                if n.endswith('.json') and os.path.getmtime(p) < old:
                    os.remove(p)
            except OSError:
                pass

    def race(self, rid, finished='N', fresh=False):
        def get():
            page = self.site.inc('races/incFunctions_races_list.py', {'a': '', 'finished': finished, 'raceid': rid},
                                 query={'masterstable': self.site.ms()})
            return R.race(page)
        d = self.cached('race:%s:%s' % (rid, finished), 'race', fresh, get)
        self.runday_note(rid, ((d or {}).get('card') or {}).get('Run', ''))
        return d

    def search(self, hid, mode, s):
        """Race Finder for one horse. s holds the settings the page shows (same names as the site's form)."""
        types = [t for t in (s.get('racetypes') or []) if t in TYPES]
        cond = s.get('cond') if s.get('cond') in CONDS else 'A'
        pick = lambda k, d, pat=r'^[0-9.]{1,7}$': str(s.get(k)) if re.match(pat, str(s.get(k, ''))) else d
        body = {
            'a': '', 'longid': hid,
            'surfaces': ''.join(c for c in str(s.get('surfaces') or '') if c in 'DTP') or 'DTP',
            'racetypes': (('|' + '|'.join(types) + '|') if types else '|A|C|O|S|') + ('cond:%s|' % cond if cond != 'A' else ''),
            'travel': s.get('travel') if s.get('travel') in ('R', 'C', 'G') else 'R',
            'lowdist': pick('lowdist', '4.5'), 'hidist': pick('hidist', '16'),
            'lowdays': pick('lowdays', '0'), 'hidays': pick('hidays', '30'),
            'lowclaim': pick('lowclaim', '1'), 'hiclaim': pick('hiclaim', '150000'),
            'lowotp': pick('lowotp', '0'), 'hiotp': pick('hiotp', '100'),
            'allages': '1' if s.get('allages') else '0', 'allsexes': '1' if s.get('allsexes') else '0',
            'includealw': '1' if s.get('includealw') else '0',
            'racelimiter': SEARCH_MODES.get(mode, 'search'),
        }
        return R.rafi_results(self.site.inc('horsepage/_rafi/rafi.py', body), hid)

    def enter(self, hid, rid, e, opts, pw=''):
        body = {'a': '', 'masterstable': self.site.ms(),
                'mainonly': 'true' if opts.get('mainonly') else 'false',
                'altonly': 'true' if opts.get('altonly') else 'false',
                'scratchoff': 'true' if opts.get('scratchoff') else 'false',
                'lastraceid': e['lastraceid'], 'longid': hid, 'raceid': rid, 'md5': e['md5'],
                'epnt': e['epnt'], 'trvpnt': e['trvpnt'], 'pw': re.sub(r'[^a-z0-9]', '', (pw or '').lower())}
        reply = R.enter_reply(self.site.inc('horsepage/_rafi/rafi_enter.py', body))
        self.forget('horses', 'entries', 'horse:' + hid, 'race:' + rid)
        return reply

    def save_finder(self, hid, s):
        """Saves the Race Finder settings as this horse's own on the site (the site's Save button)."""
        types = set(t for t in (s.get('racetypes') or []) if t in TYPES)
        surf = str(s.get('surfaces') or '')
        pick = lambda k, d: str(s.get(k)) if re.match(r'^[0-9.]{1,7}$', str(s.get(k, ''))) else d
        body = {'longid': hid,
                'surf_d': 'y' if 'D' in surf else '', 'surf_t': 'y' if 'T' in surf else '', 'surf_p': 'y' if 'P' in surf else '',
                'rt_a': 'y' if 'A' in types else '', 'rt_c': 'y' if 'C' in types else '', 'rt_o': 'y' if 'O' in types else '',
                'rt_s': 'y' if 'S' in types else '', 'rt_g1': 'y' if 'G1' in types else '', 'rt_g2': 'y' if 'G2' in types else '',
                'rt_g3': 'y' if 'G3' in types else '', 'rt_st': 'y' if 'ST' in types else '',
                'travel': s.get('travel') if s.get('travel') in ('R', 'C', 'G') else 'R',
                'lowdist': pick('lowdist', '4.5'), 'hidist': pick('hidist', '16'),
                'lowdays': pick('lowdays', '0'), 'hidays': pick('hidays', '365'),
                'lowclaim': pick('lowclaim', '1'), 'hiclaim': pick('hiclaim', '150000'),
                'lowotp': pick('lowotp', '0'), 'hiotp': pick('hiotp', '100'),
                'allages': '1' if s.get('allages') else '0', 'allsexes': '1' if s.get('allsexes') else '0',
                'includealw': '1' if s.get('includealw') else '0',
                'cond': s.get('cond') if s.get('cond') in CONDS else 'A'}
        if not any(body[k] for k in ('surf_d', 'surf_t', 'surf_p')):
            raise ValueError('Tick at least one surface before saving.')
        out = site_json(self.site.inc('horsepage/horse_rafi_save.py', body),
                        'The site sent an answer Derby Deck could not read. Open the horse on the site to check.')
        self.forget('horse:' + hid)
        return out

    @staticmethod
    def _train_day(a):
        """The date from a request: 7 days to 7 months ahead, as the site's own date box allows."""
        day = str(a.get('date', ''))
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            raise ValueError('Pick a date.')
        try:
            want = datetime.date.fromisoformat(day)
        except ValueError:
            raise ValueError('Pick a date.')
        today = datetime.date.today()
        import calendar
        y, mo = today.year + (today.month + 6) // 12, (today.month + 6) % 12 + 1
        last = datetime.date(y, mo, min(today.day, calendar.monthrange(y, mo)[1]))
        if want < today + datetime.timedelta(days=6) or want > last:
            raise ValueError('The site takes a date from 7 days to 7 months ahead.')
        return day

    def race_buy(self, h, hid, what, a, at_farm, entered):
        """The site's Train and Buy Race. racepick: what this horse can buy on the date (the site's own
        step, which can set his training date to it). buyrace: the pick is checked by the site, then bought, which enters
        him in it. The price is worked out the site's way in the page; the site checks it again and refuses a wrong one."""
        hot = what in ('hotpick', 'hotbuy')
        # a hot race runs on the game's today (the site's own page uses New York time); a bought race 7 days to 7 months out
        day = game_today() if hot else self._train_day(a)
        if at_farm:
            return {'ok': False, 'message': '%s is on the farm. Bring it back first.' % h['name']}
        if entered:
            return {'ok': False, 'message': '%s is entered to race already.' % h['name']}
        if what in ('racepick', 'hotpick'):
            if not self.once(what, hid, day):
                return {'ok': False, 'message': 'Asked a moment ago. Wait a minute before asking again.'}
            page = self.site.inc('horsepage/horse_eligibility_get.py', query={'longid': hid, 'racedate': day, 'isquick': 1, 'ishot': 1 if hot else 0, 'buyrace': 0 if hot else 1}
                                  if hot else {'longid': hid, 'racedate': day, 'isquick': 1, 'ishot': 0, 'buyrace': 1, 'allflagged': 0})
            try:
                j = json.loads(page)
            except ValueError:
                raise ValueError('The site sent an answer the Deck could not read. Try again, or open the horse on the site.')
            if not isinstance(j, dict) or j.get('status') != 'success':
                return {'ok': False, 'message': str((j or {}).get('message') or 'The site did not offer races for that date.')[:300]}
            self.forget('horses')
            return {'ok': True, 'pick': R.race_pick(j), 'date': day, 'hot': hot}
        def num(k, hi=10 ** 9):
            v = str(a.get(k, 0) or 0)
            if not re.fullmatch(r'\d{1,10}', v) or int(v) > hi:
                raise ValueError('The race details are not right. Pick again.')
            return int(v)
        surface = str(a.get('surface', ''))
        if surface not in ('', 'D', 'T', 'P'):
            raise ValueError('The race details are not right. Pick again.')
        pay = 'credits' if a.get('paywith') == 'credits' else 'cards' if a.get('paywith') == 'cards' else None
        sex = 'F' if a.get('sex') == 'F' else 'A'
        if pay is None:
            raise ValueError('Pick how to pay.')
        sel = {'track_id': num('track_id'), 'racetype_id': num('racetype_id'), 'surface': surface, 'cond_id': num('cond_id'),
               'tag_id': num('tag_id'), 'age_id': num('age_id'), 'dist_id': num('dist_id'), 'cost': num('cost', 100000),
               'islocal': 1 if not hot and a.get('islocal') in (1, True, '1') else 0, 'days_out': num('days_out', 1000), 'paywith': pay}
        if not sel['track_id'] or not sel['racetype_id'] or not sel['cost']:
            raise ValueError('Pick a track and a race type first.')
        if not self.once(what, hid, day):
            return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
        v = self.site.inc('horsepage/horse_eligibility_get.py', query={'longid': hid, 'racedate': day, 'isquick': 1, 'ishot': 1 if hot else 0,
                                                                       'validatejson': json.dumps(sel, separators=(',', ':'))})
        try:
            vj = json.loads(v)
        except ValueError:
            raise ValueError('The site could not check that race. Nothing was bought. Try again.')
        if not isinstance(vj, dict) or vj.get('status') != 'success':
            return {'ok': False, 'message': str((vj or {}).get('message') or 'The site says that race is no longer on offer. Pick again.')[:300]}
        body = {'longid': hid, 'track_id': sel['track_id'], 'racetype_id': sel['racetype_id'], 'cond_id': sel['cond_id'],
                'tag_id': sel['tag_id'], 'surface': surface, 'dist_id': sel['dist_id'], 'age_id': sel['age_id'], 'cost': sel['cost'],
                'sex': sex, 'islocal': sel['islocal'], 'isprotect': 0, 'ishot': 1 if hot else 0,
                'wait5': 1 if hot and a.get('wait5') in (1, True, '1') else 0, 'racedate': day,
                'days_out': sel['days_out'], 'paywith': pay}
        out = site_json(self.site.inc('horsepage/horse_race_entry_save.py', body),
                        'The site sent an answer the Deck could not read. Refresh to see whether the race was bought.')
        self.forget('horses'); self.forget('entries')
        return out

    # ---- flags: the site's own mark on a horse, so that one training date can be set for every flagged horse at once
    @staticmethod
    def _flag_block(h):
        """Why the flag of this horse cannot be changed, or ''. On the site the same press on a horse that is on the farm brings
        it back, and on an entered one does nothing, so neither is ever sent. When the list does not say plainly that the
        horse is active, nothing is sent either."""
        m = (h.get('actions') or {}).get('mgmt') or {}
        up = lambda v: str(v or '').strip().upper()
        status, dowhat, plan = {up(h.get('status')), up(m.get('status'))} - {''}, {up(h.get('dowhat')), up(m.get('dowhat'))} - {''}, h.get('plan')
        date = str(h.get('train_date') or '')[:10]
        ahead = bool(re.fullmatch(r'\d{4}-\d\d-\d\d', date)) and date > game_today()
        if 'I' in status or plan in ('farm', 'farmb'):
            return '%s is on the farm. Bring it back before flagging it.' % h['name']
        if 'R' in dowhat or plan == 'entered':
            return '%s is entered to race, so the site does not flag it.' % h['name']
        if plan == 'auction':
            return '%s is at auction, so the site does not flag it.' % h['name']
        if status != {'A'} or not (h.get('flag') or 'N' in dowhat or plan == 'train' or ahead):
            return 'The stable list does not say if %s can be flagged. Read the stable again.' % h['name']
        return ''

    def flag_horse(self, hid, on):
        """Flag or unflag one horse. Checked against the stable list the Deck holds (read again when it is over two minutes old),
        and that list is changed when the site has taken it, so a run of flags does not read the stable each time."""
        what = 'flag' if on else 'unflag'
        if not self.once(what, hid, ''):
            return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
        try:
            h = next((x for x in self.horses()['horses'] if x['id'] == hid), None)
        except Exception:
            self.once_done(what, hid)
            raise
        no = ('That horse is not in your horse list any more. Refresh the list.' if h is None else self._flag_block(h)
              or ('' if bool(h.get('flag')) != on else '%s is %s.' % (h['name'], 'flagged already' if on else 'not flagged')))
        if no:
            self.once_done(what, hid)                          # nothing was sent
            return dict({'ok': False, 'message': no}, **({} if h is None else {'flag': bool(h.get('flag'))}))
        try:
            # The one place a flag is sent: a form POST of these three fields, as the site's own page sends it.
            page = self.site.inc('horsepage/horse_status_save.py', {'longid': hid, 'newstatus': 'A', 'newdowhatflag': 'F' if on else 'N'})
        except Exception:
            self.forget('horses')                              # it may or may not have arrived
            raise
        lost = 'The site sent an answer Derby Deck could not read. Refresh the list to see if the horse is flagged.'
        out = site_json(page, lost)
        if not out['ok']:
            if out['message'] != lost:
                self.once_done(what, hid)                      # a plain no: the next press may go
            self.forget('horses')                              # what the Deck holds may be out of date: the next look reads it again
            return out
        with self.clock:
            held = self.cache.get('horses')
            for x in (held[1].get('horses') or []) if held else []:
                if x['id'] == hid:
                    x['dowhat'], x['flag'] = 'F' if on else 'N', on
                    if (x.get('actions') or {}).get('mgmt'):
                        x['actions']['mgmt']['dowhat'] = x['dowhat']
        self.once_done('flag', hid)
        self.once_done('unflag', hid)
        return dict(out, flag=on)

    def unflag_all(self, ids):
        """Take the flag off these horses: one request each, at the server's own pace. It stops at the first one refused and says how
        far it came. A horse that is not flagged any more is passed over, with nothing sent."""
        if not isinstance(ids, list) or not ids or len(ids) > FLAGS_GO or not all(isinstance(x, str) and ID.match(x) for x in ids):
            raise ValueError('Send 1 to %d horse numbers.' % FLAGS_GO)
        done = []
        for hid in dict.fromkeys(ids):
            h = next((x for x in self.horses()['horses'] if x['id'] == hid), None)
            if h is not None and not h.get('flag'):
                continue
            try:
                got = self.flag_horse(hid, False)
            except (LoginNeeded, Busy, OSError) as e:
                if not done:
                    raise
                got = {'ok': False, 'message': str(e) if isinstance(e, (LoginNeeded, Busy)) else 'eHorseRacing did not answer. Try again in a minute.'}
            if not got['ok']:
                return {'ok': False, 'done': done, 'message': got['message'] or 'The site did not take the flag off %s.' % (h['name'] if h else 'a horse')}
            done.append(hid)
        return {'ok': True, 'done': done, 'message': ''}

    def horse_action(self, hid, what, a):
        """Farm, bring back, auction entry, retire or geld. Checks the horse against a fresh read of the horse list first.
        Flag and unflag go by the list the Deck holds."""
        if what in ('flag', 'unflag'):
            return self.flag_horse(hid, what == 'flag')
        h = next((x for x in self.horses(fresh=True)['horses'] if x['id'] == hid), None)
        if h is None:
            raise ValueError('That horse is not in your horse list any more. Refresh the list.')
        acts = h.get('actions') or {}
        m = acts.get('mgmt') or {}
        status, dowhat = m.get('status') or h.get('status'), m.get('dowhat') or h.get('dowhat')
        at_farm = status == 'I' and dowhat == 'N'
        entered = dowhat == 'R' or h.get('plan') == 'entered'
        if what in ('racepick', 'buyrace', 'hotpick', 'hotbuy'):
            return self.race_buy(h, hid, what, a, at_farm, entered)
        if what == 'train':
            # the site's "Update Training" (not "Train and Buy Race"): a date from 7 days to 7 months ahead, as its own box allows
            day = str(a.get('date', ''))
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
                raise ValueError('Pick a training date.')
            try:
                want = datetime.date.fromisoformat(day)
            except ValueError:
                raise ValueError('Pick a training date.')
            today = datetime.date.today()
            y, mo = today.year + (today.month + 6) // 12, (today.month + 6) % 12 + 1
            import calendar
            last = datetime.date(y, mo, min(today.day, calendar.monthrange(y, mo)[1]))
            if want < today + datetime.timedelta(days=6) or want > last:
                raise ValueError('The site takes a training date from 7 days to 7 months ahead.')
            if at_farm:
                return {'ok': False, 'message': '%s is on the farm. Bring it back before setting a training date.' % h['name']}
            group = a.get('allflagged') is True               # this date for every flagged horse as well: one request, the site does the rest
            if group:
                shown = a.get('flagged')
                if not isinstance(shown, list) or not shown or len(shown) > FLAGS_MAX or not all(isinstance(x, str) and ID.match(x) for x in shown):
                    raise ValueError('Not sent: the flagged horses you saw are missing.')
                d = self.horses()                             # the list read at the top of this action
                now = {x['id'] for x in d['horses'] if x.get('flag')}
                if now != set(shown):
                    return {'ok': False, 'changed': True, 'horses': d,
                            'message': 'The flagged horses on the site are not the ones shown. Check the list and press again.'}
                if not self.once('trainall', ' '.join(sorted(now | {hid})), day):
                    return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
                self.forget(*['horse:' + x for x in now])
            elif not self.once('train', hid, day):
                return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
            page = self.site.inc('horsepage/horse_eligibility_get.py', query={'longid': hid, 'racedate': day, 'isquick': 1, 'ishot': 0, 'buyrace': 0, 'allflagged': 1 if group else 0})
            out = site_json(page, 'The site sent an answer Derby Deck could not read. Refresh the list to see the training date.')
            try:
                j = json.loads(page)
                if isinstance(j, dict) and isinstance(j.get('data'), dict) and j['data'].get('traindate'):
                    out['traindate'] = str(j['data']['traindate'])[:10]
            except ValueError:
                pass
        elif what in ('farm', 'unfarm'):
            if what == 'farm' and at_farm:
                return {'ok': False, 'message': '%s is already on the farm.' % h['name']}
            if what == 'unfarm' and not at_farm:
                return {'ok': False, 'message': '%s is not on the farm.' % h['name']}
            if what == 'farm' and entered:
                return {'ok': False, 'message': '%s is entered to race. Scratch it on My Entries first.' % h['name']}
            if not self.once(what, hid, ''):
                return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
            page = self.site.inc('horsepage/horse_status_save.py',
                                 {'longid': hid, 'newstatus': 'I' if what == 'farm' else 'A', 'newdowhatflag': 'N'})
            out = site_json(page, 'The site sent an answer Derby Deck could not read. Refresh the list to see where the horse is.')
        elif what == 'auction':
            au = acts.get('auction') or {}
            if not au.get('on'):
                return {'ok': False, 'message': au.get('why') or 'The site does not offer an auction for this horse right now.'}
            if not same_name(a.get('name'), h['name']):
                raise ValueError('Type the horse\'s name exactly to confirm.')
            cards = au.get('currency') != 'usd'
            lo, hi = (card_min(au.get('cpu')), CARD_MAX) if cards else (0, USD_MAX)
            try:
                amount = int(str(a.get('reserve', '')).replace(',', '').strip())
            except ValueError:
                raise ValueError('Enter the reserve as a whole number.')
            if not lo <= amount <= hi:
                raise ValueError('The reserve must be from %s to %s %s.' % ('{:,}'.format(lo), '{:,}'.format(hi), 'g-cards' if cards else 'dollars'))
            if not self.once('auction', hid, ''):
                return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
            page = self.site.inc('horsepage/horse_auct_save.py', {'longid': hid, 'min_bid': amount, 'auctioncost': 2222})
            out = site_json(page, 'The site sent an answer Derby Deck could not read. Check your auctions on the site before trying again.')
        elif what == 'geld':
            # the site's Management, the scissors (Geld Horse): offered only for a colt or horse (sex M). And only
            # when he is not entered to race. It cannot be reversed.
            sex = (m.get('sex') or str(h.get('sex') or '')[:1]).upper()
            if sex == 'G':
                return {'ok': False, 'message': '%s is already a gelding.' % h['name']}
            if sex != 'M':
                return {'ok': False, 'message': 'Only a colt or a horse can be gelded.'}
            if entered:
                return {'ok': False, 'message': '%s is entered to race. Scratch it on My Entries first.' % h['name']}
            if not same_name(a.get('name'), h['name']):                  # the page fills the name in; it must still be this horse
                raise ValueError('That is not this horse. Close the box and open it again.')
            if a.get('understood') is not True:
                raise ValueError('Tick the box that says gelding cannot be reversed.')
            unraced = int(m.get('starts', h.get('r', 0)) or 0) < 1
            if unraced and a.get('unraced') is not True:
                raise ValueError('%s has never raced. Tick the second box to geld him anyway.' % h['name'])
            if not self.once('geld', hid, ''):
                return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
            page = self.site.inc('horsepage/horse_geld_save.py', {'longid': hid, 'confirm': geld_code(unraced)})
            out = site_json(page, 'The site sent an answer Derby Deck could not read. Refresh the list to see if he was gelded.')
        elif what == 'retire':
            if m.get('starts', h.get('r', 0)) < 1:
                return {'ok': False, 'message': 'The site only retires a horse that has raced.'}
            if entered:
                return {'ok': False, 'message': '%s is entered to race. Scratch it on My Entries first.' % h['name']}
            if not same_name(a.get('name'), h['name']):
                raise ValueError('Type the horse\'s name exactly to confirm.')
            pts = retire_points(m)
            if str(a.get('points', '')) != str(pts):
                raise ValueError('The retire cost changed. Close this box and open it again.')
            if not self.once('retire', hid, ''):
                return {'ok': False, 'message': 'Already sent a moment ago. Refresh the list before trying again.'}
            page = self.site.inc('horsepage/horse_retire_save.py',
                                 {'longid': hid, 'newstatus': 'R', 'newdowhatflag': 'N', 'points': pts})
            out = site_json(page, 'The site sent an answer Derby Deck could not read. Refresh the list to see if it was retired.')
        else:
            raise ValueError('Unknown action.')
        self.forget('horses', 'entries', 'horse:' + hid)
        return out

    def scratch(self, hid, rid, code):
        page = self.site.inc('horsepage/horse_scratch_save.py', {'longid': hid, 'raceid': rid, 'scratch_md5': code})
        self.forget('horses', 'entries', 'horse:' + hid, 'race:' + rid)
        try:
            j = json.loads(page)
            return {'ok': j.get('status') == 'success', 'message': str(j.get('message') or '')[:300]}
        except ValueError:
            return {'ok': False, 'message': 'The site sent an answer Derby Deck could not read. Check My Entries on the site.'}


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        server_version = 'Barn'
        sys_version = ''
        timeout = 60

        def log_message(self, *a):
            pass

        # ---- replies
        def _send(self, obj, code=200, ctype='application/json; charset=utf-8', extra=()):
            body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', CSP)
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _err(self, msg, code=400):
            self._send({'error': msg}, code)

        # ---- checks
        def _host_ok(self):
            host = (self.headers.get('Host') or '').lower()
            return host in ('127.0.0.1:%d' % app.port, 'localhost:%d' % app.port)

        def _key_ok(self):
            return secrets.compare_digest(self.headers.get('X-Barn-Key') or '', app.key)

        def _origin_ok(self):
            o = self.headers.get('Origin') or ''
            return o in ('http://127.0.0.1:%d' % app.port, 'http://localhost:%d' % app.port)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._host_ok():
                return self._send(b'Unknown site name.', 421, 'text/plain; charset=utf-8')
            u = urlparse(self.path)
            if u.path in ('/', '/index.html', '/m', '/m/'):        # the desktop table, or the phone page at /m
                name = 'phone.html' if u.path.startswith('/m') else 'index.html'
                if not os.path.isfile(os.path.join(STATIC, name)):     # a copy without the phone page yet
                    return self._send(b'Not found.', 404, 'text/plain; charset=utf-8')
                with open(os.path.join(STATIC, name), 'rb') as f:
                    page = f.read().replace(b'__BARN_KEY__', app.key.encode()).replace(
                        b'__BARN_HOSTED__', b'1' if app.hosted else b'0').replace(
                        b'__BARN_REZ__', b'1' if getattr(app, 'rezlog_on', False) else b'0').replace(
                        b'__BARN_SDC__', b'' if app.hosted else (getattr(app, 'sdc_page', '') or '').encode()).replace(
                        b'__BARN_VER__', static_stamp('deck-core.js').encode())
                return self._send(page, 200, 'text/html; charset=utf-8')
            if u.path in ('/guide', '/guide/'):                  # the user guide: one page, its pictures in static/guide/
                path = os.path.join(STATIC, 'guide.html')
                if not os.path.isfile(path):
                    return self._send(b'Not found.', 404, 'text/plain; charset=utf-8')
                with open(path, 'rb') as f:
                    return self._send(f.read(), 200, 'text/html; charset=utf-8')
            if u.path == '/favicon.ico' or u.path.startswith('/static/'):
                name = 'barn.ico' if u.path == '/favicon.ico' else u.path[len('/static/'):]
                if not re.fullmatch(r'(?:guide/)?[a-z0-9][a-z0-9_.-]{0,60}\.(png|jpg|ico|svg|woff2|webm|js|webmanifest)', name):
                    return self._send(b'', 404, 'text/plain')
                path = os.path.join(STATIC, name)
                if not os.path.isfile(path):
                    return self._send(b'', 404, 'text/plain')
                ctype = {'png': 'image/png', 'jpg': 'image/jpeg', 'ico': 'image/x-icon', 'svg': 'image/svg+xml', 'woff2': 'font/woff2', 'webm': 'video/webm',
                         'js': 'text/javascript; charset=utf-8', 'webmanifest': 'application/manifest+json'}[name.rsplit('.', 1)[1]]   # the phone's home-screen install file
                extra = [('Cache-Control', 'max-age=86400')]
                if name.endswith('.js'):                   # the app's own script: no other web page may load it
                    extra.append(('Cross-Origin-Resource-Policy', 'same-origin'))
                with open(path, 'rb') as f:
                    return self._send(f.read(), 200, ctype, extra=extra)
            if not u.path.startswith('/api/'):
                return self._send(b'Not found.', 404, 'text/plain; charset=utf-8')
            if u.path == '/api/ping':
                app.last_ping = time.time()
                pid = parse_qs(u.query).get('p', [''])[0]
                if re.fullmatch(r'[a-z0-9]{6,12}', pid) and pid not in app.pages_gone:
                    if len(app.pages) > 200:
                        app.pages.clear()
                    app.pages[pid] = app.last_ping
                return self._send({'ok': True})
            if not self._key_ok():
                return self._err('This page is out of date. Reload Derby Deck.', 403)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            fresh = q.get('fresh') == '1'
            return self._run(lambda: self._get(u.path, q, fresh))

        def _get(self, path, q, fresh):
            if path == '/api/status':
                return app.status()
            if path == '/api/horses':
                return app.horses(fresh)
            if path == '/api/horse':
                hid = q.get('id', '')
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                return app.horse(hid, fresh)
            if path == '/api/entries':
                return {'entries': app.with_rundays(app.entries(fresh, q.get('which', 'N')))}
            if path == '/api/pps':
                hid, rid = q.get('id', ''), q.get('race', '')
                if not ID.match(hid) or not RACE.match(rid):
                    raise ValueError('That is not a horse and race.')
                return app.pps(hid, rid)
            if path == '/api/breed/sires':
                return app.sires(q)
            if path == '/api/breed/sire':
                sid = q.get('id', '')
                if not ID9.match(sid):
                    raise ValueError('That is not a sire number.')
                return app.sire(sid, q.get('line', 'S'))
            if path == '/api/breed/shares':
                return app.shares(fresh)
            if path == '/api/breed/recent':
                return app.breedings(fresh)
            if path == '/api/breed/mares':
                pg = q.get('page', '0')
                return app.mares(q.get('status', 'O'), fresh, int(pg) if pg.isdigit() and len(pg) < 3 else 0)   # a mare list is kept 15 minutes; Read again asks afresh
            if path == '/api/hsearch':
                pg = q.get('page', '0')
                return app.horse_search(q.get('q', ''), int(pg) if pg.isdigit() and len(pg) < 3 else 0)
            if path == '/api/watch':                      # the Watchlist: from this copy's data folder, no read of the site
                return app.watch()
            if path == '/api/watch/listings':             # watched trainers' auction lots: one read each, at most every 10 minutes
                return app.watch_listings()
            if path == '/api/hall':                       # the saved cards: from this copy's data folder, no read of the site
                return app.hall()
            if path == '/api/lists':                      # the player's own stable lists: from this copy's data folder, no read of the site
                return app.lists()
            if path == '/api/hall/card':
                hid = q.get('id', '')
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                return app.hall_card(hid)
            if path == '/api/yaps':
                return app.yaps()
            if path == '/api/rezlog':
                if not getattr(app, 'rezlog_on', False):
                    return self._err('The Residency log is not turned on for this copy of Derby Deck.', 404)
                return app.rez_log(q.get('days', '7'))
            if path == '/api/account':
                return app.account(fresh)
            if path == '/api/sirecards':
                return app.sire_cards(fresh)
            if path == '/api/account/history':
                return app.account_history(q.get('tab', ''), q.get('days', ''), fresh)
            if path == '/api/psearch':
                pg = q.get('page', '0')
                return app.player_search(q.get('q', ''), int(pg) if pg.isdigit() and len(pg) < 3 else 0)
            if path == '/api/pstable':
                pg = q.get('page', '0')
                return app.player_stable(q.get('name', ''), int(pg) if pg.isdigit() and len(pg) < 3 else 0)
            if path == '/api/eoy':
                return app.eoy(q.get('div', ''), q.get('year', ''), q.get('region', 'all'), fresh)
            if path == '/api/breed/form':
                mare = q.get('mare', '')
                if mare and not ID.match(mare):
                    raise ValueError('That is not one of your mares.')
                return app.breed_form(mare or None)
            if path == '/api/auctions':
                pg = q.get('page', '0')
                return app.auctions(q.get('view', ''), q.get('closed') == '1', fresh, int(pg) if pg.isdigit() and len(pg) < 3 else 0)
            if path == '/api/mylast':
                hid, d = q.get('id', ''), q.get('last', '')
                if not ID.match(hid) or (d and not re.match(r'^\d{4}-\d\d-\d\d$', d)):
                    raise ValueError('That is not a horse.')
                return app.my_last(hid, d)
            if path == '/api/notes':                      # the owner's notes, from this PC only
                return app.notes()
            if path == '/api/card':                       # Derby Deck: read-only, same checks as every other GET
                hid, d = q.get('id', ''), q.get('last', '')
                if not ID.match(hid) or (d and not re.match(r'^\d{4}-\d\d-\d\d$', d)):
                    raise ValueError('That is not a horse.')
                return app.my_card(hid, d, keep=q.get('keep') == '1')
            if path == '/api/pics':                       # picture locks, from this PC only
                return app.pics()
            if path == '/api/coats' and q.get('all') == '1':
                return app.coat_book()
            if path == '/api/coats':                      # the coat book only: never reads the site
                ids = [x for x in q.get('ids', '').split(',') if x]
                if not ids or len(ids) > 60 or not all(ID.match(x) for x in ids):
                    raise ValueError('That is not a list of horses.')
                return app.coats(ids)
            if path == '/api/results':
                return app.results(fresh)
            if path == '/api/chart':
                rid = q.get('id', '')
                if not RACE.match(rid):
                    raise ValueError('That is not a race number.')
                return app.chart(rid)
            if path == '/api/race':
                rid = q.get('id', '')
                if not RACE.match(rid):
                    raise ValueError('That is not a race number.')
                return app.race(rid, 'Y' if q.get('finished') == 'Y' else 'N', fresh)
            raise KeyError(path)

        def do_POST(self):
            if not self._host_ok():
                return self._send(b'Unknown site name.', 421, 'text/plain; charset=utf-8')
            if not self._origin_ok() or not self._key_ok():
                return self._err('Refused: this request did not come from Derby Deck page.', 403)
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                return self._err('Too large.', 413)
            try:
                a = json.loads(self.rfile.read(n) or b'{}')
                if not isinstance(a, dict):
                    raise ValueError
            except ValueError:
                return self._err('Bad request.')
            path = urlparse(self.path).path
            return self._run(lambda: self._post(path, a))

        def _post(self, path, a):
            if path == '/api/bye':                       # a page is closing: on the PC, the starter stops once none is left
                pid = str(a.get('p', ''))
                if re.fullmatch(r'[a-z0-9]{6,12}', pid):
                    if len(app.pages_gone) > 500:
                        app.pages_gone.clear()
                    app.pages_gone.add(pid)
                    app.pages.pop(pid, None)
                app.bye_at = time.time()
                return {'ok': True}
            if path == '/api/login':
                ok, msg = app.site.login(a.get('user'), a.get('password'), bool(a.get('remember')))
                app.forget('')
                return {'ok': ok, 'message': msg, 'status': app.status()}
            if path == '/api/logout':
                app.site.sign_out(forget=bool(a.get('forget')))
                app.forget('')
                return {'ok': True, 'status': app.status()}
            if path == '/api/search':
                hid = str(a.get('id', ''))
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                return app.search(hid, a.get('mode'), a.get('settings') or {})
            if path == '/api/breed/preview':
                return app.breed_preview(a)
            if path == '/api/breed/mare-action':
                mid, what = str(a.get('id', '')), str(a.get('action', ''))
                if not ID.match(mid) or what not in ('hide', 'unhide', 'drop'):
                    raise ValueError('That is not a mare and action.')
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: it needs the confirm button.')
                return app.mare_action(mid, what, a)
            if path == '/api/sirecards/redeem':
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: redeeming needs the confirm button.')
                return app.sire_cards_redeem()
            if path == '/api/breed/go':
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: breeding needs the confirm button.')
                return app.breed_go(a)
            if path == '/api/auction/bid':
                aid = str(a.get('aucid', ''))
                if not re.match(r'^\d{1,10}$', aid):
                    raise ValueError('That is not an auction number.')
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: a bid needs the confirm button.')
                try:
                    proxy = int(str(a.get('proxy', '')).replace(',', ''))
                except ValueError:
                    raise ValueError('Enter the bid as a whole number of g-cards.')
                pg = a.get('page', 0)
                sel = a.get('seller', '')
                sel = sel if isinstance(sel, str) and re.fullmatch(r'[A-Za-z0-9_.\-]{1,40}', sel) else ''
                return app.auction_bid(aid, proxy, pg if isinstance(pg, int) and not isinstance(pg, bool) else 0, sel)
            if path == '/api/finder-save':
                hid = str(a.get('id', ''))
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: saving settings needs the confirm button.')
                return app.save_finder(hid, a.get('settings') or {})
            if path == '/api/pics':                       # which picture each horse wears: this PC only
                return app.save_pics(a.get('locks'), a.get('migrated') is True)
            if path in ('/api/watch/save', '/api/watch/remove'):
                hid = str(a.get('id', ''))
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                return app.watch_save(hid, a.get('name'), a.get('why')) if path.endswith('save') else app.watch_remove(hid)
            if path == '/api/watch/sellers':
                return app.watch_sellers(a.get('sellers'))
            if path == '/api/watch/mare':                 # star or unstar one of your mares: watch.json only, nothing to the site
                hid = str(a.get('id', ''))
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                return app.watch_mare(hid, a.get('name'), a.get('on') is True)
            if path in ('/api/lists/make', '/api/lists/edit', '/api/lists/drop', '/api/lists/put'):   # lists.json only, nothing to the site
                if path.endswith('make'):
                    return app.list_make(a.get('name'), a.get('color'))
                lid = str(a.get('list', ''))
                if not re.fullmatch(r'L\d{1,6}', lid):
                    raise ValueError('That is not a list.')
                if path.endswith('edit'):
                    return app.list_edit(lid, a.get('name') if isinstance(a.get('name'), str) else None, a.get('color') if isinstance(a.get('color'), str) else None)
                if path.endswith('drop'):
                    if a.get('confirm') is not True:
                        raise ValueError('Not deleted: it needs the confirm button.')
                    return app.list_drop(lid)
                ids = a.get('ids')
                if not isinstance(ids, list) or not ids or len(ids) > App.LIST_IDS_MAX or not all(isinstance(x, str) and ID.match(x) for x in ids):
                    raise ValueError('Send 1 to %d horse numbers.' % App.LIST_IDS_MAX)
                return app.list_put(list(dict.fromkeys(ids)), lid, a.get('on') is True)
            if path in ('/api/hall/save', '/api/hall/remove'):
                hid = str(a.get('id', ''))
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                return app.hall_save(hid) if path.endswith('save') else app.hall_remove(hid, a.get('confirm'))
            if path == '/api/skip':                       # skip.json only, nothing to the site
                hid = a.get('id')
                if hid is not None and not (isinstance(hid, str) and ID.match(hid)):
                    raise ValueError('That is not a horse number.')
                return app.skip_book(a.get('day'), hid, a.get('on') is True)
            if path == '/api/seen':                       # seen.json only, nothing to the site
                if not isinstance(a.get('marks', {}), dict):
                    raise ValueError('Bad marks.')
                return app.seen_merge(a.get('marks', {}))
            if path == '/api/note':
                hid = str(a.get('id', ''))
                if not ID.match(hid):
                    raise ValueError('That is not a horse number.')
                if not isinstance(a.get('text', ''), str):
                    raise ValueError('Bad note.')
                return app.save_note(hid, a.get('text', ''))
            if path == '/api/horse-action':
                hid, what = str(a.get('id', '')), str(a.get('action', ''))
                if what == 'unflagall':                  # a list of horses, not one
                    if a.get('confirm') is not True:
                        raise ValueError('Not sent: it needs the confirm button.')
                    return app.unflag_all(a.get('ids'))
                if not ID.match(hid) or what not in ('farm', 'unfarm', 'auction', 'retire', 'geld', 'train', 'racepick', 'buyrace', 'hotpick', 'hotbuy', 'flag', 'unflag'):
                    raise ValueError('That is not a horse and action.')
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: it needs the confirm button.')
                return app.horse_action(hid, what, a)
            if path in ('/api/enter', '/api/scratch'):
                hid, rid = str(a.get('id', '')), str(a.get('raceid', ''))
                if not ID.match(hid) or not RACE.match(rid):
                    raise ValueError('That is not a horse and race.')
                if a.get('confirm') is not True:
                    raise ValueError('Not sent: it needs the confirm button.')
                kind = 'enter' if path == '/api/enter' else 'scratch'
                if kind == 'enter':
                    e = a.get('enter') or {}
                    clean = {k: str(e.get(k, '')) for k in ('md5', 'epnt', 'trvpnt', 'lastraceid')}
                    if not HEX.match(clean['md5'].lower()) or not re.fullmatch(r'\d{0,12}', clean['lastraceid']) \
                            or not all(re.fullmatch(r'-?[0-9.]{0,10}', clean[k]) for k in ('epnt', 'trvpnt')):
                        raise ValueError('The race details are out of date. Search again.')
                    clean['md5'] = clean['md5'].lower()
                    if not app.once(kind, hid, rid):
                        return {'ok': False, 'message': 'Already sent a moment ago. Check My Entries before trying again.'}
                    return app.enter(hid, rid, clean, a.get('options') or {}, str(a.get('pw') or ''))
                code = str(a.get('code', '')).lower()
                if not HEX.match(code):
                    raise ValueError('This entry cannot be scratched from here. Reload My Entries.')
                if not app.once(kind, hid, rid):
                    return {'ok': False, 'message': 'Already sent a moment ago. Check My Entries before trying again.'}
                return app.scratch(hid, rid, code)
            raise KeyError(path)

        def _run(self, fn):
            try:
                return self._send(fn())
            except LoginNeeded as e:
                return self._send({'error': str(e), 'login': True}, 401)
            except Busy as e:
                return self._send({'error': str(e)}, 503)
            except KeyError:
                return self._err('Not found.', 404)
            except ValueError as e:
                return self._err(str(e) or 'Bad request.')
            except Exception as e:                         # never a stack trace or a path back to the page
                # which page of ours, and what the site answered: an HTTP code, or why no answer came (Nov 30: the log said only
                # "HTTPError", so one player's 403s took a site test to find). The path only: no query, no names, no keys.
                code = getattr(e, 'code', None)
                why_not = type(getattr(e, 'reason', None)).__name__ if code is None and getattr(e, 'reason', None) is not None else ''
                said = '%s %s' % (type(e).__name__, code) if code else ('%s, %s' % (type(e).__name__, why_not) if why_not else type(e).__name__)
                print('Derby Deck: a request failed (%s) on %s.' % (said, (self.path or '').split('?')[0][:60]), flush=True)
                return self._err('Something went wrong talking to eHorseRacing (%s). Try again.' % said, 502)
    return H


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        print('Derby Deck: a connection failed (%s).' % sys.exc_info()[0].__name__, flush=True)


def start(folder, site=None, port=0, hosted=False):
    app = App(folder, site, hosted)
    app.prune_charts()
    srv = QuietServer(('127.0.0.1', port), make_handler(app))
    app.port = srv.server_address[1]
    return app, srv
