"""Mail in the same shape as the trips form: one card, inline styles, icons linked from the public repo."""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .verdict import HELD_AI, HELD_BREAKING

FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, Helvetica, Arial, sans-serif"
ICONS = Path(__file__).resolve().parents[1] / "icons"
# The repo is public: the push and the Updates box in Homer link icons here. An icon shows only once it is pushed to main.
ICON_URL = "https://raw.githubusercontent.com/helderjgoncalves/Homelab-Infrastructure/main/updates/icons"
# The mail embeds its icons instead: Gmail took the mail with images linked from raw.githubusercontent.com for phishing, and
# blocked them.
CID = re.compile(r'src="cid:icon-([\w.-]+)"')
# One sentence on who found breaking changes, after "install it by hand".
FOUND = {HELD_AI: "Breaking changes detected by AI.", HELD_BREAKING: "Breaking changes detected in the notes."}
DARK = """
.m-bg { background: #0e131c !important; }
.m-card { background: #161d2c !important; border-color: #2a3242 !important; }
.m-text { color: #e8edf7 !important; }
.m-muted { color: #8e98ab !important; }
.m-accent { color: #6fa3da !important; }
.m-rule { border-top-color: #2a3242 !important; }
.m-bad { color: #ffb4a2 !important; }
.m-warn { background: #3a2a12 !important; color: #ffc26b !important; border-color: #6b4b1c !important; }
.m-info { background: #1d2b40 !important; color: #8fbaf0 !important; border-color: #2f4a70 !important; }
.m-quiet { background: #2a3242 !important; color: #a9b3c4 !important; border-color: #3a4558 !important; }
.m-ok { background: #12301d !important; color: #7ddc9b !important; border-color: #24573a !important; }
"""
# On a phone the version moves under the name, so the text gets the whole width.
PHONE = """
.m-value { display: none !important; }
.m-phone { display: block !important; max-height: none !important; overflow: visible !important; }
.m-name { padding-right: 0 !important; }
"""
# A flag such as --api.dashboard.enabled stays on one line.
FLAG = re.compile(r"(?<![\w-])(--?[A-Za-z][\w.=-]*)")
# A tag's (background, text) in light mode; its class sets dark mode.
TONES = {"m-warn": ("#ffefd2", "#8a4b00", "#f3cf8f"), "m-info": ("#e1edfb", "#1e4f8a", "#b5cff0"), "m-quiet": ("#eef1f5", "#475569", "#d5dce6"), "m-ok": ("#dcf3e4", "#166534", "#a9dcbb")}

# The updater's own rows. The apps' titles come from config.toml through use_titles.
TITLES = {
    "images": "Images",
    "docker": "Docker",
    "updater": "Updater",
}


def use_titles(titles: dict[str, str]) -> None:
    TITLES.update(titles)


@dataclass(frozen=True)
class Notice:
    key: str
    running: str
    available: str
    url: str
    # False for a minor that only waits out its first week and then installs by itself.
    by_hand: bool = True
    # What Workers AI said (auto in config.toml): "manual", "shadow" (it would have gone in by itself), "auto" (it goes in the
    # next morning), "wait" (it is asked once its line is wait_days old), "pending" (no answer yet, asked again the next
    # morning), or "" when it is not asked. "busy" is not Workers AI's: a package that waits while it is in use (a Tailscale peer connected, someone watching Plex).
    verdict: str = ""
    reasons: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    # Sent by hand before Workers AI could answer (no tokens, or no answer for a few mornings): its answer is pushed later.
    unanswered: bool = False
    # HELD_AI or HELD_BREAKING when that is why it is held, for the sentence in FOUND.
    held: str = ""

    @property
    def title(self) -> str:
        return TITLES.get(self.key, self.key)

    @property
    def tag(self) -> tuple[str, str]:
        """A short tag after the name in the mail, with its tone: why it waits for a hand."""
        if self.verdict == "manual" and self.held == HELD_AI:
            return "Breaking · AI", "m-warn"
        if self.verdict == "manual" and self.held == HELD_BREAKING:
            return "Breaking", "m-warn"
        if self.unanswered:
            return "Not checked", "m-quiet"
        if self.verdict == "shadow":
            return "Shadow", "m-info"
        return "", ""

    @property
    def note(self) -> str:
        """The line under the name in the HTML mail; the tag and the steps say the rest."""
        if self.verdict == "manual":
            return " ".join(self.reasons)
        if self.verdict == "shadow":
            return f"Would have gone in by itself. {' '.join(self.reasons)}".strip()
        return self.detail

    @property
    def detail(self) -> str:
        reasons = " ".join(self.reasons)
        if self.verdict == "shadow":
            return f"Would have gone in by itself (shadow mode). {reasons}".strip()
        if self.verdict == "auto":
            return f"Goes in by itself the next morning. {reasons}".strip()
        if self.verdict == "wait":
            return "Checked once its line is old enough (wait_days)."
        if self.verdict == "pending":
            return "Workers AI has not answered yet; it is asked again the next morning."
        if self.verdict == "busy":
            return "Goes in by itself the first morning nobody is using it."
        if self.verdict == "manual":
            return " ".join(part for part in ("By hand.", FOUND.get(self.held, ""), reasons) if part) + todo(self.actions)
        return ""


def todo(actions: tuple[str, ...]) -> str:
    """The steps Workers AI listed, as one sentence after the reasons."""
    return f" To do: {'; '.join(action.rstrip('.') for action in actions)}." if actions else ""


@dataclass(frozen=True)
class Issue:
    name: str
    detail: str
    # A pull the registry was too busy for or could not be reached for. Nothing changed, and the next morning tries again.
    passing: bool = False

    @property
    def title(self) -> str:
        return TITLES.get(self.name, self.name)


@dataclass(frozen=True)
class Bump:
    key: str
    before: str
    after: str
    url: str = ""
    # What Workers AI said when it let a release past its tag or a held major go in by itself (auto in config.toml); the
    # mail shows only that it did, the journal keeps what it said.
    reason: str = ""
    # Installed by hand, not by the updater: the Updates box in Homer saw its app run a new image.
    hand: bool = False

    @property
    def title(self) -> str:
        return TITLES.get(self.key, self.key)

    @property
    def detail(self) -> str:
        if self.hand:
            return "Installed by hand."
        return "Safe, checked by AI." if self.reason else ""

    @property
    def tag(self) -> tuple[str, str]:
        if self.hand:
            return "By hand", "m-info"
        return ("Safe · AI", "m-ok") if self.reason else ("", "")


@dataclass(frozen=True)
class Letter:
    subject: str
    text: str
    html: str


def pinned_letter(notices: list[Notice], bumps: list[Bump] | None = None, issues: list[Issue] | None = None) -> Letter:
    done = list(bumps or [])
    failed = list(issues or [])
    several = sum(bool(part) for part in (done, notices, failed)) > 1
    if failed and not done and not notices:
        subject, title, intro = ("Container update failed", "Update failed", "These did not succeed.")
        eyebrow, eyebrow_class, eyebrow_color = "Update failed", "m-bad", "#9a3412"
    elif done and notices:
        subject, title, intro = (
            "Homelab update",
            "Update",
            "Some containers were updated. The pinned ones were left as they are.",
        )
        eyebrow, eyebrow_class, eyebrow_color = "Homelab", "m-accent", "#3a6ea5"
    elif done:
        subject, title, intro = ("Containers were updated", "Updated", "These were updated.")
        eyebrow, eyebrow_class, eyebrow_color = "Homelab", "m-accent", "#3a6ea5"
    else:
        subject, title, intro = (
            "Pinned containers have a newer release",
            "Newer releases",
            "Nothing was changed. These stay on the release they are running.",
        )
        eyebrow, eyebrow_class, eyebrow_color = "Homelab", "m-accent", "#3a6ea5"
    if failed and (done or notices):
        subject, title = "Homelab update", "Update"
    lines = [intro, ""]
    blocks: list[str] = []
    if done:
        lines.append("Updated")
        blocks.append(_label("Updated") if several else "")
        blocks.append(_table([(bump.key, bump.title, _bump_value(bump), "", bump.tag, ()) for bump in done]))
        for bump in done:
            lines.append(f"{bump.title}  {_bump_detail(bump)}")
            if bump.detail:
                lines.append(f"  {bump.detail}")
            if bump.url:
                lines.append(f"  {bump.url}")
        lines.append("")
    if notices:
        lines.append("Newer releases")
        blocks.append(_label("Newer releases") if several else "")
        blocks.append(_table([
            (notice.key, notice.title, f"{_escape(notice.running)} {_arrow()} {_link(notice.url, notice.available)}", notice.note,
             notice.tag, notice.actions)
            for notice in notices
        ]))
        for notice in notices:
            lines.append(f"{notice.title}  {notice.running} → {notice.available}")
            if notice.detail:
                lines.append(f"  {notice.detail}")
            lines.append(f"  {notice.url}")
        lines.append("")
    if failed:
        lines.append("Failed")
        blocks.append(_label("Failed") if several else "")
        blocks.append(_failure_table(failed))
        for issue in failed:
            lines += [issue.title, f"  {issue.detail}", ""]
    text = "\n".join(lines).rstrip() + "\n"
    html = _page(subject, eyebrow=eyebrow, eyebrow_class=eyebrow_class, eyebrow_color=eyebrow_color, title=title, intro=intro, body="".join(blocks))
    return Letter(subject, text, html)


def failure_letter(issues: list[Issue]) -> Letter:
    return pinned_letter([], None, issues)


def send(letter: Letter, env: dict[str, str]) -> None:
    body = {
        "from": env["RESEND_FROM"],
        "to": [env["RESEND_TO"]],
        "subject": letter.subject,
        "text": letter.text,
        "html": letter.html,
    }
    keys = sorted(set(CID.findall(letter.html)))
    if keys:
        body["attachments"] = [
            {"filename": f"{key}.png", "content": base64.b64encode((ICONS / f"{key}.png").read_bytes()).decode(), "content_id": f"icon-{key}"}
            for key in keys
        ]
    payload = json.dumps(body).encode()
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {env['RESEND_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "homelab-updates",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status // 100 != 2:
                raise RuntimeError(f"resend returned HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        reason = exc.read().decode(errors="replace").strip()[:300]
        raise RuntimeError(f"resend returned HTTP {exc.code}: {reason}") from None


def _page(subject: str, eyebrow: str, eyebrow_class: str, eyebrow_color: str, title: str, intro: str, body: str) -> str:
    dark = DARK.replace("\n", "\n    ")
    phone = PHONE.replace("\n", "\n    ")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{_escape(subject)}</title>
<style>
  :root {{ color-scheme: light dark; supported-color-schemes: light dark; }}
  @media (prefers-color-scheme: dark) {{
    {dark}
  }}
  @media (max-width: 480px) {{
    {phone}
  }}
</style>
</head>
<body class="m-bg" style="margin:0;padding:0;background:#f7f9fc;font-family:{FONT};-webkit-font-smoothing:antialiased">
  <table class="m-bg" role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f7f9fc">
    <tr><td align="center" style="padding:32px 16px">
      <table class="m-card" role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border:1px solid #e3e8ef;border-radius:16px;overflow:hidden">
        <tr><td style="height:4px;line-height:4px;font-size:0;background:#ff9a4d;background-image:linear-gradient(90deg,#ffd27a,#ff9a4d,#ff6f91)">&nbsp;</td></tr>
        <tr><td style="padding:24px 28px 0">
          <div class="{eyebrow_class}" style="font-size:12px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:{eyebrow_color}">{_escape(eyebrow)}</div>
          <h1 class="m-text" style="margin:6px 0 0;font-size:20px;line-height:1.3;font-weight:700;color:#1c2330">{_escape(title)}</h1>
          <p class="m-muted" style="margin:8px 0 0;font-size:14px;line-height:1.5;color:#54627a">{_escape(intro)}</p>
        </td></tr>
        <tr><td style="padding:18px 28px 20px">{body}</td></tr>
      </table>
      <p class="m-muted" style="margin:16px 0 0;max-width:560px;font-size:12px;line-height:1.5;color:#7a879c">Sent by the container updater on the NAS.</p>
    </td></tr>
  </table>
</body>
</html>"""


def _label(text: str) -> str:
    return (
        '<div class="m-muted" style="padding:12px 0 2px;font-size:11px;font-weight:700;'
        f'letter-spacing:0.08em;text-transform:uppercase;color:#7a879c">{_escape(text)}</div>'
    )


def _table(rows: list[tuple]) -> str:
    """(icon key, name, value, detail[, (tag, tone), steps]): the detail is a quiet line under the name, such as why a release
    waits for a hand, and the steps a short list under it."""
    body = []
    last = len(rows) - 1
    for index, (key, name, value, detail, *more) in enumerate(rows):
        (tag, tone), steps = more if more else (("", ""), ())
        border = "" if index == last else "border-bottom:1px solid #e3e8ef;"
        badge = (
            f'<span class="{tone}" style="display:inline-block;margin-left:6px;padding:0 7px;border:1px solid {TONES[tone][2]};border-radius:999px;font-size:11px;'
            f'line-height:1.5;font-weight:600;vertical-align:1px;background:{TONES[tone][0]};color:{TONES[tone][1]}">{_escape(tag)}</span>'
            if tag else ""
        )
        under = (
            f'<div class="m-muted" style="margin-top:3px;font-size:13px;line-height:1.4;font-weight:400;color:#54627a">{_flags(detail)}</div>'
            if detail else ""
        )
        listed = "".join(
            f'<div class="m-text" style="margin-top:4px;padding-left:14px;text-indent:-14px;font-size:13px;line-height:1.4;font-weight:400;color:#1c2330">'
            f'<span class="m-muted" style="color:#7a879c">&#8226;&nbsp;&nbsp;</span>{_flags(step.rstrip("."))}</div>'
            for step in steps
        )
        if listed:
            listed = (
                '<div class="m-muted" style="margin-top:8px;font-size:11px;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;'
                f'color:#7a879c">To do</div>{listed}'
            )
        phone = (
            '<div class="m-phone m-muted" style="display:none;max-height:0;overflow:hidden;mso-hide:all;margin-top:2px;font-size:13px;'
            f'line-height:1.4;font-weight:400;color:#54627a">{value}</div>'
        )
        body.append(
            "<tr>"
            + _icon_cell(key, border)
            + f'<td class="m-text m-rule m-name" valign="top" style="padding:11px 16px 11px 0;{border}font-size:14px;line-height:1.4;font-weight:700;color:#1c2330">{_escape(name)}{badge}{phone}{under}{listed}</td>'
            + f'<td class="m-text m-rule m-value" align="right" valign="top" style="padding:11px 0;{border}font-size:14px;line-height:1.4;color:#1c2330;white-space:nowrap">{value}</td>'
            + "</tr>"
        )
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(body)}</table>'


def _flags(text: str) -> str:
    return FLAG.sub(r'<span style="white-space:nowrap">\1</span>', _escape(text))


def _failure_table(issues: list[Issue]) -> str:
    rows = []
    last = len(issues) - 1
    for index, issue in enumerate(issues):
        border = "" if index == last else "border-bottom:1px solid #e3e8ef;"
        rows.append(
            "<tr>"
            + _icon_cell(issue.name, border)
            + f'<td class="m-text m-rule" style="padding:11px 0;{border}">'
            + f'<div class="m-text" style="font-size:14px;line-height:1.4;font-weight:700;color:#1c2330">{_escape(issue.title)}</div>'
            + f'<div class="m-bad" style="margin-top:3px;font-size:13px;line-height:1.4;color:#9a3412">{_escape(issue.detail)}</div>'
            + "</td></tr>"
        )
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(rows)}</table>'


def _icon_cell(key: str, border: str) -> str:
    if not (ICONS / f"{key}.png").is_file():
        return ""
    return (
        f'<td width="34" valign="top" style="width:34px;padding:9px 10px 8px 0;{border}">'
        f'<img src="cid:icon-{key}" width="24" height="24" alt="" '
        'style="display:block;width:24px;height:24px;border:0;border-radius:6px;"></td>'
    )


def _bump_value(bump: Bump) -> str:
    before, after = bump.before.strip(), bump.after.strip()
    floating = {"latest", "v3", "0", "1", "2"}
    shown = after if after and after not in floating else ""
    if before and shown and before != shown:
        return f"{_escape(before)} {_arrow()} {_linked(bump.url, shown)}"
    if shown:
        return _linked(bump.url, shown)
    if bump.url:
        return _linked(bump.url, "Notes")
    return _escape("Updated")


def _linked(url: str, label: str) -> str:
    if not url:
        return _escape(label)
    return _link(url, label)


def _bump_detail(bump: Bump) -> str:
    before, after = bump.before.strip(), bump.after.strip()
    floating = {"latest", "v3", "0", "1", "2"}
    if before and after and before != after and after not in floating:
        return f"{before} → {after}"
    if after and after not in floating:
        return after
    return "Updated"


def _arrow() -> str:
    return '<span class="m-muted" style="color:#7a879c">→</span>'


def _link(href: str, label: str) -> str:
    return f'<a class="m-accent" href="{_escape(href)}" style="color:#3a6ea5;text-decoration:none">{_escape(label)}</a>'


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
