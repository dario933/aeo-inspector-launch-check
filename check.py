"""Read-only launch review for built HTML. All input is untrusted."""

import json
import os
import re
import stat
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote_from_bytes


MAX_PAGES = 500
MAX_BYTES = 2 * 1024 * 1024
MAX_TOTAL = 48 * 1024 * 1024
MAX_ENTRIES = 20_000
MAX_RULES = 100
MAX_ROWS = 50
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
SKIP = set("title style script template noscript svg iframe textarea".split())
BLOCK = set(
    "address article aside blockquote br button caption dd details div dl dt fieldset "
    "figcaption figure footer form h1 h2 h3 h4 h5 h6 header hr li main menu nav ol p "
    "pre section summary table td th tr ul".split()
)
HIDDEN = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!important\s*)?(?:;|$)",
    re.I,
)


class InputError(Exception):
    """Static messages only. Do not echo untrusted content to the runner."""


def normalized(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def has_phrase(text, phrase):
    """Do not match just part of a number, even across decimal or thousands separators."""
    if phrase not in text:
        return False
    left = r"(?<!\d)(?<!\d[.,])" if phrase[0].isdecimal() else ""
    right = r"(?![.,]?\d)" if phrase[-1].isdecimal() else ""
    if not left and not right:
        return True
    return re.search(left + re.escape(phrase) + right, text) is not None


def invalid_constant(_):
    raise ValueError("Invalid JSON number")


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []
        self.noindex = False
        self.ld_count = 0
        self.bad_ld = False
        self.ld = None

    def handle_starttag(self, tag, attrs):
        if len(self.stack) >= 256:
            raise InputError("HTML exceeds 256 nested elements. Simplify the page.")
        fields = {key: value or "" for key, value in attrs}
        hidden, inert = self.stack[-1][1:] if self.stack else (False, False)
        inert = inert or tag in {"template", "noscript", "iframe", "textarea"}
        if not inert and tag == "meta":
            name = fields.get("name", "").strip().lower()
            directives = re.split(r"[,\s]+", fields.get("content", "").lower())
            if name in {"robots", "googlebot", "bingbot"}:
                self.noindex |= bool({"noindex", "none"}.intersection(directives))
        if not inert and tag == "script":
            mime = fields.get("type", "").split(";", 1)[0].strip().lower()
            if mime == "application/ld+json":
                self.ld_count += 1
                self.ld = []
        if not hidden and tag in BLOCK:
            self.parts.append(" ")
        if tag not in VOID and tag != "head":
            hidden = (
                hidden or tag in SKIP or "hidden" in fields
                or fields.get("aria-hidden", "").strip().lower() == "true"
                or bool(HIDDEN.search(fields.get("style", "")))
            )
            self.stack.append((tag, hidden, inert))

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
        elif not self.stack or not self.stack[-1][1]:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            try:
                payload = json.loads("".join(self.ld), parse_constant=invalid_constant)
                nodes = payload if isinstance(payload, list) else [payload]
                if not nodes or not all(isinstance(x, dict) and x for x in nodes):
                    self.bad_ld = True
            except (ValueError, RecursionError):
                self.bad_ld = True
            self.ld = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                if tag in BLOCK and not self.stack[i][1]:
                    self.parts.append(" ")
                del self.stack[i:]
                break

    def inspect(self, html):
        try:
            self.feed(html)
            self.close()
        except (AssertionError, ValueError, RecursionError, OverflowError):
            raise InputError("A page could not be parsed. Check the generated HTML.") from None
        self.bad_ld |= self.ld is not None
        self.text = normalized("".join(self.parts))
        return self


def relative(value):
    parts = value.split("/")
    if any(p in ("", ".", "..") or ":" in p or "\\" in p or "\x00" in p for p in parts):
        raise InputError("Use relative paths with forward slashes, without dot segments.")
    return parts


def inspect_path(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise InputError("Use directories without symlinks or junctions.")
    return info


def build_directory(value):
    root = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve(strict=True)
    folder = root
    for part in relative(value.strip().rstrip("/")):
        folder /= part
        if not stat.S_ISDIR(inspect_path(folder).st_mode):
            raise InputError("The build path must be a directory.")
    if not folder.resolve(strict=True).is_relative_to(root):
        raise InputError("The build must be inside the workspace.")
    return folder


def inventory(folder):
    pending = [folder]
    pages = {}
    entries = total = 0
    while pending:
        current = pending.pop()
        with os.scandir(current) as files:
            for item in files:
                entries += 1
                if entries > MAX_ENTRIES:
                    raise InputError("Over 20,000 entries. Select a smaller build directory.")
                path = Path(item.path)
                info = inspect_path(path)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif path.suffix.lower() in {".html", ".htm"}:
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise InputError("The build contains linked or nonregular HTML files.")
                    total += info.st_size
                    if info.st_size > MAX_BYTES or total > MAX_TOTAL or len(pages) >= MAX_PAGES:
                        raise InputError("Limit each build to 500 pages, 2 MiB per page and 48 MiB total.")
                    pages[path.relative_to(folder).as_posix()] = path
    if not pages:
        raise InputError("No HTML pages found. Run your build and check the configured paths.")
    return pages


def read_page(path):
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InputError("A page exceeds 2 MiB.")
    return Page().inspect(data.decode("utf-8-sig"))


def requirements():
    rules = {}
    count = 0
    for key, label in [("AEO_BUSINESS", "business fact"), ("AEO_ANSWERS", "customer answer")]:
        for line_no, line in enumerate(os.environ.get(key, "").splitlines(), 1):
            if not line.strip():
                continue
            path, _, phrase = line.partition("|")
            path, phrase = path.strip(), normalized(phrase)
            relative(path)
            count += 1
            if not path.lower().endswith((".htm", ".html")) or not 1 <= len(phrase) <= 500:
                raise InputError("Use path.html | phrase, with 1 to 500 characters per phrase.")
            if count > MAX_RULES:
                raise InputError("Limit business facts and customer answers to 100 rules combined.")
            rules.setdefault(path, []).append((f"{label} (line {line_no})", phrase))
    return rules


def scan(pages, baseline, rules):
    findings = []
    lost = 0
    for name in sorted(pages.keys() | rules.keys()):
        page = read_page(pages[name]) if name in pages else None
        if page is None:
            findings.append(("Error", name, "Required page missing. Restore it or update the rule path."))
        else:
            if page.noindex:
                findings.append(("Error", name, "Indexing blocked. Review robots, Googlebot or Bingbot meta tags."))
            if page.bad_ld:
                findings.append(("Error", name, "Check JSON-LD syntax and use a nonempty object or list of objects."))
            elif not page.ld_count:
                findings.append(("Warning", name, "No JSON-LD. Consider structured data that matches this page."))
        old = read_page(baseline[name]) if name in rules and name in baseline else None
        for label, phrase in rules.get(name, []):
            if page and has_phrase(page.text, phrase):
                continue
            if old and has_phrase(old.text, phrase):
                lost += 1
                message = f"Lost {label}. Restore the prior wording or review the change."
            else:
                message = f"Missing {label}. Check visible HTML and the expected wording."
            findings.append(("Error", name, message))
    return findings, lost


def report(pages, findings, regressions):
    errors = sum(item[0] == "Error" for item in findings)
    warnings = len(findings) - errors
    counts = dict(pages=pages, errors=errors, warnings=warnings, regressions=regressions)
    lines = [
        "## Launch check", "",
        f"Pages checked {pages} / Errors {errors} / Warnings {warnings} / Lost facts or answers {regressions}",
        "",
    ]
    if findings:
        lines += ["Level | Page | Action", "--- | --- | ---"]
        for level, path, fix in sorted(findings)[:MAX_ROWS]:
            safe = quote_from_bytes(os.fsencode(path), safe="/")
            if len(safe) > 180:
                safe = safe[:90] + "..." + safe[-80:]
            lines.append(f"{level} | `{safe}` | {fix}")
        if len(findings) > MAX_ROWS:
            lines += ["", f"Showing {MAX_ROWS} of {len(findings)} findings. Errors appear first."]
    else:
        lines.append("All configured checks passed.")
    summary = "\n".join(lines) + "\n"
    print(summary, end="")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            for key, value in counts.items():
                file.write(f"{key}={value}\n")
    return counts


def main():
    threshold = os.environ.get("AEO_FAIL_ON", "error")
    if threshold not in ("error", "warning", "never"):
        raise InputError("Set fail-on to error, warning or never.")
    rules = requirements()
    folder = build_directory(os.environ.get("AEO_DIRECTORY", "dist"))
    pages = inventory(folder)
    baseline = {}
    previous = os.environ.get("AEO_BASELINE", "").strip()
    if previous:
        source = build_directory(previous)
        if source == folder or source in folder.parents or folder in source.parents:
            raise InputError("Use separate, non-overlapping build directories.")
        baseline = inventory(source)
    counts = report(len(pages), *scan(pages, baseline, rules))
    return int((threshold != "never" and counts["errors"] > 0)
               or (threshold == "warning" and counts["warnings"] > 0))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except InputError as problem:
        print(f"Launch check stopped. {problem}", file=sys.stderr)
        sys.exit(2)
    except (OSError, UnicodeError, ValueError):
        print("Launch check stopped. Check paths, permissions and UTF-8 encoding.", file=sys.stderr)
        sys.exit(2)
