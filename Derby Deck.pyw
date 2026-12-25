"""Derby Deck with no command box. Double-click this file.

It does what start-barn-cards (show errors).bat does (see run_local.py), but Windows opens a .pyw file without the black window.
start-barn-cards.bat starts this file.
What the app would have printed goes to data\\derby-deck.log, written afresh at every start: a few plain lines, never
a password, a cookie or a key. If Derby Deck cannot start, a small box says so and points at that file.
To see errors as they happen, use start-barn-cards (show errors).bat instead.

The Windows release (Derby Deck.exe) is this file packed with its own Python. There the data folder, and so the log, is
Derby Deck\\data in the Windows user's own app-data folder: the same rule as data_folder() in run_local.py.
"""
import os, sys, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
FROZEN = bool(getattr(sys, 'frozen', False))


def data_dir():
    if not FROZEN:
        return os.path.join(HERE, 'data')
    base = os.environ.get('LOCALAPPDATA') or ''
    if base and os.path.isdir(base):
        return os.path.join(base, 'Derby Deck', 'data')
    return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), 'data')


DATA = data_dir()
LOG = os.path.join(DATA, 'derby-deck.log')


def box(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, 'Derby Deck', 0x10)
    except Exception:
        pass


def short_trace():
    """The error and where in Derby Deck's own files it happened: no folders outside this one."""
    et, ev, tb = sys.exc_info()
    lines = ['%s: %s' % (et.__name__, ev)]
    for fr in traceback.extract_tb(tb):
        if os.path.abspath(fr.filename).startswith(HERE):
            lines.append('  %s line %d, in %s' % (os.path.relpath(fr.filename, HERE), fr.lineno, fr.name))
    return '\n'.join(lines)


def main():
    try:
        os.makedirs(DATA, exist_ok=True)
        sys.stdout = sys.stderr = open(LOG, 'w', encoding='utf-8', buffering=1)   # pythonw has nowhere to print
    except OSError:
        if sys.stdout is None or sys.stderr is None:         # no log and no console: give print somewhere to go
            try:
                sys.stdout = sys.stderr = open(os.devnull, 'w')
            except OSError:
                pass
    try:
        import run_local
        run_local.main()
    except Exception:
        try:
            print('Derby Deck could not start.\n' + short_trace(), flush=True)
        except Exception:
            pass
        if FROZEN:
            box('Derby Deck could not start.\n\nThe reason is in derby-deck.log in this folder:\n' + DATA)
        else:
            box('Derby Deck could not start.\n\nThe reason is in data\\derby-deck.log in the Derby Deck folder.\nOr run start-barn-cards (show errors).bat to see it.')


if __name__ == '__main__':
    main()
