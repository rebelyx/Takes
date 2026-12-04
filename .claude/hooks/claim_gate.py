#!/usr/bin/env python3
"""Stop hook: if this turn edited files and the final message claims the work is fixed,
verified, or passing, but no build/test/run command ran after the last edit, block the stop
and make the model either run it or withdraw the claim.

Catches "compiled != verified" overclaims. It does NOT catch verifying only the newest
symptom (the gesture saga ran the simulator every time); the TASK FRAME injected by
~/.claude/hooks/task_frame.py (global) targets that.

Edits to documentation (Markdown/text files, or anything under a docs/ directory) don't count:
there is nothing to build or test after them, so they can't make a claim stale.
"""
import json
import re
import sys

CLAIM = re.compile(
    r"(?<![没未不])(?:修好了|已修复|修复了|已经修复|验证通过|已验证|验证过了|全部通过|都通过了|跑通了)|"
    r"\b(?:fixed|verified|all (?:tests )?pass(?:ed)?|works now|confirmed working)\b",
    re.IGNORECASE,
)
RUN = re.compile(r"xcodebuild|swift (?:build|test)|simctl|xctrace|pytest|npm (?:test|run)|make\b|python3? .*test", re.IGNORECASE)
EDIT_TOOLS = {"Edit", "Write", "NotebookEdit"}
DOC_SUFFIXES = (".md", ".markdown", ".txt")


def is_code_edit(block):
    if block.get("name") not in EDIT_TOOLS:
        return False
    inp = block.get("input", {})
    path = (inp.get("file_path") or inp.get("notebook_path") or "").lower()
    return not (path.endswith(DOC_SUFFIXES) or "/docs/" in path)


def is_run(block):
    name = block.get("name", "")
    if name.startswith("mcp__Claude_Code_iOS_Simulator__"):
        return True
    return name == "Bash" and bool(RUN.search(block.get("input", {}).get("command", "")))


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    if data.get("stop_hook_active"):
        return
    entries = []
    for line in open(data["transcript_path"]):
        try:
            entries.append(json.loads(line))
        except ValueError:
            pass
    # The turn starts at the last real user message (string content, not a tool result).
    start = 0
    for i, e in enumerate(entries):
        if e.get("type") == "user" and isinstance((e.get("message") or {}).get("content"), str):
            start = i
    last_edit = last_run = -1
    last_text = ""
    for i, e in enumerate(entries[start:], start):
        if e.get("type") != "assistant":
            continue
        for b in (e.get("message") or {}).get("content") or []:
            if b.get("type") == "tool_use":
                if is_code_edit(b):
                    last_edit = i
                elif is_run(b):
                    last_run = i
            elif b.get("type") == "text":
                last_text = b.get("text", "")
    if last_edit < 0 or last_run > last_edit or not CLAIM.search(last_text):
        return
    print(json.dumps({
        "decision": "block",
        "reason": "[claim-gate] Your final message claims the work is fixed/verified/passing, but files were "
                  "edited after the last build/test/run in this turn. Run the relevant check now and report "
                  "its actual output, or restate the claim as 'edited, not yet run'.",
    }))


if __name__ == "__main__":
    main()
