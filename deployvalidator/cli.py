"""CLI for local use and deployment pipelines."""
import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .checks import capture,context,file_sha256,summary
from .config import change_id,profile
from .reports import csv_report,html_report,payload
from .store import Store


def read_profile(path):
    with open(path,"rb") as f:
        raw=f.read(128*1024+1)
    if len(raw)>128*1024: raise ValueError("Profile is too large.")
    return profile(json.loads(raw))


def main(argv=None):
    parser=argparse.ArgumentParser(prog="deployvalidator",description="Read-only middleware pre/post deployment validation")
    parser.add_argument("--version",action="version",version=__version__)
    sub=parser.add_subparsers(dest="command",required=True)
    for name in ("pre","post","report","serve"):
        p=sub.add_parser(name)
        p.add_argument("--data-dir",default="validator-data")
        if name in ("pre","post","report"): p.add_argument("--change",required=True)
        if name in ("pre","post","serve"): p.add_argument("--ca-file")
        if name in ("pre","post"): p.add_argument("--artifact",help="Local artifact whose SHA-256 will be verified")
        if name=="pre": p.add_argument("--config",required=True)
        if name=="report":
            p.add_argument("--format",choices=("html","csv","json"),default="html")
            p.add_argument("--attempt",type=int)
            p.add_argument("--output",help="Write report to the specified local file")
        if name=="serve": p.add_argument("--port",type=int,default=8771)
    args=parser.parse_args(argv)
    try:
        store=Store(args.data_dir)
        if args.command=="serve":
            if not 1024<=args.port<=65535: raise ValueError("Port must be 1024–65535.")
            from .server import serve
            serve(args.port,store,context(args.ca_file)); return 0
        cid=change_id(args.change); existing=store.get(cid)
        if args.command=="report":
            data=payload(existing,args.attempt)
            if args.format=="json": out=json.dumps(data,indent=2,ensure_ascii=False)
            elif args.format=="csv": out=csv_report(existing,args.attempt)
            else: out=html_report(existing,args.attempt)
            if args.output: Path(args.output).write_text(out,encoding="utf-8")
            else: print(out)
            return 0
        if args.command=="pre":
            if existing: raise ValueError("Change ID already has a baseline.")
            cfg=read_profile(args.config)
        else:
            if not existing: raise ValueError("Capture a baseline first.")
            if existing["synthetic"]: raise ValueError("Synthetic demo changes cannot be validated against live targets.")
            cfg=existing["profile"]
        actual=file_sha256(args.artifact) if args.artifact else None
        if actual and not cfg["artifact_sha256"]: raise ValueError("Configure artifact_sha256 in the profile before checking an artifact.")
        snap=capture(cfg,args.command,context(args.ca_file),actual)
        if args.command=="pre":
            change=store.create(cid,cfg,snap); status=summary(snap)["status"]
        else:
            change=store.add_post(cid,snap); status=change["attempts"][0]["comparison"]["status"]
        print(json.dumps({"change_id":cid,"stage":args.command,"status":status,"snapshot":snap,"attempt":change["attempts"][0]["id"] if change["attempts"] else None},indent=2,ensure_ascii=False))
        return 0 if status=="pass" else 1
    except (OSError,ValueError,KeyError) as exc:
        print(f"deployvalidator: {exc}",file=sys.stderr);return 2


if __name__=="__main__":
    raise SystemExit(main())
