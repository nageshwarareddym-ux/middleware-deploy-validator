"""Loopback-only UI. No remote authentication, proxy support, or file uploads."""
import json
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from .checks import capture,summary
from .config import change_id,digest,profile
from .demo import demo
from .reports import csv_report,html_report,payload

STATIC=Path(__file__).with_name("static")
MAX_BODY=128*1024
CSP="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; connect-src 'self'"


class ValidatorServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,store,ctx):
        if address[0]!="127.0.0.1": raise ValueError("Server must bind to loopback.")
        self.store=store;self.ctx=ctx;self.capture_lock=threading.Lock()
        super().__init__(address,Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def send(self,status,content,mime="application/json; charset=utf-8",filename=None,report=False):
        if isinstance(content,str): content=content.encode()
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy",CSP if not report else "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if filename: self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
        self.end_headers()
        try: self.wfile.write(content)
        except (BrokenPipeError,ConnectionResetError,TimeoutError): pass

    def js(self,status,data): self.send(status,json.dumps(data,ensure_ascii=False))
    def error(self,status,msg): self.js(status,{"error":msg})

    def allow(self,write=False):
        host=self.headers.get("Host","")
        allowed={f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
        if host not in allowed:
            self.error(403,"Loopback host required.");return False
        origin=self.headers.get("Origin")
        if origin and origin!="http://"+host:
            self.error(403,"Cross-origin requests are not permitted.");return False
        if write and (self.headers.get("X-Deploy-Validator")!="1" or self.headers.get_content_type()!="application/json"):
            self.error(415,"JSON request and validator header required.");return False
        return True

    def do_GET(self):
        if not self.allow(): return
        try:
            p=urlsplit(self.path);q=parse_qs(p.query)
            if p.path in ("/","/app.js","/style.css"):
                path,mime={"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8")}[p.path]
                return self.send(200,(STATIC/path).read_bytes(),mime)
            if p.path=="/api/changes": return self.js(200,{"changes":self.server.store.list()})
            if p.path in ("/api/change","/api/report"):
                cid=change_id(q.get("id",[""])[0]);c=self.server.store.get(cid)
                if not c: return self.error(404,"Change not found.")
                if p.path=="/api/change": return self.js(200,c)
                fmt=q.get("format",["html"])[0]
                attempt=int(q["attempt"][0]) if "attempt" in q else None
                if fmt=="csv": return self.send(200,csv_report(c,attempt),"text/csv; charset=utf-8",f"{cid}.csv")
                if fmt=="json": return self.send(200,json.dumps(payload(c,attempt),indent=2),filename=f"{cid}.json")
                if fmt=="html": return self.send(200,html_report(c,attempt),"text/html; charset=utf-8",f"{cid}.html",report=True)
                return self.error(400,"Unknown report format.")
            self.error(404,"Not found.")
        except (ValueError,KeyError): self.error(400,"Invalid change ID, format, or attempt.")
        except OSError: self.error(500,"Unable to read local data.")

    def do_POST(self):
        if not self.allow(True): return
        if self.path not in ("/api/pre","/api/post","/api/demo"): return self.error(404,"Not found.")
        try:
            if self.headers.get("Transfer-Encoding"): raise ValueError("Chunked requests are not supported.")
            length=int(self.headers.get("Content-Length","-1"))
            if not 0<length<=MAX_BODY: return self.error(413,"Request body exceeds size limit or is empty.")
            body=json.loads(self.rfile.read(length))
            if not isinstance(body,dict): raise ValueError("Request must be a JSON object.")
            allowed={"/api/pre":{"change_id","profile","artifact_hash"},"/api/post":{"change_id","artifact_hash"},"/api/demo":set()}[self.path]
            if set(body)-allowed: raise ValueError("Unexpected request fields.")
        except (ValueError,UnicodeError,TimeoutError,RecursionError): return self.error(400,"Invalid JSON request.")
        lock=self.server.capture_lock
        if not lock.acquire(blocking=False): return self.error(409,"Another validation is running. Wait for it to finish.")
        try:
            store=self.server.store
            if self.path=="/api/demo": return self.js(201,demo(store))
            cid=change_id(body.get("change_id"));actual=digest(body.get("artifact_hash"))
            existing=store.get(cid)
            if self.path=="/api/pre":
                if existing: raise ValueError("Change ID already has a saved baseline. Create a new change.")
                cfg=profile(body.get("profile"));stage="pre"
            else:
                if not existing: raise ValueError("Capture a baseline first.")
                if existing["synthetic"]: raise ValueError("Synthetic demo cannot be run against live targets.")
                cfg=existing["profile"];stage="post"
            if actual and not cfg["artifact_sha256"]: raise ValueError("Set an expected artifact hash before checking a file.")
            snap=capture(cfg,stage,self.server.ctx,actual)
            c=store.create(cid,cfg,snap) if stage=="pre" else store.add_post(cid,snap)
            self.js(201,c)
        except (ValueError,KeyError) as exc: self.error(400,str(exc))
        except (OSError,RuntimeError): self.error(500,"Validation or local storage failed.")
        finally: lock.release()


def serve(port,store,ctx):
    with ValidatorServer(("127.0.0.1",port),store,ctx) as server:
        print(f"Middleware Deployment Validator: http://127.0.0.1:{port}",flush=True)
        print("Read-only checks against authorized targets. Ctrl+C to exit.",flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: print("\nStopped.")
