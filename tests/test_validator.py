import base64
import hashlib
import http.client
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit

from deployvalidator.config import profile,change_id,fingerprint
from deployvalidator.checks import capture,context,file_sha256,summary
from deployvalidator.compare import compare
from deployvalidator.store import Store
from deployvalidator.reports import csv_report,html_report,payload
from deployvalidator.demo import demo
from deployvalidator.server import ValidatorServer


class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        path=urlsplit(self.path).path
        self.server.requests.append((self.command,self.path))
        if path=="/health":
            if self.server.delay: time.sleep(self.server.delay)
            self.send_response(self.server.code);self.end_headers()
        elif path=="/redirect":
            self.send_response(302);self.send_header("Location","/health");self.end_headers()
        elif path.startswith("/management"):
            if self.server.auth and self.headers.get("Authorization")!="Basic "+base64.b64encode(b"demo:local-only").decode():
                self.send_response(401);self.send_header("WWW-Authenticate",'Basic realm="Test"');self.end_headers();return
            q=parse_qs(urlsplit(self.path).query)
            if q.get("operation")!=["attribute"]: self.send_error(400);return
            attr=q.get("name",[""])[0]
            data={"server-state":"running","heap-memory-usage":{"used":25,"max":100},"status":self.server.deployment,"enabled":True}
            if attr not in data: self.send_error(404);return
            value=data[attr]
            body=json.dumps({"outcome":"success","result":value} if not self.server.raw else value).encode()
            self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        else:self.send_error(404)


class LocalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="deploy-test-",dir=Path.cwd())
        self.store=Store(self.tmp.name)
        self.s=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
        self.s.code=200;self.s.delay=0;self.s.auth=False;self.s.raw=False;self.s.deployment="OK";self.s.requests=[]
        self.thread=threading.Thread(target=self.s.serve_forever,daemon=True);self.thread.start()
        self.base=f"http://127.0.0.1:{self.s.server_port}"
        self.cfg=profile({"name":"Payment","environment":"Test","targets":[{"name":"JBOSS-01","url":self.base+"/health"}]})
        self.ctx=context()
    def tearDown(self):
        self.s.shutdown();self.s.server_close();self.thread.join();self.tmp.cleanup()
    def snap(self,stage="pre",cfg=None,actual=None):return capture(cfg or self.cfg,stage,self.ctx,actual)
    def mgmt(self,**extra):
        raw={"name":"Payment","environment":"Test","targets":[{"name":"JBOSS-01","url":self.base+"/health","management":{"url":self.base+"/management","deployment":"payment.war","datasources":["ExampleDS"],**extra}}]}
        return profile(raw)
    def test_healthy(self):
        s=self.snap();self.assertEqual(summary(s)["status"],"pass");self.assertEqual(s["targets"][0]["checks"][0]["value"],200)
    def test_failed_response_and_redirect(self):
        self.s.code=503
        self.assertEqual(summary(self.snap())["status"],"fail")
        self.cfg["targets"][0]["url"]=self.base+"/redirect";self.s.requests.clear()
        c=self.snap()["targets"][0]["checks"][0]
        self.assertEqual(c["value"],302);self.assertEqual(len(self.s.requests),1)
    def test_slow_threshold(self):
        self.cfg["targets"][0]["max_latency_ms"]=50;self.s.delay=.11
        self.assertEqual(summary(self.snap())["status"],"fail")
    def test_pre_post_and_retry(self):
        pre=self.snap();self.store.create("CHG-1",self.cfg,pre);self.s.code=503
        c=self.store.add_post("CHG-1",self.snap("post"));self.assertEqual(c["attempts"][0]["comparison"]["status"],"fail")
        self.s.code=200;c=self.store.add_post("CHG-1",self.snap("post"));self.assertEqual(c["attempts"][0]["comparison"]["status"],"pass");self.assertEqual(len(c["attempts"]),2)
        self.assertEqual(Store(self.tmp.name).get("CHG-1")["pre"],pre)
        with self.assertRaises(ValueError): self.store.create("CHG-1",self.cfg,pre)
    def test_failed_baseline_blocks_post_pass(self):
        self.s.code=503;pre=self.snap();self.s.code=200
        self.assertEqual(compare(self.cfg,pre,self.snap("post"))["status"],"fail")
    def test_regression(self):
        self.cfg["targets"][0]["max_regression_ms"]=10
        pre=self.snap();self.s.delay=.07
        r=compare(self.cfg,pre,self.snap("post"))
        self.assertEqual(r["status"],"fail");self.assertGreater(r["rows"][0]["delta_ms"],10)
    def test_baseline_profile_mismatch(self):
        pre=self.snap();changed=json.loads(json.dumps(self.cfg));changed["targets"][0]["max_latency_ms"]=10000
        with self.assertRaises(ValueError):compare(self.cfg,pre,self.snap("post",changed))
    def test_management_checks(self):
        cfg=self.mgmt();pre=self.snap(cfg=cfg)
        self.assertEqual([c["status"] for c in pre["targets"][0]["checks"]],["pass","pass","pass","skip","pass"])
        self.assertEqual(summary(self.snap("post",cfg))["status"],"pass")
        self.assertTrue(all(method=="GET" for method,path in self.s.requests));self.assertTrue(any("name=server-state" in p for _,p in self.s.requests))
    def test_raw_management_result_and_failed_deployment(self):
        self.s.raw=True;self.s.deployment="FAILED"
        cfg=self.mgmt(require_existing=True)
        self.assertEqual(summary(self.snap(cfg=cfg))["status"],"fail")
        self.s.deployment="OK";self.assertEqual(summary(self.snap("post",cfg))["status"],"pass")
    def test_management_heap_limit(self):
        cfg=self.mgmt(max_heap_percent=20)
        self.assertEqual(summary(self.snap("post",cfg))["status"],"fail")
    def test_missing_credentials(self):
        with patch.dict(os.environ,{},clear=True):
            r=self.snap("post",self.mgmt(credential_env="TEST"))
        self.assertEqual(summary(r)["status"],"fail");self.assertIn("credentials",r["targets"][0]["checks"][1]["detail"])
    def test_basic_auth_endpoint_binding(self):
        self.s.auth=True; cfg=self.mgmt(credential_env="TEST")
        env={"TEST_USER":"demo","TEST_PASSWORD":"local-only","TEST_URL":self.base+"/management"}
        with patch.dict(os.environ,env):
            s=self.snap("post",cfg)
        self.assertEqual(summary(s)["status"],"pass")
        self.assertNotIn("local-only",json.dumps(s))
        env["TEST_URL"]="https://other.example.invalid/management"
        with patch.dict(os.environ,env): s=self.snap("post",cfg)
        self.assertEqual(summary(s)["status"],"fail")
        self.assertIn("binding",s["targets"][0]["checks"][1]["detail"])
    def test_artifact_mismatch(self):
        p=Path(self.tmp.name)/"sample.war";p.write_bytes(b"sample")
        actual=file_sha256(p);self.assertEqual(actual,hashlib.sha256(b"sample").hexdigest())
        self.cfg["artifact_sha256"]=actual
        self.assertEqual(summary(self.snap(actual=actual))["status"],"pass")
        self.assertEqual(summary(self.snap(actual="0"*64))["status"],"fail")
        self.assertEqual(summary(self.snap())["status"],"fail")
    def test_reports_escape_and_csv_guard(self):
        self.cfg["name"]="<script>alert(1)</script>";self.cfg["targets"][0]["name"]="=danger"
        c=self.store.create("CHG-2",self.cfg,self.snap());c=self.store.add_post("CHG-2",self.snap("post"))
        self.assertNotIn("<script>alert(1)</script>",html_report(c));self.assertIn("&lt;script&gt;",html_report(c))
        self.assertIn("'=danger",csv_report(c));self.assertEqual(payload(c)["status"],"pass")
    def test_demo_synthetic(self):
        before=len(self.s.requests);c=demo(self.store)
        self.assertTrue(c["synthetic"]);self.assertEqual(c["attempts"][0]["comparison"]["status"],"fail")
        self.assertEqual(len(self.s.requests),before)
        self.assertIn("SYNTHETIC DEMO",html_report(c))
    def test_cli_exit_codes(self):
        p=Path(self.tmp.name)/"profile.json";p.write_text(json.dumps(self.cfg))
        def run(*args):return subprocess.run([sys.executable,"-m","deployvalidator",*args,"--data-dir",self.tmp.name],capture_output=True,text=True,timeout=15)
        self.assertEqual(run("pre","--config",str(p),"--change","CLI-1").returncode,0)
        self.s.code=503;self.assertEqual(run("post","--change","CLI-1").returncode,1)
        r=run("report","--change","CLI-1","--format","json");self.assertEqual(r.returncode,0);self.assertEqual(json.loads(r.stdout)["status"],"fail")
        self.assertEqual(run("post","--change","MISSING").returncode,2)
    def test_dashboard_api(self):
        server=ValidatorServer(("127.0.0.1",0),self.store,self.ctx)
        th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
        def request(method,path,data=None,headers=None):
            h=headers or {}
            c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=8)
            try:
                if data is not None:
                    h={"Content-Type":"application/json","X-Deploy-Validator":"1",**h}
                c.request(method,path,json.dumps(data) if data is not None else None,h)
                r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
            finally:c.close()
        try:
            status,headers,raw=request("GET","/");self.assertEqual(status,200);self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
            self.assertEqual(request("GET","/api/changes",headers={"Host":"evil.invalid"})[0],403)
            self.assertEqual(request("POST","/api/demo",{},{"Origin":"https://evil.invalid"})[0],403)
            self.assertEqual(request("POST","/api/demo",{},{"X-Deploy-Validator":"0"})[0],415)
            self.assertEqual(request("POST","/api/pre",{"change_id":"WEB-1","profile":self.cfg})[0],201)
            self.assertEqual(request("POST","/api/post",{"change_id":"WEB-1","profile":self.cfg})[0],400)
            self.assertEqual(request("POST","/api/post",{"change_id":"WEB-1"})[0],201)
            status,headers,raw=request("GET","/api/report?id=WEB-1&format=html");self.assertEqual(status,200);self.assertIn("attachment",headers["Content-Disposition"])
            self.assertIn(b"PASS",raw)
        finally:server.shutdown();server.server_close();th.join()


class ValidationTests(unittest.TestCase):
    def test_invalid_ids(self):
        for x in ("../abc","/file","",None,"x y"):
            with self.subTest(x=x),self.assertRaises(ValueError):change_id(x)
    def test_invalid_urls_and_fields(self):
        for endpoint in ("file:///x","http://a:99999/","http://user:pw@x/","http://x/a?token=1","http://x/#x","http://x/\\y"):
            with self.subTest(endpoint=endpoint),self.assertRaises(ValueError):profile({"name":"X","environment":"Y","targets":[{"name":"N","url":endpoint}]})
        with self.assertRaises(ValueError):profile({"name":"X","environment":"Y","targets":[{"name":"N","url":"http://x","timeout":True}]})
    def test_remote_insecure_credentials_rejected(self):
        with self.assertRaises(ValueError):profile({"name":"X","environment":"Y","targets":[{"name":"N","url":"http://x","management":{"url":"http://x:9990/management","credential_env":"TEST"}}]})
    def test_management_path_injection(self):
        with self.assertRaises(ValueError):profile({"name":"X","environment":"Y","targets":[{"name":"N","url":"http://x","management":{"url":"http://x:9990/management","deployment":"../other"}}]})
    def test_hash_normalization(self):
        raw={"name":"X","environment":"Y","targets":[{"name":"N","url":"http://x"}],"artifact_sha256":"A"*64}
        cfg=profile(raw)
        self.assertEqual(cfg["artifact_sha256"],"a"*64);self.assertEqual(fingerprint(cfg),fingerprint(profile(cfg)))


class TLSTests(unittest.TestCase):
    def test_trusted_and_untrusted_tls(self):
        import shutil
        if not shutil.which("openssl"): self.skipTest("OpenSSL not installed")
        with tempfile.TemporaryDirectory(prefix="deploy-test-",dir=Path.cwd()) as directory:
            cert=Path(directory)/"cert.pem";key=Path(directory)/"key.pem"
            proc=subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-sha256","-days","1",
                                 "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                                 "-out",str(cert),"-keyout",str(key)],capture_output=True,timeout=30)
            if proc.returncode: self.skipTest("OpenSSL could not generate local certificate")
            with ThreadingHTTPServer(("127.0.0.1",0),Fixture) as s:
                s.code=200;s.delay=0;s.requests=[]
                ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
                s.socket=ctx.wrap_socket(s.socket,server_side=True)
                t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
                try:
                    cfg=profile({"name":"TLS","environment":"Test","targets":[{"name":"TLS-1","url":f"https://localhost:{s.server_port}/health"}]})
                    self.assertEqual(summary(capture(cfg,"pre",context()))["status"],"fail")
                    self.assertEqual(summary(capture(cfg,"pre",context(cert)))["status"],"pass")
                    cfg["targets"][0]["url"]=f"https://127.0.0.1:{s.server_port}/health"
                    self.assertEqual(summary(capture(cfg,"pre",context(cert)))["status"],"fail")
                finally:s.shutdown();t.join()
