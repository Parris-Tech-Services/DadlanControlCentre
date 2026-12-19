from pathlib import Path
import datetime as dt,sqlite3,sys,json
root=Path.home()/'Library/Application Support/DadLAN/Inkbird'
sys.path.insert(0,str(root/'app'))
import collector as c
db=sqlite3.connect((root/'readings.sqlite3').as_uri()+'?mode=ro',uri=True)
db.execute('create temp view readings as select * from main.readings where ts not in (select ts from recovered_history where restored_at>asof())')
count = 0
for f in sorted([*root.glob('daily-*.txt'),*root.glob('weekly-*.txt')]):
 ts=f.stat().st_mtime
 db.create_function('asof',0,lambda:ts)
 expected=json.loads(f.read_text().split('Measured statistics:')[-1])
 start,end=[int(dt.datetime.fromisoformat(expected[k]).timestamp()) for k in ('start','end')]
 actual=c.summarise(db,start,end)
 diff=[k for k,v in expected.items() if actual.get(k)!=v]
 count+=1
 if diff: raise ValueError((f.name,diff))
 print(f.name,expected['samples'],expected['coverage_percent'],diff)
if count == 0: raise ValueError("No saved reports")
for month,day,duration in [(4,5,25),(10,4,23)]:
 now=dt.datetime(2026,month,day,21,tzinfo=c.ZONE)
 for kind,a,b in c.due_periods(now):
  h=duration+(144 if kind=='weekly' else 0)
  assert b.timestamp()-a.timestamp()==h*3600
  d=c.summarise(db,int(a.timestamp()),int(b.timestamp()))
  assert d['expected_samples']==30*h and d['coverage_percent']==0
  print(kind,h,'hours, empty interval PASS')
