"""History store — SQLite + JSON fallback to determine new vs old tests."""
from __future__ import annotations
import pathlib, json, sqlite3, os
from datetime import datetime

class HistoryStore:
    def __init__(self, backend: str="sqlite", sqlite_path: str=".trace/history.db", json_path: str=".trace/history.json"):
        self.backend=backend
        self.sqlite_path=pathlib.Path(sqlite_path)
        self.json_path=pathlib.Path(json_path)
        self._mem={}  # fallback in-memory
        self._init_db()

    def _init_db(self):
        if self.backend!="sqlite": return
        try:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            con=sqlite3.connect(self.sqlite_path)
            con.execute("""CREATE TABLE IF NOT EXISTS test_history (
                test_name TEXT PRIMARY KEY,
                first_seen TEXT,
                last_seen TEXT,
                total_runs INTEGER,
                passes INTEGER,
                fails INTEGER,
                owner TEXT
            )""")
            con.execute("""CREATE TABLE IF NOT EXISTS test_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                test_name TEXT,
                build TEXT,
                status TEXT,
                timestamp TEXT,
                version TEXT
            )""")
            con.execute("CREATE INDEX IF NOT EXISTS idx_runs_test ON test_runs(test_name, timestamp DESC)")
            con.commit(); con.close()
        except Exception:
            self.backend="memory"

    def lookup(self, test_name: str) -> dict|None:
        if self.backend=="sqlite":
            try:
                con=sqlite3.connect(self.sqlite_path)
                cur=con.execute("SELECT first_seen,last_seen,total_runs,passes,fails,owner FROM test_history WHERE test_name=?", (test_name,))
                row=cur.fetchone(); con.close()
                if row:
                    return {"first_seen": row[0], "last_seen": row[1], "total_runs": row[2], "passes": row[3], "fails": row[4], "owner": row[5]}
                return None
            except Exception:
                pass
        if self.json_path.exists():
            try:
                data=json.loads(self.json_path.read_text())
                return data.get(test_name)
            except Exception:
                pass
        return self._mem.get(test_name)

    def timeline(self, test_name: str, n: int = 6) -> list:
        """Return last n *real* PASS/FAIL runs (oldest→newest). Never emits NOT_FOUND."""
        raw: list[dict] = []
        if self.backend == "sqlite":
            try:
                con = sqlite3.connect(self.sqlite_path)
                # pull extra rows so we can filter non-real statuses
                cur = con.execute(
                    "SELECT build, status, timestamp, version FROM test_runs WHERE test_name=? ORDER BY timestamp DESC LIMIT ?",
                    (test_name, max(n * 3, n)),
                )
                rows = cur.fetchall()
                con.close()
                for r in reversed(rows):
                    st = (r[1] or "").upper()
                    if st not in ("PASS", "FAIL"):
                        continue
                    raw.append(
                        {
                            "build": r[0] or "",
                            "status": st,
                            "date": (r[2] or "")[:10],
                            "version": r[3] or r[0] or "",
                            "log_url": "",
                        }
                    )
            except Exception:
                pass
        if not raw:
            mem = getattr(self, "_mem_timeline", {}).get(test_name)
            if mem:
                for h in mem:
                    st = (h.get("status") or "").upper()
                    if st not in ("PASS", "FAIL"):
                        continue
                    raw.append(
                        {
                            "build": h.get("build", ""),
                            "status": st,
                            "date": h.get("date", ""),
                            "version": h.get("version") or h.get("build", ""),
                            "log_url": h.get("log_url", ""),
                        }
                    )
        # Do NOT synthesize fake PASS/FAIL dots from aggregate rates — that
        # invents history and confuses "last N runs" semantics.
        if len(raw) > n:
            raw = raw[-n:]
        return raw

    def record_run(self, results: list, build: str="", version: str=""):
        """Record a run's results into store."""
        now=datetime.utcnow().isoformat()
        for tr in results:
            name=getattr(tr,"name", tr.get("name") if isinstance(tr, dict) else str(tr))
            status=getattr(tr,"status", tr.get("status") if isinstance(tr, dict) else "UNKNOWN")
            passed = status in ("PASSED","PASS","PASSED")
            if self.backend=="sqlite":
                try:
                    con=sqlite3.connect(self.sqlite_path)
                    cur=con.execute("SELECT total_runs,passes,fails FROM test_history WHERE test_name=?", (name,))
                    row=cur.fetchone()
                    if row:
                        con.execute("UPDATE test_history SET last_seen=?, total_runs=?, passes=?, fails=? WHERE test_name=?",
                                    (now, row[0]+1, row[1]+(1 if passed else 0), row[2]+(0 if passed else 1), name))
                    else:
                        con.execute("INSERT INTO test_history VALUES (?,?,?,?,?,?,?)", (name, now, now, 1, 1 if passed else 0, 0 if passed else 1, getattr(tr,"owner","") if hasattr(tr,"owner") else ""))
                    con.execute("INSERT INTO test_runs (test_name, build, status, timestamp, version) VALUES (?,?,?,?,?)", (name, str(build), "PASS" if passed else "FAIL", now, version))
                    con.commit(); con.close()
                    continue
                except Exception:
                    pass
            # persist timeline in memory as well (for fallback)
            if not hasattr(self, "_mem_timeline"):
                self._mem_timeline = {}
            self._mem_timeline.setdefault(name, []).append({"build": str(build), "status": "PASS" if passed else "FAIL", "date": now[:10], "version": version})
            if len(self._mem_timeline[name]) > 20:
                self._mem_timeline[name] = self._mem_timeline[name][-20:]
            # memory/json
            if name not in self._mem:
                self._mem[name]={"first_seen":now,"last_seen":now,"total_runs":1,"passes":1 if passed else 0,"fails":0 if passed else 1,"owner": getattr(tr,"owner","") if hasattr(tr,"owner") else ""}
            else:
                m=self._mem[name]; m["total_runs"]+=1; m["last_seen"]=now
                if passed: m["passes"]+=1
                else: m["fails"]+=1
        # persist json if needed
        if self.backend=="json" or (self.backend=="memory" and self.json_path):
            try:
                self.json_path.parent.mkdir(parents=True, exist_ok=True)
                existing={}
                if self.json_path.exists():
                    existing=json.loads(self.json_path.read_text())
                existing.update(self._mem)
                self.json_path.write_text(json.dumps(existing, indent=2))
            except Exception:
                pass

    def seed_example(self):
        """Seed with example history for demo."""
        examples={
            "test_rgw_buckets": {"first_seen":"2026-01-01","last_seen":"2026-12-20","total_runs":20,"passes":19,"fails":1,"owner":"alice@ibm.com"},
            "test_rbd_clone": {"first_seen":"2026-01-01","last_seen":"2026-12-20","total_runs":15,"passes":14,"fails":1,"owner":"bob@ibm.com"},
            "test_cephfs_mount": {"first_seen":"2026-12-20","last_seen":"2026-12-20","total_runs":1,"passes":0,"fails":1,"owner":"carol@ibm.com"},
        }
        if self.backend=="sqlite":
            con=sqlite3.connect(self.sqlite_path)
            for k,v in examples.items():
                con.execute("INSERT OR REPLACE INTO test_history VALUES (?,?,?,?,?,?,?)", (k, v["first_seen"], v["last_seen"], v["total_runs"], v["passes"], v["fails"], v["owner"]))
            con.commit(); con.close()
        else:
            self._mem.update(examples)

    def all(self) -> dict:
        if self.backend=="sqlite":
            try:
                con=sqlite3.connect(self.sqlite_path)
                cur=con.execute("SELECT test_name,total_runs,passes,fails,owner FROM test_history")
                out={r[0]: {"total_runs":r[1],"passes":r[2],"fails":r[3],"owner":r[4]} for r in cur.fetchall()}
                con.close(); return out
            except Exception:
                pass
        return dict(self._mem)
