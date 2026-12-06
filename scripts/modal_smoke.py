"""Check that this machine can run code on a Modal GPU.

    .venv\\Scripts\\python.exe -m modal run scripts/modal_smoke.py

Starts the smallest GPU (T4) for a few seconds and prints what it sees. Cost: about $0.01 of the
monthly free credit.
"""
import modal

app = modal.App("dubduo-smoke")


@app.function(gpu="T4", timeout=120)
def probe() -> str:
    import subprocess
    return subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv"],
                          capture_output=True, text=True).stdout


@app.local_entrypoint()
def main():
    print(probe.remote())
