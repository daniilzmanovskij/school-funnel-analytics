# Код написан при помощи ИИ.
from common import *
import hashlib,subprocess,sys
files=['data/raw/dataset.json','data/clean/dataset.json','reports/metrics.json','reports/obligations.json']
hashes=lambda:{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files}
before=hashes();subprocess.run([sys.executable,str(ROOT/'src/run_pipeline.py')],check=True);after=hashes()
assert before==after,'Reproducibility mismatch'
dump(ROOT/'reports/reproducibility_check.json',{'identical':True,'files':after,'seed':SEED,'snapshot':iso(SNAPSHOT)})
print('Verified identical SHA-256 for raw, clean, metrics and obligations.')
