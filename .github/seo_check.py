#!/usr/bin/env python3
"""Static technical SEO regression checks. No site markup is modified."""
import json
import re
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = (ROOT / "CNAME").read_text(encoding="utf-8").strip()
ORIGIN = "https://" + DOMAIN
REQUIRED = ("description", "robots", "og:type", "og:title", "og:description",
            "og:url", "og:image", "og:site_name", "twitter:card",
            "twitter:title", "twitter:description", "twitter:image")


class Head(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.canonical = []
        self.titles = []
        self.structured = []
        self.capture = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            key = a.get("name") or a.get("property")
            if key:
                self.meta.setdefault(key.lower(), []).append(a.get("content", ""))
        elif tag == "link" and a.get("rel", "").lower() == "canonical":
            self.canonical.append(a.get("href", ""))
        elif tag == "title":
            self.capture = "title"
            self.titles.append("")
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self.capture = "schema"
            self.structured.append("")

    def handle_endtag(self, tag):
        if tag == "title" and self.capture == "title":
            self.capture = None
        if tag == "script" and self.capture == "schema":
            self.capture = None

    def handle_data(self, data):
        if self.capture == "title":
            self.titles[-1] += data
        if self.capture == "schema":
            self.structured[-1] += data


errors = []
canonicals = set()
titles = set()
descriptions = set()


def check(condition, message):
    if not condition:
        errors.append(message)


for page in sorted(ROOT.glob("*.html")):
    raw = page.read_text(encoding="utf-8")
    match = re.search(r"</head\s*>", raw, re.I)
    if not match:
        errors.append(f"{page.name}: missing </head>")
        continue
    h = Head()
    h.feed(raw[:match.end()])
    p = page.name
    check(len(h.titles) == 1 and bool(h.titles[0].strip()), f"{p}: empty or duplicate title")
    if h.titles:
        title = h.titles[0].strip()
        check(title not in titles, f"{p}: duplicate page title")
        titles.add(title)
    for key in REQUIRED:
        values = h.meta.get(key, [])
        check(len(values) == 1 and bool(values[0].strip()), f"{p}: missing/duplicate {key}")
    desc = h.meta.get("description", [""])[0]
    check(desc not in descriptions, f"{p}: duplicate description")
    descriptions.add(desc)
    check(len(h.canonical) == 1, f"{p}: missing/duplicate canonical")
    if h.canonical:
        url = h.canonical[0]
        parts = urlsplit(url)
        expected = {ORIGIN + "/"} if p == "index.html" else {ORIGIN + "/" + p, ORIGIN + "/" + page.stem}
        check(url in expected and not parts.query and not parts.fragment, f"{p}: unexpected canonical {url}")
        check(url not in canonicals, f"{p}: duplicate canonical")
        canonicals.add(url)
        check(h.meta.get("og:url", [""])[0] == url, f"{p}: og:url differs from canonical")
    robots = h.meta.get("robots", [""])[0].lower()
    check("noindex" not in robots and "nofollow" not in robots, f"{p}: unintentionally blocked")
    for field in ("og:image", "twitter:image"):
        value = h.meta.get(field, [""])[0]
        parsed = urlsplit(value)
        check(parsed.scheme == "https" and bool(parsed.netloc), f"{p}: {field} must be an HTTPS URL")
        if parsed.netloc == DOMAIN:
            check((ROOT / unquote(parsed.path.lstrip("/"))).is_file(), f"{p}: missing local {field} asset")
    check(bool(h.structured), f"{p}: no JSON-LD found")
    for i, raw_json in enumerate(h.structured, 1):
        try:
            json.loads(raw_json)
        except ValueError as error:
            errors.append(f"{p}: invalid JSON-LD #{i}: {error}")

try:
    sitemap = ET.parse(ROOT / "sitemap.xml")
    locations = [x.text.strip() for x in sitemap.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc") if x.text]
    check(len(locations) == len(set(locations)), "sitemap.xml: duplicate locations")
    check(set(locations) == canonicals, f"sitemap.xml: missing {canonicals - set(locations)}; unexpected {set(locations) - canonicals}")
except (OSError, ET.ParseError) as error:
    errors.append(f"sitemap.xml: {error}")
try:
    robots = (ROOT / "robots.txt").read_text(encoding="utf-8")
    check(f"Sitemap: {ORIGIN}/sitemap.xml" in robots, "robots.txt: missing canonical sitemap URL")
    check(not re.search(r"^\s*Disallow:\s*/\s*$", robots, re.M | re.I), "robots.txt: blocks entire site")
except OSError as error:
    errors.append(f"robots.txt: {error}")

if errors:
    raise SystemExit("SEO regression check failed:\n- " + "\n- ".join(errors))
print(f"SEO regression check passed for {len(canonicals)} canonical HTML pages.")
