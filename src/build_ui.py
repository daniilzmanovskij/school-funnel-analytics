# Код написан при помощи ИИ.
from common import *
data=read(ROOT/'data/clean/dataset.json')
apps=[dict(a,week=dt(a['created_at']).astimezone(MSK).strftime('%G-W%V')) for a in data['applications'] if not a['duplicate_of_id']]
bundle={'funnel':read(ROOT/'reports/funnel_rows.json'),'obligations':read(ROOT/'reports/obligations.json'),'apps':apps}
(ROOT/'ui/data.js').write_text('const DATA='+json.dumps(bundle,ensure_ascii=False)+';',encoding='utf-8')
print('Offline dashboard data generated.')
