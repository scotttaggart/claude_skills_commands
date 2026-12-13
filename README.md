# Claude Code prompt history

Two slash commands for Claude Code that let you look back over what you have typed, and a Python script that does the work.

| Command | What it does |
|---|---|
| `/history` | Shows your recent prompts in the chat as a table (Date, Project, Prompt), with `claude --resume` commands to reopen sessions |
| `/history-export` | Writes your prompt history to an HTML page with statistics, pasted text, pasted images and estimated token cost |

Both cover **every project** on your machine, not just the one you are in.

## What is in this repository

| File | Goes to |
|---|---|
| `commands/history.md` | `~/.claude/commands/history.md` |
| `commands/history-export.md` | `~/.claude/commands/history-export.md` |
| `scripts/prompt_history.py` | `~/.claude/scripts/prompt_history.py` |

## Requirements

- Claude Code.
- Python 3, runnable as `python3`. No extra packages are needed.
- Built and used on Ubuntu under WSL with Python 3.12. It should work on macOS and other Linux systems, but that has not been tried.
  Native Windows (without WSL) has not been tried either; see [Troubleshooting](#troubleshooting).

## Install

Clone the repository, then copy the three files into your personal Claude Code folder.

```bash
git clone https://gitlab.com/scottttaggart/claude_skills_commands.git
cd claude_skills_commands
mkdir -p ~/.claude/commands ~/.claude/scripts
cp -i commands/history.md commands/history-export.md ~/.claude/commands/
cp -i scripts/prompt_history.py ~/.claude/scripts/
```

`cp -i` asks before replacing a file. If you already have a command called `/history` or `/history-export`, keep yours by renaming the new
file first: the command name is the file name.

Then **restart Claude Code** (or start a new session) so it finds the commands.

### Check that it works

In a terminal:

```bash
python3 ~/.claude/scripts/prompt_history.py 5
```

This should list your last five prompts. Then, inside Claude Code, type `/history 5`.

### Only for one project

To have the commands in a single project, copy the two `.md` files into that project's `.claude/commands/` folder. The script stays in
`~/.claude/scripts/`, where the commands look for it.

## Keep more than 30 days (recommended)

Claude Code deletes old session transcripts, by default after 30 days. Pasted images and token figures come from those transcripts, so once
they are gone the export cannot show them. To keep them longer, add this setting to `~/.claude/settings.json` (merge it with what is already
there):

```json
{
  "cleanupPeriodDays": 2000
}
```

It does not bring back anything already deleted. Transcripts take disk space, which grows with use.

## Use

### `/history`

| You type | You get |
|---|---|
| `/history` | The last 25 prompts |
| `/history 100` | The last 100 prompts |
| `/history deploy` | The last 25 prompts whose text or project folder contains "deploy" (capitals are ignored) |

### `/history-export`

| You type | You get |
|---|---|
| `/history-export` | Everything |
| `/history-export 200` | The last 200 prompts |
| `/history-export deploy` | Every prompt whose text or project folder contains "deploy" |

Each run writes a new file to a folder called `Claude History` in your home folder, named like
`claude-history-all-20260101-120000.html`, with pasted images in `Claude History/Images/`. Open the file in a browser. Keep the `Images`
folder beside it.

Under WSL the folder is in the Linux home. From Windows Explorer, open `\\wsl.localhost\<your distribution>\home\<your user>\Claude History`.

You can also run the script without Claude Code, which uses no tokens:

```bash
python3 ~/.claude/scripts/prompt_history.py --export-all ""
```

### What the page shows

- A summary: totals, days used, busiest day and hour, prompt lengths, estimated time spent.
- Tables by week, project, model, day and session.
- Every prompt in date order with a heading for each day, pasted text expanded and pasted images shown small (click for full size).

## About the figures

- **Time** is estimated from the gaps between your prompts. Pauses over 30 minutes are not counted (`ACTIVE_GAP_MINUTES` in the script).
- **Tokens** come from the transcripts still on disk, so deleted ones are missing.
- **Cost** is what those tokens would cost at API list prices. It is **not** what a subscription plan charges you.
- **Prices are fixed in the script** (`PRICES`, with the date checked in `PRICES_CHECKED`) and do not update themselves. A model with no
  price there is shown as "no price" and left out of the totals. To update, edit that table using
  <https://platform.claude.com/docs/en/about-claude/pricing>.

## Privacy

An export contains your prompts, everything you pasted and your images, from all projects. That can include passwords, keys or private
data. Treat the files as private and check them before sharing. This repository's `.gitignore` keeps exports out of commits made here.

The script only reads your `~/.claude` files and writes into `Claude History`. It sends nothing over the network. Running it through a slash
command does put its output into your Claude Code conversation, like any other command output.

## Settings you can change

These are near the top of `prompt_history.py`:

| Name | Meaning | Value |
|---|---|---|
| `EXPORT_DIR` | Where exports are written | `~/Claude History` |
| `LIST_DEFAULT` | How many prompts `/history` shows | 25 |
| `IMAGE_WIDTH` | Width of images on the page, in pixels | 320 |
| `ACTIVE_GAP_MINUTES` | Longest pause counted as time spent | 30 |

## Troubleshooting

| Problem | What to do |
|---|---|
| The command is not offered | Check the two `.md` files are in `~/.claude/commands/`, then start a new session |
| "No such file" for `prompt_history.py` | Check it is in `~/.claude/scripts/` |
| A permission error when the command runs | Add `Bash(python3 ~/.claude/scripts/prompt_history.py:*)` to `permissions.allow` in `~/.claude/settings.json` |
| `python3: command not found` | Install Python 3. On native Windows you can try changing `python3` to `python` in both `.md` files |
| Images show "(not saved)" | Their transcript has been deleted, see [Keep more than 30 days](#keep-more-than-30-days-recommended) |
| "skipped unreadable history line(s)" | Those lines of `~/.claude/history.jsonl` are damaged; the rest is exported |

The script reads files whose layout Claude Code does not document, so a future version of Claude Code could change them.

## Update or remove

To update, run `git pull` in your copy of the repository and copy the three files again.

To remove:

```bash
rm ~/.claude/commands/history.md ~/.claude/commands/history-export.md ~/.claude/scripts/prompt_history.py
```

Your exports in `Claude History` are not touched.

## License

[MIT](LICENSE)
