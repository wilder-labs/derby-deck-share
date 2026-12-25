# Derby Deck

Derby Deck is a stable manager for eHorseRacing (rc.derbyfever.com). It reads a player's own stable from the game site and lays it out as a card table on a desktop, with a phone version built from the same app. Everything a player does in it goes to the site the same way the site's own pages send it, and only after the player presses a confirm button.

Python 3.10 or newer, standard library only. One HTML page for the desktop, one for the phone, no frameworks, no build step, nothing loaded from outside the app.

## Quick start (Windows, nothing to install)

1. On this repo's GitHub page, open **Releases** (on the right) and download `Derby-Deck-windows.zip` from the newest one. (`version.txt` in the folder says which version you have.)
2. Unzip it anywhere: right-click the zip and choose **Extract All**. Don't run it from inside the zip.
3. Open the `Derby Deck` folder and double-click **`Derby Deck.exe`**. Derby Deck opens in its own Chrome window (Edge if there is no Chrome).
4. Log in with your own eHorseRacing name and password. Tick **Remember** to keep the login on this PC, encrypted for your Windows user.

- **The blue box.** The exe is not signed, so the first time Windows shows "Windows protected your PC". Press **More info**, then **Run anyway**. It asks once per download. Some antivirus programs stop programs packed this way; if yours does, use the Python way below. It is the same app.
- **Where your things are kept.** In `%LOCALAPPDATA%\Derby Deck\data` (paste that into File Explorer's address bar): your cards, notes, picture locks, the remembered login and `derby-deck.log`. Nothing of yours is in the program folder.
- **Updating.** Download the newer zip, unzip it and delete the old folder.
- **Coming from the Python copy.** Close Derby Deck, then copy what is in the Python copy's `data` folder into the folder above, once.
- **Phone.** The exe can't set the phone password yet. Phone on your home Wi-Fi needs the Python copy for now.
- **What is in the exe.** GitHub builds it from this repo's code each time a release is published (`.github/workflows/windows-release.yml`): this code and its own Python, nothing else. To build it yourself: `pip install pyinstaller`, then `pyinstaller derby-deck.spec`; the result is `dist/Derby Deck`.

## Quick start (Windows, with Python)

1. Install Python from [python.org/downloads](https://www.python.org/downloads/) (3.10 or newer). On the first installer screen, tick **Add python.exe to PATH**. Nothing else needs installing.
2. On this repo's GitHub page, press **Code**, then **Download ZIP**, and unzip it anywhere. (Or clone it with GitHub Desktop.)
3. Double-click **`Derby Deck.pyw`** in that folder. Derby Deck opens in its own Chrome window (Edge if there is no Chrome).
4. Log in with your own eHorseRacing name and password. Tick **Remember** to keep the login on this PC, encrypted for your Windows user.

That's all. It runs only on your PC, talks only to rc.derbyfever.com, and closes itself a few minutes after you close the window. Your cards, notes and picture locks are kept in a `data` folder next to the files. The built-in guide (the ? on any screen) explains every part.

If it doesn't open, double-click `start-barn-cards (show errors).bat` instead: it shows what went wrong in a console window. `check-connection.bat` tests whether this PC can reach the game site.

**Mac or Linux:** install Python 3, open a terminal in the folder and run `python3 run_local.py`. It opens in your default browser. Remember login is Windows only, so you log in each time.

**Updating:** download the ZIP again and copy it over the old folder. The `data` folder is not in the ZIP, so nothing of yours is lost.

## Using it on your phone (home Wi-Fi)

Derby Deck has a phone version. It is off until you turn it on, and it runs from your PC, so the PC has to be on with Derby Deck running.

1. Double-click **`set-phone-password.bat`** and choose a phone password of 16 characters or more. A few words in a row is fine. What you type isn't shown.
2. Start Derby Deck (close it first if it was open) and log in to the game on the PC. The game login can't be typed on the phone.
3. In Derby Deck, open **Menu**. It shows the address for your phone, something like `http://192.168.1.25:8040`.
4. On a phone on the same Wi-Fi, open that address in the browser and type the phone password.

The port is **8040**. Nothing needs setting.

- **Windows Firewall.** If Windows asks about Python the first time, allow it on private networks, or the phone can't connect.
- **Port in use.** If something else on the PC already uses 8040, Menu says so and phone access stays off. To use another port, change the `PHONE_PORT = 8040` line near the top of `run_local.py`.
- **Away from home.** If Tailscale is running on the PC, the same address works on its Tailscale name or 100.x address, for a phone signed in to the same tailnet.
- **Turning it off.** Run `set-phone-password.bat` again, leave the password empty and press Enter, then start Derby Deck again.

With phone access on, Derby Deck keeps running while a phone page is open, and for up to 2 hours after the last page closes. `stop-derby-deck.bat` stops it sooner.

## What it does

- **The table.** Results lie face down until the player watches the replay and flips the card, so nothing is spoiled. Horses with accepted entries sit on the track. The hand holds the whole stable, with the horses that need a decision first (sharp or ready with no entry, can leave the farm, needs work).
- **Horse cards.** Every horse is a card with its picture, Fig (average of the last five speed figures), record, condition and plan. Stakes and graded winners are printed on foil: bronze for a stakes win, silver for Grade 3, gold for Grade 2, a prism for Grade 1.
- **The horse window.** Running lines with a speed chart, past performances in racing-form style, Race Finder settings and a five-generation pedigree.
- **Races.** The Race Finder deals races as cards, best fit first. Entering, scratching, training dates, Train and Buy Race and Hot Race all go through a confirm box that names the horse, the race and the cost.
- **Stable.** The rack shows every horse, grouped by what needs attention, with filters for age, surface, condition and the player's own lists. Farm, bring back, auction entry, retire and geld are on the card, each behind a confirm box.
- **Breeding.** The player's shares and mares, the site's Find a Sire list, and a breeding table for a mare with a sire share or a foal from scratch. The cost is worked out the site's way and checked against a fresh read of the form before anything is sent.
- **Auctions.** Open lots as catalogue cards with a look at each horse's past races and pedigree. Bids are proxy bids with a maximum, one per lot per minute at most.
- **Binder.** Horses and mares in a card binder, a Hall of Fame for any horse a player wants to keep, and a Watchlist.
- **Top 10.** The season's best in a division from the site's EOY Rating, as a countdown or a podium.
- **Find and Rival board.** Search any horse or player. A player's stable opens as a read-only board to compare against your own.
- **Yaps and Rez Snitch.** New site yaps, and every move in the site's Residency log, show up as a banner while the app is open.
- **Account.** Balances, card history, and My Sire Cards with Redeem all.
- **User guide.** Built in at `/guide`, with a ? on every screen.

## How it uses the game site

- One login session per copy, reused. The game password is kept in memory, sent only to rc.derbyfever.com, and never logged, printed, put in a URL or returned to a page. On Windows a player can choose to remember it, encrypted for their Windows user.
- Requests go one at a time, 0.8 seconds apart. Horse cards are read only when they are shown, and again only after the horse has run. Finished race charts, coats and sire pages are kept so they are read once.
- Nothing is sent to the site on a timer. Every action that changes something on the site (enter, scratch, bid, breed, farm, retire, geld, training, redeem) comes from a confirm box the player pressed. The same action is never sent twice within a minute.
- Readers fail soft: if the site changes a page, a field comes back empty rather than wrong.

## Running it on a PC

Double-click `Derby Deck.pyw`. It starts the app on 127.0.0.1 port 8793 and opens it in its own Chrome window (Edge if there is no Chrome). It stops by itself about 3 minutes after the window is closed. `start-barn-cards.bat` does the same with a console window, for seeing errors as they happen. `stop-derby-deck.bat` stops a running copy.

Phone access on a home network (steps above): after `set-phone-password.bat` has been run once, the app also opens a password-locked door on port 8040 on the PC's network address (and on its Tailscale address, if Tailscale is running). The app behind the door stays on 127.0.0.1, and the game password is never taken through the door.

Small helpers for diagnosing a connection or login problem: `check-connection.bat`, `check-login.bat`. Neither prints or saves a password.

## Hosted copies

`main.py` starts the hosted version: the app on 127.0.0.1, and the front door (`barn/gate.py`) on `$PORT`. The `Dockerfile` builds it on `python:3.12-slim`. Mount a volume at `/data` to keep the app's files through updates. `/healthz` answers `ok` for a health check.

| Setting | What it does |
|---|---|
| `BARN_PASSWORD` | Starter password for the front door, 16 characters or more. Required. |
| `BARN_HOSTS` | The copy's own host name(s), comma separated. Required. |
| `BARN_HTTPS` | `1` when a reverse proxy serves https in front. Makes the cookie Secure. |
| `EHR_USER`, `EHR_PASSWORD` | Optional game login, so the copy logs in by itself after a restart. Kept in memory only. |
| `BARN_DATA` | Data folder (default `/data` if it exists, else `./data`). |
| `BARN_REZLOG` | `0` turns off Rez Snitch for this copy. |

The starter password only works once: the first sign-in with it must choose the player's own password (12 characters or more), kept as a salted hash in `app-password.json`. After that the starter password no longer opens the copy. Changing `BARN_PASSWORD` resets it, and the player is shown the choose-a-password page again, so a reset is never silent. A redeploy signs every browser out, and open pages return to the sign-in page by themselves.

## Security

- The app listens on 127.0.0.1 only. The front door is the only part that faces a network.
- Every request must carry the app's own host name (stops DNS rebinding). Every API call carries a per-launch key. A POST must come from the app's own page (Origin check). The session cookie is HttpOnly and SameSite=Strict.
- Wrong front-door passwords are limited per address and slowed down for everyone under attack.
- Pages from the game site are never served from the app's origin with their scripts. Everything the site sends goes through `esc()` before it reaches HTML, and the pages carry a Content-Security-Policy.
- Static files are served from `barn/static` only, by a strict name pattern.
- Error messages never include a password, a cookie, a full URL with data or a file path.

## Code layout

| Path | What it is |
|---|---|
| `barn/server.py` | The app: serves the pages and a JSON API, caches, confirm checks, pacing of card reads. |
| `barn/site.py` | The connection to rc.derbyfever.com: login, session, paced requests, TLS. |
| `barn/readers.py` | Turns the site's pages into plain data. Each reader returns empty fields rather than guesses. |
| `barn/gate.py` | The password front door for hosted copies and the phone door. |
| `barn/dom.py` | A small HTML tree used by the readers. |
| `barn/static/index.html` | The desktop screen. |
| `barn/static/phone.html` | The phone screen. |
| `barn/static/deck-core.js` | The part both screens share: API calls, pictures, the results cover, what a horse needs, card reads. |
| `barn/static/guide.html` | The user guide, with its pictures in `barn/static/guide/`. |
| `barn/picbook.json` | The shared picture book, so a horse wears the same picture in every copy. |
| `run_local.py`, `Derby Deck.pyw` | Start-up on a PC. |
| `main.py`, `Dockerfile` | Start-up for a hosted copy. |

## Files a copy keeps

All in its data folder, never in the code folder.

| File | What it is |
|---|---|
| `barn_login.dat` | The game login, only if the player ticked Remember (PC only, encrypted for the Windows user). |
| `cards.json` | Each horse's card row, read again only after the horse runs. |
| `coats.json` | Every coat seen, kept for good (a coat never changes). |
| `pics.json` | The picture each horse was first shown with. |
| `notes.json` | The player's own notes on each horse. Never sent to the site. |
| `watch.json` | Watchlist, watched trainers and starred mares. Names and numbers only. |
| `charts/` | Charts of finished races the player has flipped, kept 60 days. |
| `app-password.json` | Hosted copies: the player's own password as a salted hash. |
| `phone_door.dat` | PC only: the phone password, encrypted for the Windows user. |

## Pictures and fonts

The horse pictures and table art were made for this app in ComfyUI. Fonts: Anton and Inter, both under the SIL Open Font License (licence files in `barn/static`). `barn/cacert.pem` is the Mozilla root certificate list from the certifi project, used because Windows does not always give Python every root it trusts.
