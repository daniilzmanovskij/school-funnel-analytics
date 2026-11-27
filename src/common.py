# Код написан при помощи ИИ.
"""Shared deterministic time/identity helpers. No real customer data."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
from calendar import monthrange
from uuid import uuid5,NAMESPACE_URL
import json
ROOT=Path(__file__).resolve().parents[1]
MSK=timezone(timedelta(hours=3))
SNAPSHOT=datetime(2026,11,26,9,tzinfo=MSK)
VERSION='demo-1.1'
SEED=20261126
def uid(s):return str(uuid5(NAMESPACE_URL,'sport-school-demo/'+str(s)))
def dt(s):return datetime.fromisoformat(s) if isinstance(s,str) else s
def iso(t):return t.astimezone(timezone.utc).isoformat() if t else None
def work(t):
 t=dt(t).astimezone(MSK)
 if t.hour<9:return t.replace(hour=9,minute=0,second=0,microsecond=0)
 if t.hour>=21:return (t+timedelta(days=1)).replace(hour=9,minute=0,second=0,microsecond=0)
 return t
def add_work(t,minutes):
 t=work(t)
 while minutes:
  end=t.replace(hour=21,minute=0,second=0,microsecond=0);available=(end-t).total_seconds()/60
  if minutes<=available:return t+timedelta(minutes=minutes)
  minutes-=available;t=work(end)
 return t
def months(t,n=6):
 t=dt(t).astimezone(MSK);y=t.year+(t.month-1+n)//12;m=(t.month-1+n)%12+1
 return work(t.replace(year=y,month=m,day=min(t.day,monthrange(y,m)[1])))
def dump(path,obj):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def visible(events,T):
 rows=[e for e in events if dt(e['occurred_at'])<=T and dt(e['recorded_at'])<=T]
 replaced={e['payload'].get('replaces_event_id') for e in rows}
 return sorted([e for e in rows if e['event_id'] not in replaced],key=lambda e:(e['occurred_at'],e['event_seq']))
