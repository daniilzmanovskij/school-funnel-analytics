# Код написан при помощи ИИ.
"""Load synthetic project into a dedicated PostgreSQL database using psql."""
from common import *
import os,subprocess,shutil
PSQL=os.environ.get('SCHOOL_PSQL',shutil.which('psql') or 'psql')
HOST=os.environ.get('SCHOOL_PGHOST','127.0.0.1')
PORT=os.environ.get('SCHOOL_PGPORT','5432')
DB=os.environ.get('SCHOOL_DB','school_demo')
USER=os.environ.get('SCHOOL_PGUSER','postgres')

def run(sql=None,file=None,db=DB):
 args=[PSQL,'-X','-h',HOST,'-p',PORT,'-U',USER,'-d',db,'-v','ON_ERROR_STOP=1','-q','-t','-A']
 if file:args+=['-f',str(file)]
 else:args+=['-f','-']
 env=dict(os.environ,PGCLIENTENCODING='UTF8');r=subprocess.run(args,input=None if file else sql,capture_output=True,encoding='utf-8',env=env)
 if r.returncode:raise RuntimeError(r.stderr)
 return r.stdout.strip()
def query(sql):return json.loads(run('SELECT coalesce(json_agg(x),\'[]\'::json) FROM ('+sql.rstrip(';')+') x;'))
def literal(v):
 if v is None:return 'NULL'
 if isinstance(v,bool):return 'TRUE' if v else 'FALSE'
 if isinstance(v,(int,float)):return str(v)
 if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False)
 return "'"+str(v).replace("'","''")+"'"
def load(data,obligations):
 # Create the dedicated demonstration database before running this loader.
 run(file=ROOT/'sql/01_schema.sql')
 statements=['-- Код написан при помощи ИИ.\nBEGIN; SET CONSTRAINTS ALL DEFERRED; TRUNCATE events,tasks,trial_lessons,payments,applications,obligation_snapshot;']
 tables={name:data[name] for name in ['applications','trial_lessons','payments','tasks','events']};tables['obligation_snapshot']=obligations
 for name,rows in tables.items():
  if not rows:continue
  cols=list(rows[0]);values=['('+','.join(literal(row.get(c)) for c in cols)+')' for row in rows]
  for i in range(0,len(values),300):statements.append('INSERT INTO '+name+' ('+','.join(cols)+') VALUES '+',\n'.join(values[i:i+300])+';')
 statements.append('COMMIT;');dumpfile=ROOT/'sql/02_synthetic_seed.sql';dumpfile.write_text('\n'.join(statements),encoding='utf-8');run(file=dumpfile);run(file=ROOT/'sql/03_views.sql')
 return query('SELECT version() AS postgres_version')
if __name__=='__main__':print(load(read(ROOT/'data/clean/dataset.json'),read(ROOT/'reports/obligations.json')))
