import json
import os
import threading
import time
import urllib.error
import urllib.request

BASE = "https://api.roapp.io/v2"


class RemOnline:
    def __init__(self, store, settings=None, key=None, opener=urllib.request.urlopen):
        self.store, self.settings, self.open = store, settings or {}, opener
        self.key = os.environ.get("ROAPP_API_KEY", "") if key is None else key
        self.lock, self.last = threading.Lock(), 0.0

    def _post(self, ts, path, body):
        text = json.dumps(body, ensure_ascii=False)
        if not self.key:
            self.store.log(ts, f"POST {path}", text, "не отправлено: нет ключа")
            return
        request = urllib.request.Request(BASE + path, text.encode(), method="POST", headers={
            "Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        with self.lock:
            time.sleep(max(0, self.last + 0.35 - time.monotonic()))
            try:
                with self.open(request, timeout=15) as r:
                    result = f"ok {r.status}"
            except urllib.error.HTTPError as e:
                result = f"ошибка {e.code}"
            except OSError as e:
                result = f"нет связи: {e}"
            self.last = time.monotonic()
        self.store.log(ts, f"POST {path}", text, result)

    def new_car(self, ts, visit):
        car = " ".join(filter(None, (visit["color"], visit["make"], visit["model"])))
        body = {"type_id": self.settings.get("inquiry_type_id", 0),
                "comment": f"Номер {visit['plate'] or 'не прочитан'}. {car}".strip()}
        if self.settings.get("branch_id"):
            body["branch_id"] = self.settings["branch_id"]
        if visit["client"]:
            body["client_name"] = visit["client"]
        if visit["phone"]:
            body["client_phone"] = visit["phone"]
        self._post(ts, "/inquiries", body)

    def moved(self, ts, visit, text):
        if visit["order_id"]:
            self._post(ts, f"/orders/{visit['order_id']}/comments", {"comment": text, "is_private": True})
