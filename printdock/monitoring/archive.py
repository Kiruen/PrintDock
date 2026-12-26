import hashlib
import json
import time

PRIORITY = ("alarm", "suspect", "fault", "manual", "air_watch", "frozen", "inference_error")
SLOTS = ",".join("?" for _ in PRIORITY)


class Archive:
    def __init__(self, vault, quota=2 * 1024**3):
        self.vault = vault
        self.quota = quota
        with vault.db() as db:
            db.executescript("""
            create table if not exists journal(id integer primary key autoincrement,printer text,ts integer,layer integer,kind text,job integer,metadata text,digest text,frame blob);
            create index if not exists journal_time on journal(printer,id);
            create index if not exists journal_job on journal(job,id);
            create table if not exists policy(printer text primary key,settings text);
            """)

    def write(self, key, kind, info, frame=None):
        now = int(time.time())
        state = info.get("state", {})
        with self.vault.db() as db:
            job = db.execute(
                "select id,name from jobs where printer=? order by id desc limit 1", (key,)
            ).fetchone()
            job_id = job["id"] if job and job["name"] == state.get("subtask_name") else None
            cur = db.execute(
                "insert into journal(printer,ts,layer,kind,job,metadata,digest,frame) values(?,?,?,?,?,?,?,?)",
                (
                    key,
                    now,
                    state.get("layer_num"),
                    kind,
                    job_id,
                    json.dumps(info, ensure_ascii=False),
                    hashlib.sha256(frame).hexdigest() if frame else None,
                    frame,
                ),
            )
            return cur.lastrowid

    def prune(self):
        now = int(time.time())
        with self.vault.db() as db:
            db.execute("delete from journal where ts<?", (now - 90 * 86400,))
            db.execute(
                f"update journal set frame=null where frame is not null and ts<? and kind not in ({SLOTS})",
                (now - 7 * 86400, *PRIORITY),
            )
            used = db.execute("select coalesce(sum(length(frame)),0) from journal").fetchone()[0]
            if used > self.quota:
                rows = db.execute(
                    f"select id,length(frame) as n from journal where frame is not null order by kind in ({SLOTS}),id",
                    PRIORITY,
                )
                for row in rows.fetchall():
                    db.execute("update journal set frame=null where id=?", (row["id"],))
                    used -= row["n"]
                    if used < 0.95 * self.quota:
                        break

    def recent(self, key, limit=30, before=0, job=None, layer=None):
        clauses = ["printer=?"]
        args = [key]
        for value, expr in [(before or None, "id<?"), (job, "job=?"), (layer, "layer=?")]:
            if value is not None:
                clauses.append(expr)
                args.append(value)
        with self.vault.db() as db:
            rows = db.execute(
                "select id,ts,kind,job,layer,metadata,digest,frame is not null as available from journal where "
                + " and ".join(clauses)
                + " order by id desc limit ?",
                (*args, min(100, max(1, limit))),
            )
            return [{**dict(row), "metadata": json.loads(row["metadata"])} for row in rows]

    def image(self, key, record):
        with self.vault.db() as db:
            row = db.execute(
                "select frame,digest from journal where printer=? and id=?", (key, record)
            ).fetchone()
            if row and row[0] and hashlib.sha256(row[0]).hexdigest() == row[1]:
                return row[0]
            return None
