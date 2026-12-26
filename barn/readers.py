"""Turn the new site's pages into plain data for Derby Deck's screens.

Every reader fails soft: a page that changed gives empty fields, never a crash and never a guessed value.
Pages are the HTML fragments the site's own menus load (see derbyfever-site-map.md).
"""
import html, json, re
from .dom import parse, num

IMG_BASE = 'https://rc.derbyfever.com/'

HEALTH = {
    'horse is sharp!': ('sharp', 'Sharp'),
    'horse is ready to go!': ('ready', 'Ready'),
    'horse is groggy': ('groggy', 'Groggy'),
    'horse needs to train': ('train', 'Needs training'),
}
PLAN = {
    'farm': ('farm', 'On the farm'),
    'farmb': ('farmb', 'Can leave farm'),
    'untrained': ('train', 'Needs training'),
    'entered': ('entered', 'Entered'),
}


def health_of(title, src=''):
    """The site's health picture on My Horses, as (key, label). Sharp, ready, groggy and needs to train were seen on a live
    list. Injured, needs rest and sick were not, so they are read by their words or picture
    name; anything else keeps the site's own words with no key."""
    t = (title or '').strip()
    if t.lower() in HEALTH:
        return HEALTH[t.lower()]
    w = (t + ' ' + str(src or '').rsplit('/', 1)[-1]).lower()
    if 'injur' in w or 'hurt' in w:
        return ('injured', 'Injured')
    if 'sick' in w or re.search(r'\bill\b', w):
        return ('sick', 'Sick')
    if 'rest' in w:
        return ('rest', 'Needs rest')
    return ('', t)


RACE_TYPES = {'M': 'Maiden', 'A': 'Allowance', 'C': 'Claiming', 'O': 'Optional claiming', 'S': 'Starter',
              'ST': 'Stakes', 'G1': 'Grade 1', 'G2': 'Grade 2', 'G3': 'Grade 3', 'MC': 'Maiden claiming'}
SURF = {'D': 'Dirt', 'T': 'Turf', 'P': 'Poly'}


def _t(n):
    return n.text() if n is not None else ''


def img_url(src):
    """A picture on the game site as a full address, or '' if it is not a plain site picture."""
    s = (src or '').strip()
    if not s or s.lower().startswith(('javascript:', 'data:')):
        return ''
    s = re.sub(r'^(\.\./)+', '/', s)
    if s.startswith('//') or s.lower().startswith('http'):
        return s if s.lower().startswith('https://rc.derbyfever.com/') else ''
    return IMG_BASE + s.lstrip('/')


def _badges(node):
    out = []
    if node is None:
        return out
    for b in node.find_all():
        title = b.get('title')
        if title and b.tag in ('img', 'span'):
            out.append({'title': title, 'img': img_url(b.get('src')) if b.tag == 'img' else ''})
    return out


# ---------------------------------------------------------------- My Horses
def _flagged(img):
    """True when the Plan icon says the horse is flagged. A horse on the farm (status I) never is."""
    if img is None or (img.get('data-status') or '').strip().upper() == 'I':
        return False
    return (img.get('data-dowhatflag') or '').strip().upper() == 'F' or (img.get('data-horsestat') or '').strip().lower() == 'flagged'


def horse_list(page):
    """The My Horses list (stable/incFunctions_stable_list.py)."""
    d = parse(page)
    summary = {}
    acc = d.find('table', cls='acc_table')
    if acc is not None:
        rows = [r for r in acc.find_all('tr')]
        if len(rows) >= 2:
            heads = [_t(c) for c in rows[0].kids() if c.tag in ('th', 'td')]
            vals = [c for c in rows[1].kids() if c.tag in ('th', 'td')]
            for h, v in zip(heads, vals):
                txt = _t(v).replace('Tap to show', '').strip()
                summary[h] = txt
    acts = _actions(page)
    horses = []
    for r in d.find_all('tr', cls='horse-row'):
        hid = r.get('data-hrow') or ''
        if not re.fullmatch(r'\d{9,12}', hid):
            continue
        tds = r.kids('td')
        cell = lambda cls: r.find('td', cls=cls)
        name = (r.get('data-search') or '').strip()
        details = _t(r.find(cls='stable_horse_list_horse_details'))
        cap = r.find(cls='stable_cap_bar')
        health = ('', '')
        q = cell('stable_horse_list_col_quick')
        if q is not None:
            im = q.find('img')
            if im is not None:
                health = health_of(im.get('title'), im.get('src'))
        plan, plan_img = ('', ''), None
        st = cell('stable_horse_list_col_status')
        if st is not None:
            plan_img = st.find('img')
            if plan_img is not None:
                code = plan_img.get('data-horsestat')
                title = (plan_img.get('title') or '').strip()
                if code in PLAN:
                    plan = PLAN[code]
                elif 'entered' in title.lower():
                    plan = PLAN['entered']
                elif 'auction' in title.lower():      # "Horse is at auction" (seen Nov 29; the site gives it no code)
                    plan = ('auction', 'At auction')
                elif code == 'flagged' or title.lower().startswith('flagged'):
                    # the flag takes the place of the plan's own code; its title says which it was: "Flagged (in training to 2027-01-19)" or "Flagged"
                    plan = ('', 'Horse is training') if 'in training' in title.lower() else PLAN['untrained']
                else:
                    plan = ('', title)
        sire_td = cell('stable_horse_list_col_sire')
        last = cell('stable_horse_list_col_last')
        horses.append({
            'id': hid,
            'name': name,
            'details': details,
            'cap': {'heat': re.sub(r'[^#0-9A-Fa-f]', '', (cap.get('style') or '').split(':')[-1]) if cap is not None else '',
                    'title': cap.get('title') if cap is not None else ''},
            'health': health[0], 'health_label': health[1],
            'plan': plan[0], 'plan_label': plan[1],
            'train_date': plan_img.get('data-traindate') if plan_img is not None else '',
            'age': _t(cell('stable_horse_list_col_age')),
            'sex': _t(cell('stable_horse_list_col_sex')),
            'sire': (sire_td.get('data-sort') if sire_td is not None else '') or '',
            'homebred': bool(sire_td is not None and sire_td.find(cls='homebred-box')),
            'bred': _t(cell('stable_horse_list_col_bred')),
            'last': _t(last.find(cls='shl_last_full')) if last is not None else '',
            'last_ago': _t(last.find(cls='shl_last_small')) if last is not None else '',
            'r': num(_t(cell('stable_horse_list_col_r')), 0),
            'w': num(_t(cell('stable_horse_list_col_w')), 0),
            'p': num(_t(cell('stable_horse_list_col_p')), 0),
            's': num(_t(cell('stable_horse_list_col_s')), 0),
            'itm': num(_t(cell('stable_horse_list_col_itm')), 0),
            'usd': num((cell('stable_horse_list_col_usd') or parse('')).get('data-sort'), 0),
            'badges': _badges(cell('stable_horse_list_col_badges')),
            'status': (plan_img.get('data-status') or '') if plan_img is not None else '',
            'dowhat': (plan_img.get('data-dowhatflag') or '') if plan_img is not None else '',
            'flag': _flagged(plan_img),
            'actions': acts.get(hid, {}),
        })
    # how many horses the site says the stable holds in all: a big stable comes 100 to a page, so one page is not the stable
    tot = re.search(r'<table[^>]*id="horseTable"[^>]*data-total="(\d+)"|<table[^>]*data-total="(\d+)"[^>]*id="horseTable"', page or '')
    return {'summary': summary, 'horses': horses, 'total': int(tot.group(1) or tot.group(2)) if tot else None}


_ARG = r"'((?:[^'\\]|\\.)*)'"


def _args(call, n):
    m = re.match(r'\(\s*' + r'\s*,\s*'.join([_ARG] * n), call)
    return [re.sub(r'\\(.)', r'\1', g) for g in m.groups()] if m else None


def _actions(page):
    """Per horse, what the site's own action buttons on My Horses say: the auction button (on or off, and why) with its
    reserve, currency and CPU value, and the facts the Management panel works from (age, sex, starts)."""
    out = {}
    for m in re.finditer(r'<div class="([^"]*shl_action_card[^"]*)"\s+id="shl_auct_(\d{9,12})"(.*?)>', page, re.S):
        cls, hid, rest = m.group(1), m.group(2), m.group(3)
        call = re.search(r'shl_openAuct(\(.*?\))"', rest, re.S)
        a = _args(html.unescape(call.group(1)), 5) if call else None
        title = re.search(r'title="([^"]*)"', rest)
        cur = (a[3] if a else '').strip().lower() or 'cards'
        out.setdefault(hid, {})['auction'] = {
            'on': 'shl_action_card_off' not in cls and a is not None,
            'why': html.unescape(title.group(1)).strip() if title else '',
            'reserve': num(a[2], 0) if a else 0,
            'currency': 'usd' if cur == 'usd' else 'cards',
            'cpu': num(a[4], 0) if a else 0,
        }
    for m in re.finditer(r'shl_openOptions(\(.*?\))"', page, re.S):
        a = _args(html.unescape(m.group(1)), 10)
        if not a or not re.fullmatch(r'\d{9,12}', a[0]):
            continue
        out.setdefault(a[0], {})['mgmt'] = {'age': num(a[3], 0), 'sex': a[4].strip().upper()[:1], 'starts': num(a[5], 0),
                                       'status': a[6].strip(), 'dowhat': a[7].strip()}
    return out


# ---------------------------------------------------------------- one horse
def call_split(v):
    """'3 2 1/4' -> ['3', '2¼']: running position, then lengths behind (or ahead, for the leader)."""
    parts = (v or '').split()
    if not parts:
        return ['', '']
    pos, rest = parts[0], ' '.join(parts[1:])
    frac = {'1/4': '¼', '1/2': '½', '3/4': '¾'}
    rest = re.sub(r'(\d+)\s+(1/4|1/2|3/4)', lambda m: m.group(1) + frac[m.group(2)], rest)
    rest = re.sub(r'\b(1/4|1/2|3/4)\b', lambda m: frac[m.group(1)], rest)
    return [pos, rest]


def dotted(v):
    """'87 659' -> '87.659', '1:36 88' -> '1:36.88' (the site writes the decimals as a small second number)."""
    p = (v or '').split()
    return p[0] + '.' + p[1] if len(p) == 2 and p[1].isdigit() else (v or '')


def _stats_rows(d):
    out = []
    t = d.find('table', cls='horsepage_stats_table')
    if t is None:
        return out
    for tr in t.find_all('tr'):
        cls = tr.get('class') or ''
        if 'detail_row' in cls:
            continue
        tds = tr.kids('td')
        th = tr.kids('th')
        cells = [_t(c) for c in (th + tds)]
        if len(cells) >= 6 and cells[0] and cells[0] not in ('R',):
            label = cells[0]
            if label in ('', 'R'):
                continue
            out.append({'label': label, 'r': num(cells[1], 0), 'w': num(cells[2], 0), 'p': num(cells[3], 0),
                        's': num(cells[4], 0), 'usd': num(cells[5], 0)})
    return out


def _rafi_defaults(d, hid):
    f = {}
    c = d.find(cls='rafi-container')
    if c is None:
        return f
    def checked(i):
        el = c.by_id('%s_%s' % (i, hid))
        return bool(el is not None and 'checked' in el.attrs)
    f['surfaces'] = ''.join(s for s in 'DTP' if checked('surfaces_' + s))
    f['racetypes'] = [t for t in ('A', 'C', 'O', 'S', 'G1', 'G2', 'G3', 'ST') if checked('racetypes_' + t)]
    for k in ('allages', 'allsexes', 'includealw'):
        f[k] = checked(k)
    for k in ('travel', 'lowdist', 'hidist', 'lowdays', 'hidays', 'lowclaim', 'hiclaim', 'lowotp', 'hiotp', 'cond'):
        s = c.by_id('%s_%s' % ('rafi_cond' if k == 'cond' else k, hid))
        if s is None:
            continue
        opts = [o.get('value') for o in s.find_all('option')]
        sel = [o.get('value') for o in s.find_all('option') if 'selected' in o.attrs]
        f[k] = sel[0] if sel else (opts[0] if opts else '')
        f[k + '_options'] = opts
    return f


def _pp_rows(d):
    out = []
    t = d.find('table', cls='horsepage_pps_table')
    if t is None:
        return out
    heads = [_t(h) for h in t.find_all('th')]
    for tr in t.find_all('tr'):
        cls = tr.get('class') or ''
        if 'horsepage_pprow' not in cls:
            continue
        tds = tr.kids('td')
        vals = [_t(td) for td in tds]
        row = {}
        for h, td, v in zip(heads, tds, vals):
            if not h:
                continue
            if h == 'Date':
                v = _t(td.find(cls='horsepage_pp_date_full')) or v
            row[h] = v
        nxt = None
        sib = tr.parent.kids('tr')
        try:
            nxt = sib[sib.index(tr) + 1]
        except (ValueError, IndexError):
            pass
        if nxt is not None and (nxt.get('id') or '').startswith('horsepage_ppd_'):
            m = re.fullmatch(r'horsepage_ppd_\d{11}(\d+)', nxt.get('id') or '')
            if m:
                row['raceid'] = m.group(1)              # the race, for its replay (the 11 digits before it are the horse)
            detail = {}
            for it in nxt.find_all(cls='horsepage_pp_detail_item'):
                detail[_t(it.find(cls='horsepage_pp_detail_label'))] = _t(it.find(cls='horsepage_pp_detail_value'))
            row['detail'] = detail
        for k in ('C1', 'C2', 'C3', 'Fin'):
            row[k.lower() + '_split'] = call_split(row.get(k, ''))
        row['speed'] = dotted(row.get('SP#', ''))
        row['time'] = dotted(row.get('Time', ''))
        surf = re.search(r'horsepage_pprow_(\w+)', cls)
        row['surface_class'] = surf.group(1) if surf else ''
        out.append(row)
    return out


def pps(page):
    """One horse's past races (the reply that opens under a horse on a race chart)."""
    return {'pps': _pp_rows(parse(page))}


def _sire_link(el):
    """The sire number the site puts on a name that has a sire page (its own "Sire page" link), or ''. Digits only."""
    a = el.find('a', cls='js-sire-open') if el is not None else None
    sid = (a.get('data-sireid') or '') if a is not None else ''
    return sid if sid.isdigit() else ''


def _pedigree(d):
    """The 5-generation pedigree, row by row as the site draws it: each row is a list of cells
    {gen 1-5, span (rows it covers, out of 32), name, year, note}. Blank cells are kept so positions stay right."""
    tables = list(d.find_all('table', cls='horsepage_ped_table'))
    if not tables:
        return []
    t = max(tables, key=lambda x: len(list(x.find_all('td'))))
    rows = []
    for tr in t.find_all('tr'):
        cells = []
        for td in tr.kids('td'):
            txt = _t(td)
            span = num(td.get('rowspan'), 1)
            m = re.match(r'(.+?)\s*\((\d{4})\)\s*(.*)$', txt)
            cells.append({'gen': {16: 1, 8: 2, 4: 3, 2: 4, 1: 5}.get(span, 0), 'span': span,
                          'name': (m.group(1).strip() if m else txt), 'year': m.group(2) if m else '',
                          'note': m.group(3).strip() if m else '', 'sireid': _sire_link(td)})
        if cells:
            rows.append(cells)
    return rows


def horse_page(page, hid):
    d = parse(page)
    wrap = d.find(cls='horsepage_wrapper')
    if wrap is None:
        return None
    info = d.find(cls='horsepage_horse_info')
    tag = _t(info.find(cls='myTag')) if info is not None else ''
    parts = [p.strip() for p in tag.split(',')]
    sire_line = _t(info.find(cls='sire_info')) if info is not None else ''
    # the three sires on that line, in the site's order (Sire x Dam Sire x DDS), each with its sire number when it has a page
    big3 = []
    if info is not None and info.find(cls='sire_info') is not None:
        for a in info.find(cls='sire_info').find_all('a', cls='js-sire-open'):
            sid = a.get('data-sireid') or ''
            big3.append({'name': _t(a), 'sireid': sid if sid.isdigit() else ''})
    dam = _t(d.find(cls='horsepage_dam_name'))
    conn = {}
    for card in d.find_all(cls='horsepage_connections_card'):
        kids = [k for k in card.kids()]
        txt = card.text()
        if kids:
            label = _t(kids[0])
            conn[label] = txt[len(label):].strip()
    stats = {}
    for c in d.find_all(cls='horsepage_stat_card'):
        stats[_t(c.find(cls='horsepage_stat_card_label'))] = _t(c.find(cls='horsepage_stat_card_value'))
    img = d.find(cls='horsepage_horse_img')
    photo = img_url((img.find('img') or parse('')).get('src')) if img is not None else ''
    defaults = {}
    for k in ('altonly', 'mainonly', 'scratchoff'):
        el = d.by_id('%s_%s' % (k, hid))
        defaults[k] = bool(el is not None and 'checked' in el.attrs)
    return {
        'id': hid,
        # the site puts a NEW link inside the name when the horse made the news this week: the name is the text before it
        'name': _strip(re.sub(r'<a\b[^>]*hp_news_newbadge.*?</a>', '', (re.search(r'<h4 class="horsepage_horse_name">(.*?)</h4>', page or '', re.S) or re.match('()', '')).group(1), flags=re.S)) or _t(d.find(cls='horsepage_horse_name')),
        'bred': parts[0] if parts else '',
        'age': parts[1] if len(parts) > 1 else '',
        'color': parts[2] if len(parts) > 2 else '',
        'sex': parts[3] if len(parts) > 3 else '',
        'sire_line': sire_line, 'big3': big3[:3],
        'dam': dam,
        'photo': photo,
        'status': conn.get('Status', ''),
        'owner': conn.get('Owner', ''),
        'breeder': conn.get('Breeder', ''),
        'dam_badges': _badges(d.find(cls='horsepage_badges')),   # this sits in horsepage_dam_header: the dam's awards, not the horse's (seen live Nov 24)
        'record': _stats_rows(d),
        'stats': stats,
        'rafi': _rafi_defaults(d, hid),
        'entry_defaults': defaults,
        'pps': _pp_rows(d),
        'pedigree': _pedigree(d),
    }


# ---------------------------------------------------------------- Race Finder
def rafi_results(page, hid):
    d = parse(page)
    out = []
    for row in d.find_all('div', cls='results-row'):
        cell = lambda c: row.find(cls=c)
        a = row.find('a', **{'data-open-race': True})
        rid = a.get('data-open-race') if a is not None else ''
        if not re.fullmatch(r'\d{4,9}', rid or ''):
            continue
        def hidden(k):
            el = row.by_id('%s_%s_%s' % (k, hid, rid))
            return el.get('value', '') if el is not None else ''
        surf_box = cell('surf-col')
        r = {
            'raceid': rid,
            'date': (cell('date-col') or parse('')).get('title') or _t(cell('date-col')),
            'track': _t(cell('trk-col')),
            'type': _t(cell('type-col')),
            'dist': _t(cell('dist-col')),
            'cond': (cell('cond-col') or parse('')).get('title') or _t(cell('cond-col')),
            'sex': _t(cell('sex-col')),
            'surface': _t(surf_box),
            'age': _t(cell('age-col')),
            'otp': _t(cell('otp-col')),
            'travel': _t(cell('trv-col')),
            'epnt_shown': _t(cell('epnt-col')),
            'close_run': _t(cell('cr-col')),
            'entries': num(_t(a), 0),
            'enter': {k: hidden(k) for k in ('md5', 'epnt', 'trvpnt', 'lastraceid', 'hemi', 'hemimsg', 'claim', 'claimprice')},
            'can_enter': row.find('button', cls='btn-enter') is not None,
            'needs_password': row.by_id('pw_%s_%s' % (hid, rid)) is not None,
        }
        det = d.by_id('details-row_%s_%s' % (hid, rid))
        if det is not None:
            r['detail'] = {_t(it.find(cls='detail-label')): _t(it.find(cls='detail-value')) for it in det.find_all(cls='detail-item')}
        out.append(r)
    note = ''
    if not out:                                            # an empty page is only the column headings: that is not a message from the site
        hdr = d.find(cls='results-header')
        full = re.sub(r'\s+', ' ', d.text()).strip()
        head = re.sub(r'\s+', ' ', hdr.text()).strip() if hdr is not None else ''
        note = (full.replace(head, '', 1).strip() if head else full)[:300]
    return {'races': out, 'note': note}


def enter_reply(page):
    """The text the site shows after an entry attempt, and whether it reads as a success."""
    txt = parse(page).text()
    low = txt.lower()
    ok = ('entered' in low or 'success' in low) and not any(w in low for w in ('error', 'not ', 'cannot', "can't", 'failed', 'invalid'))
    return {'ok': ok, 'message': txt[:400]}


# ---------------------------------------------------------------- My Entries
def entries(page):
    d = parse(page)
    out = []
    for tr in d.find_all('tr', id=re.compile(r'^re_mainrow_\d+_\d+$')):
        m = re.match(r're_mainrow_(\d+)_(\d+)', tr.get('id'))
        hid, rid = m.group(1), m.group(2)
        cell = lambda c: tr.find('td', cls=c)
        scratch = ''
        btn = d.find('button', cls='re_scratch_yes', onclick=re.compile(r"re_scratchDo\('%s',\s*'%s'" % (hid, rid)))
        if btn is not None:
            mm = re.search(r"re_scratchDo\('\d+',\s*'\d+',\s*'([0-9a-f]{16,64})'", btn.get('onclick') or '')
            scratch = mm.group(1) if mm else ''
        name = tr.find('a', id='re_namelink_%s_%s' % (hid, rid))
        ex = _expanded(d.by_id('re_exp_%s_%s' % (hid, rid)))
        out.append({
            'id': hid, 'raceid': rid,
            'horse': _t(name),
            'track': _t(cell('re_td_trk')), 'type': _t(cell('re_td_type')), 'tag': _t(cell('re_td_tag')),
            'dist': _t(cell('re_td_dist')), 'cond': _t(cell('re_td_cond')), 'sex': _t(cell('re_td_sex')),
            'age': _t(cell('re_td_age')), 'surface': _t(cell('re_td_surf')), 'purse': num(_t(cell('re_td_purse')), 0),
            'close_run': _t(cell('re_td_cr')), 'field': num(_t(cell('re_td_num')), 0),
            'surface_class': (re.search(r'surf_(\w+)-mkw', tr.get('class') or '') or re.match('()', '')).group(1),
            'scratch_code': scratch,
            # Derby Deck: post and run time, when the page carries them (it does once a field is drawn); else 0 and ''
            'post': num(_t(cell('re_td_post')) or _t(ex.get('Post')), 0),
            'run_at': _t(ex.get('Run')),
            # the odds the site lists for an accepted entry (its M/L column, or the same item in the expanded row); blank
            # until the field is drawn, and blank for a scratch
            'ml': '' if _t(cell('re_td_ml') or ex.get('M/L')).lower() == 'scr' else (_t(cell('re_td_ml')) or _t(ex.get('M/L'))),
            # scratched from this race: the site marks the horse cell re_scratched and shows Scr for the morning line
            'scratched': cell('re_scratched') is not None or _t(cell('re_td_ml')).lower() == 'scr' or _t(ex.get('M/L')).lower() == 'scr',
        })
    return out


# ---------------------------------------------------------------- results
def _expanded(node):
    """{label: value} from the site's expanded-row items (label/value spans)."""
    out = {}
    if node is None:
        return out
    for it in node.find_all(cls='stable_horse_list_expanded_item'):
        k = _t(it.find(cls='stable_horse_list_expanded_label'))
        if k and k not in out:
            out[k] = it.find(cls='stable_horse_list_expanded_value')
    return out


def results_list(page):
    """My Entries, Results tab: races my horses have run in lately (newest first). The finish is not on this page;
    it comes from each race's chart."""
    d = parse(page)
    rows = entries(page)
    for r in rows:
        ex = _expanded(d.by_id('re_exp_%s_%s' % (r['id'], r['raceid'])))
        tr = d.by_id('re_mainrow_%s_%s' % (r['id'], r['raceid']))
        cell = (lambda c: tr.find('td', cls=c)) if tr is not None else (lambda c: None)
        r['ran'] = r.pop('close_run')
        r.pop('scratch_code', None)
        r['ml'] = _t(cell('re_td_ml')) or _t(ex.get('M/L'))
        r['post'] = num(_t(cell('re_td_post')) or _t(ex.get('Post')), 0)
        r['run_at'] = _t(ex.get('Run'))
    return rows


def _place(v):
    m = re.match(r'\s*(\d+)', v or '')
    return int(m.group(1)) if m else 0


def chart(page):
    """A finished race: header, payouts, exotics, time and fractions, and the field in finish order."""
    d = parse(page)
    box = d.find(cls='rr_race')
    if box is None:
        return {'raceid': '', 'field': [], 'ok': False}
    rid = re.sub(r'\D', '', box.get('id') or '')
    chips = [{'k': next((c[8:] for c in ch.classes if c.startswith('rr_chip_') and c not in ('rr_chip_ty',)), ''),
              'text': _t(ch), 'title': ch.get('title') or ''} for ch in box.find_all(cls='rr_chip')]
    lines = [_t(x) for x in (box.find(cls='rr_lines').find_all(cls='rr_line') if box.find(cls='rr_lines') is not None else [])]
    tag = _t(box.find(cls='rr_tag'))
    top = []
    tt = box.find('table', cls='rr_top')
    if tt is not None:
        for tr in tt.find_all('tr'):
            tds = tr.kids('td')
            if len(tds) < 8:
                continue
            g = lambda c: _t(tr.find('td', cls=c))
            top.append({'pp': num(_t(tds[0]), 0), 'horse': _t(tds[1]), 'stable': g('rr_c_stable'),
                        'mine': tr.find(cls='rr_mine') is not None,
                        'win': g('rr_c_win'), 'place': g('rr_c_place'), 'show': g('rr_c_show'),
                        'fin': g('rr_c_topfin'), 'odds': g('rr_c_topodds')})
    field = []
    for t in box.find_all('table', cls='rr_table'):
        if t.has_class('rr_top'):
            continue
        for tr in t.find_all('tr'):
            hn = tr.find('td', cls='rr_hname')
            if hn is None:
                continue
            g = lambda c: _t(tr.find('td', cls=c))
            tog = tr.find(onclick=re.compile(r'rr_togglePPs\('))
            m = re.search(r"rr_togglePPs\('(\d+)'", tog.get('onclick') or '') if tog is not None else None
            hid = m.group(1) if m else ''
            ex = _expanded(box.by_id('rrrow_%s_%s' % (hid, rid))) if hid else {}
            lb = g('rr_c_lb')
            field.append({
                'id': hid, 'pp': num(_t(tr.find('td', cls='rr_pp')), 0), 'horse': _t(hn),
                'bred': g('rr_c_bred'), 'as': g('rr_c_as'), 'owner': g('rr_c_owner'),
                'mine': tr.find(cls='rr_mine') is not None,
                'jockey': g('rr_c_jockey'), 'sp': dotted(g('rr_c_sp')),
                'calls': [call_split(g('rr_c_call' + str(i))) for i in (1, 2, 3)],
                'lb': '' if lb.strip('- ') == '' else call_split('0 ' + lb)[1],
                'odds': g('rr_c_odds'), 'badges': _badges(tr.find('td', cls='rr_c_badges')),
                'sire': _t(ex.get('Sire')), 'finish': _place(_t(ex.get('Finish'))),
                'record': _t(ex.get('R / W')), 'itm': _t(ex.get('ITM%')), 'usd': _t(ex.get('USD')),
            })
    for i, f in enumerate(field):
        if not f['finish']:
            f['finish'] = i + 1                     # the field is listed in finish order
    pay = box.find(cls='rr_exotics')
    exotics = re.findall(r'([A-Za-z][A-Za-z ]*?)\s*:\s*(\$[\d,]+\.\d\d)', _t(pay)) if pay is not None else []
    tl = _t(box.find(cls='rr_timeline'))
    ft = re.search(r'Final Time\s*:\s*([\d:]+\s+\d+)', tl)
    fr = re.search(r'\(([^)]*?)fractions\s*-\s*([^)]*)\)', tl)
    lnk = lambda k: next((a.get('href') for a in box.find_all('a', href=re.compile(r'^/replay/viewer_%s/' % k))), '')
    return {
        'ok': True, 'raceid': rid,
        'track': _t(box.find(cls='rr_track')).replace(_t(box.find(cls='rr_trackcode')), '').strip(),
        'code': _t(box.find(cls='rr_trackcode')).strip('()'),
        'when': re.sub(r'\s*\|\s*Race ID.*$', '', _t(box.find(cls='rr_when'))),
        'chips': chips, 'lines': lines, 'tag': tag, 'top': top,
        'also_ran': re.sub(r'^Also ran:\s*', '', _t(box.find(cls='rr_alsoran'))),
        'exotics': [{'name': n.strip(), 'pays': v} for n, v in exotics],
        'time': dotted(ft.group(1)) if ft else '',
        'fractions': [dotted(x.strip()) for x in fr.group(2).split(',') if x.strip()] if fr else [],
        'frac_note': fr.group(1).strip() if fr else '',
        'replay_2d': lnk('2d'), 'replay_3d': lnk('3d'),
        'field': field,
    }



def _strip(h):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', h or ''))).replace('\xa0', ' ').strip()



def _odds(v):
    v = (v or '').strip().lower()
    if v in ('even', 'evn'):
        return 1.0
    m = re.match(r'^(\d+)\s*/\s*(\d+)$', v)
    if m and int(m.group(2)):
        return int(m.group(1)) / int(m.group(2))
    try:
        return float(v)
    except ValueError:
        return 999.0


def _json(page):
    try:
        j = json.loads(page)
    except (ValueError, TypeError):
        return None
    return j if isinstance(j, dict) else None


# ---------------------------------------------------------------- a race and its field
def race(page):
    d = parse(page)
    card = {}
    for c in d.find_all(cls='rl_race_card'):
        card[_t(c.find(cls='rl_race_card_label'))] = _t(c.find(cls='rl_race_card_value'))
    rid = re.sub(r'\D', '', _t(d.find(cls='rl_race_id')))
    field = []
    # an open race lists entries in race_upcoming_entries_table; a drawn race (posts out) in raceentries_table, with
    # racesdrawn_* cells, the post position, jockey, odds and sire as well (seen live Nov 24, race 5153861)
    t = d.find('table', cls='race_upcoming_entries_table')
    pre = 'race_upcoming_entries'
    if t is None:
        t, pre = d.find('table', cls='raceentries_table'), 'racesdrawn'
    if t is not None:
        for tr in t.find_all('tr'):
            tds = tr.kids('td')
            if len(tds) < 9:
                continue
            cell = lambda c: tr.find('td', cls=c)
            nm = cell(pre + '_horse_name')
            link = (nm.find('a', **{'data-open-horse': True}) if nm is not None else None) or tr.find(**{'data-open-horse': True})
            if nm is None and link is None:
                continue
            capper = cell(pre + '_col_capper')
            pp = cell('racesdrawn_post_position')
            field.append({
                'id': link.get('data-open-horse') if link is not None else '',
                'horse': _t(link) if link is not None else _t(nm),
                'post': num(_t(pp), 0) if pp is not None else 0,
                'bred': _t(cell(pre + '_col_bred')),
                'as': _t(cell(pre + '_col_as')),
                'owner': _t(cell(pre + '_col_owner')),
                'jockey': _t(cell(pre + '_col_jockey')),
                'r': num(_t(cell(pre + '_col_r')), 0),
                'w': num(_t(cell(pre + '_col_w')), 0),
                'itm': _t(cell(pre + '_col_im')),
                'usd': _t(cell(pre + '_col_usd')),
                'odds': _t(cell(pre + '_col_odds')),
                'sire': _t(cell(pre + '_col_sire')),
                'epnt': _t(cell(pre + '_col_epnt')),
                'badges': _badges(cell(pre + '_col_badges')),
                'capper': [x.get('title') for x in (capper.find_all() if capper is not None else []) if x.get('title')],
            })
    return {'raceid': rid, 'track': _t(d.find(cls='rl_race_track')), 'card': card, 'field': field}


# ---------------------------------------------------------------- breeding
def _attrs(tag):
    return {k: html.unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}


def find_sires(page):
    """Find a Sire list (50 a page): each sire's id, name, pedigree line, where he stands, seasons and share prices."""
    page = page or ''
    tot = re.search(r'([\d,]+)\s+sires', _strip(page[:3000]))
    out = []
    for seg in re.split(r'<tr class="hl_row"', page)[1:]:
        seg = seg.split('</tr>')[0]
        m = re.search(r"sd_onePager\('(\d+)',\s*'(\w*)'\)\">(.*?)</button>", seg, re.S)
        if not m:
            continue
        tds = re.findall(r'<td\b([^>]*)>(.*?)</td>', seg, re.S)
        cell = lambda i: _strip(tds[i][1]) if i < len(tds) else ''
        # sirecred_na and sirecred_x (shown as X) both mean that price is not offered: never a 0
        price = lambda i: (num(cell(i), None) if i < len(tds) and not re.search(r'sirecred_(na|x)\b', tds[i][0]) else None)
        ped = re.search(r'<div class="fs_ped">(.*?)</div>', seg, re.S)
        avail = re.findall(r'<span class="sireage sirestat_(\d)"[^>]*title="([^"]*)">([^<]*)</span>', tds[2][1] if len(tds) > 2 else '')
        out.append({'id': m.group(1), 'line': m.group(2) or 'S', 'name': _strip(m.group(3)),
                    'ped': _strip(ped.group(1)) if ped else '', 'loc': cell(1),
                    'avail': [{'on': a[0] == '1', 'title': html.unescape(a[1]), 'text': a[2]} for a in avail],
                    'sire_c': price(3), 'sire_p': price(4), 'dds_c': price(5), 'dds_p': price(6), 'seasons': cell(7)})
    nxt = re.search(r"fs_page\('(\d+)'\)[^>]*>\s*Next", page)
    prv = re.search(r"fs_page\('(\d+)'\)[^>]*>\s*(?:&lsaquo;|‹)?\s*Prev", page)
    return {'total': num(tot.group(1), 0) if tot else len(out), 'sires': out,
            'next': int(nxt.group(1)) if nxt else None, 'prev': int(prv.group(1)) if prv else None}


def _rows(table):
    """Plain text rows of a table with at least two cells (detail rows dropped)."""
    out = []
    for tr in table.find_all('tr'):
        cells = [_t(c) for c in tr.kids('th') + tr.kids('td')]
        cells = [c for c in cells if c not in ('▲', '▼')]
        if len(cells) >= 2:
            out.append(cells)
    return out


def sire_detail(page):
    """A sire's page: who he is, where he stands, share prices, runners by year, best runners, 4-generation pedigree."""
    d = parse(page or '')
    name = _t(d.find(cls='sd3_name'))
    tag = _t(d.find(cls='sd3_tagline')).replace('|', '·')
    counters = [_t(c) for c in d.find_all(cls='sd_counter')]
    prices = []
    m = d.find('table', cls='sd3_matrix')
    if m is not None:
        for r in _rows(m):
            prices.append([re.sub(r'\s*(Grab S|Grab DS|Grab DDS|Bid Now|Grab)\s*$', '', c).strip() for c in r])
    stats = _rows(d.find('table', cls='sd_stats')) if d.find('table', cls='sd_stats') is not None else []
    stats = [r for r in stats if not r[0].startswith('Rank ')]
    best = _rows(d.find('table', cls='sd_best')) if d.find('table', cls='sd_best') is not None else []
    best = [r for r in best if not r[0].startswith('Bred ')]
    ped, pedids = [], []
    t = d.find('table', cls='sd_ped_wrap4')
    if t is not None:
        cells = list(t.find_all(cls='sd_ped_cell')) or list(t.find_all('td'))
        ped = [_t(c) for c in cells]
        pedids = [_sire_link(c) for c in cells]              # the sire number of each name that has a sire page, '' for the rest
    return {'name': name, 'tagline': tag, 'counters': counters, 'limit': _t(d.find(cls='sd_limit')),
            'prices': prices, 'stats': stats, 'best': best, 'pedigree': ped, 'pedids': pedids}


def my_shares(page):
    d = parse(page or '')
    out = []
    t = d.find('table', cls='breeding_myshares_table')
    if t is None:
        return out
    for tr in t.find_all('tr'):
        a = tr.find('a', cls='breeding_myshares_sire_name')
        tds = tr.kids('td')
        if a is None or len(tds) < 10:
            continue
        img = lambda td: (td.find('img').get('alt') if td.find('img') is not None else '') if td is not None else ''
        mys = tds[5].find('a')
        out.append({'sireid': a.get('data-sireid') or '', 'name': _t(a), 'surf': img(tds[1]), 'dist': img(tds[2]),
                    'expiry': _t(tds[3]), 'elig': _t(tds[4]), 'mysire': _t(tds[5]),
                    'mysire_id': mys.get('data-sireid') if mys is not None else '', 'loc': _t(tds[6]),
                    'cost': num(_t(tds[7]), 0), 'pc': _t(tds[8]), 'use': _t(tds[9])})
    return out


def _drop_text(block, mid):
    """The site's own words in a mare's Disassociate box, less the opening question (which only names her)."""
    m = re.search(r'id="ml_disa_%s"[^>]*>\s*<div class="lz_bidbox_txt">(.*?)</div>' % mid, block, re.S)
    if not m:
        return ''
    t = ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', m.group(1))).split())
    t = re.sub(r'^Disassociate from .*?\?\s*', '', t)
    return re.sub(r'\s+([.,:;])', r'\1', t)[:600]


def my_mares(page):
    page = page or ''
    out = []
    for block in re.split(r'<tr data-msort-tie="', page)[1:]:
        mid = re.match(r'(\d+)"', block)
        seg = block.split('</tr>')[0]
        # hidden or not: the site says it in her second row ("Hidden: Yes/No"), and her button there is Hide (1) or Unhide (0)
        hid = re.search(r'expanded_label">Hidden</span>\s*<span class="stable_horse_list_expanded_value">\s*(Yes|No)\s*<', block)
        unhide = bool(mid and re.search(r"ml_hide\('%s',\s*0\)" % mid.group(1), block))
        name = re.search(r'data-open-horse="(\d+)"[^>]*>(.*?)</a>', seg, re.S)
        if not mid or not name:
            continue
        sire = re.search(r'class="pg_link ml_sirelink[^"]*"\s+data-sireid="(\d+)"[^>]*>(.*?)</a>', seg, re.S)
        sex = re.search(r'sd_sexchip[^>]*>([^<]*)<', seg)
        tds = re.findall(r'<td\b([^>]*)>(.*?)</td>', seg, re.S)
        cellc = lambda c: next((_strip(v) for a, v in tds if c in a), '')
        born = re.match(r'(\d{4})', _strip(sex.group(1)) if sex else '')
        out.append({'id': mid.group(1), 'name': _strip(name.group(2)),
                    'sire': _strip(sire.group(2)) if sire else '', 'sireid': sire.group(1) if sire else '',
                    'dam_sire': _strip((re.search(r'<span class="ml_parents">\s*&times;\s*(.*?)</span>', seg, re.S) or re.match('()', '')).group(1)),
                    'age': num(cellc('ml_num ml_t2'), 0), 'born': born.group(1) if born else '',
                    'hpot': cellc('data-sort="') if False else _strip((re.search(r'rt_band[^>]*>([^<]*)<', seg) or re.match('()', '')).group(1)),
                    'drt': num(cellc('ml_heat'), 0), 'foals': num(cellc('ml_foals'), 0),
                    'coowned': 'Co-owned' in seg, 'can_breed': "bd_open('%s')" % mid.group(1) in seg,
                    'hidden': (hid.group(1) == 'Yes') if hid else unhide,
                    # the site's own buttons in her second row: Hide or Unhide, and Disassociate with the site's warning under it
                    'can_hide': ("ml_hide('%s'" % mid.group(1)) in block,
                    'can_drop': ("ml_disaOpen('%s')" % mid.group(1)) in block,
                    'drop_text': _drop_text(block, mid.group(1)),
                    'badges': [{'title': html.unescape(t), 'img': img_url(u)} for t, u in re.findall(r'<img title="([^"]*)"\s+src="([^"]+)"', seg)]})
    return out


MARE_PAGES = 60                             # most pages of the mare list read for one player: 50 mares to a page, so 3,000 mares


def mare_pages(page):
    """How many pages of 50 the site's mare list runs to, and how many mares in all."""
    page = page or ''
    m = re.search(r'pg_pager_at">\s*page\s+\d+\s+of\s+(\d+)', page)
    t = re.search(r'id="ml_table"[^>]*data-total="(\d+)"', page)
    return {'pages': max(1, min(int(m.group(1)), MARE_PAGES)) if m else 1, 'total': int(t.group(1)) if t else None,
            'pages_in_all': int(m.group(1)) if m else 1}


def breed_form(page):
    """The Breed a Foal form: balances, this week's limits, my mares (with fee) and my shares for each line."""
    page = page or ''
    def options(sel_id):
        m = re.search(r'<select[^>]*id="%s"[^>]*>(.*?)</select>' % sel_id, page, re.S)
        out = []
        for tag, label in re.findall(r'<option\b([^>]*)>(.*?)</option>', m.group(1) if m else '', re.S):
            a = _attrs(tag)
            if not a.get('value'):
                continue
            out.append(dict(a, label=_strip(label)))
        return out
    mares = [{'id': o['value'], 'name': o.get('data-name', o['label']), 'label': o['label'],
              'fee': num(o.get('data-marecost', '0'), 0), 'first': o.get('data-first') == '1'}
             for o in options('bd_mare') if o['value'] != '0']
    def shares(sel):
        return [{'id': o['value'], 'sireid': o.get('data-sireid', ''), 'name': o.get('data-name', o['label']), 'label': o['label'],
                 'ages': o.get('data-agedigits', ''), 'cost': num(o.get('data-cost', '0'), 0), 'pc': o.get('data-pc', 'P'),
                 'locs': [(p.split('~')[0], (p.split('~') + [''])[1] or p.split('~')[0].upper()) for p in o.get('data-locs', '').split('|') if p.split('~')[0]]}
                for o in options(sel)]
    lim = [(_strip(a), _strip(b)) for a, b in re.findall(r'<span class="bd_lim pg_chip">(.*?)<b>(.*?)</b>', page, re.S)]
    lim_full = [_strip(x) for x in re.findall(r'<span class="bd_lim pg_chip">(.*?)</span>', page, re.S)]
    bal = lambda k: num(_strip((re.search(r'id="bd_%s"[^>]*>(.*?)<' % k, page, re.S) or re.match('()', '')).group(1)), 0)
    return {'credits': bal('credits'), 'points': bal('points'), 'limits': lim_full,
            'mares': mares, 's': shares('bd_slot_s'), 'ds': shares('bd_slot_ds'), 'dds': shares('bd_slot_dds')}


NAME_OK = re.compile(r"^(?!.*([ '.])\1)[A-Za-z][A-Za-z '.]{1,16}[A-Za-z.]$")


def breed_price(form, mareid, sid, pc, sexpref):
    """The site's own price rule (bd_price in its script)."""
    if mareid and mareid != '0':
        mare = next((m for m in form['mares'] if m['id'] == mareid), None)
        share = next((s for s in form['s'] if s['id'] == sid), None)
        if mare is None or share is None:
            return None
        sc = max(min(share['cost'], 1000), 50)
        if mare['first']:
            sc = min(sc, 100)
        sur = 2 * sc if pc == 'C' and share['pc'] == 'P' and not mare['first'] else 0
        return mare['fee'] + sc + sur
    return 250 if sexpref else 0


def breed_reply(page):
    j = _json(page)
    if j is None:
        return {'ok': False, 'unclear': True, 'message': 'The site sent an answer Derby Deck could not read. Check Breeding Recent on the site before trying again.'}
    return {'ok': str(j.get('bred')) == '1', 'message': str(j.get('message') or '')[:300], 'remaining': j.get('remaining')}


def _preview_ped(page):
    """The foal's five-generation chart from the site's preview page, in the shape of a horse page's pedigree: rows of
    cells {gen 1-5, span, name, year, note}, blank boxes kept so every name stays in its place. Empty when the page has
    no such chart (then only the plain rows are used)."""
    m = re.search(r'<table class="sd_ped_table sd_ped_wrap5">(.*?)</table>', page, re.S)
    rows = []
    for tr in re.findall(r'<tr>(.*?)</tr>', m.group(1) if m else '', re.S):
        cells = []
        for a, v in re.findall(r'<td\b([^>]*)>(.*?)</td>', tr, re.S):
            sp = re.search(r'rowspan="(\d+)"', a)
            gen = {16: 1, 8: 2, 4: 3, 2: 4, 1: 5}.get(int(sp.group(1)) if sp else 1, 0)
            if not gen:
                return []                              # not the chart we know: say nothing rather than guess
            yr = re.search(r'<span class="sd_ped_yr">\s*\(?(\d{4})\)?\s*</span>', v)
            dupe = re.search(r'<span class="sd_ped_dupe[^"]*"[^>]*>(.*?)</span>', v, re.S)
            chef = re.search(r'<span class="dsg_ctag"[^>]*>([BICSP](?:/[BICSP])?)</span>', v)
            cells.append({'gen': gen, 'span': int(sp.group(1)) if sp else 1, 'name': _strip(re.split(r'<span', v)[0])[:60],
                          'year': yr.group(1) if yr else '', 'note': _strip(dupe.group(1))[:20] if dupe else '',
                          'chef': chef.group(1) if chef else ''})
        if cells:
            rows.append(cells)
    return rows if len(rows) == 32 and sum(len(r) for r in rows) == 62 else []


def dosage(page):
    """The foal's dosage from the site's preview (its "Dosage of this foal" box): DI, CD, the profile DP (Brilliant,
    Intermediate, Classic, Solid, Professional), the points and the chefs-de-race behind them. None when the page has
    no such box, and a field left empty when it is not there in the shape we know: never a guess."""
    m = re.search(r'<details class="dsg_box"[^>]*>(.*?)</details>', page or '', re.S)
    if not m:
        return None
    box = m.group(1).replace('&minus;', '-').replace('\u2212', '-')
    def num(k):
        v = re.search(r'<span class="dsg_k">' + k + r'</span>\s*([^<]+)</span>', box)
        return v.group(1).strip() if v else ''
    di, cd, dp, pts = num('DI'), num('CD'), num('DP'), num('Points')
    di = di if re.fullmatch(r'\d+(\.\d+)?|inf|\u221e|&infin;', di, re.I) else ''
    cd = cd if re.fullmatch(r'[+-]?\d+(\.\d+)?', cd) else ''
    dp = dp if re.fullmatch(r'\d+(-\d+){4}', dp) else ''
    pts = pts if re.fullmatch(r'\d+', pts) else ''
    chefs = []
    for title, name, cat in re.findall(r'<span class="dsg_chef"(?: title="([^"]*)")?>(.*?)<span class="dsg_cat">(.*?)</span>', box, re.S):
        c = _strip(cat)
        if re.fullmatch(r'[BICSP](/[BICSP])?', c):
            chefs.append({'name': _strip(name)[:60], 'cat': c, 'why': html.unescape(title or '').strip()[:120]})
    if not (di or cd or dp):
        return None
    return {'di': di, 'cd': cd, 'dp': dp, 'points': pts, 'chefs': chefs[:30]}


def preview(page):
    """The site's pedigree preview: the names in it, generation by generation, as plain text rows (what the table shows),
    and, when the page has it, the five-generation chart as `ped` (what the phone draws)."""
    d = parse(page or '')
    t = d.find('table')
    rows = []
    if t is not None:
        for tr in t.find_all('tr'):
            cells = [_t(c) for c in tr.kids('td') if _t(c)]
            if cells:
                rows.append(cells)
    return {'rows': rows, 'text': '' if rows else _t(d)[:300], 'ped': _preview_ped(page or ''), 'dosage': dosage(page or '')}


# ---------------------------------------------------------------- auctions
def auctions(page):
    """The auction list: each auction with its horse, current bid, lowest next bid and close time; my g-cards."""
    page = page or ''
    cards = re.search(r'id="auc_mycards"[^>]*>([^<]*)', page)
    out = []
    for seg in re.split(r'<tr class="au_row[^"]*" id="auc_mainrow_', page)[1:]:
        aid = re.match(r'(\d+)"', seg)
        if not aid:
            continue
        a = aid.group(1)
        body = re.split(r'<tr class="au_row', seg)[0]
        main = body.split('</tr>')[0]
        tds = {k: v for k, v in re.findall(r'<td class="auc_td_(\w+)[^"]*"[^>]*>(.*?)</td>', main, re.S)}
        # the name was a <span>; since Nov 30 it is a link, <a class="pg_key pg_name au_hname" ...> (the mat showed no name)
        name = re.search(r'<(span|a) class="pg_key pg_name[^"]*"[^>]*>(.*?)</\1>', main, re.S)
        hid = re.search(r'data-open-horse="(\d+)"', main)
        age = re.search(r'au_age">([^<]*)<', tds.get('as', ''))
        sex = re.search(r'rtg_sexbadge[^>]*>([^<]*)<', tds.get('as', ''))
        mn = re.search(r'id="auc_minnext_%s">([^<]*)<' % a, body)
        out.append({'aucid': a, 'horse': _strip(name.group(2)) if name else '', 'horse_id': hid.group(1) if hid else '',
                    'bred': _strip(tds.get('tag', '')), 'age': _strip(age.group(1)) if age else '', 'sex': _strip(sex.group(1)) if sex else '',
                    'r': num(_strip(tds.get('r', '')), 0), 'w': num(_strip(tds.get('w', '')), 0), 'sire': _strip(tds.get('sire', '')),
                    'badges': [{'title': html.unescape(t), 'img': img_url(re.sub(r'^\./', '/', u))} for u, t in re.findall(r'<img src="([^"]+)"\s+title="([^"]*)"', tds.get('badge', ''))],
                    'form': [html.unescape(t) for t in re.findall(r"title='([^']*)'", tds.get('form', ''))],
                    'seller': _strip(tds.get('owner', '')), 'high': _strip(tds.get('hibidder', '')),
                    'bids': num(_strip(tds.get('bids', '')), 0), 'bid': num(_strip(re.sub(r'<span class="au_bidmax".*?</span>', '', re.sub(r'<a\b.*?</a>', '', tds.get('bid', ''), flags=re.S), flags=re.S)), 0),
                    'mymax': num(_strip((re.search(r'<span class="au_bidmax"[^>]*>(.*?)</span>', tds.get('bid', ''), re.S) or re.match('()', '')).group(1)).strip('()'), None),   # my maximum, "(1)" after the bid (Nov 30: it was read as part of the bid, 1(1) -> 11)
                    'closes': _strip(tds.get('closes', '')), 'can_bid': 'aucCards_toggleBid' in main and mn is not None,
                    'minnext': num(mn.group(1), 0) if mn else 0})
    nxt = re.search(r'page=(\d+)&amp;listonly=1">Next', page)        # the site lists lots a page at a time; Next names the next one
    return {'cards': num(_strip(cards.group(1)), None) if cards else None, 'auctions': out, 'next': int(nxt.group(1)) if nxt else None,
            'empty': _strip(page)[:0] if out else ('You have not bid on anything.' if 'not bid on anything' in page else '')}


def bid_reply(page):
    j = _json(page)
    if j is None:
        return {'ok': False, 'unclear': True, 'message': 'The site sent an answer Derby Deck could not read. Check My bids on the site before bidding again.'}
    d = j.get('data') if isinstance(j.get('data'), dict) else {}
    reason = str(d.get('reason') or '')
    return {'ok': j.get('status') == 'success' and reason in ('', 'ok'), 'placed': j.get('status') == 'success',
            'reason': reason, 'message': str(j.get('message') or '')[:300],
            'minnext': num(str(d.get('minnext', '')), 0) or None, 'balance': d.get('balance')}


def horse_search(page):
    """The site's Horse Search (Misc > Horse Search): horses whose name starts with what was typed, or one by number.
    Each row: site number, name, the horse's own badges, sex, age, status, starts, wins, ITM, earnings, owner, sire, dam."""
    page = page or ''
    out = []
    for seg in re.split(r'<tr class="hsr_row"', page)[1:]:
        hid = re.search(r'data-open-horse="(\d{9,12})"[^>]*>(.*?)</a>', seg, re.S)
        if not hid:
            continue
        main = seg.split('</tr>')[0]
        tds = re.findall(r'<td\b[^>]*>(.*?)</td>', main, re.S)
        cell = lambda i: _strip(tds[i]) if len(tds) > i else ''
        sex = re.search(r'rtg_sexbadge[^>]*>([^<]*)<', main)
        st = re.search(r'hsr_st\b[^>]*>([^<]*)<', main)
        info = {_strip(l): _strip(v) for l, v in re.findall(r'expanded_label[^>]*>(.*?)</span>\s*<span class="stable_horse_list_expanded_value[^"]*">(.*?)</span>', seg, re.S)}
        out.append({'id': hid.group(1), 'name': _strip(hid.group(2)),
                    'badges': [{'title': html.unescape(t)} for t in re.findall(r'<img title="([^"]*)"', tds[2] if len(tds) > 2 else '')],
                    'sex': _strip(sex.group(1)) if sex else '', 'age': num(cell(4), 0), 'status': _strip(st.group(1)) if st else '',
                    'starts': num(cell(6), 0), 'wins': num(cell(7), 0), 'itm': cell(8), 'usd': num(cell(9), 0), 'owner': cell(10),
                    'sire': info.get('Sire', ''), 'dam': info.get('Dam', '')})
    nxt = re.search(r"hsr_search\((\d+)\)[^>]*>\s*Next", page)
    sub = re.search(r'(\d[\d,]*)\s+horses?\s+start', _strip(page))
    return {'horses': out, 'next': int(nxt.group(1)) if nxt else None, 'total': num(sub.group(1), None) if sub else None}


def stable_search(page):
    """The site's Player Search (Misc > Player Search, ratings/stable_search.py): master stables whose name starts with
    what was typed. Each row: the stable's name, whether it is the player's own, its racing circuit when the page
    shows one, and the site's own columns (Horses, Starts, Wins, Win %, Earned, Last seen, Since), read by their
    headings so a moved column is not misread. A changed page gives an empty list, never a guess."""
    page = page or ''
    heads = [re.sub(r'\s+', ' ', _strip(re.sub(r'<span[^>]*stable-sort-arrow[^>]*>.*?</span>', '', h, flags=re.S))).strip().lower()
             for h in re.findall(r'<th\b[^>]*>(.*?)</th>', page.split('</thead>')[0], re.S)] if '</thead>' in page else []
    col = {h: i for i, h in enumerate(heads)}
    out = []
    for m in re.finditer(r'<tr class="([^"]*\bss_row\b[^"]*)"[^>]*>(.*?)</tr>', page, re.S):
        seg = m.group(2)
        name = re.search(r'data-rtg-stable="([^"]+)"', seg)
        tds = re.findall(r'<td\b[^>]*>(.*?)</td>', seg, re.S)
        if not name or not tds:
            continue
        cell = lambda h: _strip(tds[col[h]]) if h in col and col[h] < len(tds) else ''
        circ = re.search(r'<div class="[^"]*\bss_rz\b[^"]*">(.*?)</div>', seg, re.S)
        out.append({'name': html.unescape(name.group(1)).strip(), 'mine': 'ss_row_mine' in m.group(1).split(),
                    'circuit': _strip(circ.group(1)) if circ else '',
                    'horses': num(cell('horses'), None), 'starts': num(cell('starts'), None), 'wins': num(cell('wins'), None),
                    'win_pct': cell('win %'), 'earned': cell('earned'), 'last_seen': cell('last seen'), 'since': cell('since')})
    tot = re.search(r'(\d[\d,]*)\s+stables?\s+matching', _strip(page))
    nxt = re.search(r'<a\b[^>]*js-loadhere[^>]*\bpage=(\d+)[^>]*>\s*Next', page)
    return {'stables': out, 'total': num(tot.group(1), None) if tot else None, 'next': int(nxt.group(1)) if nxt else None}


EOY_SECS = {'Lifetime record': 'life', 'Lifetime earnings': 'life_usd', 'Season record': 'season', 'All stakes wins / ITM': 'stk', 'Breeder': 'breeder'}


def eoy_list(page):
    """The site's EOY Rating list (Misc > EOY Rating): the season's top horses in one division, ranked by stakes money.
    Each row: rank, site number, name, owner, sire, damsire, sex, age, graded wins and in-the-money finishes, stakes
    money, and from the row's detail panel the lifetime record and earnings, the season record and all stakes wins.
    A changed page gives an empty list, never a guess."""
    page = page or ''
    out = []
    cell = lambda seg, c: _strip((re.search(r'<td class="[^"]*\b%s\b[^"]*">(.*?)</td>' % c, seg, re.S) or re.match('()', '')).group(1))
    intn = lambda v: int(v) if str(v).isdigit() else 0
    money = lambda v: int(re.sub(r'[^\d]', '', v)) if re.search(r'\d', v or '') else None
    for seg in re.split(r'<tr class="eoy_row"', page)[1:]:
        hid = re.search(r'data-open-horse="(\d{9,12})"', seg)
        name = re.search(r'<span class="[^"]*\beoy_name\b[^"]*">(.*?)</span>', seg, re.S)
        if not hid or not name:
            continue
        own = re.search(r'data-rtg-player="([^"]*)"', seg)
        secs = {_strip(l): _strip(v) for l, v in re.findall(r'<span class="eoy_x_lab[^"]*">(.*?)</span>\s*<span class="eoy_x_n[^"]*">(.*?)</span>\s*</div>', seg, re.S)}
        row = {'rank': intn(cell(seg, 'eoy_c_rank')), 'id': hid.group(1), 'name': _strip(name.group(1)),
               'owner': html.unescape(own.group(1)) if own else '', 'sire': cell(seg, 'eoy_c_sire'), 'damsire': cell(seg, 'eoy_c_damsire'),
               'sex': cell(seg, 'eoy_c_sex'), 'age': intn(cell(seg, 'eoy_c_age')), 'usd': money(cell(seg, 'eoy_c_money'))}
        for k in ('g1', 'g2', 'g3'):
            row[k], row[k + 'i'] = intn(cell(seg, 'eoy_c_' + k)), intn(cell(seg, 'eoy_c_%sitm' % k))
        for lab, k in EOY_SECS.items():
            row[k] = secs.get(lab, '')
        rec = lambda v: [int(x) for x in re.findall(r'\d+', v)][:4]
        lr, sr, st = rec(row['life']), re.match(r'\s*(\d+)\s+starts?,\s*(\d+)-(\d+)-(\d+)', row['season']), re.match(r'\s*(\d+)\s*/\s*(\d+)', row['stk'])
        row['life'] = lr if len(lr) == 4 else None
        row['season'] = [int(x) for x in sr.groups()] if sr else None
        row['life_usd'] = money(row['life_usd'])
        row['stk'], row['stki'] = (int(st.group(1)), int(st.group(2))) if st else (0, 0)
        out.append(row)
    title = re.search(r'<h3 class="pg_card_title">(.*?)</h3>', page, re.S)
    sub = re.search(r'<span class="pg_muted">(.*?)</span>', page, re.S)
    return {'rows': out, 'season': _strip(title.group(1)) if title else '',
            'label': re.sub(r'\s*·\s*ranked by.*$', '', _strip(sub.group(1))) if sub else ''}


def yaps(page):
    """The site's Yaps (yaps/yaps.py): short posts from the game team and the Black Type Bugler crew, newest first.
    Each: who, whether the site marks them SysOp, the game-time stamp, the text, and when it expires if it says.
    The id is made from who, when and the text, so the same yap always has the same id. A changed page gives none."""
    import hashlib
    out = []
    for r in parse(page or '').find_all('article', cls='yap_row'):
        who, st, body = _t(r.find(cls='yap_who')), r.find('time', cls='yap_stamp'), r.find(cls='yap_body')
        at = _t(st)
        text = re.sub(r'\s+', ' ', re.sub(r'([.!?])(?=[A-Z])', r'\1 ', body.text('') if body is not None else '')).strip()
        if not who or not re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d$', at) or not text:
            continue
        ex = r.find(cls='yap_expin')
        exp = re.sub(r'^Expires\s+|\s*\(game time\)$', '', (ex.attrs.get('title', '') if ex is not None else '')).strip()
        out.append({'id': hashlib.sha1(('%s|%s|%s' % (who, at, text[:120])).encode('utf-8')).hexdigest()[:12],
                    'who': who, 'sysop': r.find(cls='yap_badge_sysop') is not None, 'at': at, 'text': text[:600],
                    'expires': exp if re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d$', exp) else ''})
    return out[:60]


def residency_log(page):
    """The site's Residency log (Misc > Residencies > Residency log, residency/residency_log.py), as the site showed it
    on Dec 5 2026: every residency declaration, approval and mark, newest first. Each event: when (game clock, US
    Eastern), the residency, the stable it was about, what happened and its detail line, the backing change, and who did
    it. The id is made from those, so the same event always has the same id. Also the residency list from the page's
    filter. A changed page gives no events, never a guess."""
    import hashlib
    page = page or ''
    tbl = re.search(r'<table\b[^>]*\brzl_table\b[^>]*>(.*?)</table>', page, re.S)
    out = []
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>', tbl.group(1) if tbl else '', re.S):
        cells = {}
        for cls, body in re.findall(r'<td class="([^"]*)"[^>]*>(.*?)</td>', tr, re.S):
            k = next((c[6:] for c in cls.split() if c.startswith('rzl_c_')), '')
            if k and k not in cells:
                cells[k] = body
        at = _strip(cells.get('when', ''))
        what = re.search(r'<span class="rzl_what\s*([^"]*)">(.*?)</span>', cells.get('what', ''), re.S)
        if not re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d$', at) or not what:
            continue
        rez = re.search(r'data-rez="(\d+)"', cells.get('rez', ''))
        det = re.search(r'<div class="rzl_dim">(.*?)</div>', cells.get('what', ''), re.S)
        tone = what.group(1).strip()
        ev = {'at': at, 'rez': _strip(cells.get('rez', ''))[:80], 'rez_id': rez.group(1) if rez else '',
              'stable': _strip(cells.get('sup', ''))[:40], 'what': _strip(what.group(2))[:80],
              'tone': 'good' if 'rzl_good' in tone else 'bad' if 'rzl_bad' in tone else '',
              'detail': _strip(det.group(1))[:300] if det else '', 'backing': _strip(cells.get('back', ''))[:80],
              'by': _strip(cells.get('by', ''))[:40]}
        ev['id'] = hashlib.sha1('|'.join(ev[k] for k in ('at', 'rez', 'stable', 'what', 'detail', 'by')).encode('utf-8')).hexdigest()[:12]
        out.append(ev)
    sel = re.search(r'<select[^>]*name="rzl_rez"[^>]*>(.*?)</select>', page, re.S)
    rezs = []
    for v, lab in re.findall(r'<option value="(\d+)"[^>]*>(.*?)</option>', sel.group(1) if sel else '', re.S):
        lab = _strip(lab); m = re.match(r'^(.*?)\s*\((rez_[\w-]+)\)$', lab)
        if v != '0' and lab:
            rezs.append({'id': v, 'name': (m.group(1) if m else lab)[:80], 'code': m.group(2) if m else ''})
    cnt = re.search(r'(\d[\d,]*)\s+events?\b', _strip(page[:20000] if not tbl else page[:tbl.start()]))
    return {'events': out[:400], 'residencies': rezs[:60], 'total': num(cnt.group(1), None) if cnt else None}


def price_window(read, pages, key, lo, hi, desc=True, start=None, budget=8):
    """Sires priced lo..hi from a list the site sorts by that price (50 a page), reading as few pages as it can.

    read(page) -> list of sires on that page, key(sire) -> price or None (not offered: sorted after every price).
    pages: how many pages the list has. start: carry on from this page (a "show more"), else find where the range
    begins by halving (about 7 reads for 3,000 sires). budget: most pages read in this call.
    Returns {'sires', 'next' (page to carry on from, or None), 'reads'}."""
    reads = [0]
    def get(p):
        reads[0] += 1
        return read(p)
    def past_start(v):          # this price is at or after the start of the range, in the list's order
        return v is None or (v <= hi if desc else v >= lo)
    def past_end(v):            # this price comes after the range has ended
        return v is None or (v < lo if desc else v > hi)
    if pages <= 0:
        return {'sires': [], 'next': None, 'reads': 0}
    if start is None:
        a, b, first = 0, pages - 1, pages - 1
        while a <= b:           # the first page whose last sire is at or past the start of the range
            m = (a + b) // 2
            rows = get(m)
            if not rows or past_start(key(rows[-1])):
                first, b = m, m - 1
            else:
                a = m + 1
        start = first
    out, p, n = [], start, 0         # n: pages read for the list itself (the halving reads above are cached, so start is cheap)
    while p < pages:
        rows = get(p); n += 1
        out += [x for x in rows if key(x) is not None and lo <= key(x) <= hi]
        if not rows or past_end(key(rows[-1])):
            return {'sires': out, 'next': None, 'reads': reads[0]}
        p += 1
        if n >= budget and p < pages:
            return {'sires': out, 'next': p, 'reads': reads[0]}
    return {'sires': out, 'next': None, 'reads': reads[0]}


def race_pick(j):
    """The site's Train and Buy Race answer (horse_eligibility_get.py, buyrace=1) cut down to what the Deck's picker uses:
    tracks with their race types, surfaces, conditions and claim tags; ages; distances; the price rules and the balances.
    Only known keys, as plain numbers and short strings, so nothing else from the page reaches the browser."""
    d = j.get('data') if isinstance(j, dict) else None
    d = d if isinstance(d, dict) else {}
    def n(v, default=0):
        try:
            f = float(v)
            return f if f == f and abs(f) < 1e9 else default
        except (TypeError, ValueError):
            return default
    def i(v):
        return int(n(v))
    def t(v, cap=60):
        return str(v if v is not None else '')[:cap]
    tracks = []
    for tr in (d.get('eligible_tracks') or [])[:200]:
        if not isinstance(tr, dict):
            continue
        rts = []
        for rt in (tr.get('racetypes') or [])[:20]:
            if not isinstance(rt, dict) or not t(rt.get('racetype'), 6):
                continue
            rts.append({'racetype': t(rt.get('racetype'), 6), 'rt_id': i(rt.get('rt_id')), 'factor_cost': n(rt.get('factor_cost'), 1),
                        'surfaces': [x for x in (rt.get('surfaces') or []) if x in ('D', 'T', 'P')],
                        'locals': 1 if rt.get('locals') else 0,
                        'conds': [{'id': i(c.get('id')), 'desc': t(c.get('desc'), 40), 'factor_cost': n(c.get('factor_cost'), 1),
                                   'lxc': t(c.get('lxc'), 4), 'wins': i(c.get('wins'))} for c in (rt.get('eligible_conds') or [])[:60] if isinstance(c, dict)],
                        'tags': [{'id': i(g.get('id')), 'tag': i(g.get('tag'))} for g in (rt.get('eligible_tags') or [])[:60] if isinstance(g, dict)]})
        tracks.append({'track_id': i(tr.get('track_id')), 'name': t(tr.get('track_name')), 'code': t(tr.get('track_code'), 8),
                       'region': i(tr.get('id_region')), 'factor_cost': n(tr.get('factor_cost'), 1),
                       'locals': t(tr.get('track_restrictions_local'), 400).lower(), 'racetypes': rts})
    pr = (d.get('myJSON') or [{}])
    pr = pr[0] if isinstance(pr, list) and pr and isinstance(pr[0], dict) else {}
    def week(w):
        return {'limit': i(w.get('limit')), 'left': i(w.get('left')), 'unlimited': i(w.get('unlimited')),
                'week_start': t(w.get('week_start'), 10), 'week_end': t(w.get('week_end'), 10)} if isinstance(w, dict) else None
    prof = {'base_cost': n(pr.get('base_cost'), 20) or 20, 'cost_min': n(pr.get('cost_min'), 15) or 15, 'cost_max': n(pr.get('cost_max'), 100) or 100,
            'local_factor_cost': n(pr.get('local_factor_cost'), 1.5) or 1.5, 'days_out_factor': pr.get('days_out_factor'),
            'days_out': i(pr.get('days_out')), 'card_factor': n(pr.get('card_factor'), 1) or 1,
            'cards_have': i(pr.get('cards_have')), 'credits_have': i(pr.get('credits_have')),
            'pay_currency': t(pr.get('pay_currency'), 10), 'status': t(pr.get('status'), 20), 'message': t(pr.get('message'), 300),
            'cards_week': week(pr.get('cards_week')), 'credits_week': week(pr.get('credits_week'))}
    dof = prof['days_out_factor']
    prof['days_out_factor'] = n(dof, None) if dof not in (None, '') else None
    return {'tracks': tracks,
            'ages': [{'id': i(a.get('id')), 'age': t(a.get('race_age'), 10), 'factor_cost': n(a.get('factor_cost'), 1)} for a in (d.get('eligible_ages') or [])[:20] if isinstance(a, dict)],
            'dists': [{'id': i(x.get('dist_id')), 'dist': t(x.get('dist'), 8)} for x in (d.get('eligible_dists') or [])[:60] if isinstance(x, dict)],
            'profile': prof}



ACC_TIERS = ('a', 'b', 'c', 'd', 'e', 'f', 'g')


def account_tiers(page):
    """The Sire cards box on the account page (account/acc.py): how many cards of each tier, A (Classic) to G (Common,
    the g-cards). [{'tier': 'a'..'g', 'name', 'n'}]; a changed page gives []."""
    out = []
    for c in parse(page or '').find_all(cls='acc_cardmatrix_cell'):
        tier = next((k[-1] for k in c.classes if re.match(r'^acc_cardtier_[a-g]$', k)), '')
        n = num(_t(c.find(cls='acc_cardmatrix_count')))
        name = re.sub(r'\s*g-card$', '', _t(c.find(cls='acc_cardmatrix_label')), flags=re.I).strip()
        if tier and n is not None and name:
            out.append({'tier': tier, 'name': name[:20], 'n': int(n)})
    return out if len(out) == len({x['tier'] for x in out}) else []


def sire_cards_waiting(page):
    """The Waiting to be redeemed panel on Breeding > My Sire Cards (breeding/sire_cards.py), as the site showed it on
    Dec 5 2026: one row per card letter with how many wait and when the oldest expires, and one Redeem all button
    (js-sc-claim, data-tier 0). {'rows': [{'tier', 'n', 'expires', 'left'}], 'total', 'can'}. A page without the panel or
    the button gives no rows and can False; a page that is not the sire cards page at all gives None."""
    page = page or ''
    if 'sc_' not in page or not re.search(r'My Sire Cards|sc_panel', page):
        return None
    pan = re.search(r'<div class="sc_panel sc_panel_unclaimed\b.*?</table>', page, re.S)
    rows = []
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>', pan.group(0) if pan else '', re.S):
        let = re.search(r'class="sc_cardletter[^"]*">\s*([A-Ga-g])\s*<', tr)
        tds = re.findall(r'<td\b[^>]*>(.*?)</td>', tr, re.S)
        if not let or len(tds) < 3:
            continue
        n = num(_strip(tds[1]), None)
        exp = re.search(r'(\d{4}-\d\d-\d\d)', tds[2])
        left = re.search(r'(\d+)\s+days?\s+left', _strip(tds[2]))
        if n is None:
            continue
        rows.append({'tier': let.group(1).lower(), 'n': int(n), 'expires': exp.group(1) if exp else '', 'left': int(left.group(1)) if left else None})
    btn = re.search(r'<button\b[^>]*\bjs-sc-claim\b[^>]*>(.*?)</button>', page, re.S)
    can = bool(btn) and 'disabled' not in btn.group(0)[:btn.group(0).find('>')]
    shown = num((re.search(r'(\d[\d,]*)', _strip(btn.group(1))) or re.match('()', '')).group(1), None) if btn else None
    total = int(shown) if shown is not None else sum(r['n'] for r in rows)
    return {'rows': rows, 'total': total if (rows or can) else 0, 'can': can and total > 0}


def sire_cards_reply(page):
    j = _json(page)
    if j is None:
        return {'ok': False, 'unclear': True, 'message': 'The site sent an answer Derby Deck could not read. Look at My Sire Cards on the site before trying again.'}
    return {'ok': bool(j.get('ok')) and str(j.get('ok')) not in ('0', 'false', 'False'), 'message': _strip(str(j.get('message') or ''))[:300]}


def account_history(page):
    """One History tab from the account page (account/acc_history.py, tab cards | credits | points). The summary line
    as label/value pairs, and the rows, newest first: when (game time), what, detail, change (a whole number), card
    (tier letter on the Cards tab), status, and the race id when the row names one. A changed page gives no rows."""
    d = parse(page or '')
    sm = d.find(cls='acch_sum')
    summary = []
    if sm is not None:
        for sp in sm.children if hasattr(sm, 'children') else []:
            if getattr(sp, 'tag', '') != 'span':
                continue
            b = sp.find('b')
            if b is None:
                continue
            mu = sp.find(cls='pg_muted')
            note = _t(mu).strip()
            lab = re.sub(r'\s+', ' ', sp.text(' ').replace(b.text(), '', 1).replace(note, '', 1) if note else sp.text(' ').replace(b.text(), '', 1)).strip()
            summary.append({'label': lab[:60], 'value': b.text().replace('\u2212', '-').strip()[:20], 'note': note.strip('() ')[:60]})
    rows = []
    for tr in d.find_all('tr'):
        w, wh = tr.find(cls='acch_when'), tr.find(cls='acch_what')
        when = _t(w).strip()
        if wh is None or not re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d$', when):
            continue
        what, det = _t(wh.find(cls='pg_key')).strip(), _t(wh.find(cls='acch_detail')).strip()
        ch = tr.find(cls='pg_num')
        cv = re.sub(r'[^\d\-+]', '', _t(ch).replace('\u2212', '-'))
        if not what or not re.match(r'^[+\-]?\d+$', cv):
            continue
        card = _t(tr.find(cls='acch_tier')).strip().lower()
        st = tr.find(cls='acch_c_status')
        rid = re.search(r'race (\d{5,9})\b', det)
        rows.append({'when': when, 'what': what[:60], 'detail': det[:140], 'change': int(cv),
                     'card': card if card in ACC_TIERS else '', 'status': _t(st).strip()[:20], 'race': rid.group(1) if rid else ''})
    return {'summary': summary[:4], 'rows': rows[:600]}


def recent_breedings(page):
    """The site's Recent Breedings list (breeding/breeding_recent.py): the last 7 days, plus any still waiting.
    Each row: when, the foal (and its horse id once foaled), sex, S / DS / DDS with sire ids, the dam (or Scratch Bred),
    what it was paid with, the status word and the site's message. A changed page gives an empty list."""
    d = parse(page or '')
    t = d.find('table', cls='br_table')
    out = []
    if t is None:
        return {'rows': out, 'days': None}
    for tr in t.find_all('tr'):
        tds = tr.kids('td')
        if len(tds) < 5:
            continue
        b = tds[1].find(cls='pg_name')
        hid = (b.get('data-open-horse') or '') if b is not None else ''
        ped = {}
        dam = ''
        for r in tds[2].find_all(cls='br_ped_row'):
            lab = _t(r.find(cls='br_ped_lab')).strip().upper()
            if 'br_dam' in r.classes:
                dam = ' '.join(_t(r).split())[len('Dam'):].strip() if _t(r).strip().lower().startswith('dam') else _t(r).strip()
                continue
            a = r.find(cls='js-sire-open')
            if lab in ('S', 'DS', 'DDS') and a is not None:
                sid = a.get('data-sireid') or ''
                ped[lab] = {'name': _t(a).strip(), 'id': sid if re.fullmatch(r'\d{1,12}', sid) else '',
                            'line': a.get('data-line') if a.get('data-line') in ('S', 'D', 'G') else 'S'}
        chip = tds[4].find(cls='br_chip')
        kind = ''
        if chip is not None:
            for c in chip.classes:
                if c.startswith('br_chip_'):
                    kind = c[len('br_chip_'):]
        cost = ' '.join(_t(tds[3]).split())
        out.append({'ago': _t(tds[0].find(cls='br_ago')).strip(), 'when': ' '.join(_t(tds[0].find(cls='br_exact')).split()),
                    'foal': _t(b).strip() if b is not None else '', 'hid': hid if re.fullmatch(r'\d{6,14}', hid) else '',
                    'sex': _t(tds[1].find(cls='br_sexchip')).strip()[:2], 's': ped.get('S'), 'ds': ped.get('DS'), 'dds': ped.get('DDS'),
                    'dam': '' if dam.lower() == 'scratch bred' else dam, 'scratch': dam.lower() == 'scratch bred',
                    'paid': '' if cost in ('—', '-', '') else cost, 'status': _t(chip).strip() if chip is not None else '',
                    'kind': re.sub(r'[^a-z]', '', kind)[:12], 'msg': ' '.join(_t(tds[4].find(cls='br_msg')).split())})
    m = re.search(r'last\s+(\d+)\s+days', _t(d.find(cls='br_sub')))
    return {'rows': out, 'days': int(m.group(1)) if m else None}
