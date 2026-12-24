# Daysheet

A site that shows each day's important tech and world news: one front page, and a page for each story.

## Every day

    ./daily.sh

This collects the last 24 hours of news with [Horizon](https://github.com/Thysrael/Horizon),
has an AI pick up to 10 stories and write a page for each, checks their facts, finds and saves photos,
and rebuilds the site. The whole run takes about 15 minutes.
It needs [uv](https://docs.astral.sh/uv/), Python 3.10+ and [Claude Code](https://code.claude.com/docs).

The AI work uses the Claude plan you are signed in to in Claude Code, so there is no API key.
It counts toward your plan's usage limits. If a run says "Not logged in", run `claude`, then `/login`.
`run_horizon.py` makes this connection; Horizon's own code is not changed.

## Publishing an edition

    ./publish.sh

This uploads the new edition (`news/` and `site/`) to the `main` branch. Changes to the scripts are not included.
GitHub Pages then puts `site/` online in a minute or two (`.github/workflows/publish.yml`).
If editions are also made on another computer, run `git pull` before `./daily.sh`.

## Story pages

The front page is only a brief: a headline, a summary of about 40 words and a link. Everything else is on the
story's own page, about 500-600 words long.

For each story, `write_pages.py` lets Claude search the web several times and then write "What happened",
"Key facts", "Why it matters", "Background", "What comes next" and "Still unclear". The last two are left out
when there is nothing to say. When reports don't support the full length, the page is shorter.

The text is in our own words, with every report listed at the bottom. Copying full articles from other
outlets needs their permission. The script refuses an answer with a number or quote that is not in the
search results, or with 12 words in a row copied from them, and asks once more. If that fails too, the story
gets no page of its own, and the front page links to the original reports instead.

To write the newest brief's pages again (this replaces the text, so run the fact-check after it):

    uv run --python 3.12 --directory horizon python ../write_pages.py
    uv run --python 3.12 --directory horizon python ../check_facts.py
    python3 build.py

To correct a text, edit the day's file in `news/summaries/` and run `python3 build.py`.

Story pages stay in `site/stories/<date>/`, so old links keep working. They use that day's photos.

## Fact-check

For each story, `check_facts.py` lets Claude search the web for denials, corrections and conflicting reports.
It changes only the sentences that a reliable report shows to be wrong, out of date or one-sided, and adds
that report to the story's sources. When reports disagree, the page gives both sides. It reads search
results, not full articles, and takes about two minutes.

`news/checks/<date>.json` lists what was checked and every change: old text, new text, reason and source.
Read it after each run. The check finds many mistakes but not all, and two runs can find different ones.

A story that could not be checked is still published, and its page says so. To check the newest brief again:

    uv run --python 3.12 --directory horizon python ../check_facts.py
    python3 build.py

## Photos

`pictures.py` looks for a free-to-use photo of the person, place or thing in each story on
[Wikimedia Commons](https://commons.wikimedia.org). A story without a fitting photo stays text only.
The credit and licence under each photo are required, so keep them.
Requests to Wikimedia carry the site's public address, because it limits scripts that don't say who they are.
If the site moves, change `USER_AGENT` in `build.py`.

`save_photos.py` keeps a copy of each photo in `site/photos/<date>/`, so publish that folder with the
rest of `site/`. If a photo can't be saved, the page links to it on Wikimedia instead. A day's photos
take a few MB. If you delete an older day's photos, delete that day's folder in `site/stories/` too.

To remove a photo, delete its entry in that day's file in `news/pictures/` and run `python3 build.py`.
To change one, edit its entry, then run `python3 save_photos.py` and `python3 build.py`.

## Good to know

Horizon dates each briefing in UTC, so in China run it after 8:00 in the morning.

Some VPN and proxy apps give every website a private address. Horizon then refuses to open full articles
("resolves to a non-public address") and works from the short texts in the news feeds and from web searches.

## What to change where

| To change | Edit |
| --- | --- |
| News sources, number of stories, AI model | `news/config.json` |
| What counts as important | `news/profiles/world-news/`, `news/profiles/tech-news/` |
| What a story page contains, and how it is written | `WRITE` in `write_pages.py` |
| Length of the front-page summary | `SUMMARY_WORDS` in `briefing.py`, and the "40 words" in `WRITE` and `CHECK` |
| What the fact-check looks for | `CHECK` in `check_facts.py` |
| Front page text and layout | `template.html`, `site/styles.css` |
| Story page layout | `template-story.html`, `site/styles.css` |
| Sign-up form address | `data-endpoint` in `template.html` |

After editing a template, run `python3 build.py`. Don't edit `site/index.html` or `site/stories/`: they are rebuilt.

`enrichment_concurrency` in `news/config.json` is how many stories are written at once. Always start Horizon
through `run_horizon.py`, which makes web searches take turns. Two at once can freeze Horizon.
