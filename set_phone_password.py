"""Set (or clear) the phone password for Derby Deck on your home network. You type it here yourself; nobody else sees it.

The password is saved in data\\phone_door.dat, encrypted for your Windows user (the same way a remembered game login
is). It is never printed, logged or sent anywhere. With a password set, starting Derby Deck also opens a password door on
this PC's home-network address, port 8040. Leave the box empty and press Enter to turn that off again.
"""
import getpass, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from barn import site as SITE
import run_local as RL

MIN = 16                    # the front door's own rule (barn/gate.py)


def save(folder, pw):
    path = os.path.join(folder, RL.PHONE_FILE)
    data = SITE.protect(pw.encode('utf-8')) if pw else b''
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)


def main():
    folder = os.path.join(HERE, 'data')
    os.makedirs(folder, exist_ok=True)
    print('Phone password for Derby Deck on your home network.')
    print('It needs %d characters or more. A few words in a row is fine, for example four words you will remember.' % MIN)
    print('What you type is not shown. Leave it empty and press Enter to turn phone access off.')
    print()
    while True:
        a = getpass.getpass('New phone password: ')
        if a == '':
            save(folder, '')
            print('Phone access is off. Start Derby Deck again for that to take effect.')
            return
        if len(a) < MIN:
            print('That is %d characters. It needs %d or more. Try again.' % (len(a), MIN))
            continue
        if a != getpass.getpass('Type it once more: '):
            print('Those two were not the same. Try again.')
            continue
        save(folder, a)
        break
    ip = RL.lan_ip()
    print()
    print('Saved. Close Derby Deck if it is open, wait for it to stop, and start it again.')
    print('Then, on a phone on the same Wi-Fi, open:  http://%s:%d' % (ip or '<this PC\'s address>', RL.PHONE_PORT))
    print('The address is also in Derby Deck\'s Menu on this PC.')
    print('The first time, Windows may ask whether Python may be reached on your network. Choose Private networks and Allow.')
    print('Log in to eHorseRacing on the PC; the phone uses that login and never asks for the game password.')


if __name__ == '__main__':
    main()
