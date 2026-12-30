#!/usr/bin/env python3
"""Read nap prompt on stdin, print one summary line via local llama-server.
Qwen3.5 thinks by default and burns the whole budget in reasoning_content
leaving content empty — thinking is disabled explicitly, and an empty
reply exits nonzero so the eval aborts instead of writing placeholders.

Weakness knobs (the eval needs a LOSSY compressor to discriminate arms):
  --max-tokens N   summary budget; ~300 was lossless on the 2B model,
                   ~50-80 forces triage. Calibrate on arm A first.
  --temperature F  sampling temperature (default 0.2)
  --seed N         llama.cpp seed for reproducible sampling across arms
"""
import argparse, json, sys, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--max-tokens", type=int, default=300)
ap.add_argument("--temperature", type=float, default=0.2)
ap.add_argument("--seed", type=int, default=None)
a = ap.parse_args()

prompt = sys.stdin.read()
body_dict = {
    "messages": [
        {"role": "user", "content": prompt + "\n\nReply with ONLY the one summary line, no preamble."}
    ],
    "temperature": a.temperature, "max_tokens": a.max_tokens,
    "stream": False,
    "chat_template_kwargs": {"enable_thinking": False},
}
if a.seed is not None:
    body_dict["seed"] = a.seed
body = json.dumps(body_dict).encode()
req = urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions",
                             data=body, headers={"Content-Type": "application/json"})
r = json.load(urllib.request.urlopen(req, timeout=600))
msg = r["choices"][0]["message"]
line = (msg.get("content") or "").strip().splitlines()
if not line or not line[0].strip():
    print("empty completion (finish=%s)" % r["choices"][0].get("finish_reason"),
          file=sys.stderr)
    sys.exit(1)
print(line[0][:270])
