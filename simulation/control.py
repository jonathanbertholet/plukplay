"""Authenticated loopback command queue for this simulator, never robot hardware."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import secrets
import threading
import time

PORT=18890

class ControlBridge:
    def __init__(self,directory:Path):
        token_path=directory/'control.token'
        if not token_path.exists(): token_path.write_text(secrets.token_urlsafe(32))
        token_path.chmod(0o600)
        self.token=token_path.read_text().strip()
        self.pending=queue.SimpleQueue()
        self.lock=threading.Lock()
        self.snapshot={'simulation_only':True,'status':'starting'}
        bridge=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def reply(self,code,body):
                content=json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(content)))
                self.end_headers();self.wfile.write(content)
            def authenticated(self):
                if not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+bridge.token):
                    self.reply(401,{'error':'Unauthorized'});return False
                return True
            def do_GET(self):
                if not self.authenticated(): return
                if self.path!='/state': self.reply(404,{'error':'Not found'});return
                with bridge.lock: result=dict(bridge.snapshot)
                self.reply(200,result)
            def do_POST(self):
                if not self.authenticated(): return
                if self.path!='/command': self.reply(404,{'error':'Not found'});return
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=65536: raise ValueError('Invalid request size')
                    body=json.loads(self.rfile.read(length))
                    if not isinstance(body,dict): raise ValueError('Expected an object')
                except (ValueError,TypeError) as e:
                    self.reply(400,{'error':str(e)});return
                item={'body':body,'done':threading.Event(),'result':None,'deadline':time.monotonic()+14,'cancelled':False}
                bridge.pending.put(item)
                if not item['done'].wait(15):
                    item['cancelled']=True
                    self.reply(504,{'error':'Simulator did not respond'});return
                self.reply(400 if 'error' in item['result'] else 200,item['result'])
        self.server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
    def publish(self,state):
        with self.lock: self.snapshot=state
    def close(self):
        self.server.shutdown();self.server.server_close()
