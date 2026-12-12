import cv2
import numpy as np
import onnxruntime as ort

from .stays import Seen, iou
from .store import norm_plate

VEHICLES = [2, 5, 7]
SIZE = 640


def is_plate(text):
    return 5 <= len(text) <= 10 and any(c.isdigit() for c in text) and any(c.isalpha() for c in text)


class Detector:
    def __init__(self, model, conf=0.4, threads=4):
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self.net = ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
        self.input, self.conf = self.net.get_inputs()[0].name, conf
        grid, stride = [], []
        for s in (8, 16, 32):
            n = SIZE // s
            x, y = np.meshgrid(np.arange(n), np.arange(n))
            grid.append(np.stack((x, y), 2).reshape(-1, 2))
            stride.append(np.full((n * n, 1), s))
        self.grid, self.stride = np.concatenate(grid), np.concatenate(stride)

    def __call__(self, img):
        h, w = img.shape[:2]
        r = min(SIZE / h, SIZE / w)
        pad = np.full((SIZE, SIZE, 3), 114, np.uint8)
        small = cv2.resize(img, (int(w * r), int(h * r)))
        pad[:small.shape[0], :small.shape[1]] = small
        out = self.net.run(None, {self.input: pad.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        score = (out[:, 4:5] * out[:, 5:])[:, VEHICLES].max(1)
        keep = score > self.conf
        xy = ((out[:, :2] + self.grid) * self.stride)[keep] / r
        wh = (np.exp(out[:, 2:4]) * self.stride)[keep] / r
        if not len(xy):
            return []
        rects = np.concatenate([xy - wh / 2, wh], 1)
        best = np.array(cv2.dnn.NMSBoxes(rects.tolist(), score[keep].tolist(), self.conf, 0.5)).flatten()
        return [(100 * x / w, 100 * y / h, 100 * (x + a) / w, 100 * (y + b) / h) for x, y, a, b in rects[best].tolist()]


class PlateReader:
    def __init__(self, conf=0.8):
        from fast_alpr import ALPR
        self.alpr = ALPR(detector_model="yolo-v9-t-384-license-plate-end2end", ocr_model="cct-xs-v1-global-model")
        self.conf = conf

    def __call__(self, img):
        h, w = img.shape[:2]
        found = []
        for r in self.alpr.predict(img):
            if not r.ocr or not r.ocr.text:
                continue
            conf = r.ocr.confidence
            conf = sum(conf) / len(conf) if isinstance(conf, list) and conf else conf or 0
            b, text = r.detection.bounding_box, norm_plate(r.ocr.text)
            if conf >= self.conf and is_plate(text):
                found.append((text, 50 * (b.x1 + b.x2) / w, 50 * (b.y1 + b.y2) / h))
        return found


def assign(boxes, zones, min_iou=0.4):
    pairs = sorted(((iou(b, z), i, p) for i, b in enumerate(boxes) for p, z in zones.items()), reverse=True)
    result, used = {}, set()
    for score, i, place in pairs:
        if score >= min_iou and i not in used and place not in result:
            result[place] = boxes[i]
            used.add(i)
    return result


def look(frames, cameras, detect, read_plates=None):
    result = {}
    for cam, img in frames.items():
        zones = cameras[cam]["zones"]
        found = assign(detect(img), zones)
        plates = read_plates(img) if read_plates and found else []
        for place in zones:
            result.setdefault(place, None)
            if place not in found:
                continue
            x1, y1, x2, y2 = found[place]
            seen = result[place] = result[place] or Seen()
            seen.boxes[cam] = found[place]
            inside = [t for t, x, y in plates if x1 <= x <= x2 and y1 <= y <= y2]
            if len(set(inside)) == 1:
                seen.plate = seen.plate or inside[0]
    return result
