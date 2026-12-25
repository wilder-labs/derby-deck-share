# Packs Derby Deck for Windows: a folder holding Derby Deck.exe and _internal (its own Python and the app's files).
# Nothing but Python's standard library goes in. Build:  pyinstaller --noconfirm derby-deck.spec
# The result is dist/Derby Deck. The release workflow (.github/workflows/windows-release.yml) runs this at GitHub.

a = Analysis(
    ['Derby Deck.pyw'],
    pathex=['.'],
    datas=[('barn/static', 'barn/static'), ('barn/cacert.pem', 'barn'), ('barn/picbook.json', 'barn')],
    excludes=['tkinter'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Derby Deck', console=False, upx=False,
          icon='barn/static/barn.ico')
coll = COLLECT(exe, a.binaries, a.datas, name='Derby Deck', upx=False)
