"""Release notes for a question: the releases in between, the parts about breaking changes, and what in them names this setup."""

from __future__ import annotations

import re
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

from .releases import USER_AGENT, Release, newer

# A body this short goes as it is. A longer one keeps its sections about breaking
# changes, and from the rest only the lines that mention one.
WHOLE = 4000
HEADING = re.compile(r"(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*")
BOLD = re.compile(r"\*\*([^*]{3,100})\*\*:?")
SECTION = re.compile(
    r"breaking|backward[- ]?incompatib|incompatib|deprecat|migrat|upgrad|remov|farewell|important|\bnotes?\b"
    r"|before (?:you )?updat|action required|heads.up|known issues|^changed:?$|config(?:uration)? changes?",
    re.I,
)
LINE = re.compile(
    r"breaking|incompatib|deprecat|migrat|remov|renam|no longer|dropp|drop support|end of life|\brequires?\b|\bmust\b"
    r"|\bmanual(?:ly)?\b|now defaults?|default (?:is|was) changed|changed the default|by default"
    r"|\b(?:option|setting|config(?:uration)?) keys?\b",
    re.I,
)
# A compose environment line: its key and its value (`RADARR__AUTH__METHOD=Forms`).
ENV_SETTING = re.compile(r"^[ \t]*-?[ \t]*[\"']?([A-Z][A-Z0-9_]+)[\"']?[ \t]*[=:][ \t]*(.*?)[ \t]*$", re.M)
# Words of a setting too common in notes to say a line is about it: "Update React" is not about UPDATE__MECHANISM.
GENERIC = {
    "auto", "config", "data", "debug", "default", "disable", "disabled", "enable", "enabled", "false", "group", "host", "info",
    "level", "method", "mode", "name", "none", "path", "port", "required", "true", "type", "update", "updates", "user", "value",
    "warn",
}
LINK = re.compile(r"\[([^\]]+)\]\((https://[^)\s]+)\)")
DEFINITION = re.compile(r"^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*\S+.*$", re.M)
# A dependency moved to a new version, "- Bump zha to 2.5.2 (#195925)": it names a library, not a change to what is set up.
# The line ends at the version and its brackets: "Updated Z-Wave JS to 15.0; the old server no longer works" is a change.
BUMP = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:bump(?:s|ed)?|update[sd]?|upgrade[sd]?)\b[^\n]*?\bto[ \t]+v?\d[\w.+-]*(?:[ \t]+in[ \t]+[\w./-]+)?"
    r"(?:[ \t]*(?:\([^()\n]*\)|\[[^\[\]\n]*\]))*[ \t]*$",
    re.I | re.M,
)
# A heading of its own: "**AprilAire**" or "## 2026.12.0", where Home Assistant's notes start the change of one integration.
CHANGE_START = re.compile(r"^[ \t]*(?:\*\*[^*\n]+\*\*|#{1,6}[ \t].*)[ \t]*$", re.M)
BARE = re.compile(r"https://[^\s<>()\[\]\"'`]+")
LINKED = re.compile(r"release notes|migration guide|upgrade guide|upgrading|breaking", re.I)
# What a rollback can't take back. Each match is shown with its whole sentence.
UNDONE = re.compile(
    r"\b(?:irreversibl\w*|(?:can ?not|can't) be (?:undone|reverted|rolled back)|(?:can ?not|can't) (?:be )?downgrad\w*"
    r"|downgrad\w* (?:is|are|will be) not (?:supported|possible)|no (?:way|path) back)\b",
    re.I,
)
SENTENCE_END = re.compile(r"[.\n]")
ENV_KEY = re.compile(r"^[ \t]*-?[ \t]*[\"']?([A-Z][A-Z0-9_]+)[\"']?[ \t]*[=:]", re.M)
FLAG = re.compile(r"(?<![\w-])--([A-Za-z][\w.-]*\w)")
ANCHOR = re.compile(r" \{#[^}]*\}$")
FENCE = re.compile(r"[ \t]*(?:```|~~~)")
PAGE_LIMIT = 4 * 1024 * 1024
EPOCH = datetime.min.replace(tzinfo=timezone.utc)


class NotesError(ValueError):
    """The notes can't support a verdict, and asking again will not change that."""


def between(releases: list[Release], current: tuple[int, ...], target: tuple[int, ...]) -> list[Release]:
    """The stable releases after `current` up to `target`, each after its betas, oldest first. Raises when the list may be missing some."""
    stable = [release for release in releases if release.version and not release.prerelease and not release.draft]
    chosen = sorted((release for release in stable if newer(release.version, current) and not newer(release.version, target)), key=lambda release: _pad(release.version))
    if not any(_pad(release.version) == _pad(target) for release in chosen):
        raise NotesError(f"There are no release notes for {_text(target)}.")
    if not any(not newer(release.version, current) for release in stable):
        raise NotesError(f"The releases listed stop after {_text(current)}, so notes in between may be missing.")
    # The betas of a release shown: its own notes often list only what changed since the last of them.
    shown = {_pad(release.version) for release in chosen}
    early = [release for release in releases if release.prerelease and not release.draft and release.version and _pad(release.version) in shown]
    return sorted(chosen + early, key=lambda release: (_pad(release.version), not release.prerelease, release.published or EPOCH))


def relevant(text: str, words=()) -> str:
    """The parts of release notes about breaking changes, deprecations, removals and migrations, and a count of the lines left out.

    A line that names one of `words` (setup_words: what the compose service sets) is kept too, matched as the start of a word,
    so "auth" keeps "Fixed redirection to login page for forms authentication".
    """
    text = text.strip()
    if len(text) <= WHOLE:
        return text
    setup = re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(words)))})", re.I) if words else None
    kept: list[str] = []
    level = 0
    left_out = 0
    # The heading of the section being left out, kept above the first line of it that is kept.
    above = ""
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        # A `#` line in a code block is a comment, not a heading.
        depth, title = (0, "") if fenced or FENCE.match(line) else heading(line)
        if depth:
            if level and depth <= level:
                level = 0
            if not level and SECTION.search(title.strip()):
                level = depth
            above = "" if level else line
        if level:
            kept.append(line)
        elif not depth and (LINE.search(line) or (setup and setup.search(line))):
            if above:
                kept.append(above)
                left_out -= 1
                above = ""
            kept.append(line)
        elif line.strip():
            left_out += 1
    if left_out:
        also = ", or what the compose service sets" if words else ""
        kept.append(f"[{left_out} other lines left out: none mention a breaking change, deprecation, removal or migration{also}]")
    return "\n".join(kept).strip()


def heading(line: str) -> tuple[int, str]:
    """(level, title) of a Markdown heading, or of a line that is all bold, which ranks below every heading. (0, "") otherwise."""
    text = line.strip()
    match = HEADING.fullmatch(text)
    if match:
        return len(match.group(1)), match.group(2)
    match = BOLD.fullmatch(text)
    if match:
        return 7, match.group(1)
    return 0, ""


def links(body: str) -> list[str]:
    """Pages the notes send the reader to for the rest: a link named release notes, migration or upgrade guide, or breaking changes.

    A bare URL counts when it is the whole body, or its line says one of those.
    """
    found = [url for label, url in LINK.findall(body) if LINKED.search(label)]
    plain = LINK.sub(" ", body)
    alone = plain.strip().rstrip(".!,;:")
    if BARE.fullmatch(alone):
        found.append(alone)
    for line in plain.splitlines():
        if LINKED.search(BARE.sub(" ", line)):
            found += [url.rstrip(".!,;:") for url in BARE.findall(line)]
    return list(dict.fromkeys(found))


def fetch_page(url: str) -> str:
    """A linked page as text, or only its section when the link names one (`#v380`)."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html, text/markdown, text/plain"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(PAGE_LIMIT + 1)
        kind = response.headers.get_content_type()
        charset = response.headers.get_content_charset() or "utf-8"
    if len(data) > PAGE_LIMIT:
        raise NotesError(f"{url} is too large to read.")
    text = data.decode(charset, errors="replace")
    fragment = url.partition("#")[2]
    if kind == "text/html":
        return page_text(text, fragment)
    if kind.startswith("text/"):
        return text
    raise NotesError(f"{url} is {kind}, not a page.")


def page_text(html: str, fragment: str = "") -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = parser.text().splitlines()
    if fragment:
        lines = _section(lines, fragment)
    return "\n".join(ANCHOR.sub("", line) for line in lines).strip()


def named(text: str, terms, pattern: str = "{}") -> list[str]:
    """The terms the text names. `pattern` is how it names one, `{}` the term: `/integrations/{}/`. The default is the term as a whole word."""
    found = []
    # A link's definition (`[zha docs]: …/integrations/zha/`) names what every line of the notes links, fixes too, and is kept only
    # in notes short enough not to be trimmed.
    text = BUMP.sub("", DEFINITION.sub("", text))
    for term in sorted(set(terms)):
        if pattern == "{}":
            hit = re.search(rf"(?<![\w-]){re.escape(term)}(?![\w-])", text) is not None
        else:
            hit = pattern.replace("{}", term) in text
        if hit:
            found.append(term)
    return found


def marked(text: str, marker: str, pattern: str, terms) -> list[str]:
    """The lines carrying `marker` that name one of `terms`, or name nothing: a change to the app itself.

    `pattern` is how a line names something, `{}` the name: `[{} docs]`. With no pattern, every marked line counts.
    """
    names = re.compile(re.escape(pattern).replace(r"\{\}", r"([\w.-]+)")) if pattern else None
    found = []
    for line in text.splitlines():
        if marker not in line:
            continue
        named = set(names.findall(line)) if names else set()
        if not named or named & set(terms):
            found.append(" ".join(line.split()).lstrip("-* ")[:200])
    return found


def compose_terms(block: str) -> set[str]:
    """What a compose service sets that notes would name: its environment keys and command-line flags."""
    terms = set(ENV_KEY.findall(block))
    for flag in FLAG.findall(block):
        terms.add(f"--{flag}")
        if "." in flag:
            terms.add(flag)
    return terms


def setup_words(block: str) -> set[str]:
    """The words notes would use for what a compose service sets: each part of its environment keys, past an `APP__` prefix,
    and each value that is one word. `RADARR__AUTH__METHOD=Forms` gives "auth" and "forms"; GENERIC words and ones under
    four letters are left out."""
    found = set()
    for key, value in ENV_SETTING.findall(block):
        parts = key.lower().split("__")
        parts = parts[1:] if len(parts) > 1 else parts
        words = [word for part in parts for word in part.split("_")]
        value = value.strip("\"'")
        if re.fullmatch(r"[A-Za-z]+", value):
            words.append(value.lower())
        found.update(word for word in words if len(word) >= 4 and word not in GENERIC)
    return found


def undone(text: str, terms=(), pattern: str = "{}") -> list[str]:
    """Sentences saying a change can't be undone.

    With a `pattern` that links an integration (`/integrations/{}/`), one under a heading whose section links only integrations
    this setup does not use (`terms`) is left out: "The migration cannot be undone" under **AprilAire**, with no AprilAire here.
    """
    found = []
    for match in UNDONE.finditer(text):
        if not _about_setup(text, match.start(), set(terms), pattern):
            continue
        start = max(text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
        end = SENTENCE_END.search(text, match.end())
        # A long sentence is cut around what was found.
        cut = match.start() - 100 > start
        start, stop = max(start, match.start() - 100), min(end.start() if end else len(text), match.end() + 100)
        sentence = " ".join(text[start:stop].split()[cut:])
        if sentence not in found:
            found.append(sentence)
    return found


def _about_setup(text: str, at: int, terms: set[str], pattern: str) -> bool:
    """Whether the change at `at` may be about this setup: False only when its section links integrations, none of them used."""
    if "{}" not in pattern or pattern == "{}":
        return True
    starts = [heading.start() for heading in CHANGE_START.finditer(text)]
    begin = max((start for start in starts if start <= at), default=None)
    if begin is None:
        return True
    end = min((start for start in starts if start > at), default=len(text))
    head, tail = (re.escape(part) for part in pattern.split("{}", 1))
    linked = set(re.findall(rf"{head}([\w-]+){tail}", text[begin:end]))
    return not linked or bool(linked & terms)


def _section(lines: list[str], fragment: str) -> list[str]:
    for index, line in enumerate(lines):
        depth, title = heading(line)
        if depth and title.endswith(f"{{#{fragment}}}"):
            end = next((later for later in range(index + 1, len(lines)) if 0 < heading(lines[later])[0] <= depth), len(lines))
            return lines[index:end]
    return lines


def _pad(version: tuple[int, ...]) -> tuple[int, ...]:
    return version + (0,) * (6 - len(version))


def _text(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


class _Text(HTMLParser):
    """HTML as Markdown-ish text: headings as `#` lines with their id, list items, link targets in brackets."""

    SKIP = {"script", "style", "svg", "noscript", "nav", "header", "footer", "aside", "template", "button", "form", "iconify-icon"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    BLOCK = {"p", "div", "section", "article", "main", "ul", "ol", "table", "tr", "pre", "blockquote", "dd", "dt", "details", "hr", "br"}
    HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        # Inside a skipped element: its tag, and how deep in that tag. Only that tag counts, since HTML may leave </li> or
        # </p> out.
        self.skip_tag = ""
        self.skipping = 0
        self.links: list[str] = []
        self.ids: list[str] = []
        self.pre = 0
        # A summary is one bold line, whatever blocks it holds.
        self.summary = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        values = dict(attrs)
        if self.skipping:
            self.skipping += tag == self.skip_tag
            return
        if (tag in self.SKIP or "tooltip" in (values.get("class") or "")) and tag not in self.VOID:
            self.skip_tag, self.skipping = tag, 1
            return
        if tag in self.HEADINGS:
            self.parts.append(f"\n{'#' * self.HEADINGS[tag]} ")
            self.ids.append(values.get("id") or "")
        elif tag == "summary":
            self.summary += 1
            self.parts.append("\n**")
        elif self.summary:
            pass
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "pre":
            self.pre += 1
        elif tag == "code" and not self.pre:
            self.parts.append("`")
        elif tag == "a":
            self.links.append(values.get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if self.skipping:
            self.skipping -= tag == self.skip_tag
            return
        if tag in self.HEADINGS:
            anchor = self.ids.pop() if self.ids else ""
            self.parts.append(f" {{#{anchor}}}\n" if anchor else "\n")
        elif tag == "summary":
            self.summary = max(0, self.summary - 1)
            self.parts.append("**\n")
        elif self.summary:
            pass
        elif tag in self.BLOCK or tag == "li":
            self.parts.append("\n")
        if tag == "pre":
            self.pre = max(0, self.pre - 1)
        elif tag == "code" and not self.pre:
            self.parts.append("`")
        elif tag == "a" and self.links:
            href = self.links.pop()
            if href and not href.startswith(("#", "javascript:", "mailto:")):
                self.parts.append(f" ({href})")

    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.parts.append(data if self.pre else re.sub(r"\s+", " ", data))

    def text(self) -> str:
        lines = []
        for raw in "".join(self.parts).splitlines():
            line = re.sub(r"[ \t]+", " ", raw).strip()
            line = re.sub(r"\*\* ?(.*?) ?\*\*", r"**\1**", line)
            if line or (lines and lines[-1]):
                lines.append(line)
        return "\n".join(lines)
