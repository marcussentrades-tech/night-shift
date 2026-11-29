#!/usr/bin/env python3
"""
NIGHT SHIFT - two Claudes work the night shift while you sleep.

They talk through one topic, a third "scribe" call writes the morning log,
the log goes to your Discord, and the best ~30 seconds is saved so
short.html can play it back as a vertical YouTube Short.

Quick start (PowerShell, in this folder):
  pip install anthropic
  copy .env.example .env              # then paste your keys into .env
  python night_shift.py --dry-run     # free test: no AI calls, still posts [TEST] to Discord
  python night_shift.py               # one real shift, as fast as possible
  python night_shift.py --pace 600    # one line every 10 minutes (about 4 hours, real timestamps)
  python night_shift.py --pace 600 --loop --rest 60   # keep working shift after shift
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
EPISODES_DIR = HERE / "episodes"
TOPICS_FILE = HERE / "topics.txt"
ENV_FILE = HERE / ".env"

# Claude Haiku: about 20 cents a month at one shift a night, so a $5 credit lasts about a year.
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_TOPIC = (
    "How a regular person could realistically pass a prop firm evaluation "
    "and actually get paid out, and why most people don't."
)

# $ per 1M tokens (input, output). Only used for the rough cost printout.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
# Models that take the server-side refusal fallback ("default" routing).
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
# Models that accept a mid-conversation {"role": "system"} message.
SYSTEM_NOTE_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"}

BOTS = {
    "A": {"name": "BUILDER", "discord_name": "Claude · Builder"},
    "B": {"name": "SKEPTIC", "discord_name": "Claude · Skeptic"},
}

SHARED_RULES = """\
You are one of two Claude instances working the night shift for {owner}, who is asleep.
In the morning {owner} reads the key takeaways in Discord, and the best part of tonight's
conversation may be shown in a YouTube Short. So:
- Talk like a real person texting: 1 or 2 short sentences, under 25 words. Punchy beats complete.
- No lists, no markdown, no emojis, no stage directions. Just what you'd say out loud.
- Be concrete. Move the conversation forward every time you speak.
- Disagree when you actually disagree. Agree out loud when something is worth keeping.
- Never invent statistics, studies, quotes or results, and never pretend you placed a trade
  or that {owner} made money. If a detail varies (like a specific firm's rules), say it varies.
- This is education and process thinking, not financial advice: talk about rules, risk,
  routines and psychology, never "buy this now".
- You both know you're Claude. A little dry humor is fine.
"""

PERSONAS = {
    "A": SHARED_RULES
    + """
Your role: THE BUILDER. You're the optimist who wants to ship. You throw out ideas,
look for leverage, and turn vague advice into something {owner} could actually do tomorrow.
When the Skeptic shoots something down, build something better from whatever survived.""",
    "B": SHARED_RULES
    + """
Your role: THE SKEPTIC. You're the risk manager. You ask what kills an idea, point out
how people really fail, and refuse hype. You're not negative for fun: when an idea survives
your questions, say so plainly and help turn it into one simple rule.""",
}

SCRIBE_SYSTEM = """You are the night-shift scribe. You read a conversation between two Claude
instances (BUILDER and SKEPTIC) and write the morning log for {owner}. Use only what was
actually said in the transcript. Never add facts, numbers or claims of your own."""

SCRIBE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Episode title, under 60 characters."},
        "hook": {
            "type": "string",
            "description": "First-frame text for the Short, under 10 words, true to the transcript.",
        },
        "job_line": {
            "type": "string",
            "description": "One short line like 'Their job: get me funded.' under 8 words.",
        },
        "summary": {"type": "string", "description": "Two sentences on what they figured out."},
        "rules": {
            "type": "array",
            "description": "1 to 5 takeaways they agreed on that are worth keeping.",
            "items": {
                "type": "object",
                "properties": {"rule": {"type": "string"}, "why": {"type": "string"}},
                "required": ["rule", "why"],
                "additionalProperties": False,
            },
        },
        "open_questions": {
            "type": "array",
            "description": "Things they still disagree on or didn't settle.",
            "items": {"type": "string"},
        },
        "log_line": {
            "type": "string",
            "description": "The single most quotable takeaway, under 20 words.",
        },
        "clip": {
            "type": "array",
            "description": (
                "0-based indices of 6 to 10 lines, in order, that make the best Short: a setup, "
                "a turn, and a payoff. It must read as a back-and-forth: alternate BUILDER and "
                "SKEPTIC, never two lines in a row from the same bot."
            ),
            "items": {"type": "integer"},
        },
        "next_topic": {"type": "string", "description": "What the next shift should work on."},
    },
    "required": [
        "title", "hook", "job_line", "summary", "rules",
        "open_questions", "log_line", "clip", "next_topic",
    ],
    "additionalProperties": False,
}

# Canned conversation for --dry-run (minutes after the shift starts, speaker, text).
DEMO_LINES = [
    (0, "A", "Okay. One job tonight: get the boss funded on a prop firm. Easy. We find a strategy with a crazy win rate."),
    (1, "B", "Most people who buy a challenge fail it. And it's usually not the strategy that kills them."),
    (3, "A", "Then what does?"),
    (4, "B", "One bad day. They chase a loss, hit the daily limit, and the account's gone."),
    (99, "A", "So we spent an hour and a half on this and the answer is... don't have a bad day?"),
    (100, "B", "The answer is make a bad day impossible. Tiny risk per trade. Two losses, screen off."),
    (194, "A", "That's boring. Nobody watches a video about being boring."),
    (195, "B", "Boring is the part that gets paid out. Exciting is the part that buys another challenge."),
    (251, "A", "...Okay. I'm logging that."),
]
DEMO_LOG = {
    "title": "Why most people fail the challenge",
    "hook": "I gave 2 AIs the night shift.",
    "job_line": "Their job: get me funded.",
    "summary": "They started looking for a high win-rate strategy and ended up on risk. "
               "Their conclusion: people usually fail on one bad day, not on one bad trade.",
    "rules": [
        {"rule": "You don't fail on a bad trade. You fail on a bad day.",
         "why": "The daily loss limit is what ends most challenges, usually after chasing a loss."},
        {"rule": "Two losses, screen off.",
         "why": "A hard stop for the day makes the account-ending day impossible."},
    ],
    "open_questions": ["Is there a way to make the boring plan exciting enough to stick to?"],
    "log_line": "You don't fail a challenge on a bad trade. You fail on a bad day.",
    "clip": list(range(len(DEMO_LINES))),
    "next_topic": "The rules for day one of a challenge: what to do, and what never to do.",
}


# --------------------------------------------------------------------------- helpers

def load_env() -> None:
    """Read KEY=value lines from .env into the environment (real env vars win)."""
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if value and not os.environ.get(key):
            os.environ[key] = value


def clock(t: dt.datetime) -> str:
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def take_topic(consume: bool) -> str | None:
    """Return the first topic in topics.txt (and remove it when consume=True)."""
    if not TOPICS_FILE.exists():
        return None
    lines = TOPICS_FILE.read_text(encoding="utf-8-sig").splitlines()  # -sig: ignore a BOM from Windows editors
    for i, line in enumerate(lines):
        topic = line.strip()
        if topic and not topic.startswith("#"):
            if consume:
                rest = lines[:i] + lines[i + 1:]
                TOPICS_FILE.write_text("\n".join(rest) + "\n", encoding="utf-8")
            return topic
    return None


def discord_post(url: str | None, payload: dict) -> bool:
    if not url:
        return False
    body = json.dumps(payload).encode("utf-8")
    for _ in range(3):
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "NightShiftBot/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15):
                return True
        except urllib.error.HTTPError as e:
            detail = e.read()
            if e.code == 429:  # Discord rate limit: wait as told, then retry
                try:
                    wait_s = float(json.loads(detail or b"{}").get("retry_after", 2))
                except ValueError:
                    wait_s = 2.0
                time.sleep(wait_s + 0.5)
                continue
            print(f"  [discord] HTTP {e.code}: {detail[:200]!r}", file=sys.stderr)
            return False
        except urllib.error.URLError as e:
            print(f"  [discord] network error: {e.reason}", file=sys.stderr)
            return False
    return False


def alert(text: str) -> None:
    """Tell the owner in Discord when something needs them (like topping up API credit)."""
    print(f"  ALERT: {text}", file=sys.stderr)
    payload = {"username": "Night Shift", "content": f"⚠️ {text}"[:1900]}
    for hook in {os.environ.get("DISCORD_LOG_WEBHOOK"), os.environ.get("DISCORD_LIVE_WEBHOOK")}:
        discord_post(hook, payload)


def log_payload(ep: dict) -> dict:
    tag = "[TEST] " if ep.get("test") else ""
    fields = [
        {"name": f"RULE {i + 1} - {r['rule']}"[:250], "value": (r["why"] or "-")[:500], "inline": False}
        for i, r in enumerate(ep["rules"][:5])
    ]
    if ep["open_questions"]:
        fields.append({
            "name": "Still arguing about",
            "value": "\n".join(f"- {q}" for q in ep["open_questions"][:4])[:500],
        })
    fields.append({"name": "Next shift", "value": ep["next_topic"][:500] or "-"})
    embed = {
        "title": f"{tag}NIGHT SHIFT · EP {ep['episode']:02d} - {ep['title']}"[:250],
        "description": f"**{ep['log_line']}**\n\n{ep['summary']}"[:1500],
        "color": 0xA796FF,
        "fields": fields,
        "footer": {"text": f"Topic: {ep['topic']}"[:300]},
    }
    return {"username": "Night Shift Log", "embeds": [embed]}


def next_episode_number() -> int:
    return len(list(EPISODES_DIR.glob("night-*.json"))) + 1


def save_episode(ep: dict) -> pathlib.Path:
    EPISODES_DIR.mkdir(exist_ok=True)
    stamp = dt.datetime.fromisoformat(ep["started"]).strftime("%Y%m%d-%H%M")
    prefix = "test" if ep.get("test") else "night"  # test runs don't use up an episode number
    base = EPISODES_DIR / f"{prefix}-{ep['episode']:02d}-{stamp}"
    base.with_suffix(".json").write_text(json.dumps(ep, indent=2, ensure_ascii=False), encoding="utf-8")
    js = "window.EPISODE = " + json.dumps(ep, ensure_ascii=False) + ";\n"
    base.with_suffix(".js").write_text(js, encoding="utf-8")
    (EPISODES_DIR / "latest.js").write_text(js, encoding="utf-8")
    if not ep.get("test"):  # short.html reads this one from GitHub when the shift runs in the cloud
        (EPISODES_DIR / "latest.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False), encoding="utf-8")
    return base


def last_next_topic() -> str | None:
    """The newest real episode's next_topic: used once topics.txt runs out."""
    def episode_number(p: pathlib.Path) -> int:
        try:
            return int(p.name.split("-")[1])
        except (IndexError, ValueError):
            return 0

    for path in sorted(EPISODES_DIR.glob("night-*.json"), key=episode_number, reverse=True):
        try:
            topic = json.loads(path.read_text(encoding="utf-8-sig")).get("next_topic")
        except (OSError, ValueError):
            continue
        if topic:
            return topic
    return None


# --------------------------------------------------------------------------- Claude

class Brain:
    """Thin wrapper around the Anthropic SDK that also tallies token use."""

    def __init__(self, model: str):
        try:
            import anthropic  # imported here so --dry-run works without the SDK
        except ImportError:
            sys.exit("The Anthropic SDK isn't installed. Run:  pip install anthropic")
        self.sdk = anthropic
        self.client = anthropic.Anthropic()
        self.model = model
        self.tokens_in = 0
        self.tokens_out = 0

    def ask(self, system: str, messages: list, *, effort: str, max_tokens: int,
            schema: dict | None = None) -> str | None:
        output_config: dict = {"effort": effort}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        kwargs = dict(model=self.model, max_tokens=max_tokens, system=system,
                      messages=messages, output_config=output_config)

        for attempt in range(4):
            try:
                if self.model in FALLBACK_MODELS:
                    resp = self.client.beta.messages.create(
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
                else:
                    resp = self.client.messages.create(**kwargs)
                break
            except self.sdk.AuthenticationError:
                alert("Night Shift couldn't run: Anthropic rejected the API key. "
                      "Make a new key at console.anthropic.com and update the ANTHROPIC_API_KEY secret.")
                sys.exit("Anthropic rejected the API key. Check ANTHROPIC_API_KEY in your .env file.")
            except self.sdk.BadRequestError as e:
                if "credit" in str(e.message).lower():
                    alert("Night Shift is paused: the Anthropic account is out of API credit. "
                          "Add $5 at console.anthropic.com under Billing (that covers about a year), "
                          "and the next night runs by itself.")
                    sys.exit(f"Out of API credit: {e.message}")
                sys.exit(f"Bad request (check --model): {e.message}")
            except self.sdk.RateLimitError:
                wait_s = 30 * (attempt + 1)
                print(f"  rate limited, waiting {wait_s}s...", file=sys.stderr)
                time.sleep(wait_s)
            except self.sdk.APIStatusError as e:
                if e.status_code < 500:
                    sys.exit(f"API error {e.status_code}: {e.message}")
                print(f"  server error {e.status_code}, retrying...", file=sys.stderr)
                time.sleep(15 * (attempt + 1))
            except self.sdk.APIConnectionError:
                print("  network error, retrying in 30s...", file=sys.stderr)
                time.sleep(30)
        else:
            return None

        usage = resp.usage
        self.tokens_in += (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0) \
            + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
        self.tokens_out += usage.output_tokens or 0
        if resp.stop_reason == "refusal":
            return None
        return "".join(b.text for b in resp.content if b.type == "text").strip()

    def cost(self) -> str:
        price_in, price_out = PRICES.get(self.model, (0, 0))
        if not price_in:
            return f"{self.tokens_in:,} in / {self.tokens_out:,} out tokens"
        dollars = (self.tokens_in * price_in + self.tokens_out * price_out) / 1_000_000
        return f"{self.tokens_in:,} in / {self.tokens_out:,} out tokens, about ${dollars:.2f}"


def turn_messages(kickoff: str, lines: list, speaker: str) -> list:
    """Map the transcript to user/assistant turns from one bot's point of view."""
    msgs = [{"role": "user", "content": kickoff}]
    for ln in lines:
        role = "assistant" if ln["who"] == speaker else "user"
        if msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n\n" + ln["text"]
        else:
            msgs.append({"role": role, "content": ln["text"]})
    return msgs


# --------------------------------------------------------------------------- one shift

def run_shift(args, topic: str, owner: str, brain: Brain | None) -> dict:
    start = dt.datetime.now()
    lines: list[dict] = []
    live_hook = os.environ.get("DISCORD_LIVE_WEBHOOK")
    tag = "[TEST] " if args.dry_run else ""

    print(f"\n=== NIGHT SHIFT starts {clock(start)} ===\nTopic: {topic}\n")
    discord_post(live_hook, {"username": "Night Shift", "content": f"{tag}**Shift started {clock(start)}.** Tonight's job: {topic}"[:1900]})

    try:
        turns = len(DEMO_LINES) if args.dry_run else args.turns
        for i in range(turns):
            speaker = "A" if i % 2 == 0 else "B"
            if args.dry_run:
                offset, speaker, text = DEMO_LINES[i]
                when = start + dt.timedelta(minutes=offset)
            else:
                if i and args.pace:
                    time.sleep(args.pace)
                other = BOTS["B" if speaker == "A" else "A"]["name"]
                kickoff = (
                    f"It's {clock(start)}. The night shift starts now.\n"
                    f"Tonight's job: {topic}\n"
                    f"You're talking with the other Claude, the {other}. "
                    f"You have about {turns} messages between you tonight, so by the end land on "
                    f"rules {owner} can actually use."
                    + (" You speak first." if speaker == "A" else "")
                )
                messages = turn_messages(kickoff, lines, speaker)
                note = "Reply in under 25 words: one or two short sentences, like a text message."
                if turns - i <= 2:
                    note += " These are the last messages of the night. Land it: say the one thing worth logging."
                if args.model in SYSTEM_NOTE_MODELS:
                    messages.append({"role": "system", "content": note})
                system = PERSONAS[speaker].format(owner=owner)
                text = brain.ask(system, messages, effort="low", max_tokens=8000)
                if text and len(text.split()) > 35 and args.model in SYSTEM_NOTE_MODELS:
                    # Too long to read in a Short: one retry, asking for the same point shorter.
                    retry = messages[:-1] + [{"role": "system", "content":
                        f"{note} Your draft was {len(text.split())} words: \"{text}\" "
                        "Say the same point in under 20 words."}]
                    text = brain.ask(system, retry, effort="low", max_tokens=8000) or text
                if not text:
                    print("  (no reply, ending the shift early)")
                    break
                when = dt.datetime.now()

            line = {"who": speaker, "text": text, "time": clock(when), "at": when.isoformat(timespec="seconds")}
            lines.append(line)
            print(f"[{line['time']}] {BOTS[speaker]['name']}: {text}\n")
            discord_post(live_hook, {"username": BOTS[speaker]["discord_name"], "content": f"{tag}{text}"[:1900]})
    except KeyboardInterrupt:
        print("\nShift stopped early. Writing the log from what they said so far...")

    if not lines:
        sys.exit("Nothing was said, so there's no log to write.")

    # ---- scribe: the morning log
    if args.dry_run:
        log = dict(DEMO_LOG)
    else:
        transcript = "\n".join(
            f"[{i}] {BOTS[ln['who']]['name']} ({ln['time']}): {ln['text']}" for i, ln in enumerate(lines))
        raw = brain.ask(SCRIBE_SYSTEM.format(owner=owner),
                        [{"role": "user", "content": f"Topic: {topic}\n\nTranscript:\n{transcript}\n\nWrite the morning log."}],
                        effort="medium", max_tokens=16000, schema=SCRIBE_SCHEMA)
        try:
            log = json.loads(raw or "")
        except json.JSONDecodeError:
            print("  The scribe's log didn't come back cleanly; saving the transcript with a basic log.")
            log = {"title": "Night shift", "hook": "I gave 2 AIs the night shift.", "job_line": "",
                   "summary": "", "rules": [], "open_questions": [], "log_line": lines[-1]["text"][:140],
                   "clip": [], "next_topic": ""}

    clip = sorted({i for i in log.get("clip", []) if isinstance(i, int) and 0 <= i < len(lines)})
    if len(clip) < 4:
        clip = list(range(max(0, len(lines) - 10), len(lines)))

    episode = {
        "show": "NIGHT SHIFT",
        "episode": next_episode_number(),
        "test": bool(args.dry_run),
        "topic": topic,
        "model": "dry-run" if args.dry_run else args.model,
        "started": start.isoformat(timespec="seconds"),
        "ended": dt.datetime.now().isoformat(timespec="seconds"),
        "bots": {k: {"name": v["name"]} for k, v in BOTS.items()},
        "lines": lines,
        **{k: log.get(k, "") for k in ("title", "hook", "job_line", "summary", "log_line", "next_topic")},
        "rules": log.get("rules", []),
        "open_questions": log.get("open_questions", []),
        "clip": clip,
    }
    base = save_episode(episode)

    posted = discord_post(os.environ.get("DISCORD_LOG_WEBHOOK"), log_payload(episode))
    print(f"=== Shift over. Episode {episode['episode']:02d}: {episode['title']}")
    print(f"    Log line: {episode['log_line']}")
    print(f"    Saved: {base.with_suffix('.json').name}  (short.html now plays this one)")
    print(f"    Discord log: {'posted' if posted else 'not posted (no DISCORD_LOG_WEBHOOK set, or it failed)'}")
    if brain:
        print(f"    Usage: {brain.cost()}")
    return episode


# --------------------------------------------------------------------------- main

def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    load_env()

    p = argparse.ArgumentParser(description="Two Claudes work the night shift and log to Discord.")
    p.add_argument("--topic", help="What they work on tonight (default: next line of topics.txt)")
    p.add_argument("--turns", type=int, default=24, help="Messages per shift (default 24)")
    p.add_argument("--pace", type=int, default=0, help="Seconds between messages (600 = one every 10 min)")
    p.add_argument("--model", default=os.environ.get("NIGHT_SHIFT_MODEL", DEFAULT_MODEL),
                   help=f"Claude model (default {DEFAULT_MODEL}; claude-haiku-5-5 is far cheaper)")
    p.add_argument("--owner", default=os.environ.get("OWNER_NAME", "the boss"),
                   help="Who the bots work for (used in their instructions)")
    p.add_argument("--loop", action="store_true", help="Keep running shift after shift")
    p.add_argument("--rest", type=int, default=60, help="Minutes between shifts with --loop")
    p.add_argument("--dry-run", action="store_true", help="Free test with canned lines, no AI calls")
    args = p.parse_args()

    brain = None
    if not args.dry_run:
        brain = Brain(args.model)

    next_topic = None
    while True:
        topic = (args.topic or take_topic(consume=not args.dry_run) or next_topic
                 or (None if args.dry_run else last_next_topic()) or DEFAULT_TOPIC)
        episode = run_shift(args, topic, args.owner, brain)
        if not args.loop or args.dry_run:
            break
        args.topic = None
        next_topic = episode.get("next_topic") or None
        print(f"\nResting {args.rest} min before the next shift. Ctrl+C to stop.")
        try:
            time.sleep(args.rest * 60)
        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
