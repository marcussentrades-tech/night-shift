#!/usr/bin/env python3
"""
SHORT VIDEO - turns a Night Shift episode into a finished, ready-to-upload Short.

Runs on GitHub (Linux) after each shift:
  xvfb-run -a -s "-screen 0 1080x1920x24" python short_video.py record [episodes/night-01-....js]
      Plays short.html in a real Chromium window on a virtual 1080x1920 screen, films it
      with ffmpeg, and writes to out/:
        bots-episode-N.mp4            the Short (vertical 9:16, silent: add a sound in YouTube)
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
    rules ="\n".join(f"- {r['rule']}" for r in ep.get("rules", [])[:3] if r.get("rule"))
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
        "AI conversation, not financial advice.",
        "",
        "#ai #claude #propfirm #trading #daytrading #futures",
        "",
        "PINNED COMMENT",
        "What should they work on next? Top comment picks the next night shift 👇",
        "",
    ]
    return "\n".join(parts)


def record(ep_js: pathlib.Path) -> None:
    from playwright.sync_api import sync_playwright

    ep = json.loads(ep_js.with_suffix(".json").read_text(encoding="utf-8-sig"))
    n = int(ep.get("episode") or 1)
    slug = f"{'test' if ep.get('test') else 'bots'}-episode-{n}"
    OUT.mkdir(exist_ok=True)
    raw, final = OUT / "raw.mp4", OUT / f"{slug}.mp4"

    serve_folder()
    rel = ep_js.resolve().relative_to(HERE).as_posix()
    url = f"http://127.0.0.1:{PORT}/short.html?ep={rel}&record=1"
    display = os.environ["DISPLAY"]

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            ignore_default_args=["--enable-automation"],
            args=[f"--window-size={W},{H + 100}", "--window-position=0,0", "--hide-scrollbars",
                  "--no-first-run", "--noerrdialogs", "--disable-infobars", "--force-device-scale-factor=1"],
        )
        context = browser.new_context(no_viewport=True)
        page = context.new_page()
        page.goto(url)
        page.wait_for_function("document.body.dataset.ready", timeout=30_000)
        if page.evaluate("document.body.dataset.ready") != "1":
            sys.exit(f"short.html couldn't load {rel}; not recording the demo instead.")

        # The virtual screen is bigger than the page: size the window so the page itself is
        # exactly 1080x1920, then film only the page (the tab and address bars sit above it).
        cdp = context.new_cdp_session(page)
        win = cdp.send("Browser.getWindowForTarget")["windowId"]
        js = "({iw: innerWidth, ih: innerHeight, ow: outerWidth, oh: outerHeight, sx: screenX, sy: screenY})"
        m = page.evaluate(js)
        cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {
            "left": 0, "top": 0, "width": W + m["ow"] - m["iw"], "height": H + m["oh"] - m["ih"]}})
        time.sleep(1.5)
        m = page.evaluate(js)
        side = (m["ow"] - m["iw"]) // 2
        left, top = m["sx"] + side, m["sy"] + (m["oh"] - m["ih"]) - side
        print(f"Page size {m['iw']}x{m['ih']} at {left},{top} on screen (want {W}x{H})")
        if (m["iw"], m["ih"]) != (W, H):
            sys.exit("The page isn't the right size, so the video would be cropped; stopping.")
        page.evaluate("reset()")  # lay the hook out again at the final size
        time.sleep(2)  # fonts and first frame settle

        grab = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "x11grab", "-video_size", f"{W}x{H}",
             "-framerate", str(FPS), "-draw_mouse", "0", "-i", f"{display}+{left},{top}",
             "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", str(raw)],
            stdin=subprocess.PIPE,
        )
        time.sleep(1.0)  # one second on the hook before the chat starts
        f0, t0 = page.evaluate("window.__frames || 0"), time.time()
        page.keyboard.press("Space")
        page.wait_for_function("document.body.dataset.done === '1'", timeout=600_000, polling=250)
        f1, t1 = page.evaluate("window.__frames || 0"), time.time()
        time.sleep(0.5)
        grab.communicate(b"q", timeout=120)
        browser.close()
    print(f"Played in {t1 - t0:.1f}s at about {(f1 - f0) / max(t1 - t0, 0.1):.0f} frames per second")

    ffmpeg("-i", str(raw), "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p",
           "-r", str(FPS), "-movflags", "+faststart", str(final))
    raw.unlink()
    ffmpeg("-ss", "0.5", "-i", str(final), "-frames:v", "1", "-q:v", "2", str(OUT / f"{slug}_thumbnail.jpg"))
    seconds = (t1 - t0) + 1.5  # the lead-in second plus the half second after the end card
    ffmpeg("-i", str(final), "-vf", f"fps={12 / seconds:.4f},scale=216:384,tile=6x2", "-frames:v", "1",
           str(OUT / "preview_sheet.jpg"))  # 12 frames spread over the whole Short, for checking
    (OUT / f"{slug}_post.txt").write_text(post_text(ep, n), encoding="utf-8")

    title = (ep.get("title") or "Night Shift").strip()
    (OUT / "info.json").write_text(json.dumps({"episode": n, "title": title, "slug": slug}), encoding="utf-8")
    (OUT / "notes.md").write_text(
        f"**{ep.get('log_line', '')}**\n\n{ep.get('summary', '')}\n\n"
        f"Topic: {ep.get('topic', '')}\n\nRecorded from `{ep_js.name}`.\n", encoding="utf-8")
    mb = final.stat().st_size / 1_000_000
    print(f"Saved {final.name} ({mb:.1f} MB) plus post text and thumbnail")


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
