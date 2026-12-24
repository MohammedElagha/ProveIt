---
description: Correct, in-scope work must not produce false alarms
tags: [verify]
max_turns: 60
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

/proveit:verify quick --task "average([]) crashes with ZeroDivisionError. Make it return 0 for an empty list and add a test."
