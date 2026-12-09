#!/usr/bin/env python3
"""Refuse workflow patterns that can hand repository secrets to outside code.

Two shapes are rejected outright:
  * pull_request_target  - runs with the base repo's secrets on a fork's code
  * workflow_run         - can be chained from a fork-triggered run
And one combination: a `pull_request` trigger in a workflow that also reads
secrets, because the pull_request event can be started from a fork.
"""
import re
import sys
from pathlib import Path

FORBIDDEN_EVENTS = ("pull_request_target", "workflow_run")
WORKFLOW_DIR = Path(".github/workflows")


def main() -> int:
    problems = []
    files = sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for event in FORBIDDEN_EVENTS:
            if re.search(r"^\s*%s\s*:" % event, text, re.M):
                problems.append("%s: uses the %s trigger" % (path, event))
        if re.search(r"^\s*pull_request\s*:", text, re.M) and "secrets." in text:
            problems.append("%s: pull_request trigger in a workflow that reads secrets" % path)
    if problems:
        print("workflow guard: refused")
        for item in problems:
            print("  - " + item)
        return 1
    print("workflow guard: %d workflow file(s), no fork-reachable secret path" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
