# Код написан при помощи ИИ.
"""Loopback-only local REST API and interactive prototype. No external CRM writes."""
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from common import *
from workflow import connect,state,save,WorkflowError
import argparse
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(ROOT/'ui'),**kwargs)
 def reply(self,status,obj):
  raw=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_GET(self):
  if self.path=='/api/state':
   with connect(ROOT/'.runtime/prototype.sqlite') as db:self.reply(200,state(db))
  elif self.path in ['/api/metrics','/api/exceptions','/api/obligations']:
   self.reply(200,read(ROOT/('reports/'+self.path.split('/')[-1]+'.json')))
  else:super().do_GET()
 def do_POST(self):
  if self.path!='/api/contact-result':return self.reply(404,{'error':'Not found'})
  if self.headers.get('Origin') not in [None,'http://127.0.0.1:'+str(self.server.server_port),'http://localhost:'+str(self.server.server_port)]:return self.reply(403,{'error':'Local origin only'})
  try:
   size=int(self.headers.get('Content-Length','0'))
   if size>16000:raise WorkflowError('Запрос слишком большой.',413)
   body=json.loads(self.rfile.read(size));
   with connect(ROOT/'.runtime/prototype.sqlite') as db:result=save(db,body)
   self.reply(200,result)
  except WorkflowError as e:self.reply(e.status,{'error':str(e)})
  except (ValueError,TypeError):self.reply(400,{'error':'Некорректный JSON'})
  except Exception:self.reply(500,{'error':'Сохранение отменено; состояние не изменилось.'})
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8769);args=p.parse_args();(ROOT/'.runtime').mkdir(exist_ok=True)
 print(f'Local synthetic prototype: http://127.0.0.1:{args.port}',flush=True);ThreadingHTTPServer(('127.0.0.1',args.port),Handler).serve_forever()
