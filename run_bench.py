"""LiteLLM gateway bench against local mock OpenAI-compatible providers.

No provider accounts, no real API keys, no paid calls. Two stdlib HTTP
servers on 127.0.0.1 act as providers. LiteLLM Router routes to them.

Measures:
  a) routing overhead: direct-to-mock vs through-LiteLLM latency (p50/p95)
  b) failover: primary returns HTTP 500, success rate and latency with
     fallback configured vs without
  c) usage accounting: token counts and cost reported by LiteLLM vs the
     mock-reported usage
  d) config surface: lines of config for routing + fallback + budget

Run: pip install -r requirements.txt && python3 run_bench.py
Writes results.json next to this file and prints it.
"""
import asyncio
import json
import os
import statistics
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

MOCK_LATENCY_S = 0.005
PROMPT_TOKENS = 120
COMPLETION_TOKENS = 30
INPUT_COST_PER_TOKEN = 2e-6    # $2 per 1M input tokens, declared in config
OUTPUT_COST_PER_TOKEN = 8e-6   # $8 per 1M output tokens, declared in config
EXPECTED_COST_PER_CALL = (
    PROMPT_TOKENS * INPUT_COST_PER_TOKEN
    + COMPLETION_TOKENS * OUTPUT_COST_PER_TOKEN
)
PAYLOAD = {
    "model": "primary",
    "messages": [{"role": "user", "content": "Reply with ok."}],
    "temperature": 0,
}


class MockState:
    def __init__(self, name):
        self.name = name
        self.fail = False
        self.requests = 0
        self.successes = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.lock = threading.Lock()


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            with state.lock:
                state.requests += 1
                fail = state.fail
            time.sleep(MOCK_LATENCY_S)
            if fail:
                data = json.dumps(
                    {"error": {"message": "mock provider failure",
                               "type": "server_error", "code": 500}}
                ).encode()
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            with state.lock:
                state.successes += 1
                state.prompt_tokens += PROMPT_TOKENS
                state.completion_tokens += COMPLETION_TOKENS
            data = json.dumps({
                "id": "chatcmpl-mock",
                "object": "chat.completion",
                "created": 0,
                "model": body.get("model", "mock"),
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": "ok"},
                    "finish_reason": "stop",
                }],
                "usage": {
                    "prompt_tokens": PROMPT_TOKENS,
                    "completion_tokens": COMPLETION_TOKENS,
                    "total_tokens": PROMPT_TOKENS + COMPLETION_TOKENS,
                },
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def start_mock(name):
    state = MockState(name)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return state, server, f"http://127.0.0.1:{server.server_address[1]}/v1"


# --- config surface (d): this literal is the whole gateway config ---
def build_config(primary_base, backup_base):
    return {
        "model_list": [
            {"model_name": "primary",
             "litellm_params": {"model": "openai/mock-primary",
                                "api_base": primary_base,
                                "api_key": "fake-mock-key-not-real"},
             "model_info": {"input_cost_per_token": INPUT_COST_PER_TOKEN,
                            "output_cost_per_token": OUTPUT_COST_PER_TOKEN}},
            {"model_name": "backup",
             "litellm_params": {"model": "openai/mock-backup",
                                "api_base": backup_base,
                                "api_key": "fake-mock-key-not-real"},
             "model_info": {"input_cost_per_token": INPUT_COST_PER_TOKEN,
                            "output_cost_per_token": OUTPUT_COST_PER_TOKEN}},
        ],
        "fallbacks": [{"primary": ["backup"]}],
        "num_retries": 0,
        "timeout": 10,
        "provider_budget_config": {"openai": {"max_budget": 10.0, "budget_duration": "1d"}},
    }


CONFIG_LINES = 20  # non-blank lines of the build_config dict literal above


def pct(values, q):
    s = sorted(values)
    idx = min(len(s) - 1, int(round(q * (len(s) - 1))))
    return s[idx]


def stats_ms(values_s):
    return {
        "n": len(values_s),
        "p50_ms": round(statistics.median(values_s) * 1000, 2),
        "p95_ms": round(pct(values_s, 0.95) * 1000, 2),
        "mean_ms": round(statistics.mean(values_s) * 1000, 2),
    }


def direct_call(base):
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps({**PAYLOAD, "model": "mock-primary"}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer fake-mock-key-not-real"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


async def main():
    import litellm
    from litellm import Router

    litellm.suppress_debug_info = True
    primary_state, primary_srv, primary_base = start_mock("primary")
    backup_state, backup_srv, backup_base = start_mock("backup")
    config = build_config(primary_base, backup_base)
    router = Router(**config, disable_cooldowns=True)
    router_no_fallback = Router(
        model_list=config["model_list"], num_retries=0, timeout=10,
        disable_cooldowns=True,
    )

    async def gateway_call(rtr):
        return await rtr.acompletion(model="primary",
                                     messages=PAYLOAD["messages"],
                                     temperature=0)

    # warmup
    for _ in range(10):
        direct_call(primary_base)
        await gateway_call(router)

    # (a) overhead, interleaved to share machine conditions
    n = 250
    direct_t, gateway_t = [], []
    gateway_usage = {"prompt_tokens": 0, "completion_tokens": 0}
    gateway_cost = 0.0
    cost_seen = 0
    for _ in range(n):
        t0 = time.perf_counter()
        direct_call(primary_base)
        direct_t.append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        resp = await gateway_call(router)
        gateway_t.append(time.perf_counter() - t0)
        gateway_usage["prompt_tokens"] += resp.usage.prompt_tokens
        gateway_usage["completion_tokens"] += resp.usage.completion_tokens
        hidden = getattr(resp, "_hidden_params", {}) or {}
        if hidden.get("response_cost") is not None:
            gateway_cost += hidden["response_cost"]
            cost_seen += 1

    direct_stats = stats_ms(direct_t)
    gateway_stats = stats_ms(gateway_t)
    overhead = {
        "direct": direct_stats,
        "through_litellm": gateway_stats,
        "p50_overhead_ms": round(
            gateway_stats["p50_ms"] - direct_stats["p50_ms"], 2),
        "p95_overhead_ms": round(
            gateway_stats["p95_ms"] - direct_stats["p95_ms"], 2),
        "mock_latency_ms": MOCK_LATENCY_S * 1000,
    }

    # (c) accounting over the gateway leg of (a)
    accounting = {
        "gateway_calls": n,
        "mock_usage_per_call": {"prompt_tokens": PROMPT_TOKENS,
                                "completion_tokens": COMPLETION_TOKENS},
        "gateway_reported_usage_total": gateway_usage,
        "expected_usage_total": {
            "prompt_tokens": PROMPT_TOKENS * n,
            "completion_tokens": COMPLETION_TOKENS * n,
        },
        "usage_exact_match": gateway_usage == {
            "prompt_tokens": PROMPT_TOKENS * n,
            "completion_tokens": COMPLETION_TOKENS * n,
        },
        "cost_reported_on_calls": cost_seen,
        "gateway_reported_cost_total_usd": round(gateway_cost, 6),
        "expected_cost_total_usd": round(EXPECTED_COST_PER_CALL * n, 6),
        "declared_pricing_usd_per_1m": {"input": 2.0, "output": 8.0},
        "provider_budget_config": config["provider_budget_config"],
    }

    # (b) failover: primary hard-fails
    primary_state.fail = True
    m = 100
    fb_ok, fb_t = 0, []
    for _ in range(m):
        t0 = time.perf_counter()
        try:
            await gateway_call(router)
            fb_ok += 1
        except Exception:
            pass
        fb_t.append(time.perf_counter() - t0)
    nf_ok, nf_t = 0, []
    for _ in range(m):
        t0 = time.perf_counter()
        try:
            await gateway_call(router_no_fallback)
            nf_ok += 1
        except Exception:
            pass
        nf_t.append(time.perf_counter() - t0)
    primary_state.fail = False

    failover = {
        "attempts_each": m,
        "with_fallback": {"successes": fb_ok,
                          "success_rate": fb_ok / m,
                          **stats_ms(fb_t)},
        "without_fallback": {"successes": nf_ok,
                             "success_rate": nf_ok / m,
                             **stats_ms(nf_t)},
        "added_p50_ms_vs_healthy_gateway": round(
            stats_ms(fb_t)["p50_ms"] - gateway_stats["p50_ms"], 2),
    }

    results = {
        "litellm_version": __import__("importlib.metadata", fromlist=["version"]).version("litellm"),
        "overhead": overhead,
        "failover": failover,
        "accounting": accounting,
        "config_lines": CONFIG_LINES,
        "mock_counters": {
            "primary_requests": primary_state.requests,
            "backup_requests": backup_state.requests,
        },
    }
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "results.json")
    with open(out, "w") as f:
        json.dump(results, f, indent=2)
    print(json.dumps(results, indent=2))
    primary_srv.shutdown()
    backup_srv.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
