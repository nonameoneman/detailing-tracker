import argparse
import json
import pathlib
import threading

from . import demo, server
from .app import App

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(prog="python -m tracker", description="Где какая машина стоит в детейлинге")
    ap.add_argument("--config", help="настройки площадки; без них запускается демо")
    ap.add_argument("--folder", help="брать кадры из папки, а не с регистратора")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()

    config = json.loads(pathlib.Path(a.config or ROOT / "config.example.json").read_text(encoding="utf-8"))
    if a.config:
        from . import cameras, vision
        app = App(config, config.get("db", "tracker.db"))
        source = cameras.Folder(a.folder) if a.folder else cameras.Hikvision(config["nvr_url"])
        args = (app, source, vision.Detector(config.get("model", "models/yolox_m.onnx")), vision.PlateReader(),
                config.get("every_s", 20))
        web = server.make(app, a.host, a.port)
        threading.Thread(target=cameras.run, args=args, daemon=True).start()
    else:
        config["demo"] = True
        clock = demo.Clock()
        app = App(config, now=clock, remonline_key="")
        web = server.make(app, a.host, a.port)
        demo.run(app, clock)
    print(f"Менеджер: http://localhost:{a.port}/\nЭкран для клиентов: http://localhost:{a.port}/board")
    try:
        web.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
