# Код написан при помощи ИИ.
"""Idempotent local Metabase demo provisioning. No email, no cloud publishing."""
from common import *
from database import run,HOST,PORT,DB,literal
import urllib.request,urllib.error,os
BASE=os.environ.get('SCHOOL_METABASE','http://127.0.0.1:3039')
EMAIL=os.environ.get('SCHOOL_METABASE_EMAIL','demo@example.invalid')
PASSWORD=os.environ.get('SCHOOL_DEMO_PASSWORD')
READER_PASSWORD=os.environ.get('SCHOOL_READER_PASSWORD')
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));session=None
def api(path,payload=None,method=None):
 headers={'Content-Type':'application/json'}
 if session:headers['X-Metabase-Session']=session
 request=urllib.request.Request(BASE+'/api/'+path,json.dumps(payload).encode() if payload is not None else None,headers,method=method or ('POST' if payload is not None else 'GET'))
 try:
  with opener.open(request,timeout=90) as r:return json.load(r)
 except urllib.error.HTTPError as e:raise RuntimeError(f'{path}: {e.code} {e.read().decode()[:1500]}')
def main():
 global session
 if not PASSWORD or not READER_PASSWORD:raise ValueError('Set SCHOOL_DEMO_PASSWORD and SCHOOL_READER_PASSWORD in the environment.')
 properties=api('session/properties')
 if not properties['has-user-setup']:
  session=api('setup',{'token':properties['setup-token'],'user':{'first_name':'Demo','last_name':'Analyst','email':EMAIL,'password':PASSWORD},'prefs':{'site_name':'Спортивная школа | СИНТЕТИКА','site_locale':'ru','allow_tracking':False}})['id']
 else:session=api('session',{'username':EMAIL,'password':PASSWORD})['id']
 run("DO $$ BEGIN IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='school_reader') THEN CREATE ROLE school_reader LOGIN; END IF; END $$;")
 run("ALTER ROLE school_reader WITH PASSWORD "+literal(READER_PASSWORD)+"; GRANT USAGE ON SCHEMA public TO school_reader; GRANT SELECT ON ALL TABLES IN SCHEMA public TO school_reader;")
 dbs=api('database')['data'];db=next((d for d in dbs if d['name']=='School Analytics · synthetic'),None)
 if not db:db=api('database',{'name':'School Analytics · synthetic','engine':'postgres','details':{'host':HOST,'port':int(PORT),'dbname':DB,'user':'school_reader','password':READER_PASSWORD,'ssl':False},'is_full_sync':True})
 cardspec=[
  ('Воронка · синтетика','funnel',"SELECT stage,count FROM v_funnel_totals ORDER BY CASE stage WHEN 'Заявки' THEN 0 WHEN 'Контакт' THEN 1 WHEN 'Запись' THEN 2 WHEN 'Посещение' THEN 3 ELSE 4 END",{'graph.dimensions':['stage'],'graph.metrics':['count']},0,0,12,8),
  ('Заявка → покупка, % · синтетика','scalar','SELECT round(100.0*sum(n4)/nullif(sum(n0),0),1) AS conversion_pct FROM v_funnel',{},0,12,4,4),
  ('Без нужной задачи · заявки','scalar','SELECT count(distinct application_id) FROM v_control WHERE missing',{},0,16,4,4),
  ('Просроченные действия','scalar','SELECT count(*) FROM v_control WHERE overdue',{},0,20,4,4),
  ('SLA по действиям, % · синтетика','bar','SELECT action_type,on_time_pct FROM v_sla WHERE eligible>0 ORDER BY action_type',{'graph.dimensions':['action_type'],'graph.metrics':['on_time_pct']},4,12,12,4),
  ('Конверсия по источникам · синтетика','bar','SELECT source,conversion_pct FROM v_sources ORDER BY source',{'graph.dimensions':['source'],'graph.metrics':['conversion_pct']},8,0,12,6),
  ('Когорты по неделям · синтетика','line','SELECT week,applications,purchases FROM v_weeks ORDER BY week',{'graph.dimensions':['week'],'graph.metrics':['applications','purchases']},8,12,12,6),
  ('Контроль исключений · синтетика','table','SELECT application_id,action_type,owner_id,due_at_original,missing,overdue FROM v_exceptions ORDER BY due_at_original',{},14,0,24,7)]
 dashboards=api('dashboard');dashboard=next((x for x in dashboards if x['name']=='School Analytics · воронка и контроль · СИНТЕТИКА'),None)
 if not dashboard:dashboard=api('dashboard',{'name':'School Analytics · воронка и контроль · СИНТЕТИКА','description':'Срез 26.11.2026 09:00 МСК. Воронка: зрелые когорты 30 дней. Контроль: все заявки на дату. Данные искусственные, не показатели компании.'})
 existing=api('card');dashcards=[];evidence=[]
 for i,(name,display,sql,vis,row,col,sx,sy) in enumerate(cardspec):
  body={'name':name,'display':display,'visualization_settings':vis,'dataset_query':{'database':db['id'],'type':'native','native':{'query':sql}}}
  card=next((x for x in existing if x['name']==name),None)
  card=api('card/'+str(card['id']),body,'PUT') if card else api('card',body)
  result=api('card/'+str(card['id'])+'/query',{});assert result['status']=='completed',result
  evidence.append({'name':name,'card_id':card['id'],'rows':result['row_count'],'status':result['status']})
  dashcards.append({'id':-(i+1),'card_id':card['id'],'row':row,'col':col,'size_x':sx,'size_y':sy,'parameter_mappings':[]})
 api('dashboard/'+str(dashboard['id']),{'dashcards':dashcards},'PUT')
 dump(ROOT/'reports/metabase_verification.json',{'version':properties['version'],'dashboard_url':BASE+'/dashboard/'+str(dashboard['id']),'database_id':db['id'],'cards':evidence})
 dump(ROOT/'bi/dashboard_definition.json',{'name':dashboard['name'],'cards':[{'name':x[0],'display':x[1],'sql':x[2],'visualization_settings':x[3]} for x in cardspec]})
 print('Verified Metabase dashboard:',BASE+'/dashboard/'+str(dashboard['id']),'cards:',len(evidence))
if __name__=='__main__':main()
