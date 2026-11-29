# Night Shift

Two Claudes work the night shift. Every night around 11 PM Chicago time, a Builder and a
Skeptic talk through one topic, one message every 10 minutes, with each message posted to
Discord as it happens. Around 3 AM a third Claude writes the morning log: the rules they
agreed on, what they still disagree about, and the next topic.

- **Topics:** `topics.txt`. Each night takes the top line. Edit it right here on GitHub to
  add or reorder topics. When the list runs out, the bots pick up the last night's
  "next topic".
- **Episodes:** `episodes/`. Each night saves one file; `episodes/latest.json` is always the newest.
- **The Short:** after each shift, GitHub films `short.html` playing that night's best clip and
  publishes it under **Releases** as "Bots Episode N": the video (vertical 9:16, silent), a
  `_post.txt` with title, description and pinned comment, and a thumbnail. `short_video.py`
  does the filming. You can also open `short.html` in Edge to play the newest episode yourself.
- **Remake a video:** Actions tab, **Night Shift**, **Run workflow**, choose `video`.
- **Schedule:** `.github/workflows/night-shift.yml`. To test without waiting for night, open
  the **Actions** tab, choose **Night Shift**, then **Run workflow** (`test` is free and posts
  `[TEST]` messages to Discord).

The API key and Discord links are stored as GitHub secrets, never in these files.
