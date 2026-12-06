"""Saves what rc.derbyfever.com sends for your mare lists, so Derby Deck can be matched to how the site marks
hidden (or inactive) mares.

Uses Derby Deck's saved login (or asks; the password is hidden, never printed or saved). Reads only, five pages:
My Unhidden Mares, My Hidden Mares, All My Mares (first page of each), the second page of All My Mares if there
is one, and the Breed a Foal form. Nothing is hidden, unhidden, bought or bred.
Writes the pages to data\\samples\\ (the data folder is never copied to GitHub) and prints a short summary.
"""
import getpass, os, re, sys, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from barn.site import Site
from barn import readers as R

OUT = os.path.join(HERE, 'data', 'samples')
BODY = {'page': '0', 'status': 'O', 'name': '', 'sirename': '', 'days': '', 'hpot': '', 'drt': '', 'cur': '', 'sort': '', 'mom': '', 'bred': '', 'lease': ''}
WORDS = ('hidden', 'unhide', 'inactive', 'deactivat', 'reactivat', 'retired')


def plain(html):
    return re.sub(r'\s+', ' ', re.sub(r'(?s)<[^>]*>', ' ', re.sub(r'(?is)<(script|style)\b.*?</\1\s*>', ' ', html))).strip()


def describe(name, page):
    """A few lines about one saved mare list: sizes, what the status box offers, and how its rows are marked."""
    rows = re.split(r'<tr data-msort-tie="', page)[1:]
    pg = R.mare_pages(page)
    try:
        mares = R.my_mares(page)
    except Exception as e:                      # a changed page must not stop the save
        mares = []
        print('      (Derby Deck could not read the rows: %s)' % type(e).__name__)
    print('  ok  %-22s %7d bytes | %d rows read as %d mares | site says %s in all, %s page(s)'
          % (name, len(page), len(rows), len(mares), pg.get('total'), pg.get('pages')))
    sel = re.search(r'(?is)<select[^>]*id="ml_status"[^>]*>(.*?)</select>', page)
    if sel:
        opts = re.findall(r'(?is)<option\b([^>]*)>(.*?)</option>', sel.group(1))
        print('      status box: ' + ', '.join(('[%s]' if 'selected' in a else '%s') % (plain(t) + '=' + (re.search(r'value="([^"]*)"', a) or re.match('()', '')).group(1)) for a, t in opts))
    else:
        print('      status box: not found on this page')
    yes = len(re.findall(r'expanded_label">Hidden</span>\s*<span class="stable_horse_list_expanded_value">\s*Yes', page))
    no = len(re.findall(r'expanded_label">Hidden</span>\s*<span class="stable_horse_list_expanded_value">\s*No', page))
    hide = len(re.findall(r"ml_hide\('\d+',\s*1\)", page))
    unhide = len(re.findall(r"ml_hide\('\d+',\s*0\)", page))
    print('      rows marked Hidden: Yes %d, No %d | Hide buttons %d, Unhide buttons %d | Derby Deck reads %d as hidden'
          % (yes, no, hide, unhide, len([m for m in mares if m.get('hidden')])))
    labels = sorted(set(plain(x) for x in re.findall(r'(?s)expanded_label"[^>]*>(.*?)</span>', page)))
    print('      labels in a row: ' + (', '.join(labels)[:300] or 'none found'))
    btns = sorted(set(re.findall(r'onclick="(ml_[a-zA-Z]+)\(', page)))
    print('      row buttons: ' + (', '.join(btns)[:200] or 'none found'))
    low = page.lower()
    counts = ['%s x%d' % (w, low.count(w)) for w in WORDS if low.count(w)]
    print('      words on the page: ' + (', '.join(counts) or 'none of: ' + ', '.join(WORDS)))
    if rows:
        first = plain(rows[0].split('<tr data-msort-tie="')[0])
        for w in ('inactive', 'deactivat', 'retired'):
            i = first.lower().find(w)
            if i >= 0:
                print('      first row, around "%s": ...%s...' % (w, first[max(0, i - 60):i + 60]))


def main():
    site = Site(os.path.join(HERE, 'data'))
    if not site._load():
        user = input('eHorseRacing user name: ').strip()
        ok, msg = site.login(user, getpass.getpass('Password (hidden): '))
        if not ok:
            print('Login failed:', msg)
            return
    os.makedirs(OUT, exist_ok=True)
    steps = [('mares-unhidden.html', 'breeding/mare_list.py', dict(BODY, status='O')),
             ('mares-hidden.html', 'breeding/mare_list.py', dict(BODY, status='H')),
             ('mares-all.html', 'breeding/mare_list.py', dict(BODY, status='A')),
             ('breed-form.html', 'breeding/breed.py', {})]
    all_pages = 1
    for name, path, body in steps:
        try:
            page = site.inc(path, body, query={'masterstable': site.ms()})
        except urllib.error.HTTPError as e:
            print('  NO  %-22s site answered %s %s' % (name, e.code, e.reason))
            continue
        except Exception as e:
            print('  NO  %-22s %s %s' % (name, type(e).__name__, getattr(e, 'reason', '') or e))
            continue
        with open(os.path.join(OUT, name), 'w', encoding='utf-8') as f:
            f.write(page)
        if name.startswith('mares-'):
            describe(name, page)
            if name == 'mares-all.html':
                all_pages = R.mare_pages(page).get('pages') or 1
        else:
            m = re.search(r'(?is)<select[^>]*id="bd_mare"[^>]*>(.*?)</select>', page)
            n = len(re.findall(r'<option\b', m.group(1))) - 1 if m else 0
            note = re.search(r'Showing\s+\d+\s+of\s+\d+\s+mares', plain(page))
            print('  ok  %-22s %7d bytes | the form offers %d mares%s' % (name, len(page), max(n, 0), ' | it says: ' + note.group(0) if note else ''))
    if all_pages > 1:                            # one more read: does the second page come when asked for as page 1?
        try:
            page = site.inc('breeding/mare_list.py', dict(BODY, status='A', page='1'), query={'masterstable': site.ms()})
            with open(os.path.join(OUT, 'mares-all-page2.html'), 'w', encoding='utf-8') as f:
                f.write(page)
            describe('mares-all-page2.html', page)
        except Exception as e:
            print('  NO  mares-all-page2.html', type(e).__name__, getattr(e, 'reason', '') or e)
    print()
    print('Saved in', OUT)
    print('Done. Nothing was changed on the site. Send a screenshot of this window to the developer.')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print('Stopped:', type(e).__name__, getattr(e, 'reason', '') or e)
