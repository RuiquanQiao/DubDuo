"""Minimal Chrome DevTools Protocol client (stdlib only) for the UI check.

Starts a headless Chrome/Edge, keeps one page, and records what goes wrong while it runs:
uncaught exceptions, console errors, and HTTP responses with status >= 400.
"""
import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            "google-chrome", "chromium", "chromium-browser", "microsoft-edge"]


def find_browser():
    """chrome-headless-shell first: headless Chrome and Edge still create a real, hidden window that shows up in Alt+Tab."""
    shells = sorted((Path.home() / ".cache" / "puppeteer" / "chrome-headless-shell").glob("*/*/chrome-headless-shell.exe"),
                    key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.parent.name)])
    if shells:
        return str(shells[-1])
    for b in BROWSERS:
        if os.path.isfile(b) or shutil.which(b):
            return b
    return None


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _WS:
    def __init__(self, url):
        host, path = url[len("ws://"):].split("/", 1)
        h, p = host.split(":")
        self.s = socket.create_connection((h, int(p)))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(1 << 16)
            if not chunk:
                raise ConnectionError("browser closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, obj):
        data = json.dumps(obj).encode()
        n = len(data)
        hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536
                              else bytes([0x80 | 127]) + struct.pack(">Q", n))
        mask = os.urandom(4)
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        msg = b""
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            msg += self._read(n)
            if b1 & 0x80:
                return json.loads(msg)


class Browser:
    def __init__(self, width=1500, height=940):
        exe = find_browser()
        if not exe:
            raise RuntimeError("no Chrome / Edge found")
        self.port = _free_port()
        self.prof = tempfile.mkdtemp(prefix="dubduo-check-")
        self.proc = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.prof}",
                                      "--no-first-run", "--disable-gpu", "--mute-audio", "--autoplay-policy=no-user-gesture-required",
                                      "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json"))
                break
            except OSError:
                time.sleep(0.1)
        self.ws = _WS(next(t for t in tabs if t["type"] == "page")["webSocketDebuggerUrl"])
        self.id = 0
        self.errors = []
        for m in ("Runtime.enable", "Page.enable", "Network.enable", "Log.enable"):
            self.call(m)
        self.size(width, height)

    def _event(self, m):
        meth, p = m.get("method"), m.get("params", {})
        if meth == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            self.errors.append(("js-exception", (d.get("exception", {}).get("description") or d.get("text", ""))[:300]))
        elif meth == "Runtime.consoleAPICalled" and p["type"] == "error":
            self.errors.append(("console-error", " ".join(str(a.get("value", a.get("description", ""))) for a in p["args"])[:300]))
        elif meth == "Network.responseReceived" and p["response"]["status"] >= 400:
            self.errors.append(("http-" + str(p["response"]["status"]), p["response"]["url"][:200]))
        elif meth == "Network.loadingFailed" and not p.get("canceled") and p.get("type") not in ("Media",):
            self.errors.append(("net-failed", p.get("errorText", "")))

    def call(self, method, **params):
        self.id += 1
        self.ws.send({"id": self.id, "method": method, "params": params})
        while True:
            m = self.ws.recv()
            if m.get("id") == self.id:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})
            self._event(m)

    def size(self, w, h):
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)

    def goto(self, url, settle=2.0):
        """Full page load (a hash change alone would keep the app's state, e.g. an open dialog)."""
        self.call("Page.navigate", url="about:blank")
        self.call("Page.navigate", url=url)
        self.wait(settle)

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError("JS: " + (r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"].get("text", ""))[:400])
        return r.get("result", {}).get("value")

    def wait(self, sec):
        self.js(f"new Promise(r => setTimeout(r, {int(sec * 1000)}))")

    def until(self, cond, timeout=10.0):
        """Wait until JS expression `cond` is truthy."""
        end = time.time() + timeout
        while time.time() < end:
            if self.js(f"!!({cond})"):
                return True
            self.wait(0.15)
        raise TimeoutError(f"timed out waiting for: {cond}")

    def shot(self, path):
        data = self.call("Page.captureScreenshot", format="png")["data"]
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))

    def take_errors(self):
        e, self.errors = self.errors, []
        return e

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.prof, ignore_errors=True)
