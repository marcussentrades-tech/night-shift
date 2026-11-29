# Night Shift

Two Claudes work the night shift. A Builder and a Skeptic talk through one topic, one short
message every 10 minutes, with each message posted to Discord as it happens. (The nightly
schedule is off: this is a one-time sample. To run another shift, use **Run workflow** with
`real`, or turn the schedule back on in `.github/workflows/night-shift.yml`.) Around 3 AM a third Claude writes the morning log: the rules they
agreed on, what they still disagree about, and the next topic. The bots run on Claude Haiku:
about 20 cents a month, so a $5 API credit lasts about a year.

- **Topics:** `topics.txt`. Each night takes the top line. Edit it right here on GitHub to
  add or reorder topics. When the list runs out, the bots pick up the last night's
  "next topic".
- **Episodes:** `episodes/`. Each night saves one file; `episodes/latest.json` is always the newest.
- **The Short:** after each shift, GitHub makes a finished vertical Short and publishes it under
  **Releases** as "Bots Episode N", with a `_post.txt` (title, description, pinned comment)
  and a thumbnail:
  - `intro.html`: the 3D cold open. Rain, a push through the Builder's window, he hits Enter,
    the message flies across the street into the Skeptic's phone.
  - `chat.html`: the Skeptic's phone. The night fast-forwards, rewinds, the best back-and-forth
    plays out, then "AGREED" and the end card.
  - `sound.py`: robot voices (Kokoro TTS) and generated sound effects.
  - `short_video.py`: films both pages frame by frame and puts the video and sound together.
- **Remake a video:** Actions tab, **Night Shift**, **Run workflow**, choose `video`.
- **Schedule:** `.github/workflows/night-shift.yml`. To test without waiting for night, open
  the **Actions** tab, choose **Night Shift**, then **Run workflow** (`test` is free and posts
  `[TEST]` messages to Discord).
- If the API credit runs out, Night Shift posts a warning in Discord instead of running.

The API key and Discord links are stored as GitHub secrets, never in these files.
