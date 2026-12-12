import threading
import time

from .stays import Seen

BOX = (20, 20, 60, 60)
DAY = [
    (1, 9, "handover", "01000AAA"), (10.5, 30, "clean1", ""), (31.5, 50, "polish", ""),
    (52, 75, "handover", "01000AAA"),
    (4, 14, "wash", "02000BBB"), (16, 60, "wrap1", "02000BBB"),
    (9.6, 10, "clean2", ""),
    (18, 26, "wash", "S0000ZZ"), (28, 70, "clean3", ""),
    (33, 70, "clean2", "03000CCC"),
    (10.75, 12.5, "handover", "04000DDD"), (36, 45, "handover", "04000DDD"),
]
LENGTH = 80


def seen_at(minute, places):
    result = {p: None for p in places}
    for start, end, place, plate in DAY:
        if start <= minute < end:
            result[place] = Seen({"demo": BOX}, plate)
    return result


class Clock:
    def __init__(self, speed=60):
        day = time.localtime()
        self.start = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 9, 0, 0, 0, 0, -1))
        self.real, self.speed = time.monotonic(), speed

    def __call__(self):
        return self.start + (time.monotonic() - self.real) * self.speed


def run(app, clock, step_s=15):
    def loop():
        ts = clock.start
        while ts < clock.start + LENGTH * 60:
            if ts <= clock():
                app.observe(ts, seen_at((ts - clock.start) / 60, app.names))
                ts += step_s
            else:
                time.sleep(0.05)
    threading.Thread(target=loop, daemon=True).start()
