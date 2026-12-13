"""List or export Claude Code prompt history (used by /history and /history-export).

Usage: prompt_history.py [--export | --export-all] [keyword, count or "all"]

--export keeps the last 100 matches; --export-all keeps every match unless a count is given.
"all" means no keyword filter with --export-all only.

Exports are HTML pages. They include pasted text, and show pasted images at reduced size. The images are
copied from the session transcripts into an Images folder next to the export file.
Statistics for the exported prompts are shown at the top of the page, including token usage
from the transcripts that are still on disk.
"""
import base64
import collections
import datetime
import glob
import hashlib
import html
import json
import os
import re
import sys

HISTORY = os.path.expanduser("~/.claude/history.jsonl")
EXPORT_DIR = os.path.expanduser("~/Claude History")
PROJECTS = os.path.expanduser("~/.claude/projects")
PASTE_CACHE = os.path.expanduser("~/.claude/paste-cache")
IMAGE_DIR = "Images"
IMAGE_WIDTH = 320
# Longest allowed gap between typing a prompt and the transcript recording its image.
IMAGE_MATCH_SECONDS = 6 * 3600
EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
IMAGE_MARK = re.compile(r"\[Image #(\d+)\]")
TEXT_MARK = re.compile(r"\[(?:\.\.\.)?(?:Pasted|Truncated) text #(\d+)[^\]]*\]")
LIST_DEFAULT = 25
EXPORT_DEFAULT = 100
# A pause longer than this between two prompts is not counted as time spent.
ACTIVE_GAP_MINUTES = 30
STYLE = """body { font: 14px/1.4 system-ui, sans-serif; margin: 20px; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; }
th, td { border: 1px solid #ccc; padding: 6px 8px; text-align: left; vertical-align: top; }
th { background: #eee; }
#prompts thead th { position: sticky; top: 0; }
.stats { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; margin-bottom: 12px; }
.stats table { width: auto; table-layout: auto; }
.stats caption { font-weight: bold; text-align: left; padding-bottom: 4px; }
.stats td, .stats th { padding: 3px 8px; }
.stats td.number { text-align: right; white-space: nowrap; }
.scroll { max-height: 26em; overflow: auto; }
.note { color: #555; margin: 0 0 16px; }
.wide { flex-basis: 100%; }
.stats .wide table { width: 100%; }
.stats .wide td.words { overflow-wrap: anywhere; }
tr.day td { background: #dde6f2; font-weight: bold; }
tr.total td { background: #eee; font-weight: bold; }
/* Classic wide desktop scrollbar */
::-webkit-scrollbar { width: 16px; height: 16px; }
::-webkit-scrollbar-track { background: #f1f1f1; border-left: 1px solid #dcdcdc; }
::-webkit-scrollbar-thumb { background: #c1c1c1; border-radius: 0; border: 2px solid #f1f1f1; }
::-webkit-scrollbar-thumb:hover { background: #a8a8a8; }
.date { width: 9.5em; white-space: nowrap; }
.project { width: 11em; }
td { overflow-wrap: anywhere; }
.text { white-space: pre-wrap; }
.pasted { white-space: pre-wrap; background: #f5f5f5; border-left: 3px solid #999;
          margin: 6px 0; padding: 6px 8px; max-height: 20em; overflow: auto; }
img { display: block; max-width: 100%; margin: 6px 0; border: 1px solid #ccc; }"""


def load():
    """Return (entries, numbers of the lines that could not be read)."""
    entries, bad = [], []
    if not os.path.exists(HISTORY):
        return entries, bad
    with open(HISTORY, encoding="utf-8", errors="replace") as f:
        for number, line in enumerate(f, 1):
            try:
                # An interrupted write can leave zero bytes around an entry.
                entry = json.loads(line.strip("\0 \r\n"))
            except ValueError:
                entry = None
            if isinstance(entry, dict):
                entries.append(entry)
            else:
                bad.append(number)
    return entries, bad


def select(entries, query, default):
    """A number limits the count; any other text filters by prompt or project."""
    if query.isdigit():
        return entries[-int(query):] if int(query) else []
    low = query.lower()
    matches = [e for e in entries
               if low in e.get("display", "").lower() or low in e.get("project", "").lower()]
    return matches[-default:] if default else matches


def when(entry):
    stamp = datetime.datetime.fromtimestamp(entry.get("timestamp", 0) / 1000)
    return stamp.strftime("%Y-%m-%d %H:%M")


def project(entry):
    return os.path.basename(entry.get("project", ""))


def show(selected):
    for e in selected:
        print(f"{when(e)} | {project(e)} | session:{e.get('sessionId', 'unknown')} | "
              f"{e.get('display', '').strip()}")
    if not selected:
        print("No matching prompts found.")


def find_images(sessions):
    """Map (session ID, image number) to [(time, media type, base64 data)] from the transcripts."""
    found, problems = {}, []
    for session in sorted(sessions):
        for path in glob.glob(os.path.join(PROJECTS, "*", f"{glob.escape(session)}.jsonl")):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    for number, line in enumerate(f, 1):
                        if '"imagePasteIds"' not in line:
                            continue
                        try:
                            add_images(found, session, json.loads(line.strip("\0 \r\n")))
                        except (ValueError, KeyError, TypeError, AttributeError) as error:
                            problems.append(f"{path} line {number}: {type(error).__name__}")
            except OSError as error:
                problems.append(f"{path}: {error}")
    return found, problems


def add_images(found, session, entry):
    """Collect the pasted images of one transcript entry (sent directly or queued)."""
    holder = entry.get("attachment") or entry
    content = holder.get("prompt") or (entry.get("message") or {}).get("content")
    ids = holder.get("imagePasteIds")
    if not ids or not isinstance(content, list):
        return
    blocks = [b["source"] for b in content if isinstance(b, dict) and b.get("type") == "image"]
    stamp = datetime.datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp()
    for number, source in zip(ids, blocks):
        found.setdefault((session, int(number)), []).append(
            (stamp, source["media_type"], source["data"]))


def save_image(candidates, stamp):
    """Write the image closest in time to the prompt; return its relative path, or None."""
    best = min(candidates, key=lambda c: abs(c[0] - stamp), default=None)
    if best is None or abs(best[0] - stamp) > IMAGE_MATCH_SECONDS or best[1] not in EXTENSIONS:
        return None
    data = base64.b64decode(best[2])
    relative = f"{IMAGE_DIR}/{hashlib.sha256(data).hexdigest()[:20]}.{EXTENSIONS[best[1]]}"
    path = os.path.join(EXPORT_DIR, relative)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(data)
    return relative


def pasted_text(entry, number):
    """Return the text of one pasted block, or None when it was not kept."""
    item = (entry.get("pastedContents") or {}).get(str(number)) or {}
    if "content" in item:
        return item["content"]
    if "contentHash" in item:
        try:
            with open(os.path.join(PASTE_CACHE, f"{item['contentHash']}.txt"),
                      encoding="utf-8", errors="replace") as f:
                return f.read()
        except FileNotFoundError:
            return None
    return None


def prompt_cell(entry, images, counts):
    """The prompt for one table row as HTML, with pasted text expanded and images shown."""
    def text(number, mark):
        content = pasted_text(entry, number)
        if content is None:
            counts["text missing"] += 1
            return f"{html.escape(mark)} (not saved)"
        counts["text"] += 1
        return f'<div class="pasted"><b>Pasted text #{number}</b>\n{html.escape(content)}</div>'

    def image(match):
        candidates = images.get((entry.get("sessionId"), int(match.group(1))), [])
        relative = save_image(candidates, entry.get("timestamp", 0) / 1000)
        if relative is None:
            counts["image missing"] += 1
            return f"{match.group(0)} (not saved)"
        counts["image"] += 1
        return (f'<a href="{relative}"><img src="{relative}" width="{IMAGE_WIDTH}" loading="lazy" '
                f'alt="Image {match.group(1)}"></a>')

    def typed(part):
        return IMAGE_MARK.sub(image, html.escape(part))

    # Walk the pasted-text marks, so that image marks inside pasted text are left alone.
    display = entry.get("display", "").strip()
    result, position = [], 0
    for mark in TEXT_MARK.finditer(display):
        result.append(typed(display[position:mark.start()]))
        result.append(text(mark.group(1), mark.group(0)))
        position = mark.end()
    result.append(typed(display[position:]))
    return "".join(result)


def duration(seconds):
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes:02d} min"


def stat_table(caption, headings, rows, total=None):
    """One small statistics table; every column after the first is right aligned."""
    out = [f"<table><caption>{html.escape(caption)}</caption>"]
    if headings:
        out.append("<tr>" + "".join(f"<th>{html.escape(h)}</th>" for h in headings) + "</tr>")
    for first, *rest in rows:
        out.append(f"<tr><td>{html.escape(str(first))}</td>"
                   + "".join(f'<td class="number">{html.escape(str(v))}</td>' for v in rest) + "</tr>")
    if total:
        out.append(f'<tr class="total"><td>{html.escape(str(total[0]))}</td>'
                   + "".join(f'<td class="number">{html.escape(str(v))}</td>' for v in total[1:]) + "</tr>")
    out.append("</table>")
    return "".join(out)


def word_count(entry):
    """Words in a prompt, counting pasted text in place of its mark and ignoring image marks."""
    def expand(match):
        content = pasted_text(entry, match.group(1))
        return "" if content is None else f" {content} "
    return len(TEXT_MARK.sub(expand, IMAGE_MARK.sub(" ", entry.get("display", ""))).split())


TOKEN_KINDS = (("Input", "input_tokens"), ("Output", "output_tokens"),
               ("Cache write", "cache_creation_input_tokens"), ("Cache read", "cache_read_input_tokens"))


# API list prices in US dollars per million tokens, checked on PRICES_CHECKED at
# https://platform.claude.com/docs/en/about-claude/pricing
# Order: input, output, 5-minute cache write, 1-hour cache write, cache read.
PRICES_CHECKED = "2026-12-13"
PRICES = {
    "claude-fable-5-2": (8, 40, 10, 16, 0.20),
    "claude-opus-5-5": (4, 20, 5, 8, 0.20),
    "claude-opus-5": (5, 25, 6.25, 10, 0.50),
    "claude-sonnet-5-5": (2, 10, 2.50, 4, 0.10),
    "claude-sonnet-5": (2, 10, 2.50, 4, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.20, 0.01),
    "claude-haiku-4-5": (1, 5, 1.25, 2, 0.10),
}
# Haiku 5.5 has higher prices for prompts over this many tokens.
HAIKU_LONG_PROMPT = 100_000
HAIKU_LONG_PRICES = (0.50, 2.50, 0.625, 1, 0.05)
FAST_MULTIPLIER = 2
WEB_SEARCH_PRICE = 0.01


def reply_cost(model, usage):
    """Estimated cost of one reply in US dollars, or None when the model has no price here."""
    name = re.sub(r"-\d{8}$", "", model)
    if name not in PRICES:
        return None
    fresh, output, written, read = (int(usage.get(key) or 0) for _, key in
                                    (TOKEN_KINDS[0], TOKEN_KINDS[1], TOKEN_KINDS[2], TOKEN_KINDS[3]))
    prices = PRICES[name]
    if name == "claude-haiku-5-5" and fresh + written + read > HAIKU_LONG_PROMPT:
        prices = HAIKU_LONG_PRICES
    hour = int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    amounts = (fresh, output, written - hour, hour, read)
    cost = sum(a * price for a, price in zip(amounts, prices)) / 1_000_000
    if usage.get("speed") == "fast":
        cost *= FAST_MULTIPLIER
    searches = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0
    return cost + searches * WEB_SEARCH_PRICE


def money(amount):
    return f"${amount:,.0f}"


def find_usage(sessions):
    """Token usage of every reply in the transcripts, subagents included.

    sessions limits the result to those session IDs; None means all of them.
    """
    replies, problems = {}, []
    for path in glob.glob(os.path.join(PROJECTS, "**", "*.jsonl"), recursive=True):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for number, line in enumerate(f, 1):
                    if '"usage"' not in line:
                        continue
                    try:
                        entry = json.loads(line.strip("\0 \r\n"))
                        message = entry.get("message")
                        if entry.get("type") != "assistant" or not message.get("usage"):
                            continue
                        if sessions is not None and entry.get("sessionId") not in sessions:
                            continue
                        counts = tuple(int(message["usage"].get(key) or 0) for _, key in TOKEN_KINDS)
                        if not sum(counts):
                            continue
                        stamp = datetime.datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
                        # One reply spans several lines, and resumed sessions repeat it: count it once.
                        replies[message.get("id") or entry["uuid"]] = (
                            stamp.astimezone().date(), entry.get("sessionId"),
                            os.path.basename(entry.get("cwd", "")), message.get("model", "unknown"), counts,
                            reply_cost(message.get("model", "unknown"), message["usage"]))
                    except (ValueError, KeyError, TypeError, AttributeError) as error:
                        problems.append(f"{path} line {number}: {type(error).__name__}")
        except OSError as error:
            problems.append(f"{path}: {error}")
    return list(replies.values()), problems


def tokens(number):
    if number >= 1_000_000:
        return f"{number / 1_000_000:,.1f} M"
    return f"{number / 1000:,.1f} K" if number >= 1000 else str(number)


def time_spent(entries):
    """Estimated seconds spent, by day and by session ID."""
    by_day, by_session = collections.Counter(), collections.Counter()
    ordered = sorted((e for e in entries if "timestamp" in e), key=lambda e: e["timestamp"])
    for earlier, later in zip(ordered, ordered[1:]):
        gap = (later["timestamp"] - earlier["timestamp"]) / 1000
        if gap <= ACTIVE_GAP_MINUTES * 60:
            by_day[datetime.datetime.fromtimestamp(later["timestamp"] / 1000).date()] += gap
    previous = {}
    for e in ordered:
        session = e.get("sessionId")
        if session in previous:
            gap = (e["timestamp"] - previous[session]) / 1000
            if gap <= ACTIVE_GAP_MINUTES * 60:
                by_session[session] += gap
        previous[session] = e["timestamp"]
    return by_day, by_session


def day_of(entry):
    return datetime.datetime.fromtimestamp(entry.get("timestamp", 0) / 1000).date()


def session_table(entries, usage):
    """One row per session, newest first."""
    sessions = collections.defaultdict(list)
    for e in entries:
        sessions[e.get("sessionId", "unknown")].append(e)
    used, cost = collections.Counter(), collections.Counter()
    for _, session, _, _, counts, price in usage:
        used[session] += sum(counts)
        cost[session] += price or 0
    _, spent = time_spent(entries)
    out = ['<div class="wide scroll"><table><caption>By session</caption>',
           "<tr><th>Started</th><th>Project</th><th>First prompt</th>"
           "<th>Prompts</th><th>Time</th><th>Tokens</th><th>Est. cost</th></tr>"]
    for session, items in sorted(sessions.items(), key=lambda s: s[1][0].get("timestamp", 0), reverse=True):
        typed = [e.get("display", "") for e in items]
        first = next((t for t in typed if not t.lstrip().startswith("/")), typed[0])
        first = " ".join(first.split())
        first = first if len(first) <= 90 else first[:87] + "..."
        out.append(f'<tr><td class="number">{when(items[0])}</td><td>{html.escape(project(items[0]))}</td>'
                   f'<td class="words">{html.escape(first)}</td><td class="number">{len(items)}</td>'
                   f'<td class="number">{duration(spent[session])}</td>'
                   f'<td class="number">{tokens(used[session]) if session in used else "no data"}</td>'
                   f'<td class="number">{money(cost[session]) if session in used else "no data"}</td></tr>')
    extra = [s for s in used if s not in sessions]
    if extra:
        out.append(f'<tr><td></td><td></td><td class="words">Sessions with no prompt in this history '
                   f'({len(extra)})</td><td class="number">0</td><td></td>'
                   f'<td class="number">{tokens(sum(used[s] for s in extra))}</td>'
                   f'<td class="number">{money(sum(cost[s] for s in extra))}</td></tr>')
    out.append(f'<tr class="total"><td>Total</td><td></td><td></td><td class="number">{len(entries)}</td>'
               f'<td class="number">{duration(sum(spent[s] for s in sessions))}</td>'
               f'<td class="number">{tokens(sum(used.values()))}</td>'
               f'<td class="number">{money(sum(cost.values()))}</td></tr>')
    out.append("</table></div>")
    return "".join(out)


def day_rows(entries, usage):
    """The heading row that goes above each day's prompts, by date."""
    counts = collections.Counter(day_of(e) for e in entries)
    spent, _ = time_spent(entries)
    used = collections.Counter()
    cost = collections.Counter()
    for day, _, _, _, amounts, price in usage:
        used[day] += sum(amounts)
        cost[day] += price or 0
    return {day: (f'<tr class="day"><td colspan="3">{day:%A} {day} &mdash; {count} prompts, '
                  f'{duration(spent[day])}, tokens: {tokens(used[day]) if day in used else "no data"}, '
                  f'estimated cost: {money(cost[day]) if day in used else "no data"}</td></tr>')
            for day, count in counts.items()}


def statistics(entries, images, pasted, usage):
    """The statistics block for the top of the page."""
    stamps = sorted(e["timestamp"] / 1000 for e in entries if "timestamp" in e)
    if not stamps:
        return ""
    moments = [datetime.datetime.fromtimestamp(t) for t in stamps]
    days = collections.Counter(m.date() for m in moments)
    weeks, week_days = collections.Counter(), collections.Counter()
    for day, count in days.items():
        monday = day - datetime.timedelta(days=day.weekday())
        weeks[monday] += count
        week_days[monday] += 1
    spent = collections.Counter()
    for earlier, later, moment in zip(stamps, stamps[1:], moments[1:]):
        if later - earlier <= ACTIVE_GAP_MINUTES * 60:
            spent[moment.date()] += later - earlier
    total_spent = sum(spent.values())
    streak = best_streak = 0
    previous = None
    for day in sorted(days):
        streak = streak + 1 if previous and (day - previous).days == 1 else 1
        best_streak, previous = max(best_streak, streak), day
    calendar_days = (max(days) - min(days)).days + 1
    busiest, busiest_count = days.most_common(1)[0]
    longest = max(days, key=lambda d: spent[d])
    hour = collections.Counter(m.hour for m in moments).most_common(1)[0][0]
    lengths = sorted((word_count(e) for e in entries), reverse=True)
    top = lengths[:10]
    commands = sum(e.get("display", "").lstrip().startswith("/") for e in entries)
    summary = [
        ("Total prompts", len(entries)),
        ("Slash commands among them", commands),
        ("Sessions", len({e["sessionId"] for e in entries if e.get("sessionId")})),
        ("First to last day", f"{min(days)} to {max(days)}"),
        ("Days used", f"{len(days)} of {calendar_days}"),
        ("Longest run of days in a row", best_streak),
        ("Prompts per day used", round(len(entries) / len(days))),
        ("Time spent (estimate)", duration(total_spent)),
        ("Time per day used (estimate)", duration(total_spent / len(days))),
        ("Busiest day", f"{busiest} ({busiest_count})"),
        ("Longest day (estimate)", f"{longest} ({duration(spent[longest])})"),
        ("Busiest hour of the day", f"{hour:02d}:00 to {hour:02d}:59"),
        ("Average words per prompt", round(sum(lengths) / len(lengths))),
        ("Longest prompt (words)", lengths[0]),
        (f"Average of the {len(top)} longest prompts (words)", round(sum(top) / len(top))),
        ("Images pasted", images),
        ("Pasted text blocks shown", pasted),
    ]
    owner = {e["sessionId"]: project(e) for e in entries if e.get("sessionId")}
    day_total, day_output, week_total = (collections.Counter() for _ in range(3))
    project_total, model_total, model_output = (collections.Counter() for _ in range(3))
    day_cost, week_cost, project_cost, model_cost = (collections.Counter() for _ in range(4))
    unpriced = collections.Counter()
    kinds = [0] * len(TOKEN_KINDS)
    for day, session, folder, model, counts, price in usage:
        if price is None:
            unpriced[model] += 1
        day_cost[day] += price or 0
        week_cost[day - datetime.timedelta(days=day.weekday())] += price or 0
        project_cost[owner.get(session, folder)] += price or 0
        model_cost[model] += price or 0
        day_total[day] += sum(counts)
        day_output[day] += counts[1]
        week_total[day - datetime.timedelta(days=day.weekday())] += sum(counts)
        project_total[owner.get(session, folder)] += sum(counts)
        model_total[model] += sum(counts)
        model_output[model] += counts[1]
        kinds = [a + b for a, b in zip(kinds, counts)]
    running, total = {}, 0
    for day in sorted(day_total):
        total += day_total[day]
        running[day] = total
    if usage:
        summary += [("Tokens, all kinds", tokens(total))]
        summary += [(f"Tokens: {name.lower()}", tokens(n)) for (name, _), n in zip(TOKEN_KINDS, kinds)]
        summary += [("Token data starts", str(min(day_total))),
                    ("Estimated cost at API prices", money(sum(day_cost.values()))),
                    ("Estimated cost per day with data", money(sum(day_cost.values()) / len(day_total)))]
        if unpriced:
            summary += [("Replies with no known price", sum(unpriced.values()))]

    def shown(counter, key):
        return tokens(counter[key]) if key in counter else "no data"

    def cost(counter, key, have):
        return money(counter[key]) if key in have else "no data"

    all_weeks = set(weeks) | set(week_total)
    by_week = [(week, weeks[week], week_days[week],
                duration(sum(v for d, v in spent.items() if 0 <= (d - week).days < 7)),
                shown(week_total, week), cost(week_cost, week, week_total))
               for week in sorted(all_weeks, reverse=True)]
    by_day = [(f"{day} {day:%a}", days[day], duration(spent[day]), shown(day_output, day),
               shown(day_total, day), shown(running, day), cost(day_cost, day, day_total))
              for day in sorted(set(days) | set(day_total), reverse=True)]
    by_project = [(name, count, shown(project_total, name), cost(project_cost, name, project_total))
                  for name, count in collections.Counter(project(e) for e in entries).most_common()]
    listed = {row[0] for row in by_project}
    by_project += [(name, 0, shown(project_total, name), cost(project_cost, name, project_total))
                   for name in project_total if name not in listed]
    by_model = [(name, tokens(model_output[name]), tokens(n),
                 "no price" if name in unpriced else money(model_cost[name]))
                for name, n in model_total.most_common()]
    all_tokens, all_cost = tokens(sum(day_total.values())), money(sum(day_cost.values()))
    week_sum = ("Total", len(entries), len(days), duration(total_spent), all_tokens, all_cost)
    project_sum = ("Total", len(entries), all_tokens, all_cost)
    model_sum = ("Total", tokens(sum(model_output.values())), all_tokens, all_cost)
    day_sum = ("Total", len(entries), duration(total_spent), tokens(sum(day_output.values())),
               all_tokens, all_tokens, all_cost)

    return ('<div class="stats">'
            + stat_table("Summary", None, summary)
            + stat_table("By week", ("Week of", "Prompts", "Days", "Time", "Tokens", "Est. cost"), by_week, week_sum)
            + stat_table("By project", ("Project", "Prompts", "Tokens", "Est. cost"), by_project, project_sum)
            + stat_table("By model", ("Model", "Output", "All tokens", "Est. cost"), by_model, model_sum)
            + '<div class="scroll">' + stat_table("By day", ("Day", "Prompts", "Time", "Output", "All tokens", "Running total", "Est. cost"), by_day, day_sum) + "</div>"
            + session_table(entries, usage)
            + "</div>"
            + f'<p class="note">Time is estimated from the gaps between your prompts. '
              f"Pauses longer than {ACTIVE_GAP_MINUTES} minutes are not counted. "
              "Token counts come from the transcripts still on disk, so deleted ones are missing. "
              "Cache read is earlier conversation sent again, and is usually most of the total. "
              f"Costs are what these tokens would cost at API list prices (checked {PRICES_CHECKED}), "
              "not what a subscription plan charges.</p>")


def export(selected, query, default):
    if not selected:
        print("No matching prompts found; no file created.")
        return
    keyword = query and not query.isdigit()
    if keyword:
        slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")
    elif query:
        slug = f"last-{int(query)}"
    else:
        slug = "recent" if default else "all"
    os.makedirs(EXPORT_DIR, exist_ok=True)
    name = os.path.join(EXPORT_DIR,
                        f"claude-history-{slug}-{datetime.datetime.now():%Y%m%d-%H%M%S}.html")
    if keyword:
        title = query
    elif query:
        title = f"last {int(query)}"
    else:
        title = f"last {default}" if default else "all"
    heading = html.escape(f"Claude Code Prompt History ({title})")
    rows = ["<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
            f"<title>{heading}</title>", f"<style>\n{STYLE}\n</style>", "</head>", "<body>",
            f"<h1>{heading}</h1>", "", '<table id="prompts">',
            '<thead><tr><th class="date">Date</th><th class="project">Project</th><th>Prompt</th></tr></thead>',
            "<tbody>"]
    os.makedirs(os.path.join(EXPORT_DIR, IMAGE_DIR), exist_ok=True)
    images, problems = find_images({e["sessionId"] for e in selected
                                    if e.get("sessionId") and IMAGE_MARK.search(e.get("display", ""))})
    counts = dict.fromkeys(("image", "image missing", "text", "text missing"), 0)
    selected = sorted(selected, key=lambda e: e.get("timestamp", 0))
    everything = not query and default is None
    usage, unread = find_usage(None if everything else {e.get("sessionId") for e in selected})
    headings = day_rows(selected, usage)
    day = None
    for e in selected:
        if day_of(e) != day:
            day = day_of(e)
            rows.append(headings[day])
        rows.append(f'<tr><td class="date">{when(e)}</td><td>{html.escape(project(e))}</td>'
                    f'<td class="text">{prompt_cell(e, images, counts)}</td></tr>')
    problems += unread
    rows[rows.index("")] = statistics(selected, counts["image"], counts["text"], usage)
    rows += ["</tbody>", "</table>", "</body>", "</html>"]
    with open(name, "w", encoding="utf-8") as f:
        f.write("\n".join(rows))
    print(f"Exported {len(selected)} prompts to {name}")
    print(f"Images included: {counts['image']}, not found: {counts['image missing']}")
    print(f"Pasted text blocks included: {counts['text']}, not found: {counts['text missing']}")
    for problem in problems:
        print(f"Warning: could not read {problem}")


def main(args):
    mode = args[0] if args[:1] in (["--export"], ["--export-all"]) else None
    query = " ".join(args[1:] if mode else args).strip()
    if mode == "--export-all" and query.lower() == "all":
        query = ""
    entries, bad = load()
    if mode:
        default = EXPORT_DEFAULT if mode == "--export" else None
        export(select(entries, query, default), query, default)
    else:
        show(select(entries, query, LIST_DEFAULT))
    if bad:
        print(f"Warning: skipped {len(bad)} unreadable history line(s), "
              f"line number(s): {', '.join(map(str, bad[:20]))}")


if __name__ == "__main__":
    main(sys.argv[1:])
