import os
import pathlib
import sys
import time
import urllib.request

import cv2
import numpy as np


class Folder:
    def __init__(self, path):
        self.path = pathlib.Path(path)

    def __call__(self, name, camera):
        data = (self.path / f"{name}.jpg").read_bytes()
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


class Hikvision:
    def __init__(self, url):
        self.url = url.rstrip("/")
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, self.url, os.environ["NVR_USER"], os.environ["NVR_PASSWORD"])
        self.http = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(passwords))

    def __call__(self, name, camera):
        with self.http.open(f"{self.url}/ISAPI/Streaming/channels/{camera['channel']}01/picture", timeout=10) as r:
            return cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_COLOR)


def grab(source, cameras):
    frames = {}
    for name, camera in cameras.items():
        try:
            img = source(name, camera)
        except Exception as e:
            print(f"{name}: нет кадра ({e})", file=sys.stderr)
            continue
        if img is not None:
            frames[name] = img
    return frames


def run(app, source, detect, read_plates, every_s=20):
    from .vision import look
    while True:
        started = time.monotonic()
        try:
            app.observe(time.time(), look(grab(source, app.config["cameras"]), app.config["cameras"], detect, read_plates))
        except Exception as e:
            print(f"ошибка обхода камер: {e}", file=sys.stderr)
        time.sleep(max(0, every_s - (time.monotonic() - started)))
