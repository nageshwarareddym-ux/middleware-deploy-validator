"""Compare the same profile's pre/post evidence."""
from .checks import summary
from .config import fingerprint


def compare(cfg,pre,post):
    if pre["stage"]!="pre" or post["stage"]!="post" or pre["profile_hash"]!=fingerprint(cfg) or post["profile_hash"]!=pre["profile_hash"]:
        raise ValueError("Cannot compare captures from different profiles or stages.")
    if pre["synthetic"]!=post["synthetic"]: raise ValueError("Cannot mix demo and real evidence.")
    pnames=[x["name"] for x in pre["targets"]]; qnames=[x["name"] for x in post["targets"]]
    if pnames!=qnames or pnames!=[t["name"] for t in cfg["targets"]]: raise ValueError("Target inventory differs.")
    rows=[]; nodes=[]
    for t,b,a in zip(cfg["targets"],pre["targets"],post["targets"]):
        old={c["key"]:c for c in b["checks"]}
        new={c["key"]:c for c in a["checks"]}
        if old.keys()!=new.keys(): raise ValueError("Check inventory differs.")
        node_fail=False
        for key,c in new.items():
            previous=old[key]
            failed=c["status"]=="fail" or previous["status"]=="fail"
            delta=None
            detail=c["detail"]
            if key=="http" and c["status"]==previous["status"]=="pass" and c.get("latency_ms") is not None and previous.get("latency_ms") is not None:
                delta=round(c["latency_ms"]-previous["latency_ms"],1)
                if t["max_regression_ms"] and delta>t["max_regression_ms"]:
                    failed=True; detail+=f"; latency increased by {delta} ms (limit {t['max_regression_ms']} ms)"
            if previous["status"]=="fail": detail+="; pre-check failed"
            status="fail" if failed else "skip" if c["status"]=="skip" else "pass"
            node_fail|=failed
            rows.append({"target":t["name"],"check":c["title"],"key":key,"pre":previous,"post":c,"delta_ms":delta,"status":status,"detail":detail})
        nodes.append({"name":t["name"],"status":"fail" if node_fail else "pass",
                      "pre_http":old["http"],"post_http":new["http"]})
    if cfg["artifact_sha256"]:
        b,a=pre["artifact"],post["artifact"]
        if not b or not a: raise ValueError("Missing artifact evidence.")
        failed=b["status"]=="fail" or a["status"]=="fail"
        rows.append({"target":"Artifact","check":"Artifact SHA-256","key":"artifact","pre":b,"post":a,"delta_ms":None,
                     "status":"fail" if failed else "pass","detail":a["detail"]+("; pre-check failed" if b["status"]=="fail" else "")})
    return {"status":"fail" if any(r["status"]=="fail" for r in rows) else "pass","rows":rows,"nodes":nodes,
            "pre_summary":summary(pre),"post_summary":summary(post),"synthetic":pre["synthetic"]}
