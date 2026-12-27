import hashlib
import json
import re
import shutil
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from threading import Lock

from ..application import Rejected
from .models import MAX_BYTES, describe


def norm(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def rank(query, text):
    q, t = norm(query), norm(text)
    if not q:
        return 1
    if q in t:
        return 100
    pairs = {q[i : i + 2] for i in range(len(q) - 1)}
    return int(85 * sum(p in t for p in pairs) / max(1, len(pairs)))


class Vault:
    def __init__(self, path, quota=2 * 1024**3):
        self.path = path
        self.quota = quota
        self.lock = Lock()
        self.path.mkdir(exist_ok=True, parents=True, mode=0o700)
        with self.db() as db:
            db.executescript("""
            create table if not exists assets(id text primary key,name text,kind text,size integer,ts integer,parts text,labels text,origin text,recipe text,alias text default '');
            create table if not exists copies(source text primary key,asset text,ts integer);
            create table if not exists jobs(id integer primary key,printer text,name text,state text,start integer,last integer,percent integer,layers integer,material text,ref text);
            create index if not exists by_device on jobs(printer,id);
            """)

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path / "catalog.sqlite3", timeout=8)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def has(self, source):
        with self.db() as db:
            return bool(db.execute("select 1 from copies where source=?", (source,)).fetchone())

    def ingest(self, name, data, origin="upload", source=None, recipe=None):
        if (
            not name
            or len(name) > 240
            or not name.isprintable()
            or "/" in name
            or "\\" in name
            or not 0 < len(data) <= MAX_BYTES
        ):
            raise Rejected("文件名称或大小不合法，单件上限 48 MiB", 422)
        key = hashlib.sha256(data).hexdigest()
        now = int(time.time())
        with self.lock, self.db() as db:
            if not db.execute("select 1 from assets where id=?", (key,)).fetchone():
                used = db.execute("select coalesce(sum(size),0) from assets").fetchone()[0]
                if (
                    used + len(data) > self.quota
                    or shutil.disk_usage(self.path).free < len(data) + 512 * 1024**2
                ):
                    raise Rejected("资产库存储不足", 507)
                try:
                    kind, parts, labels = describe(name, data)
                except Exception as exc:
                    raise Rejected("无法解析模型或切片，未入库", 422) from exc
                temp = self.path / (key + ".part")
                temp.write_bytes(data)
                temp.replace(self.path / key)
                db.execute(
                    "insert into assets values(?,?,?,?,?,?,?,?,?,?)",
                    (
                        key,
                        name,
                        kind,
                        len(data),
                        now,
                        json.dumps(parts, ensure_ascii=False),
                        json.dumps(labels, ensure_ascii=False),
                        origin,
                        json.dumps(recipe),
                        "",
                    ),
                )
            db.execute(
                "insert or replace into copies values(?,?,?)",
                (source or origin + ":" + name + ":" + key, key, now),
            )
        return self.get(key)

    def alias(self, key, alias):
        if len(alias) > 100 or (alias and not alias.isprintable()):
            raise Rejected("别名不合法", 422)
        with self.db() as db:
            db.execute("update assets set alias=? where id=?", (alias.strip(), key))
        return self.get(key)

    def get(self, key):
        with self.db() as db:
            row = db.execute("select * from assets where id=?", (key,)).fetchone()
            if not row:
                raise Rejected("找不到资产", 404)
            a = dict(row)
            for k in ("parts", "labels", "recipe"):
                a[k] = json.loads(a[k])
            return a

    def catalog(self):
        from .previews import inspect

        with self.db() as db:
            rows = db.execute("select * from assets order by ts desc,id").fetchall()
        out = []
        for row in rows:
            a = dict(row)
            parts = json.loads(a.pop("parts"))
            a.update(
                matches=parts,
                part_count=len(parts),
                labels=json.loads(a["labels"]),
                recipe=json.loads(a["recipe"]),
            )
            a["info"] = inspect(self.path / a["id"], a["name"].rsplit(".", 1)[-1].lower())
            out.append(a)
        return out

    def search(self, q="", limit=30):
        if not 1 <= limit <= 100 or len(q) > 100:
            raise Rejected("查询超出限制", 422)
        results = []
        with self.db() as db:
            for row in db.execute("select * from assets order by ts desc"):
                a = dict(row)
                parts = json.loads(a.pop("parts"))
                labels = json.loads(a.pop("labels"))
                hits = []
                for part in parts:
                    score = rank(q, part["name"] + " " + part.get("plate_name", ""))
                    if score:
                        hits.append({**part, "score": score})
                hits.sort(key=lambda x: -x["score"])
                score = max(
                    rank(q, a["alias"] + " " + a["name"] + " " + " ".join(labels)),
                    hits[0]["score"] if hits else 0,
                )
                if score:
                    results.append(
                        {
                            **a,
                            "recipe": json.loads(a["recipe"]),
                            "part_count": len(parts),
                            "labels": labels[:12],
                            "matches": hits[:12],
                            "score": score,
                        }
                    )
        results.sort(key=lambda a: (-a["score"], -a["ts"]))
        return results[:limit]

    def observe(self, key, s):
        if not s.get("online") or not s.get("subtask_name"):
            return
        now = int(time.time())
        state = s.get("gcode_state")
        if state not in ("RUNNING", "PAUSE", "FINISH", "FAILED"):
            return
        mats = [
            t.get("tray_type", "")
            for u in s.get("ams", {}).get("ams", [])
            for t in u.get("tray", [])
            if t.get("tray_type")
        ]
        with self.db() as db:
            prev = db.execute(
                "select * from jobs where printer=? order by id desc limit 1", (key,)
            ).fetchone()
            active = state in ("RUNNING", "PAUSE")
            fields = (
                state,
                now,
                s.get("mc_percent"),
                s.get("total_layer_num"),
                ",".join(sorted(set(mats))),
            )
            if (
                prev
                and prev["name"] == s["subtask_name"]
                and not (
                    active
                    and (
                        prev["state"] not in ("RUNNING", "PAUSE")
                        or (s.get("mc_percent") or 0) + 5 < (prev["percent"] or 0)
                    )
                )
            ):
                if (
                    prev["state"] != state
                    or prev["percent"] != fields[2]
                    or (active and now - prev["last"] >= 60)
                ):
                    db.execute(
                        "update jobs set state=?,last=?,percent=?,layers=?,material=? where id=?",
                        (*fields, prev["id"]),
                    )
                return
            db.execute(
                "insert into jobs(printer,name,start,state,last,percent,layers,material,ref) values(?,?,?,?,?,?,?,?,?)",
                (key, s["subtask_name"], now if active else None, *fields, None),
            )

    def history(self, q="", limit=30):
        if not 1 <= limit <= 100 or len(q) > 100:
            raise Rejected("查询超出限制", 422)
        result = []
        with self.db() as db:
            names = db.execute("select name,id from assets order by ts desc").fetchall()
            for j in db.execute("select * from jobs order by id desc"):
                if rank(q, j["name"] + " " + j["material"] + " " + j["printer"]):
                    related = [
                        r["id"]
                        for r in names
                        if norm(j["name"])
                        == norm(re.sub(r"(?i)(\.gcode)?\.(3mf|gcode)$", "", r["name"]))
                    ]
                    result.append({**dict(j), "name_matches": related[:8]})
                    if len(result) >= limit:
                        break
        return result
