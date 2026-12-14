"""Put a Derby Deck shortcut on this PC's desktop. It starts Derby Deck with no command box (pythonw runs Derby Deck.pyw)
and wears the horseshoe icon. Run make-desktop-shortcut.bat; running it again replaces the shortcut."""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def pythonw():
    for p in (os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'), shutil.which('pythonw'), shutil.which('pyw')):
        if p and os.path.isfile(p):
            return p
    return ''


def main():
    if os.name != 'nt':
        sys.exit('The desktop shortcut is for Windows. On other systems run: python3 run_local.py')
    exe = pythonw()
    if not exe:
        sys.exit('Could not find pythonw.exe next to this Python. Reinstall Python from python.org and run this again.')
    q = lambda s: "'" + s.replace("'", "''") + "'"          # a PowerShell string
    script = '\n'.join([
        '$desk = [Environment]::GetFolderPath("Desktop")',
        '$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk "Derby Deck.lnk"))',
        '$s.TargetPath = ' + q(exe),
        '$s.Arguments = ' + q('"' + os.path.join(HERE, 'Derby Deck.pyw') + '"'),
        '$s.WorkingDirectory = ' + q(HERE),
        '$s.IconLocation = ' + q(os.path.join(HERE, 'barn', 'static', 'barn.ico')),
        '$s.Description = "Derby Deck"',
        '$s.Save()',
        'Write-Output (Join-Path $desk "Derby Deck.lnk")'])
    fd, path = tempfile.mkstemp(suffix='.ps1')
    with os.fdopen(fd, 'w', encoding='utf-8-sig') as f:
        f.write(script)
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', path],
                             capture_output=True, text=True, timeout=60)
    finally:
        os.remove(path)
    if out.returncode != 0:
        sys.exit('Windows did not make the shortcut: ' + (out.stderr or out.stdout).strip()[:300])
    print('Made ' + out.stdout.strip())
    print('Double-click it to start Derby Deck. No command box opens, and Derby Deck stops a few seconds after you close its window.')
    print('To pin it to the taskbar: start Derby Deck, right-click its button on the taskbar and choose Pin to taskbar.')


if __name__ == '__main__':
    main()
