import argparse
import webbrowser

import uvicorn


def main():
    ap = argparse.ArgumentParser(prog="dubduo")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if not a.no_browser:
        import threading
        threading.Timer(2.0, lambda: webbrowser.open(f"http://{a.host}:{a.port}")).start()
    uvicorn.run("dubduo.server:app", host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
