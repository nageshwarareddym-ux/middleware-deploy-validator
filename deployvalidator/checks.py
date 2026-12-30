"""Read-only checks; no raw response body, credentials, or arbitrary operations are retained."""
import concurrent.futures
import hashlib
import http.client
import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from .config import digest, fingerprint, profile, url

MAX_RESPONSE=1024*1024


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")


def context(ca_file=None):
    ctx=ssl.create_default_context()
    if ca_file: ctx.load_verify_locations(cafile=ca_file)
    return ctx


def result(key, title, status, detail, value=None, **extra):
    return dict(key=key,title=title,status=status,detail=detail,value=value,**extra)


def network_reason(exc):
    if isinstance(exc,urllib.error.URLError): return network_reason(exc.reason)
    if isinstance(exc,ssl.SSLCertVerificationError): return "TLS certificate verification failed"
    if isinstance(exc,ssl.SSLError): return "TLS connection failed"
    if isinstance(exc,(TimeoutError,socket.timeout)): return "Network timeout"
    if isinstance(exc,socket.gaierror): return "DNS lookup failed"
    if isinstance(exc,ConnectionRefusedError): return "Connection refused"
    return "Network or protocol error"


def http_check(t,ctx):
    p=urlsplit(t["url"]); start=time.monotonic(); conn=None
    try:
        cls=http.client.HTTPSConnection if p.scheme=="https" else http.client.HTTPConnection
        options={"timeout":t["timeout"]}
        if p.scheme=="https": options["context"]=ctx
        conn=cls(p.hostname,p.port,**options)
        conn.request("GET",p.path or "/",headers={"User-Agent":"MiddlewareDeployValidator/0.1","Accept":"*/*","Connection":"close"})
        resp=conn.getresponse()
        code=resp.status
        resp.close()
        ms=round((time.monotonic()-start)*1000,1)
        if not t["expected_min"]<=code<=t["expected_max"]:
            return result("http","HTTP health","fail",f"Unexpected HTTP {code}",code,latency_ms=ms)
        if ms>t["max_latency_ms"]:
            return result("http","HTTP health","fail",f"HTTP {code}; latency exceeded limit",code,latency_ms=ms)
        return result("http","HTTP health","pass",f"HTTP {code}",code,latency_ms=ms)
    except (OSError,http.client.HTTPException,ValueError) as exc:
        return result("http","HTTP health","fail",network_reason(exc),None,latency_ms=round((time.monotonic()-start)*1000,1))
    finally:
        if conn: conn.close()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None


class ManagementError(Exception):
    pass


class Management:
    """Only fixed GET read-attribute requests to a configured management origin."""
    def __init__(self,m,timeout,ctx):
        handlers=[urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ctx)]
        prefix=m["credential_env"]
        if prefix:
            user,password=os.environ.get(prefix+"_USER"),os.environ.get(prefix+"_PASSWORD")
            if not user or not password:
                raise ManagementError("Management credentials are missing from the configured environment variables")
            try:
                bound_url=url(os.environ.get(prefix+"_URL"),True)
            except ValueError:
                raise ManagementError("Credential endpoint binding is missing or invalid") from None
            if bound_url!=m["url"]:
                raise ManagementError("Credential endpoint binding does not match the configured management URL")
            mgr=urllib.request.HTTPPasswordMgrWithDefaultRealm()
            mgr.add_password(None,m["url"]+"/",user,password)
            mgr.add_password(None,m["url"],user,password)
            handlers += [urllib.request.HTTPDigestAuthHandler(mgr),urllib.request.HTTPBasicAuthHandler(mgr)]
        self.opener=urllib.request.build_opener(*handlers)
        self.url=m["url"]
        self.timeout=timeout

    def attribute(self,path,name):
        # Each component is encoded individually. The caller can only request known attribute names.
        endpoint=self.url + ("/"+"/".join(quote(x,safe="") for x in path) if path else "")
        endpoint+="?"+urlencode({"operation":"attribute","name":name})
        try:
            request=urllib.request.Request(endpoint,headers={"Accept":"application/json","User-Agent":"MiddlewareDeployValidator/0.1"},method="GET")
            with self.opener.open(request,timeout=self.timeout) as response:
                raw=response.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE: raise ManagementError("Management response exceeded size limit")
            data=json.loads(raw)
            if isinstance(data,dict) and "outcome" in data:
                if data.get("outcome")!="success" or "result" not in data:
                    raise ManagementError("Management read failed or is not supported")
                return data["result"]
            # Some GET management implementations return the attribute directly.
            # The caller still checks the exact expected type/value.
            return data
        except urllib.error.HTTPError as exc:
            code=exc.code;exc.close()
            raise ManagementError(f"Management HTTP {code}") from None
        except (OSError,http.client.HTTPException,urllib.error.URLError) as exc:
            raise ManagementError(network_reason(exc)) from None
        except (ValueError,UnicodeError,TypeError):
            raise ManagementError("Invalid management response") from None


def management_checks(t,stage,ctx):
    m=t["management"]
    if not m: return []
    planned=[("server","Server state")]
    planned.append(("heap","JVM heap utilization"))
    if m["deployment"]: planned.append(("deployment","Deployment status"))
    planned.extend((f"ds:{n}","Datasource "+n) for n in m["datasources"])
    try:
        api=Management(m,t["timeout"],ctx)
    except ManagementError as exc:
        return [result(k,n,"fail",str(exc)) for k,n in planned]
    checks=[]
    def check(key,title,read,evaluate):
        try:
            value=read()
            status,detail,actual=evaluate(value)
            checks.append(result(key,title,status,detail,actual))
        except ManagementError as exc:
            checks.append(result(key,title,"fail",str(exc)))
    check("server","Server state",lambda:api.attribute([],"server-state"),
          lambda v:("pass","Server is running","running") if v=="running" else ("fail","Server is not in running state",None))
    def heap(v):
        if not isinstance(v,dict) or type(v.get("used")) is not int or type(v.get("max")) is not int or v["used"]<0 or v["max"]<=0:
            return "fail","Heap usage or maximum is unavailable",None
        pct=round(v["used"]*100/v["max"],1)
        return ("pass" if pct<=m["max_heap_percent"] else "fail",f"{pct}% of maximum heap",pct)
    check("heap","JVM heap utilization",lambda:api.attribute(["core-service","platform-mbean","type","memory"],"heap-memory-usage"),heap)
    if m["deployment"]:
        if stage=="pre" and not m["require_existing"]:
            checks.append(result("deployment","Deployment status","skip","New or replacement deployment; pre-stage status not required"))
        else:
            check("deployment","Deployment status",lambda:api.attribute(["deployment",m["deployment"]],"status"),
                  lambda v:("pass","Deployment reports OK","OK") if v=="OK" else ("fail","Deployment does not report OK",None))
    for name in m["datasources"]:
        check("ds:"+name,"Datasource "+name,lambda n=name:api.attribute(["subsystem","datasources","data-source",n],"enabled"),
              lambda v:("pass","Datasource configured as enabled",True) if v is True else ("fail","Datasource is not enabled",False))
    return checks


def file_sha256(path):
    h=hashlib.sha256()
    p=Path(path)
    if not p.is_file(): raise ValueError("Artifact path must be a regular file.")
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()


def artifact_check(cfg,actual):
    expected=cfg["artifact_sha256"]
    if not expected: return None
    actual=digest(actual)
    if not actual: return result("artifact","Artifact SHA-256","fail","Artifact hash required")
    return result("artifact","Artifact SHA-256","pass" if actual==expected else "fail",
                  "Hash matches expected artifact" if actual==expected else "Hash mismatch",actual)


def capture(cfg,stage,ctx,actual_hash=None):
    if stage not in ("pre","post"): raise ValueError("Invalid capture stage.")
    cfg=profile(cfg); started=utc()
    def target(t):
        return {"name":t["name"],"checks":[http_check(t,ctx)]+management_checks(t,stage,ctx)}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        nodes=list(pool.map(target,cfg["targets"]))
    a=artifact_check(cfg,actual_hash)
    return {"stage":stage,"started_at":started,"completed_at":utc(),"profile_hash":fingerprint(cfg),
            "targets":nodes,"artifact":a,"synthetic":False}


def summary(snapshot):
    checks=[c for n in snapshot["targets"] for c in n["checks"]]+([snapshot["artifact"]] if snapshot["artifact"] else [])
    return {"pass":sum(c["status"]=="pass" for c in checks),"fail":sum(c["status"]=="fail" for c in checks),
            "skip":sum(c["status"]=="skip" for c in checks),"status":"fail" if any(c["status"]=="fail" for c in checks) else "pass"}
