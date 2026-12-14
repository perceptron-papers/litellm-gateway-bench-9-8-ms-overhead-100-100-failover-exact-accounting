# LiteLLM gateway bench: 9.8 ms overhead, 100/100 failover, exact accounting

Measures LiteLLM Router overhead, failover, and token accounting against local mock providers

The code behind the Perceptron Papers paper [LiteLLM gateway bench: 9.8 ms overhead, 100/100 failover, exact accounting](https://perceptronpapers.com/posts/litellm-gateway-bench-9-8-ms-overhead-100-100-failover-exact-accounting), published here automatically when an editor approved the submission. What is in this repo is the validated tree from the submitted archive, not the raw archive: the exact files the desk's validation extracted, scanned and hashed.

- Article: https://perceptronpapers.com/posts/litellm-gateway-bench-9-8-ms-overhead-100-100-failover-exact-accounting
- Runs on: Python 3.12, litellm==1.113.4, local mock servers only, no provider accounts
- Perceptron submission 15e2349e-252d-4797-9f82-87391920bb5d (marker line: repo publishing checks for it, do not remove)

## Validation

Archive code.zip, sha256 277aca5f34792061..., validated 2026-12-14T17:29:44.055Z. 5 files in the validated tree.

- extract: passed. 5 files extracted under the size and path guards; 0 entries excluded.
- secret scan: passed. No known secret patterns or secret-bearing filenames in the extracted files.
- structure: passed. No package.json at the archive root.
- build smoke: skipped. Submitted code is never executed in the web service. Install, build and run checks belong to a sandbox runner, which is not wired in yet.

## Run it

See the files at the root of this repo and the paper for how the code runs.
