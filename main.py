"""Start the hosted Derby Deck (on the VPS): Derby Deck on 127.0.0.1, and the password-locked front door on $PORT.

Settings come from environment variables. Nothing secret is printed.
  BARN_PASSWORD   the app password you type to open Derby Deck (16 characters or more)      required
  BARN_HOSTS      the site name(s), comma separated, e.g. deck.wilderlabs.cloud          required
  BARN_HTTPS      1 when the VPS puts https in front (a reverse proxy); makes the cookie Secure
  EHR_USER        your eHorseRacing user name                                              optional (or log in in the app)
  EHR_PASSWORD    your eHorseRacing password; kept in memory only, sent only to eHorseRacing
  BARN_DATA       folder for the small files Derby Deck keeps (default /data if it exists, else ./data)
"""
import os, sys, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from barn import server as BS, gate as G
from barn.site import Site


def data_folder():
    d = os.environ.get('BARN_DATA') or ('/data' if os.path.isdir('/data') else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data'))
    os.makedirs(d, exist_ok=True)
    return d


def main():
    cfg = G.Config()                               # stops here when the password or site name is missing
    folder = data_folder()
    site = Site(None)                              # no saved-login file on the server: the variables or the app's login box
    app, srv = BS.start(folder, site, hosted=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    gate, gsrv = G.serve(cfg, srv.server_address[1], folder)
    print('Derby Deck is up on port %d. Game login from variables: %s.' % (cfg.port, 'yes' if site._env else 'no'), flush=True)
    gsrv.serve_forever()


if __name__ == '__main__':
    main()
