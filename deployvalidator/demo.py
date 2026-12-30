"""Explicitly synthetic demo; never treated as real evidence."""
import uuid
from .config import profile,fingerprint
from .checks import result,utc


def demo(store):
    cid="DEMO-"+uuid.uuid4().hex[:8].upper()
    cfg=profile({"name":"Payment service","environment":"Synthetic demo","targets":[
        {"name":f"JBOSS-{i:02}","url":f"http://node-{i}.example.invalid/health","max_regression_ms":250} for i in range(1,5)]})
    def snap(stage):
        values=[120,150,110,128] if stage=="pre" else [135,160,125,205]
        nodes=[]
        for t,ms in zip(cfg["targets"],values):
            code=503 if stage=="post" and t["name"]=="JBOSS-04" else 200
            nodes.append({"name":t["name"],"checks":[result("http","HTTP health","pass" if code==200 else "fail",f"HTTP {code}" if code==200 else "Unexpected HTTP 503",code,latency_ms=ms)]})
        timestamp=utc()
        return {"stage":stage,"started_at":timestamp,"completed_at":timestamp,"profile_hash":fingerprint(cfg),"targets":nodes,"artifact":None,"synthetic":True}
    store.create(cid,cfg,snap("pre"))
    return store.add_post(cid,snap("post"))
