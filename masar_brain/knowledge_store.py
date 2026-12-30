"""Private local SQLite snapshots; never publish corpus data with source code."""
import sqlite3
import json
import hashlib
from contextlib import closing
from .knowledge import KnowledgeIndex

def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":"))

class KnowledgeStore:
    def __init__(self,path):
        self.path=str(path)
        if self.path==":memory:":
            raise ValueError("Persistent path required")
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshots (digest TEXT PRIMARY KEY, payload TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)")
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.execute("PRAGMA foreign_keys=ON")
        return db
    def import_rows(self,rows):
        rows=list(rows)
        index=KnowledgeIndex(rows)
        payload=encode(rows)
        digest=hashlib.sha256(payload.encode()).hexdigest()
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO snapshots(digest,payload) VALUES (?,?)",(digest,payload))
        return {"snapshot":digest,**index.summary()}
    def load(self,digest):
        with closing(self.connect()) as db:
            row=db.execute("SELECT payload FROM snapshots WHERE digest=?",(digest,)).fetchone()
        if row is None:
            raise KeyError(digest)
        if hashlib.sha256(row[0].encode()).hexdigest()!=digest:
            raise ValueError("Snapshot integrity failure")
        return KnowledgeIndex(json.loads(row[0]))
