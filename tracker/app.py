import time

from .remonline import RemOnline
from .stays import Places
from .store import Store, mask_plate


def clock(ts):
    return time.strftime("%H:%M", time.localtime(ts))


class App:
    def __init__(self, config, db=":memory:", now=time.time, remonline_key=None):
        self.config, self.now = config, now
        self.names = {p["id"]: p["name"] for p in config["places"]}
        self.places = Places(self.names, **config.get("timing", {}))
        self.store = Store(db, config.get("link_window_s", 900))
        self.crm = RemOnline(self.store, config.get("remonline"), remonline_key)
        self._restore()

    def _restore(self):
        for v in self.store.rows("SELECT * FROM visits WHERE place IS NOT NULL AND status!='done'"):
            place = self.places.items.get(v["place"])
            if place:
                place.parked, place.absent_since, place.last_seen = True, None, self.now()

    def observe(self, ts, seen_by_place):
        for event in self.places.observe(ts, seen_by_place):
            done = self.store.apply(event)
            if not done:
                continue
            visit, new = done
            name = self.names[event.place]
            if not new:
                verb = "встала на место" if event.kind == "arrived" else "уехала с места"
                self.crm.moved(ts, visit, f"{clock(event.ts)} {verb} «{name}»")

    def confirm(self, vid, data):
        first = self.store.visit(vid)["status"] == "new"
        visit = self.store.confirm(vid, data)
        if first and not visit["order_id"]:
            self.crm.new_car(self.now(), visit)
        return visit

    def state(self):
        visits = self.store.rows("SELECT * FROM visits WHERE status!='done' ORDER BY id")
        for v in visits:
            if v["status"] == "new":
                v["previous"] = self.store.previous(v)
                v["candidates"] = self.store.candidates(v)
            v["moves"] = self.store.rows("SELECT * FROM moves WHERE visit_id=? ORDER BY arrived", v["id"])
        return {"now": self.now(), "title": self.config["title"], "demo": self.config.get("demo", False),
                "places": self.config["places"], "visits": visits, "trips": self.store.trips(self.now()),
                "moves": self.store.rows("SELECT m.*, v.plate FROM moves m JOIN visits v ON v.id=m.visit_id "
                                         "ORDER BY m.id DESC LIMIT 40"),
                "outbox": self.store.rows("SELECT * FROM outbox ORDER BY id DESC LIMIT 15")}

    def board(self):
        stage = {p["id"]: p.get("stage", p["name"]) for p in self.config["places"]}
        visits = self.store.rows("SELECT * FROM visits WHERE status='active' ORDER BY id")
        return {"title": self.config["title"], "now": self.now(), "cars": [
            {"plate": mask_plate(v["plate"]) or f"Визит {v['id']}",
             "stage": stage.get(v["place"], "Между этапами")} for v in visits]}
