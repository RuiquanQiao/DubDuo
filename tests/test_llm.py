"""Language-model calls survive transient failures and fail fast on permanent ones (run by scripts/check.py)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
import httpx  # noqa: E402

from dubduo import llm  # noqa: E402

CFG = {"base_url": "http://llm.invalid/v1", "model": "m", "api_key": ""}
OK = {"choices": [{"message": {"content": '{"en": "Hurry!"}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}


def fake(responses):
    calls = []

    def post(url, **kw):
        calls.append(url)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(r, Exception):
            raise r
        code, body = r
        return httpx.Response(code, json=body) if isinstance(body, dict) else httpx.Response(code, text=body)
    return post, calls


def run(responses, **kw):
    post, calls = fake(responses)
    httpx.post = post
    try:
        return llm.chat([{"role": "user", "content": "x"}], cfg=CFG, **kw), len(calls)
    except llm.LLMError as e:
        return e, len(calls)


def main():
    time.sleep = lambda s: None  # no real waiting in the test
    bad = []
    r, n = run([(502, "bad gateway"), httpx.ConnectError("reset"), (200, OK)])
    if r != {"en": "Hurry!"} or n != 3:
        bad.append(f"transient errors: expected success on the 3rd call, got {r!r} after {n}")
    r, n = run([(200, {"choices": [{"message": {"content": "sorry, no json"}}]}), (200, OK)])
    if r != {"en": "Hurry!"} or n != 2:
        bad.append(f"malformed reply: expected a retry, got {r!r} after {n}")
    r, n = run([(402, "Add usage credits"), (200, OK)])
    if n != 1 or "额度" not in str(r):
        bad.append(f"402 (no credit left) must say so at once, got {r!r} after {n} calls")
    r, n = run([(401, "invalid key"), (200, OK)])
    if not isinstance(r, llm.LLMError) or n != 1:
        bad.append(f"401 must fail at once, got {r!r} after {n} calls")
    r, n = run([(429, "slow down")])
    if not isinstance(r, llm.LLMError) or n != 1 + llm.RETRIES or "429" not in str(r):
        bad.append(f"persistent 429: expected {1 + llm.RETRIES} calls then the error, got {r!r} after {n}")
    r, n = run([(500, "x")], retries=0)
    if n != 1:
        bad.append(f"retries=0 (connection test) must call once, called {n}")
    print("\n".join(bad) or "ok")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
