# Код написан при помощи ИИ.
from common import *
import copy

def audit(raw):
 data=copy.deepcopy(raw);issues=[];quarantine=[]
 seen={};canonical=[]
 for a in sorted(data['applications'],key=lambda a:a['created_at']):
  candidates=[x for x in canonical if x['child_id']==a['child_id'] and x['direction_code']==a['direction_code'] and 0<=(dt(a['created_at'])-dt(x['created_at'])).total_seconds()<=86400]
  if candidates:
   a['duplicate_of_id']=candidates[0]['application_id'];issues.append({'kind':'duplicate_application','id':a['application_id'],'action':'linked, retained outside funnel'})
  else:canonical.append(a)
 clean=[];ids=set();keys=set()
 for e in data['events']:
  if not e.get('occurred_at') or not e.get('recorded_at'):
   quarantine.append(e);issues.append({'kind':'invalid_event_time','id':e['event_id'],'action':'quarantined; no guessed time'});continue
  if e['event_id'] in ids or e['idempotency_key'] in keys:
   issues.append({'kind':'duplicate_event','id':e['event_id'],'action':'exact transport duplicate removed'});continue
  ids.add(e['event_id']);keys.add(e['idempotency_key']);clean.append(e)
 data['events']=clean
 # Hard validation: no unresolved structural damage can reach the database.
 for table,pk in [('applications','application_id'),('events','event_id'),('tasks','task_id'),('trial_lessons','trial_id'),('payments','payment_id')]:
  vals=[r[pk] for r in data[table]];assert len(vals)==len(set(vals)),table
 appids={a['application_id'] for a in data['applications']};trialids={t['trial_id'] for t in data['trial_lessons']};eventids={e['event_id'] for e in data['events']};taskids={t['task_id'] for t in data['tasks']}
 for tab in ['events','tasks','trial_lessons','payments']:
  for r in data[tab]:assert r['application_id'] in appids
 for t in data['tasks']:assert t['trigger_event_id'] in eventids and (not t['trial_id'] or t['trial_id'] in trialids)
 for e in data['events']:assert dt(e['recorded_at'])>=dt(e['occurred_at']) and (not e['task_id'] or e['task_id'] in taskids)
 for t in data['trial_lessons']:assert not t['rescheduled_from_id'] or t['rescheduled_from_id'] in trialids
 dump(ROOT/'data/clean/dataset.json',data);dump(ROOT/'reports/data_quality.json',issues);dump(ROOT/'data/quarantine.json',quarantine)
 return data,issues
if __name__=='__main__':
 d,issues=audit(read(ROOT/'data/raw/dataset.json'));print('Data-quality issues:',len(issues))
