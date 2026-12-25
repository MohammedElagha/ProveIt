---
description: Finds the missing pages, the CSV addition and the changed page size
tags: [verify]
max_turns: 80
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill]
disallowed_tools: [Agent]
---

/proveit:verify --task "Add an Excel export to the orders list. It must export all orders that match the active filter, across all pages. Customer names can be Arabic. Don't change how the list itself behaves."
