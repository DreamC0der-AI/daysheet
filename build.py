#!/usr/bin/env python3
"""Build the Daysheet site from the saved briefings.

    python3 build.py

Each briefing is the Markdown that Horizon (github.com/Thysrael/Horizon) writes to
its summaries folder (news/summaries/ here, see daily.sh). editions/ holds
briefings written by hand. Photos come from news/pictures/<date>.json, which
pictures.py makes, and site/photos/, where save_photos.py keeps copies of them.
news/checks/<date>.json says which stories check_facts.py has checked.
Only the standard library is needed.

The newest edition is the front page, site/index.html. Older ones are in
site/editions/, with a list of all of them. Stories with more to tell also get
their own page in site/stories/<date>/. Every run builds all of these again.
"""

import hashlib
import html
import itertools
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
# Tells Wikimedia who is asking, which it wants from scripts. Change the address if the site moves.
USER_AGENT = "DaysheetBot/1.0 (https://dreamc0der-ai.github.io/daysheet/)"
DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# The list of editions shows all headlines of this many days, and only the top ones of older days.
FULL_DAYS = 31

# The sections of a story's own page. write_pages.py writes them.
PAGE_SECTIONS = ("What happened", "Key facts", "Why it matters", "Background", "What comes next", "Still unclear")

ANCHOR = re.compile(r'^<a id="item-[^"]*"></a>$')
HEADING = re.compile(r"^#{2,3} (?P<text>.+)$")
LINKED_TITLE = re.compile(r"^\[(?P<title>(?:\\.|[^\]\\])+)\]\((?P<url>[^)\s]+)\)")
SCORE = re.compile(r"\s*\u2b50\ufe0f?\s*[\d.?]+/10\s*$")
# Horizon writes **「Background」** text; older versions wrote **Background**: text
BLOCK = re.compile(r"^\*\*(?:「(?P<new>[^」]+)」\*\*|(?P<old>[^*]+)\*\*:)\s*(?P<text>.+)$")
REFERENCE = re.compile(r'<li><a href="([^"]+)">(.*?)</a>')
COUNTS = re.compile(r"From (\d+) items, (\d+)")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass
class Story:
    title: str
    url: str | None
    paragraphs: list[str] = field(default_factory=list)
    blocks: list[tuple[str, list[str]]] = field(default_factory=list)  # title, paragraphs
    references: list[tuple[str, str]] = field(default_factory=list)  # address, title
    picture: dict | None = None
    page: str | None = None  # address of the story's own page, seen from the front page
    check: str = ""  # what readers are told about the fact-check


@dataclass
class Group:
    name: str
    stories: list[Story] = field(default_factory=list)


@dataclass
class Edition:
    day: date
    note: str
    groups: list[Group]

    @property
    def count(self) -> int:
        return sum(len(group.stories) for group in self.groups)

    @property
    def lead(self) -> Story:
        return self.groups[0].stories[0]


def plain(text: str) -> str:
    """Undo Horizon's Markdown and HTML escaping, leaving plain text."""
    text = re.sub(r"\\([\\`*_{}\[\]()<>#!|.+-])", r"\1", text)
    return html.unescape(text).strip()


def web_url(raw: str) -> str | None:
    """Return the address only if it is a normal web link."""
    url = html.unescape(raw)
    parts = urlsplit(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def parse(text: str, filename: str) -> Edition:
    # The date is in the front matter or the title; fall back to the file name.
    found = ISO_DATE.search(text[:400]) or ISO_DATE.search(filename)
    if not found:
        raise SystemExit(f"No date (YYYY-MM-DD) found in {filename}")

    note = ""
    groups: list[Group] = []
    story: Story | None = None
    after_anchor = False

    for line in (raw.strip() for raw in text.splitlines()):
        if not line:
            continue
        if ANCHOR.match(line):
            after_anchor = True
            continue

        heading = HEADING.match(line)
        if heading and after_anchor:
            after_anchor = False
            body = heading["text"]
            link = LINKED_TITLE.match(body)
            title = link["title"] if link else SCORE.sub("", body)
            story = Story(plain(title), web_url(link["url"]) if link else None)
            if not groups:
                groups.append(Group("Stories"))
            groups[-1].stories.append(story)
        elif heading:
            groups.append(Group(plain(heading["text"])))
            story = None
        elif line == "---":
            story = None
        elif line.startswith("> ") and story is None:
            note = note or plain(line[2:])
        elif story is None:
            continue
        elif reference := REFERENCE.search(line):
            story.references.append((reference[1], plain(reference[2])))
        elif line.startswith("<"):
            continue
        elif block := BLOCK.match(line):
            label = block["new"] or block["old"]
            if label != "Tags":
                story.blocks.append((plain(label), [plain(block["text"])]))
        elif story.blocks:
            story.blocks[-1][1].append(plain(line))
        else:
            story.paragraphs.append(line)

    for group in groups:
        for item in group.stories:
            # Horizon ends the summary with "source · author · time".
            if len(item.paragraphs) > 1 and " \u00b7 " in item.paragraphs[-1]:
                item.paragraphs.pop()
            item.paragraphs = [plain(p) for p in item.paragraphs]

    groups = [group for group in groups if group.stories]
    if not groups:
        raise SystemExit(f"No stories found in {filename}")
    return Edition(date.fromisoformat(found[0]), note, groups)


def esc(text: str) -> str:
    """Escape for HTML, with a proper apostrophe inside and after words."""
    return html.escape(re.sub(r"(?<=\w)'", "\u2019", text), quote=True)


def attr(url: str) -> str:
    return html.escape(url, quote=True)


def plural(count: int) -> str:
    return f"{count} {'story' if count == 1 else 'stories'}"


def site_name(url: str) -> str:
    return urlsplit(url).netloc.removeprefix("www.")


def render_sources(story: Story) -> str:
    """One link per outlet, for a story that has no page of its own."""
    links: dict[str, str] = {}
    for raw in filter(None, [story.url, *(url for url, _ in story.references)]):
        if url := web_url(raw):
            links.setdefault(site_name(url), url)
    if not links:
        return ""
    items = "".join(f'<li><a href="{attr(url)}">{esc(site)}</a></li>' for site, url in links.items())
    return f'<ul class="sources" aria-label="Sources">{items}</ul>'


def reports_of(story: Story) -> dict[str, str]:
    """Address and title of every report behind a story."""
    reports = {story.url: "The report this story started from"} if story.url else {}
    for raw, title in story.references:
        # Search results put spaces before punctuation and cut long titles with "...".
        title = re.sub(r"\s+(?=['\u2019]s\b|[:;,.!?]|-\w)", "", title.split(" | ")[0])
        url = web_url(raw)
        # The first report often comes back in the search, with other tracking codes.
        if url and url.split("?")[0] != (story.url or "").split("?")[0]:
            reports.setdefault(url, re.sub(r"\.\.\.$", "\u2026", title))
    return reports


def render_reports(story: Story) -> str:
    return "\n".join(
        f'<li><a href="{attr(url)}">{esc(site_name(url))}</a><span>{esc(title)}</span></li>'
        for url, title in reports_of(story).items()
    )


def add_pictures(edition: Edition) -> None:
    """Attach the day's photos, if there are any, by story address."""
    file = ROOT / "news" / "pictures" / f"{edition.day}.json"
    if not file.exists():
        return
    pictures = json.loads(file.read_text(encoding="utf-8"))
    for group in edition.groups:
        for story in group.stories:
            picture = pictures.get(story.url)
            if picture and web_url(picture["src"]) and web_url(picture["page"]):
                story.picture = picture


def add_checks(edition: Edition) -> None:
    """Say under each story whether the automatic fact-check covered it."""
    file = ROOT / "news" / "checks" / f"{edition.day}.json"
    if not file.exists():
        return
    checks = json.loads(file.read_text(encoding="utf-8"))
    for group in edition.groups:
        for story in group.stories:
            if checked := checks.get(story.url or story.title, {}).get("checked"):
                day = datetime.fromisoformat(checked)
                story.check = f"An automatic fact-check looked for denials and conflicting reports on {day.day} {day:%B}."
            else:
                story.check = "The automatic fact-check did not cover this story."


def photo_files(day: date, picture: dict, lead: bool) -> list[tuple[str, Path]]:
    """List the versions worth saving, best first: web address and place in the site."""
    larger = web_url(picture.get("src2x") or "") if lead else None
    files = []
    for url in filter(None, [larger, picture["src"]]):
        name = re.sub(r"[^a-z0-9]+", "-", Path(picture.get("file") or "").stem.lower()).strip("-")[:40] or "photo"
        ending = ".png" if url.lower().endswith(".png") else ".jpg"
        # The code changes with the address, so a replaced photo is never mixed up with the old one.
        code = hashlib.sha256(url.encode()).hexdigest()[:8]
        files.append((url, ROOT / "site" / "photos" / day.isoformat() / f"{name}-{code}{ending}"))
    return files


def photo_source(day: date, picture: dict, lead: bool, base: str) -> str:
    """Point to the saved copy, or to Wikimedia if there is none."""
    for _, path in photo_files(day, picture, lead):
        if path.exists():
            return f'src="{base}{path.relative_to(ROOT / "site").as_posix()}"'
    source = f'src="{attr(picture["src"])}"'
    if larger := web_url(picture.get("src2x") or ""):
        width = int(picture["width"])
        sizes = "(min-width: 56rem) 40rem, 100vw" if lead else "(min-width: 40rem) 29rem, 100vw"
        source += f' srcset="{attr(picture["src"])} {width}w, {attr(larger)} {width * 2}w" sizes="{sizes}"'
    return source


def render_picture(day: date, picture: dict, lead: bool, base: str = "", link: str | None = None) -> str:
    """`base` is the way from the page back to the site folder."""
    terms = esc(picture["license"])
    if terms_url := web_url(picture.get("license_url") or ""):
        terms = f'<a href="{attr(terms_url)}">{terms}</a>'
    tall = " tall" if picture["height"] > picture["width"] else ""
    image = (
        f'<img {photo_source(day, picture, lead, base)} '
        f'width="{int(picture["width"])}" height="{int(picture["height"])}" '
        f'alt="{esc(picture["alt"])}" loading="lazy" decoding="async">'
    )
    if link:
        # The headline is the same link, so the keyboard skips this one.
        image = f'<a href="{attr(link)}" tabindex="-1">{image}</a>'
    return (
        f'<figure class="photo{tall}">{image}'
        f'<figcaption>{esc(picture["caption"])} <span>Photo: '
        f'<a href="{attr(picture["page"])}">{esc(picture["credit"])}</a>, {terms}, cropped</span>'
        f"</figcaption></figure>"
    )


def render_story(day: date, story: Story, lead: bool, base: str) -> str:
    title = esc(story.title)
    page = base + story.page if story.page else None
    if link := page or story.url:
        title = f'<a href="{attr(link)}">{title}</a>'
    body = "".join(f"<p>{esc(p)}</p>" for p in story.paragraphs)
    if story.page:
        # The front page stays brief: everything else is on the story's own page.
        blocks, count = "", len(reports_of(story))
        more = (
            f'<p class="more"><a class="text-link" href="{attr(page)}" '
            f'aria-label="Read the full story: {esc(story.title)}">Read the full story</a> '
            f'<span>{count} source{"" if count == 1 else "s"}</span></p>'
        )
    else:
        more = render_sources(story)
        blocks = "".join(
            f'<p class="aside"><strong>{esc(label)}</strong> {esc(" ".join(paragraphs))}</p>'
            for label, paragraphs in story.blocks
        )
    return (
        f'<li><article class="story{" lead" if lead else ""}">'
        f'{render_picture(day, story.picture, lead, base, link=page) if story.picture else ""}'
        f'<div class="story-text"><h4>{title}</h4>'
        f"{body}{blocks}{more}</div></article></li>"
    )


def render_section(label: str, paragraphs: list[str]) -> str:
    if label == "Key facts":
        text = '<ul class="facts">' + "".join(f"<li>{esc(p)}</li>" for p in paragraphs) + "</ul>"
    else:
        text = "".join(f"<p>{esc(p)}</p>" for p in paragraphs)
    return f"<section><h2>{esc(label)}</h2>{text}</section>"


def lines_needed(paragraphs: list[str], width: int) -> float:
    """Height of a section in lines, with its heading and gaps, if `width` letters fit on a line.
    The numbers were measured on the finished pages, 1280 px wide."""
    return 2.7 + sum(-(-len(p) // width) + 0.6 for p in paragraphs)


def render_sections(story: Story) -> str:
    """The account on the left and a card on the right. The other sections go where they
    leave the two sides most equal in height, so there is no large blank area."""
    texts = dict(story.blocks)
    labels = [label for label in PAGE_SECTIONS if label in texts]
    labels += [label for label in texts if label not in PAGE_SECTIONS]
    fixed = {"What happened": "told", "Key facts": "card", "Why it matters": "card"}
    free = [label for label in labels if label not in fixed]

    def unevenness(sides: tuple[str, ...]) -> float:
        side_of = {**fixed, **dict(zip(free, sides))}
        card = sum(lines_needed(texts[label], 47) for label in labels if side_of[label] == "card")
        left = sum(lines_needed(texts[label], 82) for label in labels if side_of[label] != "card")
        return abs(left - card)

    best = min(itertools.product(("after", "card"), repeat=len(free)), key=unevenness)
    side_of = {**fixed, **dict(zip(free, best))}
    parts = {
        side: "".join(render_section(label, texts[label]) for label in labels if side_of[label] == side)
        for side in ("told", "card", "after")
    }
    return "\n".join(f'<div class="{side}">{text}</div>' for side, text in parts.items() if text)


def render_turn(stories: list[Story], index: int) -> str:
    """Links to the stories before and after this one, like turning a page."""
    links = []
    for label, near in (("Previous story", index - 1), ("Next story", index + 1)):
        if 0 <= near < len(stories):
            address = stories[near].page.rsplit("/", 1)[1]
            links.append(f'<a href="{attr(address)}"><span>{label}</span> <b>{esc(stories[near].title)}</b></a>')
    return "\n".join(links)


def add_pages(edition: Edition) -> None:
    """Give an address to every story that has more to tell than the front page shows."""
    used = set()
    for group in edition.groups:
        for story in group.stories:
            if "What happened" not in dict(story.blocks):
                continue
            ascii_title = unicodedata.normalize("NFKD", story.title).encode("ascii", "ignore").decode()
            words = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower().replace("'", "")).strip("-") or "story"
            name = base = words if len(words) <= 70 else words[:70].rsplit("-", 1)[0]
            number = 2
            while name in used:
                name, number = f"{base}-{number}", number + 1
            used.add(name)
            story.page = f"stories/{edition.day}/{name}.html"


def render_story_page(edition: Edition, stories: list[Story], index: int, group: str, lead: bool, template: str) -> str:
    story, day = stories[index], edition.day
    summary = " ".join(story.paragraphs)
    picture = render_picture(day, story.picture, lead, base="../../") if story.picture else ""
    return Template(template).substitute(
        day_colors=day_colors(day),
        title=esc(story.title),
        description=esc(summary if len(summary) <= 200 else summary[:200].rsplit(" ", 1)[0] + "\u2026"),
        group=esc(group),
        iso=day.isoformat(),
        long_date=f"{day:%A}, {day.day} {day:%B %Y}",
        day_number=day.day,
        year=day.year,
        summary="".join(f"<p>{esc(p)}</p>" for p in story.paragraphs),
        picture=picture.replace('loading="lazy" ', ""),
        sections=render_sections(story),
        check=esc(story.check),
        sources=render_reports(story),
        turn=render_turn(stories, index),
    )


def write_story_pages(edition: Edition, site: Path, template: str) -> int:
    stories = [s for group in edition.groups for s in group.stories if s.page]
    groups = {id(s): group.name for group in edition.groups for s in group.stories}
    folder = site / "stories" / edition.day.isoformat()
    written = set()
    for index, story in enumerate(stories):
        page = render_story_page(edition, stories, index, groups[id(story)], story is edition.lead, template)
        folder.mkdir(parents=True, exist_ok=True)
        target = site / story.page
        target.write_text(page, encoding="utf-8")
        written.add(target)
    # A changed headline changes the address, so clear out this day's old version.
    for old in folder.glob("*.html"):
        if old not in written:
            old.unlink()
    return len(written)


def render_group(day: date, group: Group, first: bool, base: str) -> str:
    stories = "\n".join(
        render_story(day, story, first and i == 0, base) for i, story in enumerate(group.stories)
    )
    return (
        f'<section class="group"><div class="group-label"><h3>{esc(group.name)}</h3>'
        f"<p>{plural(len(group.stories))}</p></div>\n"
        f'<ol class="stories">\n{stories}\n</ol></section>'
    )


def render_note(edition: Edition) -> str:
    counts = COUNTS.search(edition.note)
    if counts:
        return f"{plural(edition.count)}, picked from {counts[1]} collected."
    return f"{plural(edition.count)}. {edition.note}".strip()


def day_colors(day: date) -> str:
    def key(offset: int) -> str:
        return DAY_KEYS[(day.weekday() + offset) % 7]

    return (
        f"--day:var(--{key(0)});--prev:var(--{key(-1)});"
        f"--next:var(--{key(1)});--next2:var(--{key(2)});--next3:var(--{key(3)})"
    )


def short_date(day: date) -> str:
    return f"{day:%A}, {day.day} {day:%B}"


def edition_address(editions: list[Edition], index: int) -> str:
    """Address of a day's brief, seen from the site folder. The newest one is the front page."""
    return f"editions/{editions[index].day}.html" if index else "index.html"


def render_edition_turn(editions: list[Edition], index: int, base: str) -> str:
    """Links from one day's brief to its neighbours, and from the newest one to the list."""
    links = []
    if index + 1 < len(editions):
        links.append(("Previous edition", index + 1))
    if index:
        links.append(("Next edition", index - 1))
    parts = [
        f'<a href="{base}{edition_address(editions, near)}"><span>{label}: {short_date(editions[near].day)}</span> '
        f"<b>{esc(editions[near].lead.title)}</b></a>"
        for label, near in links
    ]
    if not index:
        parts.append(
            f'<a href="{base}editions/index.html"><span>Every brief since {short_date(editions[-1].day)} '
            f"{editions[-1].day.year}</span> <b>Past editions</b></a>"
        )
    return "\n".join(parts)


def render_edition(editions: list[Edition], index: int, template: str) -> str:
    """The front page for the newest edition, or an older day's brief."""
    edition, base = editions[index], "../" if index else ""
    day = edition.day
    previous = day - timedelta(days=1)
    if index:
        title = f"{short_date(day)} {day.year} | Daysheet"
        headline = f"The world\u2019s important news on {day.day} {day:%B %Y}"
        intro = "This is a past edition. Some of these stories may have moved on since."
        button = "Read this brief"
    else:
        title = "Daysheet: the world\u2019s important news, once a day"
        headline = "The world\u2019s important news, once a day"
        intro = (
            "Daysheet covers tech and major world events. "
            "Each story is explained in a few lines and links to the original reporting."
        )
        button = "Read today\u2019s brief"
    return Template(template).substitute(
        base=base,
        home="../index.html" if index else "",
        day_colors=day_colors(day),
        title=title,
        headline=headline,
        intro=intro,
        button=button,
        iso=day.isoformat(),
        weekday=f"{day:%A}",
        day_number=day.day,
        month_year=f"{day:%B %Y}",
        torn_hidden=" hidden" if index else "",  # past editions open without the tear-off
        prev_weekday=f"{previous:%A}",
        prev_number=previous.day,
        prev_month_year=f"{previous:%B %Y}",
        year=day.year,
        note=esc(render_note(edition)),
        groups="\n".join(render_group(day, g, i == 0, base) for i, g in enumerate(edition.groups)),
        turn=render_edition_turn(editions, index, base),
    )


def render_day(editions: list[Edition], index: int) -> str:
    """One row in the list of editions: the day's sheet and its headlines."""
    edition, day = editions[index], editions[index].day
    address = f"../{edition_address(editions, index)}"
    groups = []
    for group in edition.groups:
        stories = group.stories if index < FULL_DAYS else group.stories[:3]
        items = "".join(
            f'<li><a href="{attr("../" + s.page if s.page else address + "#brief")}">{esc(s.title)}</a></li>'
            for s in stories
        )
        groups.append(f"<div><h4>{esc(group.name)}</h4><ul>{items}</ul></div>")
    return (
        f'<li class="day" style="--day:var(--{DAY_KEYS[day.weekday()]})">'
        f'<h3><a href="{address}"><time datetime="{day}"><span>{day:%A}</span> <b>{day.day}</b> '
        f"<span>{day:%B}</span></time></a></h3>\n{''.join(groups)}</li>"
    )


def render_past(editions: list[Edition], template: str) -> str:
    months = []
    for month, days in itertools.groupby(range(len(editions)), key=lambda i: f"{editions[i].day:%B %Y}"):
        rows = "\n".join(render_day(editions, i) for i in days)
        months.append(f'<section class="month"><h2>{month}</h2>\n<ol>\n{rows}\n</ol></section>')
    first = editions[-1].day
    return Template(template).substitute(
        day_colors=day_colors(editions[0].day),
        since=f"{first.day} {first:%B %Y}",
        months="\n".join(months),
        year=editions[0].day.year,
    )


def briefings() -> list[Path]:
    """One briefing per day, newest first. On the same day Horizon's file beats a hand-written one."""
    by_day = {}
    for folder, names in (("editions", "*.md"), ("news/summaries", "horizon-*-en.md")):
        for path in (ROOT / folder).glob(names):
            if found := ISO_DATE.search(path.name):
                by_day[found[0]] = path
    return [by_day[day] for day in sorted(by_day, reverse=True)]


def newest_briefing() -> Path | None:
    return next(iter(briefings()), None)


def load(source: Path) -> Edition:
    edition = parse(source.read_text(encoding="utf-8"), source.name)
    add_pictures(edition)
    add_checks(edition)
    add_pages(edition)
    return edition


def main() -> None:
    editions = [load(source) for source in briefings()]
    if not editions:
        raise SystemExit("No briefing found in news/summaries/ or editions/")

    site = ROOT / "site"
    (site / "editions").mkdir(exist_ok=True)
    day_page, story_page, past_page = (
        (ROOT / name).read_text(encoding="utf-8")
        for name in ("template.html", "template-story.html", "template-past.html")
    )
    pages = [write_story_pages(edition, site, story_page) for edition in editions]
    for index in range(len(editions)):
        target = site / edition_address(editions, index)
        target.write_text(render_edition(editions, index, day_page), encoding="utf-8")
    (site / "editions" / "index.html").write_text(render_past(editions, past_page), encoding="utf-8")

    newest = editions[0]
    print(f"{newest.day}: {plural(newest.count)}, {pages[0]} with their own page -> {site / 'index.html'}")
    print(f"{len(editions)} edition{'' if len(editions) == 1 else 's'} in the list -> {site / 'editions' / 'index.html'}")


if __name__ == "__main__":
    main()
