#!/usr/bin/env python3
"""Read nap prompt on stdin, print one summary line via local llama-server.
Qwen3.5 thinks by default and burns the whole budget in reasoning_content
leaving content empty — thinking is disabled explicitly, and an empty
reply exits nonzero so the eval aborts instead of writing placeholders."""
import json, sys, urllib.request
prompt = sys.stdin.read()
body = json.dumps({
    "messages": [
        {"role": "user", "content": prompt + "\n\nReply with ONLY the one summary line, no preamble."}
    ],
    "temperature": 0.2, "max_tokens": 300, "stream": False,
    "chat_template_kwargs": {"enable_thinking": False},
}).encode()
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
