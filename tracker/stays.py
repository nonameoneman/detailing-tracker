from dataclasses import dataclass, field


@dataclass
class Seen:
    boxes: dict = field(default_factory=dict)
    plate: str = ""
    photo: str = ""


@dataclass
class Event:
    kind: str
    place: str
    ts: float
    plate: str = ""
    photo: str = ""


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


class Place:
    def __init__(self, name, park_s=60, leave_s=60, still_iou=0.7, max_gap_s=180):
        self.name = name
        self.park_s, self.leave_s = park_s, leave_s
        self.still_iou, self.max_gap_s = still_iou, max_gap_s
        self.parked = False
        self.since = None
        self.last_seen = None
        self.last_obs = None
        self.boxes = {}
        self.plate = self.photo = ""

    def _moved(self, boxes):
        return any(iou(self.boxes[c], b) < self.still_iou for c, b in boxes.items() if c in self.boxes)

    def observe(self, ts, seen):
        gap = self.last_obs is not None and ts - self.last_obs > self.max_gap_s
        self.last_obs = ts
        if self.parked:
            if seen:
                self.last_seen = ts
                return []
            if gap:
                self.absent_since = ts
                return []
            if self.absent_since is None or self.absent_since < self.last_seen:
                self.absent_since = ts
            if ts - self.last_seen < self.leave_s or ts - self.absent_since < min(self.leave_s, self.max_gap_s) / 2:
                return []
            event = Event("left", self.name, self.last_seen)
            self.parked, self.since = False, None
            return [event]

        if not seen:
            self.since = None
            return []
        if self.since is None or gap or self._moved(seen.boxes):
            self.since, self.boxes, self.plate, self.photo = ts, dict(seen.boxes), "", ""
        self.boxes.update({c: b for c, b in seen.boxes.items() if c not in self.boxes})
        self.plate = self.plate or seen.plate
        self.photo = seen.photo or self.photo
        self.last_seen = ts
        if ts - self.since < self.park_s:
            return []
        self.parked, self.absent_since = True, None
        return [Event("arrived", self.name, self.since, self.plate, self.photo)]


class Places:
    def __init__(self, names, **settings):
        self.items = {n: Place(n, **settings) for n in names}

    def observe(self, ts, seen_by_place):
        events = [e for n, s in seen_by_place.items() for e in self.items[n].observe(ts, s)]
        return sorted(events, key=lambda e: e.kind == "arrived")
