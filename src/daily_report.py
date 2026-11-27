# Код написан при помощи ИИ.
"""Idempotent report: file input or read-only REST. Scheduling is optional and not enabled."""
from common import *
from rules import control
import argparse,csv,urllib.request,html
def build(as_of=SNAPSHOT,api=None,destination=None):
 as_of=dt(as_of).astimezone(timezone.utc)
 if api:
  opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
  with opener.open(api.rstrip('/')+'/api/obligations',timeout=10) as r:rows=json.load(r)
  # API exposes a frozen snapshot, never pretend it represents another date.
  if as_of!=SNAPSHOT:raise ValueError('API demo snapshot is fixed at 2026-11-26 09:00 MSK')
 else:rows=control(read(ROOT/'data/clean/dataset.json'),as_of)
 exceptions=[r for r in rows if r['missing'] or r['overdue'] or r['false_completion'] or r['wrong_task']]
 dest=Path(destination or ROOT/'reports/daily');dest.mkdir(parents=True,exist_ok=True)
 stamp=as_of.strftime('%Y%m%dT%H%M%S%z');p=dest/('exceptions_'+stamp+'.csv');cols=['application_id','obligation_key','action_type','owner_id','due_at_original','missing','overdue','false_completion','wrong_task']
 with p.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');w.writeheader();w.writerows(exceptions)
 lines=''.join('<tr>'+''.join('<td>'+html.escape(str(r.get(c,'')))+'</td>' for c in cols)+'</tr>' for r in exceptions)
 (dest/('exceptions_'+stamp+'.html')).write_text('<meta charset="utf-8"><style>body{font:14px system-ui;margin:32px}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:8px}</style><h1>Контроль следующего действия · СИНТЕТИКА</h1><p>Срез '+html.escape(iso(as_of))+'; исключений '+str(len(exceptions))+'. Это не число потерянных клиентов.</p><table><tr>'+''.join('<th>'+c+'</th>' for c in cols)+'</tr>'+lines+'</table>',encoding='utf-8')
 return {'snapshot':iso(as_of),'exceptions':len(exceptions),'path':str(p),'delivery':'local file only; no messages sent'}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--as-of',default=iso(SNAPSHOT));p.add_argument('--api');args=p.parse_args();print(json.dumps(build(dt(args.as_of),args.api),ensure_ascii=False))
