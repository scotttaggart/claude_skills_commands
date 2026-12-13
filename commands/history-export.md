---
description: Export all or filtered prompt history to an HTML file in the Claude History folder
argument-hint: "[optional keyword, count, or 'all']"
allowed-tools: Bash(python3 ~/.claude/scripts/prompt_history.py:*)
---

Confirm to the user that the prompt history export completed using the exact file path and count reported below. Do not modify any other files.

!`python3 ~/.claude/scripts/prompt_history.py --export-all "$ARGUMENTS"`
