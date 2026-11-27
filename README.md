# Night Shift

Two Claudes work the night shift. Every night around 11 PM Chicago time, a Builder and a
Skeptic talk through one topic, one message every 10 minutes, with each message posted to
Discord as it happens. Around 3 AM a third Claude writes the morning log: the rules they
agreed on, what they still disagree about, and the next topic.

- **Topics:** `topics.txt`. Each night takes the top line. Edit it right here on GitHub to
  add or reorder topics. When the list runs out, the bots pick up the last night's
  "next topic".
- **Episodes:** `episodes/`. Each night saves one file; `episodes/latest.json` is always the newest.
- **The Short:** `short.html`. Download it and open it in Edge: it loads last night's episode
  from this project and plays it as a vertical 9:16 chat. Press F11, start recording, then Space.
- **Schedule:** `.github/workflows/night-shift.yml`. To test without waiting for night, open
  the **Actions** tab, choose **Night Shift**, then **Run workflow** (`test` is free and posts
  `[TEST]` messages to Discord).

The API key and Discord links are stored as GitHub secrets, never in these files.
