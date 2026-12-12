import json
import pathlib
import threading
import unittest
import urllib.error
import urllib.request

from tracker import demo, server
from tracker.app import App
from tracker.stays import Place, Seen
from tracker.store import mask_plate

CONFIG = json.loads((pathlib.Path(__file__).parent.parent / "config.example.json").read_text(encoding="utf-8"))
A, B = (20, 20, 60, 60), (40, 40, 80, 80)


def feed(place, steps):
    return [e for ts, box in steps for e in place.observe(ts, Seen({"c": box}) if box else None)]


class Stays(unittest.TestCase):
    def test_parks_after_a_minute(self):
        got = feed(Place("p"), [(0, A), (20, A), (40, A), (60, A), (80, A)])
        self.assertEqual([(e.kind, e.ts) for e in got], [("arrived", 0)])

    def test_passing_by_is_ignored(self):
        self.assertEqual(feed(Place("p"), [(0, A), (20, A), (40, None), (60, A), (80, A), (100, None)]), [])

    def test_manoeuvring_restarts_the_minute(self):
        got = feed(Place("p"), [(0, A), (20, A), (40, B), (60, B), (80, B), (100, B)])
        self.assertEqual([e.ts for e in got], [40])

    def test_person_in_front_is_not_departure(self):
        got = feed(Place("p"), [(0, A), (60, A), (80, None), (100, A), (120, None), (140, A)])
        self.assertEqual([e.kind for e in got], ["arrived"])

    def test_left_at_last_seen_time(self):
        got = feed(Place("p"), [(0, A), (60, A), (80, None), (100, None), (120, None), (140, None)])
        self.assertEqual([(e.kind, e.ts) for e in got], [("arrived", 0), ("left", 60)])

    def test_connection_gap_does_not_count_as_standing_or_absence(self):
        place = Place("p")
        self.assertEqual(feed(place, [(0, A), (1000, A)]), [])
        feed(place, [(1060, A)])
        self.assertTrue(place.parked)
        self.assertEqual(feed(place, [(5000, None)]), [])


class Visits(unittest.TestCase):
    def setUp(self):
        self.t = 0
        self.app = App(CONFIG, now=lambda: self.t, remonline_key="")

    def stand(self, place, start, end, plate=""):
        for ts in range(start, end + 1, 20):
            self.t = ts
            self.app.observe(ts, {place: Seen({"c": A}, plate)})
        for ts in range(end + 20, end + 121, 20):
            self.t = ts
            self.app.observe(ts, {place: None})

    def visits(self):
        return self.app.state()["visits"]

    def test_single_car_is_followed_without_plate(self):
        self.stand("wash", 0, 300, "01 000 AAA")
        self.stand("clean1", 440, 800)
        [v] = self.visits()
        self.assertEqual([(m["place"], m["guessed"]) for m in v["moves"]], [("wash", 0), ("clean1", 1)])

    def test_two_candidates_ask_the_manager(self):
        self.stand("wash", 0, 100, "01000AAA")
        self.stand("handover", 240, 340, "02000BBB")
        self.stand("clean1", 480, 600)
        new = self.visits()[-1]
        self.assertEqual({c["plate"] for c in new["candidates"]}, {"01000AAA", "02000BBB"})
        self.app.store.merge(new["id"], new["candidates"][0]["id"])
        self.assertEqual(len(self.visits()), 2)

    def test_other_plate_is_never_joined(self):
        self.stand("wash", 0, 100, "01000AAA")
        self.stand("clean1", 240, 400, "02000BBB")
        self.assertEqual(len(self.visits()), 2)

    def test_known_plate_is_only_a_hint(self):
        self.stand("wash", 0, 100, "01000AAA")
        self.app.confirm(1, {"plate": "01000AAA", "make": "Hyundai", "client": "Тест"})
        self.app.store.finish(1, 300)
        self.stand("wash", 5000, 5100, "01000AAA")
        [v] = self.visits()
        self.assertEqual((v["status"], v["make"], v["previous"]["make"]), ("new", "", "Hyundai"))

    def test_remonline_is_not_called_without_key(self):
        self.app.crm.open = lambda *a, **k: self.fail("запрос не должен уйти")
        self.stand("wash", 0, 100, "01000AAA")
        self.app.confirm(1, {"plate": "01000AAA", "order_id": "7"})
        self.stand("clean1", 240, 400, "01000AAA")
        rows = self.app.state()["outbox"]
        self.assertEqual({r["action"] for r in rows}, {"POST /orders/7/comments"})
        self.assertTrue(all("не отправлено" in r["result"] for r in rows))

    def test_restart_keeps_parked_car(self):
        self.stand("wash", 0, 100)
        self.app.observe(1000, {"clean1": Seen({"c": A}, "01000AAA")})
        self.app.observe(1060, {"clean1": Seen({"c": A}, "01000AAA")})
        before = len(self.visits())
        self.app.places = type(self.app.places)(self.app.names)
        self.app._restore()
        for ts in (1100, 1160, 1220):
            self.app.observe(ts, {"clean1": Seen({"c": A})})
        self.assertEqual(len(self.visits()), before)

    def test_demo_day(self):
        for s in range(0, demo.LENGTH * 60, 15):
            self.t = s
            self.app.observe(s, demo.seen_at(s / 60, self.app.names))
        got = {v["plate"]: [m["place"] for m in v["moves"]] for v in self.visits()}
        self.assertEqual(got, {"01000AAA": ["handover", "clean1", "polish", "handover"], "02000BBB": ["wash", "wrap1"],
                               "S0000ZZ": ["wash", "clean3"], "03000CCC": ["clean2"], "04000DDD": ["handover", "handover"]})

    def test_trips_count_exit_and_return(self):
        self.stand("wash", 0, 300, "01000AAA")
        self.stand("clean1", 440, 800, "01000AAA")
        self.assertEqual([(t["arrived"], t["where"]) for t in self.app.store.trips(900)], [(0, "moving")])
        self.assertEqual([(m["place"], m["arrived"], m["left_at"]) for m in self.app.store.trips(900)[0]["route"]],
                         [("wash", 0, 300), ("clean1", 440, 800)])
        self.assertEqual([(t["left"], t["where"]) for t in self.app.store.trips(5000)], [(800, "gone")])
        self.stand("wash", 5000, 5100, "01000AAA")
        self.app.store.finish(1, 5300)
        self.stand("wash", 5400, 5500, "01000AAA")
        self.assertEqual([(t["arrived"], t["number"]) for t in self.app.store.trips(5510)], [(5400, 3), (5000, 2), (0, 1)])

    def test_finish_keeps_real_exit_time(self):
        self.stand("wash", 0, 300, "01000AAA")
        self.app.store.finish(1, 9000)
        self.assertEqual(self.app.store.trips(9000)[0]["left"], 300)


class Web(unittest.TestCase):
    def start(self, password=""):
        app = App(CONFIG, now=lambda: 0, remonline_key="")
        for ts in (0, 60):
            app.observe(ts, {"wash": Seen({"c": A}, "01000AAA")})
        web = server.make(app, port=0, password=password)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        return f"http://127.0.0.1:{web.server_port}"

    def call(self, url, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def test_confirm_and_board_hides_client(self):
        url = self.start()
        body = {"plate": "01000AAA", "client": "Секрет", "phone": "0555"}
        self.assertEqual(self.call(url + "/api/visits/1/confirm", body, Content_Type="application/json")[0], 200)
        text = self.call(url + "/api/board")[1]
        self.assertIn("01•••AAA", text)
        for secret in ("Секрет", "0555", "01000AAA"):
            self.assertNotIn(secret, text)

    def test_bad_requests(self):
        url = self.start()
        self.assertEqual(self.call(url + "/api/visits/99/finish", {}, Content_Type="application/json")[0], 404)
        self.assertEqual(self.call(url + "/api/visits/1/confirm", [], Content_Type="application/json")[0], 400)
        self.assertEqual(self.call(url + "/api/visits/1/finish", {}, Content_Type="text/plain")[0], 415)
        self.assertEqual(self.call(url + "/api/state", Host="evil.example")[0], 401)

    def test_password(self):
        url = self.start("secret")
        self.assertEqual(self.call(url + "/api/state")[0], 401)
        self.assertEqual(self.call(url + "/api/state", Authorization="Basic OnNlY3JldA==")[0], 200)
        self.assertEqual(self.call(url + "/api/board")[0], 200)
        with self.assertRaises(SystemExit):
            server.make(None, "0.0.0.0", 0, "")

    def test_mask(self):
        self.assertEqual([mask_plate(p) for p in ("01000AAA", "S0000ZZ", "A12", "")], ["01•••AAA", "S••••ZZ", "•••", ""])


if __name__ == "__main__":
    unittest.main()
