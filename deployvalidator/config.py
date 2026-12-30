"""Strict, portable profile validation. Profiles must never contain secrets."""
import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit

ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
ENV = re.compile(r"^[A-Z][A-Z0-9_]{0,47}$")
HEX = re.compile(r"^[0-9a-fA-F]{64}$")
MAX_TARGETS = 12


def change_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Change ID: use 1–64 letters, digits, dots, underscores or hyphens; start with a letter or digit.")
    return value


def obj(value, allowed, label):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise ValueError(f"Invalid or unexpected fields in {label}.")
    return value


def label(value, name, max_len=100):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_len or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError(f"{name} must contain 1–{max_len} printable characters.")
    return value.strip()


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{name} must be an integer from {lo} to {hi}.")
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be true or false.")
    return value


def url(value, management=False):
    if not isinstance(value, str) or not value or len(value)>2048 or not value.isascii() or any(ord(c)<33 or ord(c)==127 for c in value) or any(c in value for c in "\\?#"):
        raise ValueError("Use an ASCII HTTP(S) URL without spaces, query strings or fragments.")
    try:
        p=urlsplit(value)
        port=p.port
        host=p.hostname
    except ValueError:
        raise ValueError("Invalid URL or port.") from None
    if p.scheme not in ("http","https") or not host or p.username is not None or p.password is not None or "@" in p.netloc or "%" in host:
        raise ValueError("Use HTTP(S) with no embedded credentials.")
    if port is not None and not 1<=port<=65535:
        raise ValueError("Invalid port.")
    if p.path.startswith("//") or re.search(r"%(?![0-9a-fA-F]{2})",p.path):
        raise ValueError("Invalid URL path.")
    path=p.path or "/"
    if management and path.rstrip("/")!="/management":
        raise ValueError("Management URL must end at /management.")
    authority=f"[{host}]" if ":" in host else host
    if port is not None: authority+=f":{port}"
    return urlunsplit((p.scheme,authority,"/management" if management else path,"",""))


def digest(value):
    if value is None or value=="": return None
    if not isinstance(value,str) or not HEX.fullmatch(value):
        raise ValueError("SHA-256 must be exactly 64 hexadecimal characters.")
    return value.lower()


def resource_name(value,name):
    value=label(value,name,120)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",value) or value in (".",".."):
        raise ValueError(f"{name} must use letters, digits, dashes, dots or underscores.")
    return value


def management(value):
    if value is None: return None
    d=obj(value,("url","credential_env","deployment","require_existing","datasources","max_heap_percent"),"management")
    endpoint=url(d.get("url"),True)
    prefix=d.get("credential_env") or None
    if prefix is not None:
        if not isinstance(prefix,str) or not ENV.fullmatch(prefix):
            raise ValueError("Credential prefix must be an uppercase environment variable prefix.")
        p=urlsplit(endpoint)
        if p.scheme!="https" and p.hostname not in ("127.0.0.1","::1"):
            raise ValueError("Credentials require HTTPS for non-loopback management URLs.")
    dep=d.get("deployment") or None
    if dep is not None: dep=resource_name(dep,"Deployment")
    ds=d.get("datasources",[])
    if not isinstance(ds,list) or len(ds)>5: raise ValueError("Configure at most five datasources per target.")
    ds=[resource_name(x,"Datasource") for x in ds]
    if len(ds)!=len(set(ds)): raise ValueError("Duplicate datasource names.")
    return {"url":endpoint,"credential_env":prefix,"deployment":dep,
            "require_existing":boolean(d.get("require_existing",False),"Require existing"),
            "datasources":ds,"max_heap_percent":integer(d.get("max_heap_percent",90),"Heap limit",1,100)}


def profile(value):
    d=obj(value,("name","environment","targets","artifact_sha256"),"profile")
    targets=d.get("targets")
    if not isinstance(targets,list) or not 1<=len(targets)<=MAX_TARGETS:
        raise ValueError(f"Configure 1–{MAX_TARGETS} targets.")
    result=[]
    for raw in targets:
        t=obj(raw,("name","url","timeout","expected_min","expected_max","max_latency_ms","max_regression_ms","management"),"target")
        low=integer(t.get("expected_min",200),"Minimum HTTP status",100,599)
        high=integer(t.get("expected_max",299),"Maximum HTTP status",100,599)
        if low>high: raise ValueError("Minimum HTTP status must not exceed maximum.")
        result.append({"name":label(t.get("name"),"Target name",80),"url":url(t.get("url")),
                       "timeout":integer(t.get("timeout",5),"Network timeout",1,15),
                       "expected_min":low,"expected_max":high,"max_latency_ms":integer(t.get("max_latency_ms",2000),"Latency limit",50,60000),
                       "max_regression_ms":integer(t.get("max_regression_ms",500),"Latency regression limit",0,60000),
                       "management":management(t.get("management"))})
    if len({t["name"] for t in result})!=len(result): raise ValueError("Target names must be unique.")
    return {"name":label(d.get("name"),"Application"),"environment":label(d.get("environment"),"Environment",60),
            "targets":result,"artifact_sha256":digest(d.get("artifact_sha256"))}


def fingerprint(cfg):
    canonical=json.dumps(cfg,sort_keys=True,separators=(",",":"),ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()
