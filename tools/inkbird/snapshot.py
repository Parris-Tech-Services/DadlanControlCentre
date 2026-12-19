"""Hourly macOS Inkbird snapshots. Never replace the live database."""
import contextlib, datetime as dt, json, os, pathlib, plistlib, sqlite3, sys, tempfile, time
from pathlib import Path

ROOT = Path.home() / 'Library/Application Support/DadLAN/Inkbird'
LABEL = 'au.dadlan.inkbird.snapshot'

def verify(db):
    if db.execute('pragma integrity_check').fetchall() != [('ok',)]:
        raise ValueError('SQLite integrity failure')
    n, last = db.execute('select count(*), max(ts) from readings').fetchone()
    if not n or last > time.time()+120:
        raise ValueError('Missing or future measurements')
    recovered = db.execute('select count(*) from recovered_history').fetchone()[0]
    return n, last, recovered

def copy_checked(src, dest):
    with contextlib.closing(sqlite3.connect(src.resolve().as_uri()+'?mode=ro',uri=True)) as db, contextlib.closing(sqlite3.connect(dest)) as out:
        db.execute('begin')
        expected = verify(db)
        db.backup(out)
        if verify(out) != expected:
            raise ValueError('Copy mismatch')
        return expected

def snapshot(root):
    folder = root/'backups'/'verified'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    now = dt.datetime.now(dt.timezone.utc)
    target = folder/now.strftime('office-%Y%m%d-%H.sqlite3')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)/'snapshot'
        stats = copy_checked(root/'readings.sqlite3',stage)
        restored = copy_checked(stage,Path(tmp)/'restore')
        if stats != restored:
            raise ValueError('Restore mismatch')
        status = folder/'status.json'
        if status.exists():
            prev = json.loads(status.read_text())
            if any(a<b for a,b in zip(stats,prev['stats'])):
                raise ValueError('Source regressed, retaining all snapshots')
        stage.replace(target)
        result = dict(at=now.isoformat(),file=target.name,stats=stats)
        state = Path(tmp)/'state'
        state.write_text(json.dumps(result))
        state.replace(status)
        print(result)
    days = set()
    for f in sorted(folder.glob('office-????????-??.sqlite3'), reverse=True):
        age = now.timestamp()-f.stat().st_mtime
        day = f.name[:15]
        if age>48*3600 and (day in days or age>35*86400):
            f.unlink()
        days.add(day)

def install():
    path = Path.home()/'Library/LaunchAgents'/(LABEL+'.plist')
    dest = ROOT/'snapshot.py'
    dest.write_bytes(Path(__file__).read_bytes())
    path.write_bytes(plistlib.dumps(dict(Label=LABEL,ProgramArguments=[str(ROOT/'venv/bin/python'),str(dest)],RunAtLoad=True,StartInterval=3600,Umask=63,StandardErrorPath=str(ROOT/'snapshot-error.log'))))
    print(path)

if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:]==['--install']:
        install()
    else:
        snapshot(ROOT)
