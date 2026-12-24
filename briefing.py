"""Shared by write_pages.py and check_facts.py: read and change a day's briefing.

Both let Claude search the web about one story, check its answer against the search
results, and put the new text into the day's file in news/summaries/.
"""

import asyncio
import html
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from build import ROOT, Story, newest_briefing, parse, web_url
from run_horizon import ClaudePlanClient
from src.ai.summarizer import _escape_markdown, _safe_url
from src.ai.utils import parse_json_response

AT_ONCE = 5
SUMMARY_WORDS = 40
COPIED_WORDS = 12
REQUIRED = ("Headline", "Summary")

REPAIR = """

# Your searches are finished

You cannot search again. These were your results:

{results}

# Your answer had a problem

{answer}

Problem: {problem}

Return the complete corrected JSON object and nothing else."""


def sections_of(story: Story) -> dict[str, str]:
    """The story's text by section name, as readers see it."""
    blocks = {label: "\n\n".join(paragraphs) for label, paragraphs in story.blocks}
    return {"Headline": story.title, "Summary": "\n\n".join(story.paragraphs), **blocks}


def addresses(results: list[str]) -> dict[str, str]:
    """Every web address in the search results, with its title."""
    found = {}
    for result in results:
        start = result.find("Links: [")
        if start < 0:
            continue
        try:
            links, _ = json.JSONDecoder().raw_decode(result, start + len("Links: "))
        except ValueError:
            continue
        for link in links:
            if isinstance(link, dict) and web_url(str(link.get("url"))):
                title = " ".join(str(link.get("title") or "").split())  # a line break would split the entry
                found.setdefault(link["url"], title or link["url"])
    return found


def flat(text: str) -> str:
    """Text without the differences in case, quotes, commas and spaces that don't matter."""
    text = re.sub(r'https?://[^\s"]+', " ", text.lower())
    return " ".join(re.sub(r"[\u2018\u2019']", "'", text).replace(",", "").split())


def invented(new: str, known: str) -> list[str]:
    """Numbers and quoted phrases that appear in neither the story nor the search results."""
    numbers = set(re.findall(r"\d+(?:\.\d+)?", known))
    quotes = re.findall(r'["\u201c]([^"\u201c\u201d]+)["\u201d]', new)
    return [q for q in quotes if flat(q).strip(" .") not in known] + [
        n for n in re.findall(r"\d+(?:\.\d+)?", flat(new)) if n not in numbers
    ]


def copied(new: str, results: str) -> list[str]:
    """Long word-for-word runs taken from the search results: our text must be our own."""
    words, seen = flat(new).split(), f" {results} "
    runs = (" ".join(words[i : i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1))
    return [run for run in runs if f" {run} " in seen]


@dataclass
class Evidence:
    """What Claude found for one story."""

    sources: dict[str, str]  # address and title of every search result
    results: str  # the text of the results
    question: str  # the story as Claude got it

    def check(self, new: str) -> None:
        if extra := invented(new, f"{self.question} {self.results}"):
            raise ValueError(f"not in the story or the search results: {', '.join(extra)}")
        if runs := copied(new, self.results):
            raise ValueError(f"copied word for word, so say it in your own words: {runs[0]!r}")


def tidy(text: str) -> str:
    """Drop lines without words and Horizon's source-line dot, which would confuse build.py."""
    text = re.sub(r"[^\S\n]+", " ", text.replace("\u00b7", "-"))
    return "\n\n".join(line.strip() for line in text.split("\n") if re.search(r"\w", line))


def check_summary(text: str) -> None:
    if (count := len(text.split())) > SUMMARY_WORDS + 5:
        raise ValueError(
            f"the Summary has {count} words, but the front page has room for {SUMMARY_WORDS}. Move details to What happened"
        )


async def research(client: ClaudePlanClient, system: str, question: str, read: Callable, title: str):
    """Let Claude search and answer. If `read` finds a problem, ask once more without searching."""
    answer, results = await client.search_and_complete(system, question)
    evidence = Evidence(addresses(results), flat(" ".join(results)), flat(question))
    if not evidence.sources:
        raise RuntimeError("the web search gave no results")
    try:
        return read(parse_json_response(answer), evidence)
    except ValueError as problem:
        print(f"  asked again  {title}  ({str(problem)[:160]})", flush=True)
        repair = REPAIR.format(results="\n\n".join(results), answer=answer, problem=problem)
        return read(parse_json_response(await client.complete(system, question + repair)), evidence)


def rewrite(part: str, sections: dict[str, str], sources: dict[str, str], keep: bool = True) -> str:
    """Write a story back in Horizon's format with its new text. `keep` keeps the sources it had."""
    anchor, heading, *lines = part.split("\n")
    tail = next(i for i, line in enumerate(lines) if line.startswith("**Tags**") or line == "---")
    first = next(i for i, line in enumerate(lines) if line.startswith(("**\u300c", "<details>")) or i == tail)
    byline = [line for line in lines[:first] if " \u00b7 " in line][-1:]
    references = [line for line in lines[:tail] if line.startswith("<li>")] if keep else []
    listed = {html.unescape(url).split("?")[0] for url in re.findall(r'href="([^"]+)"', "\n".join(references))}
    for url, title in sources.items():
        if (safe := _safe_url(url)) and url.split("?")[0] not in listed:
            references.append(f'<li><a href="{safe}">{html.escape(title, quote=True)}</a></li>')

    title = heading.split(" ", 1)[1].rsplit(" \u2b50", 1)
    link = re.search(r"\]\([^)\s]+\)$", title[0])
    title[0] = f"[{_escape_markdown(sections['Headline'])}{link[0]}" if link else _escape_markdown(sections["Headline"])
    heading = heading.split(" ", 1)[0] + " " + " \u2b50".join(title)

    blocks = [f"**\u300c{_escape_markdown(name)}\u300d** {_escape_markdown(text)}"
              for name, text in sections.items() if name not in REQUIRED and text]
    if references:
        blocks.append("<details><summary>References</summary>\n<ul>\n" + "\n".join(references) + "\n\n</ul>\n</details>")
    body = "\n\n".join([_escape_markdown(sections["Summary"]), *byline, *blocks])
    return f"{anchor}\n{heading}\n\n{body}\n\n" + "\n".join(lines[tail:])


class Briefing:
    """One day's file. Each change is saved at once, so a run that stops loses nothing."""

    def __init__(self) -> None:
        source = Path(sys.argv[1]) if len(sys.argv) > 1 else newest_briefing()
        if source is None:
            raise SystemExit("No briefing yet")
        text = source.read_text(encoding="utf-8")
        edition = parse(text, source.name)
        self.source, self.day = source, edition.day
        self.stories = [story for group in edition.groups for story in group.stories]
        self.contents, *self.parts = re.split(r'(?m)^(?=<a id="item-)', text)
        if len(self.parts) != len(self.stories):
            raise SystemExit(f"{source.name} is not in Horizon's format, so it was left as it is")
        config = json.loads((ROOT / "news" / "config.json").read_text(encoding="utf-8"))
        self.client = ClaudePlanClient(SimpleNamespace(model=config["ai"]["model"]))

    def question(self, story: Story) -> str:
        reports = [story.url, *(f"{url} ({title})" for url, title in story.references)]
        return (
            f"Day of the brief: {self.day.day} {self.day:%B %Y}\n\n# The story\n\n"
            + "\n\n".join(f"## {name}\n\n{text}" for name, text in sections_of(story).items())
            + "\n\n# Reports used so far\n\n" + "\n".join(f"- {report}" for report in filter(None, reports))
        )

    def change(self, index: int, sections: dict[str, str], sources: dict[str, str], keep: bool = True) -> None:
        self.parts[index] = rewrite(self.parts[index], sections, sources, keep)
        item = re.search(r'id="([^"]+)"', self.parts[index])[1]
        old, new = (f"[{_escape_markdown(t)}](#{item})" for t in (self.stories[index].title, sections["Headline"]))
        self.contents = self.contents.replace(old, new)
        self.source.write_text(self.contents + "".join(self.parts), encoding="utf-8")

    async def each(self, work: Callable) -> None:
        """Run `work(index, story)` for every story, a few at a time."""
        turn = asyncio.Semaphore(AT_ONCE)

        async def one(index: int, story: Story) -> None:
            async with turn:
                await work(index, story)

        await asyncio.gather(*(one(index, story) for index, story in enumerate(self.stories)))
