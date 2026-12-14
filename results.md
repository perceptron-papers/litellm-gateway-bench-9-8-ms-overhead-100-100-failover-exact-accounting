# Results quoted in the article (Dec 14, 2026)

litellm==1.113.4 from PyPI, Python 3.12, local mock providers with
5 ms fixed latency. Two consecutive runs agreed: p50 overhead
9.74 ms and 9.81 ms. The article quotes the second run, recorded
in results.json.

- Direct to mock, 250 requests: p50 6.57 ms, p95 7.09 ms.
- Through LiteLLM, 250 requests: p50 16.38 ms, p95 19.80 ms.
- Overhead: 9.81 ms at p50, 12.71 ms at p95.
- Primary returning HTTP 500, fallback configured: 100 of 100
  succeeded, p50 38.95 ms, p95 52.55 ms. Added p50 against the
  healthy gateway path: 22.57 ms.
- Primary returning HTTP 500, no fallback: 0 of 100 succeeded,
  p50 23.43 ms to failure.
- Accounting over 250 gateway calls: LiteLLM reported 30,000
  prompt tokens and 7,500 completion tokens, an exact match with
  mock-reported usage. Reported cost $0.12 total, exact against
  the declared $2 / $8 per 1M token pricing, present on all
  250 responses.
- Config: 20 lines for two deployments, fallback, pricing, and a
  $10/day provider budget.
