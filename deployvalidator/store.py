"""SQLite-backed immutable pre snapshots and append-only post attempts."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import change_id, profile, fingerprint
from .compare import compare
from .checks import summary

SCHEMA="""
CREATE TABLE IF NOT EXISTS changes (
  change_id TEXT PRIMARY KEY,
  profile TEXT NOT NULL,
  pre TEXT NOT NULL,
  synthetic INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  change_id TEXT NOT NULL REFERENCES changes(change_id),
  post TEXT NOT NULL,
  comparison TEXT NOT NULL,
  captured_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_change ON attempts(change_id,id);
"""


class Store:
    def __init__(self,directory):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.path=self.directory/"validator.sqlite3"
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db: yield db
        finally: db.close()

    def create(self,cid,cfg,pre):
        cid=change_id(cid); cfg=profile(cfg)
        if pre["stage"]!="pre" or pre["profile_hash"]!=fingerprint(cfg): raise ValueError("Invalid baseline evidence.")
        try:
            with self.connect() as db:
                db.execute("INSERT INTO changes VALUES (?,?,?,?,?)",(cid,json.dumps(cfg),json.dumps(pre),int(pre["synthetic"]),pre["completed_at"]))
        except sqlite3.IntegrityError:
            raise ValueError("This change ID already has a baseline. Use a new ID to start over.") from None
        return self.get(cid)

    def get(self,cid):
        cid=change_id(cid)
        with self.connect() as db:
            r=db.execute("SELECT * FROM changes WHERE change_id=?",(cid,)).fetchone()
            if not r: return None
            posts=db.execute("SELECT id,post,comparison,captured_at FROM attempts WHERE change_id=? ORDER BY id DESC LIMIT 50",(cid,)).fetchall()
        return {"change_id":cid,"profile":json.loads(r["profile"]),"pre":json.loads(r["pre"]),
                "created_at":r["created_at"],"synthetic":bool(r["synthetic"]),
                "attempts":[{"id":a["id"],"post":json.loads(a["post"]),"comparison":json.loads(a["comparison"]),"captured_at":a["captured_at"]} for a in posts]}

    def add_post(self,cid,post):
        cid=change_id(cid)
        with self.connect() as db:
            r=db.execute("SELECT profile,pre FROM changes WHERE change_id=?",(cid,)).fetchone()
            if not r: raise ValueError("Capture a baseline before post-deployment validation.")
            cfg=json.loads(r["profile"]);pre=json.loads(r["pre"]);comparison=compare(cfg,pre,post)
            db.execute("INSERT INTO attempts(change_id,post,comparison,captured_at) VALUES (?,?,?,?)",(cid,json.dumps(post),json.dumps(comparison),post["completed_at"]))
        return self.get(cid)

    def list(self):
        with self.connect() as db:
            rows=db.execute("""SELECT c.change_id,c.profile,c.pre,c.synthetic,c.created_at,a.comparison,a.captured_at
                FROM changes c LEFT JOIN attempts a ON a.id=(SELECT MAX(id) FROM attempts WHERE change_id=c.change_id)
                ORDER BY c.created_at DESC,c.rowid DESC LIMIT 200""").fetchall()
        result=[]
        for r in rows:
            p=json.loads(r["profile"]); pre=summary(json.loads(r["pre"])); post=json.loads(r["comparison"]) if r["comparison"] else None
            result.append({"change_id":r["change_id"],"name":p["name"],"environment":p["environment"],"targets":len(p["targets"]),
                           "synthetic":bool(r["synthetic"]),"created_at":r["created_at"],"pre_status":pre["status"],
                           "status":post["status"] if post else "baseline" if pre["status"]=="pass" else "fail","post_at":r["captured_at"]})
        return result
