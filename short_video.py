#!/usr/bin/env python3
"""
SHORT VIDEO - turns a Night Shift episode into a finished, ready-to-upload Short.

Runs on GitHub (Linux) after each shift:
  python short_video.py record [episodes/night-01-....js]
      1. robot voices for the chat lines (sound.py)
      2. films intro.html (the 3D cold open) and chat.html (his phone) frame by frame
      3. builds the soundtrack and puts it all together, writing to out/:
        bots-episode-N.mp4            the Short (vertical 9:16, with sound)
        bots-episode-N_post.txt       title, description and pinned comment
        bots-episode-N_thumbnail.jpg  the opening frame
        info.json, notes.md, preview_sheet.jpg (for the GitHub release and checking)
  python short_video.py announce <release-url>
      Posts "Bots Episode N is ready" with the link to #night-shift-log.
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out"
W, H, FPS = 1080, 1920, 30
PORT = 8765
INTRO_TIMES = {"type0": 0.9, "enter": 3.35, "land": 6.0, "inside_a0": 1.6, "inside_a1": 4.2, "inside_b0": 6.6}


def episode_number(p: pathlib.Path) -> int:
    try:
        return int(p.name.split("-")[1])
    except (IndexError, ValueError):
        return 0


def newest_night_js() -> pathlib.Path:
    files = list((HERE / "episodes").glob("night-*.js"))
    if not files:
        sys.exit("No saved episodes to record yet.")
    return max(files, key=episode_number)


def serve_folder() -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(HERE))
    handler.log_message = lambda *a, **k: None  # keep the GitHub log quiet
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def post_text(ep: dict, n: int) -> str:
    title = (ep.get("title") or "Night Shift").strip()
    suffix = f" | Bots Episode {n} #shorts"
    if len(title) + len(suffix) > 100:  # YouTube's title limit
        title = title[: 99 - len(suffix)].rstrip() + "…"
    rules = "\n".join(f"- {r['rule']}" for r in ep.get("rules", [])[:3] if r.get("rule"))
    parts = [
        "TITLE",
        title + suffix,
        "",
        "DESCRIPTION",
        f"I gave 2 AIs the night shift. {ep.get('job_line') or ''}".strip(),
        "",
        f"Tonight's job: {ep.get('topic', '')}",
        "",
        (ep.get("summary") or "").strip(),
    ]
    if rules:
        parts += ["", "What they logged:", rules]
    if ep.get("next_topic"):
        parts += ["", f"Next shift: {ep['next_topic']}"]
    parts += [
        "",
        "Two Claude AIs (a Builder and a Skeptic), real timestamps, no edits to what they said. "
        "AI conversation, not financial advice. Robot voices: Kokoro TTS.",
        "",
        "#ai #claude #propfirm #trading #daytrading #futures",
        "",
        "PINNED COMMENT",
        "What should they work on next? Top comment picks the next night shift 👇",
        "",
    ]
    return "\n".join(parts)


def film(page, render_js: str, seconds: float, out_mp4: pathlib.Path, label: str) -> None:
    """Render the page at each frame time and pipe the screenshots into ffmpeg."""
    frames = int(round(seconds * FPS))
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-r", str(FPS), str(out_mp4)],
        stdin=subprocess.PIPE)
    start = time.time()
    for i in range(frames):
        page.evaluate(f"""async () => {{ {render_js}({i / FPS:.5f});
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); }}""")
        enc.stdin.write(page.screenshot(type="jpeg", quality=93, clip={"x": 0, "y": 0, "width": W, "height": H}))
        if i % 60 == 0:
            print(f"  {label}: frame {i}/{frames}  ({time.time() - start:.0f}s)", flush=True)
    enc.stdin.close(); enc.wait()
    if enc.returncode:
        sys.exit(f"ffmpeg failed while making {out_mp4.name}")


def record(ep_js: pathlib.Path) -> None:
    from playwright.sync_api import sync_playwright
    import sound

    ep = json.loads(ep_js.with_suffix(".json").read_text(encoding="utf-8-sig"))
    n = int(ep.get("episode") or 1)
    slug = f"{'test' if ep.get('test') else 'bots'}-episode-{n}"
    OUT.mkdir(exist_ok=True)
    final = OUT / f"{slug}.mp4"
    serve_folder()
    rel = ep_js.resolve().relative_to(HERE).as_posix()
    base = f"http://127.0.0.1:{PORT}"

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                          "--ignore-gpu-blocklist", "--hide-scrollbars"])
        ctx = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1)
        page = ctx.new_page()
        page.on("pageerror", lambda e: print(f"  page error: {e}", flush=True))

        # 1. which lines get spoken, then the robot voices (their lengths set the chat's pacing)
        page.goto(f"{base}/chat.html?capture=1&ep={rel}")
        page.wait_for_function("window.chatReady === true", timeout=60_000)
        clash = page.evaluate("CHAT.clash")
        t0 = time.time()
        durations = sound.robot_voices(clash, OUT)
        (OUT / "voice.json").write_text(json.dumps({"durations": durations}), encoding="utf-8")
        print(f"Robot voices: {len(durations)} lines, {sum(durations):.1f}s ({time.time() - t0:.0f}s to make)")

        # 2. the 3D cold open, frame by frame
        page.goto(f"{base}/intro.html?capture=1&ep={rel}")
        page.wait_for_function("window.introReady === true", timeout=120_000)
        intro_sec = page.evaluate("INTRO_DURATION")
        film(page, "renderAt", intro_sec, OUT / "intro.mp4", "cold open")

        # 3. his phone, paced to the voices
        page.goto(f"{base}/chat.html?capture=1&ep={rel}&voice=out/voice.json")
        page.wait_for_function("window.chatReady === true", timeout=60_000)
        chat = page.evaluate("({duration: CHAT.duration, cues: CHAT.cues})")
        film(page, "renderChat", chat["duration"], OUT / "chat.mp4", "phone chat")
        browser.close()

    # 4. the soundtrack, then everything together (loudness set for YouTube)
    voices = [OUT / f"voice_{k}.wav" for k in range(len(durations))]
    sound.build_mix(intro_sec, chat["cues"], chat["duration"], voices, OUT / "mix.wav", INTRO_TIMES)
    ffmpeg("-i", str(OUT / "intro.mp4"), "-i", str(OUT / "chat.mp4"), "-i", str(OUT / "mix.wav"),
           "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v];[2:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]",
           "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p",
           "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(final))
    for f in ["intro.mp4", "chat.mp4", "mix.wav", *[v.name for v in voices]]:
        (OUT / f).unlink(missing_ok=True)

    seconds = intro_sec + chat["duration"]
    ffmpeg("-ss", "0.2", "-i", str(final), "-frames:v", "1", "-q:v", "2", str(OUT / f"{slug}_thumbnail.jpg"))
    ffmpeg("-i", str(final), "-vf", f"fps={12 / seconds:.4f},scale=216:384,tile=6x2", "-frames:v", "1",
           str(OUT / "preview_sheet.jpg"))  # 12 frames spread over the whole Short, for checking
    (OUT / f"{slug}_post.txt").write_text(post_text(ep, n), encoding="utf-8")

    title = (ep.get("title") or "Night Shift").strip()
    (OUT / "info.json").write_text(json.dumps({"episode": n, "title": title, "slug": slug}), encoding="utf-8")
    (OUT / "notes.md").write_text(
        f"**{ep.get('log_line', '')}**\n\n{ep.get('summary', '')}\n\n"
        f"Topic: {ep.get('topic', '')}\n\nRecorded from `{ep_js.name}`.\n", encoding="utf-8")
    mb = final.stat().st_size / 1_000_000
    print(f"Saved {final.name}: {seconds:.1f}s, {mb:.1f} MB, plus post text and thumbnail")


def announce(url: str) -> None:
    hook = os.environ.get("DISCORD_LOG_WEBHOOK")
    info = json.loads((OUT / "info.json").read_text(encoding="utf-8"))
    if not hook:
        print("No DISCORD_LOG_WEBHOOK set; skipping the Discord post.")
        return
    content = (f"🎬 **Bots Episode {info['episode']} is ready:** {info['title']}\n{url}\n"
               "It lands in your Finished Shorts folder the next time your PC is on.")
    req = urllib.request.Request(hook, data=json.dumps({"username": "Night Shift", "content": content}).encode(),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "User-Agent": "NightShiftBot/1.0"})
    with urllib.request.urlopen(req, timeout=15):
        print("Posted to #night-shift-log")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "record":
        record(pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else newest_night_js())
    elif cmd == "announce" and len(sys.argv) > 2:
        announce(sys.argv[2])
    else:
        sys.exit(__doc__)
