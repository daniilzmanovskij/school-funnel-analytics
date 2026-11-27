# Код написан при помощи ИИ.
"""One reproducible entry point. --postgres validates against a running demo database."""
from common import *
from generate import generate
from audit import audit
from analyze import analyze
from daily_report import build
import argparse,subprocess,sys,hashlib
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--postgres',action='store_true');args=p.parse_args()
 raw=generate();data,issues=audit(raw);metrics=analyze(data)
 if args.postgres:
  from database import load
  load(data,read(ROOT/'reports/obligations.json'))
 subprocess.run([sys.executable,str(ROOT/'src/build_ui.py')],check=True)
 build();files=['data/raw/dataset.json','data/clean/dataset.json','reports/metrics.json','reports/obligations.json']
 dump(ROOT/'reports/reproducibility.json',{'seed':SEED,'rule_version':VERSION,'snapshot':iso(SNAPSHOT),'sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files}})
 print('Synthetic pipeline complete:',metrics['stages'],'quality issues:',len(issues))
