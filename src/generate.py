# Код написан при помощи ИИ.
"""Reproducible synthetic dataset: six business routes plus pending boundary cases."""
from common import *
from rules import derive
import random,copy,hashlib

def generate(seed=SEED):
 rng=random.Random(seed);data={k:[] for k in ['applications','events','trial_lessons','payments','tasks']};routes=[];counter=0
 def event(a,typ,at,p=None,trial=None,payment=None,task=None):
  nonlocal counter
  counter+=1;e=dict(event_id=uid(f'event/{counter}'),application_id=a,event_type=typ,occurred_at=iso(at),recorded_at=iso(at),event_seq=counter,actor_id='system' if typ in ['application_created','message_sent','message_delivery_recorded','subscription_paid'] else owners[a],trial_id=trial,payment_id=payment,task_id=task,payload=p or {},rule_version=VERSION,idempotency_key=f'demo-{counter}');data['events'].append(e);return e
 owners={}
 def contact(a,at,context='initial',attempt=1,outcome='reached'):
  e=event(a,'contact_attempted',at,dict(context=context,attempt_no=attempt,channel='phone',outcome=outcome))
  if outcome=='reached':event(a,'contact_succeeded',at,{'attempt_event_id':e['event_id']})
  return e
 def trial(a,created,scheduled,previous=None):
  tid=uid(f'trial/{a}/{len(data["trial_lessons"])}');tr=dict(trial_id=tid,application_id=a,created_at=iso(created),scheduled_at=iso(scheduled),scheduled_end_at=iso(scheduled+timedelta(hours=1)),actual_at=None,status='scheduled',rescheduled_from_id=previous,admin_present=True)
  data['trial_lessons'].append(tr)
  event(a,'trial_rescheduled' if previous else 'trial_booked',created,{'old_trial_id':previous,'new_trial_id':tid} if previous else {},trial=tid)
  msg=event(a,'message_sent',created,{'message_id':uid(tid+'booking'),'channel':'messenger','purpose':'booking'},trial=tid)
  event(a,'message_delivery_recorded',created,{'message_id':msg['payload']['message_id'],'delivery_status':'delivered'},trial=tid)
  return tr
 def confirm(a,tr,checkpoint,result='confirmed',late=False):
  lesson=dt(tr['scheduled_at']).astimezone(MSK);start=(lesson-timedelta(days=1)).replace(hour=18,minute=0) if checkpoint=='confirm_before' else lesson.replace(hour=10,minute=0)
  msg=event(a,'message_sent',start-timedelta(hours=1),{'message_id':uid(tr['trial_id']+checkpoint),'channel':'messenger','purpose':'day_before' if checkpoint=='confirm_before' else 'day_of'},trial=tr['trial_id'])
  event(a,'message_delivery_recorded',start-timedelta(hours=1),{'message_id':msg['payload']['message_id'],'delivery_status':'delivered'},trial=tr['trial_id'])
  if late:start+=timedelta(minutes=30)
  ch=event(a,'confirmation_checked',start,{'checkpoint':checkpoint,'response':'none' if result=='no_response' else ('no' if result=='rescheduled' else 'yes'),'response_at':None if result=='no_response' else iso(start-timedelta(minutes=15))},trial=tr['trial_id']);refs=[ch['event_id']];finish=start
  if result=='no_response':
   for j in range(2 if checkpoint=='confirm_before' else 1):
    finish=start+timedelta(hours=2*j);refs.append(event(a,'contact_attempted',finish,{'context':checkpoint,'attempt_no':j+1,'channel':'phone','outcome':'no_answer'},trial=tr['trial_id'])['event_id'])
  event(a,'confirmation_processed',finish,{'checkpoint':checkpoint,'result':result,'evidence_event_ids':refs},trial=tr['trial_id']);return start
 for i in range(204):
  a=uid(f'app/{i}');source=rng.choice(['website','social','referral','walk_in']);owner=f'E{rng.randrange(1,8):02d}';owners[a]=owner
  created=(datetime(2026,9,1,10,tzinfo=MSK)+timedelta(days=rng.randrange(48),minutes=rng.randrange(480))) if i<192 else datetime(2026,11,25,10,tzinfo=MSK)+timedelta(minutes=(i-192)*20)
  route=(i%6+1) if i<6 else rng.choices([1,2,3,4,5,6],weights=[26,16,18,14,12,14] if source!='referral' else [40,8,10,20,6,16])[0]
  if i>=180:route=7 if i<192 else 8
  # Adjacent children share a household but never a child_id.
  app=dict(application_id=a,household_id=uid(f'family/{i//2}'),child_id=uid(f'child/{i}'),direction_code='football' if i%2 else 'gymnastics',created_at=iso(created),source=source,initial_owner_id=owner,duplicate_of_id=None,status='open',close_reason_code=None,contact_permission='allowed',is_synthetic=True,is_test=False,row_version=1)
  data['applications'].append(app);routes.append({'application_id':a,'route':route,'synthetic_index':i})
  event(a,'application_created',created,{'source':source,'initial_owner_id':owner})
  if route in [7,8]:continue
  first=add_work(created,rng.randrange(15,110) if i%13 else 190)
  if route==2:
   contact(a,first,attempt=1,outcome='no_answer');contact(a,first+timedelta(days=1),attempt=2,outcome='no_answer');first+=timedelta(days=3);contact(a,first,attempt=3)
  else:contact(a,first)
  if route==3:
   agreed=work(first+timedelta(days=2));event(a,'callback_agreed',first,{'agreed_at':iso(agreed),'reason':'thinking','next_action_type':'callback'});actual=agreed+timedelta(minutes=30 if i%11==0 else 0);contact(a,actual,'callback');event(a,'application_closed',actual,{'reason_code':'other_school','reason_quality':'proxy'});app.update(status='closed',close_reason_code='other_school');continue
  booked=first+timedelta(minutes=5);lesson=(booked+timedelta(days=3)).astimezone(MSK).replace(hour=17,minute=0)
  tr=trial(a,booked,lesson)
  if route==4:
   at=confirm(a,tr,'confirm_before','rescheduled');tr['status']='rescheduled';tr=trial(a,at,lesson+timedelta(days=3),tr['trial_id'])
  confirm(a,tr,'confirm_before','no_response' if route==5 else 'confirmed',late=(i%17==0))
  confirm(a,tr,'confirm_day','no_response' if route==5 else 'confirmed',late=(i%19==0))
  end=dt(tr['scheduled_end_at'])
  if route==5:
   tr['status']='no_show';at=end+timedelta(hours=1);event(a,'trial_no_show',at,{},trial=tr['trial_id'])
   # Half are genuinely pending follow-up at the snapshot, the rest have refusal + reactivation.
   if i%2:
    follow=add_work(at,80);contact(a,follow,'followup');event(a,'application_closed',follow,{'reason_code':'not_now','reason_quality':'literal'});app.update(status='closed',close_reason_code='not_now')
   continue
  tr.update(status='attended',actual_at=tr['scheduled_at']);event(a,'trial_attended',dt(tr['scheduled_at']),{'actual_at':tr['scheduled_at']},trial=tr['trial_id'])
  if route==2 and i>=6 and i%2:
   follow=(end.astimezone(MSK)+timedelta(days=1)).replace(hour=12,minute=0);contact(a,follow,'followup');event(a,'application_closed',follow,{'reason_code':'price','reason_quality':'literal'});app.update(status='closed',close_reason_code='price');continue
  if route==6:
   follow=(end.astimezone(MSK)+timedelta(days=1)).replace(hour=12,minute=0);contact(a,follow,'followup');event(a,'callback_agreed',follow,{'agreed_at':iso(follow+timedelta(days=4)),'reason':'payment_later','next_action_type':'callback'})
  paid=end+timedelta(days=4 if route==6 else 0,minutes=10);pid=uid('payment/'+a)
  data['payments'].append(dict(payment_id=pid,application_id=a,paid_at=iso(paid),amount=rng.choice([4500,6000,7500]),currency='RUB',product_code='subscription',status='confirmed',reversed_at=None,external_key='synthetic/'+pid))
  event(a,'subscription_paid',paid,{},payment=pid);app['status']='won'
 # Expected obligations first; task creation is a separate, deliberately imperfect layer.
 obligations=derive(data,SNAPSHOT);defects=[]
 for j,o in enumerate(obligations):
  active=o['active'];i=next(x['synthetic_index'] for x in routes if x['application_id']==o['application_id'])
  if active and (i in [180,181,182,183,192] or (o['action_type']=='reactivation' and i%5==0)):
   defects.append({'kind':'missing_task','application_id':o['application_id'],'obligation_key':o['obligation_key']});continue
  tid=uid('task/'+o['obligation_key']);task=dict(task_id=tid,application_id=o['application_id'],obligation_key=o['obligation_key'],trigger_event_id=o['trigger_event_id'],trial_id=o['trial_id'],action_type=o['action_type'],owner_id=o['owner_id'],created_at=o['required_since'],start_due_at_original=o['start_due_at_original'],due_at_original=o['due_at_original'],due_at_current=o['due_at_current'],status='completed' if o['satisfied_at'] else 'cancelled' if o['cancelled_at'] else 'open',completed_at=o['satisfied_at'],cancelled_at=o['cancelled_at'],rule_version=VERSION,row_version=1)
  if active and i==184:task['action_type']='reactivation';defects.append({'kind':'wrong_task','application_id':o['application_id'],'obligation_key':o['obligation_key']})
  if active and i==185:task.update(status='completed',completed_at=iso(SNAPSHOT-timedelta(days=1)));defects.append({'kind':'false_completion','application_id':o['application_id'],'obligation_key':o['obligation_key']})
  data['tasks'].append(task)
  event(o['application_id'],'task_created',dt(task['created_at']),{'obligation_key':o['obligation_key'],'action_type':task['action_type'],'owner_id':task['owner_id'],'due_at_original':task['due_at_original'],'due_at_current':task['due_at_current']},task=tid)
  if task['completed_at']:event(o['application_id'],'task_completed',dt(task['completed_at']),{'obligation_key':o['obligation_key'],'evidence_event_ids':o['evidence_event_ids']},task=tid)
  if task['cancelled_at']:event(o['application_id'],'task_cancelled',dt(task['cancelled_at']),{'reason':o['cancel_reason']},task=tid)
 # Raw transport/data-quality issues, distinguish them from operational missing tasks.
 raw=copy.deepcopy(data)
 for i in [1,3,5]:
  row=copy.deepcopy(raw['applications'][i]);row.update(application_id=uid('duplicate/'+str(i)),created_at=iso(dt(row['created_at'])+timedelta(hours=2)),duplicate_of_id=None);raw['applications'].append(row);defects.append({'kind':'duplicate_application','id':row['application_id']})
 raw['events'].append(copy.deepcopy(raw['events'][0]));defects.append({'kind':'duplicate_event','id':raw['events'][0]['event_id']})
 bad=copy.deepcopy(raw['events'][1]);bad.update(event_id=uid('bad-event'),idempotency_key='bad-event',event_seq=999999,occurred_at=None);raw['events'].append(bad);defects.append({'kind':'invalid_event_time','id':bad['event_id']})
 dump(ROOT/'data/raw/dataset.json',raw);dump(ROOT/'data/route_truth.json',routes);dump(ROOT/'data/defect_truth.json',defects)
 return raw
if __name__=='__main__':
 raw=generate();print('RAW synthetic rows:',{k:len(v) for k,v in raw.items()})
