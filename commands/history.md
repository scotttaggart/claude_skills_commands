---
description: Search or list recent typed prompts with timestamps and session IDs
argument-hint: "[optional keyword or count]"
allowed-tools: Bash(python3 ~/.claude/scripts/prompt_history.py:*)
---

Present the user's matching Claude Code prompt history below as a table with one row per prompt and the columns Date, Project and Prompt (no session ID column) (filtered by `$ARGUMENTS` if provided). Include the `claude --resume <sessionId>` command below the table for any relevant sessions so the user can reopen them directly. Do not modify any files.

!`python3 ~/.claude/scripts/prompt_history.py "$ARGUMENTS"`
