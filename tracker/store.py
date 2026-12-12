import re
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS visits(
  id INTEGER PRIMARY KEY, status TEXT NOT NULL DEFAULT 'new',
  plate TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '', make TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '', client TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
  master TEXT NOT NULL DEFAULT '', order_id INTEGER, place TEXT,
  created REAL NOT NULL, left_at REAL, closed REAL);
CREATE TABLE IF NOT EXISTS moves(
  id INTEGER PRIMARY KEY, visit_id INTEGER NOT NULL REFERENCES visits(id), place TEXT NOT NULL,
  arrived REAL NOT NULL, left_at REAL, photo TEXT NOT NULL DEFAULT '',
  guessed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, action TEXT NOT NULL, body TEXT NOT NULL,
  result TEXT NOT NULL);
"""
FIELDS = ("plate", "color", "make", "model", "client", "phone", "master")


def norm_plate(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def mask_plate(plate):
    if len(plate) < 5:
        return "•" * len(plate)
    a, b = (2, 3) if len(plate) >= 8 else (1, 2)
    return plate[:a] + "•" * (len(plate) - a - b) + plate[-b:]


class Store:
    def __init__(self, path=":memory:", link_window_s=900):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.link_window_s = link_window_s

    def rows(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def visit(self, vid):
        found = self.rows("SELECT * FROM visits WHERE id=?", vid)
        if not found:
            raise KeyError(f"нет визита {vid}")
        return found[0]

    def _between(self, ts):
        return self.rows("SELECT * FROM visits WHERE status!='done' AND place IS NULL AND left_at BETWEEN ? AND ?",
                         ts - self.link_window_s, ts)

    def apply(self, event):
        with self.lock, self.db:
            if event.kind == "left":
                found = self.rows("SELECT * FROM visits WHERE place=? AND status!='done'", event.place)
                if not found:
                    return None
                vid = found[0]["id"]
                self.db.execute("UPDATE moves SET left_at=? WHERE visit_id=? AND left_at IS NULL", (event.ts, vid))
                self.db.execute("UPDATE visits SET place=NULL, left_at=? WHERE id=?", (event.ts, vid))
                return self.visit(vid), False

            plate, guessed, new = norm_plate(event.plate), 0, False
            same = self.rows("SELECT * FROM visits WHERE plate=? AND status!='done'", plate) if plate else []
            free = [v for v in self._between(event.ts) if not (plate and v["plate"])]
            if same:
                vid = same[0]["id"]
            elif len(free) == 1:
                vid, guessed = free[0]["id"], 1
            else:
                vid, new = self._create(plate, event.ts), True
            if plate:
                self.db.execute("UPDATE visits SET plate=? WHERE id=? AND plate=''", (plate, vid))
            self.db.execute("UPDATE moves SET left_at=? WHERE visit_id=? AND left_at IS NULL", (event.ts, vid))
            self.db.execute("INSERT INTO moves(visit_id,place,arrived,photo,guessed) VALUES(?,?,?,?,?)",
                            (vid, event.place, event.ts, event.photo, guessed))
            self.db.execute("UPDATE visits SET place=?, left_at=NULL WHERE id=?", (event.place, vid))
            return self.visit(vid), new

    def _create(self, plate, ts):
        return self.db.execute("INSERT INTO visits(plate,created) VALUES(?,?)", (plate, ts)).lastrowid

    def trips(self, now, limit=100):
        cars = {}
        for m in self.rows("SELECT m.arrived, m.left_at, m.place, m.guessed, v.id, v.plate, v.status FROM moves m "
                           "JOIN visits v ON v.id=m.visit_id ORDER BY m.arrived, m.id"):
            trips = cars.setdefault(m["plate"] or m["id"], [])
            last = trips[-1] if trips else None
            if not last or (last["left"] is not None and (
                    last["closed"] and last["visit"] != m["id"] or m["arrived"] - last["left"] > self.link_window_s)):
                last = {"visit": m["id"], "plate": m["plate"], "arrived": m["arrived"], "number": len(trips) + 1, "route": []}
                trips.append(last)
            last["route"].append({k: m[k] for k in ("place", "arrived", "left_at", "guessed")})
            last.update(left=m["left_at"], closed=m["status"] == "done")
        result = [t for trips in cars.values() for t in trips]
        for t in result:
            if t["left"] is None:
                t["where"] = "here"
            else:
                t["where"] = "gone" if t["closed"] or now - t["left"] > self.link_window_s else "moving"
        return sorted(result, key=lambda t: t["arrived"], reverse=True)[:limit]

    def previous(self, visit):
        if not visit["plate"]:
            return None
        found = self.rows("SELECT * FROM visits WHERE plate=? AND id<? AND status='done' ORDER BY id DESC LIMIT 1",
                          visit["plate"], visit["id"])
        return found[0] if found else None

    def candidates(self, visit):
        return [v for v in self._between(visit["created"])
                if v["id"] != visit["id"] and not (visit["plate"] and v["plate"])]

    def confirm(self, vid, data):
        values = {f: str(data.get(f) or "").strip()[:200] for f in FIELDS}
        values["plate"] = norm_plate(values["plate"])
        order = str(data.get("order_id") or "").strip()
        if order and not order.isdigit():
            raise ValueError("ID заказа - это число")
        with self.lock, self.db:
            if self.visit(vid)["status"] == "done":
                raise ValueError("визит уже закрыт")
            self.db.execute(f"UPDATE visits SET status='active', order_id=?, {','.join(f + '=?' for f in FIELDS)} WHERE id=?",
                            (int(order) if order else None, *values.values(), vid))
        return self.visit(vid)

    def merge(self, vid, into):
        with self.lock, self.db:
            src, dst = self.visit(vid), self.visit(into)
            if vid == into or src["status"] != "new" or dst["status"] == "done" or dst["place"]:
                raise ValueError("эти визиты нельзя объединить")
            self.db.execute("UPDATE moves SET visit_id=? WHERE visit_id=?", (into, vid))
            self.db.execute("UPDATE visits SET place=?, left_at=?, plate=CASE plate WHEN '' THEN ? ELSE plate END WHERE id=?",
                            (src["place"], src["left_at"], src["plate"], into))
            self.db.execute("DELETE FROM visits WHERE id=?", (vid,))
        return self.visit(into)

    def finish(self, vid, ts):
        with self.lock, self.db:
            self.visit(vid)
            self.db.execute("UPDATE moves SET left_at=? WHERE visit_id=? AND left_at IS NULL", (ts, vid))
            self.db.execute("UPDATE visits SET status='done', place=NULL, closed=? WHERE id=?", (ts, vid))
        return self.visit(vid)

    def log(self, ts, action, body, result):
        with self.lock, self.db:
            self.db.execute("INSERT INTO outbox(ts,action,body,result) VALUES(?,?,?,?)", (ts, action, body, result))
