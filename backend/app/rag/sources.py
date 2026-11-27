"""Allowlisted, rights-scoped public text ingestion. Never used on the chat request path."""
import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

REGISTRY = Path(__file__).with_name("sources.json")
AGENT = "AttuneKnowledgeBot"
HOSTS = {"www.nimh.nih.gov", "www.cdc.gov", "medlineplus.gov", "wsearch.nlm.nih.gov", "www.nhs.uk",
         "pmc.ncbi.nlm.nih.gov", "www.ebi.ac.uk", "www.nice.org.uk", "www.who.int", "chadd.org"}


def now():
    return datetime.now(UTC).isoformat()


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8-sig"))


class Fetcher:
    def __init__(self, client):
        self.client = client
        self.robots = {}
        self.last = {}

    def fetch(self, url, *, allowed_urls=None):
        for _ in range(4):
            if allowed_urls is not None and url not in allowed_urls:
                raise ValueError("destination_not_approved")
            target = urlsplit(url)
            if target.scheme != "https" or target.netloc not in HOSTS:
                raise ValueError("destination_not_approved")
            origin = "https://" + target.netloc
            if origin not in self.robots:
                response = self.client.get(origin + "/robots.txt")
                if response.status_code not in {200, 404, 410}:
                    raise ValueError("robots_unavailable")
                parser = RobotFileParser()
                parser.parse(response.text.splitlines() if response.status_code == 200 else [])
                self.robots[origin] = parser
                self.last[origin] = time.monotonic()
            rules = self.robots[origin]
            if not rules.can_fetch(AGENT, url):
                raise ValueError("robots_disallowed")
            rate = rules.request_rate(AGENT)
            delay = max(1.2, rules.crawl_delay(AGENT) or 0, rate.seconds/rate.requests if rate else 0)
            time.sleep(max(0, delay - (time.monotonic() - self.last[origin])))
            self.last[origin] = time.monotonic()
            with self.client.stream("GET", url) as res:
                if res.is_redirect:
                    url = urljoin(url, res.headers["location"])
                    continue
                res.raise_for_status()
                parts = bytearray()
                for part in res.iter_bytes():
                    parts.extend(part)
                    if len(parts) > 6_000_000:
                        raise ValueError("source_too_large")
                return bytes(parts), url
        raise ValueError("redirect_limit")


def extract(source, data, resolved):
    import trafilatura
    from bs4 import BeautifulSoup

    kind = source["kind"]
    soup = BeautifulSoup(data, "xml" if kind in {"medline", "pmc"} else "html.parser")
    pub = updated = ""
    credit = source["org"]
    url = source["url"]
    if kind == "medline":
        entry = next((d for d in soup.find_all("document") if d.get("url") == url), None)
        if entry is None:
            raise ValueError("topic_missing_in_feed")
        title = BeautifulSoup(entry.find("content", attrs={"name": "title"}).get_text(), "html.parser").get_text()
        summary = entry.find("content", attrs={"name": "FullSummary"})
        soup = BeautifulSoup(summary.get_text(), "html.parser")
    elif kind == "pmc":
        license_node = soup.find("license")
        if license_node is None or not ("/licenses/by/" in str(license_node) or "Creative Commons Attribution License (CC BY)" in license_node.get_text(" ", strip=True)):
            raise ValueError("cc_by_license_unverified")
        title = soup.find("article-title").get_text(" ", strip=True)
        authors = [v.get_text(strip=True) for v in soup.select("contrib surname")]
        credit = (", ".join(authors) + " — CC BY")[:500]
        date = soup.find("pub-date")
        pub = date.get_text("-", strip=True) if date else ""
        soup = soup.find("body")
        if soup is None:
            raise ValueError("article_body_unavailable")
        for tag in soup.select("table-wrap, fig, supplementary-material, ref-list"):
            tag.decompose()
    else:
        url = resolved
        if not soup.title:
            raise ValueError("no_article_title")
        title = (soup.find("h1") or soup.title).get_text(" ", strip=True)
        for attr, key in (("article:published_time", "published"), ("article:modified_time", "updated")):
            meta = soup.find("meta", property=attr)
            if meta and key == "published":
                pub = meta.get("content", "")
            elif meta:
                updated = meta.get("content", "")
        canonical = soup.find("link", rel="canonical")
        if canonical:
            candidate = urljoin(resolved, canonical.get("href", ""))
            if urlsplit(candidate).netloc == urlsplit(resolved).netloc and candidate.startswith("https://"):
                url = candidate
        for tag in soup.select("nav,header,footer,aside,form,script,style,figure,iframe,.cookie-banner,.advertisement"):
            tag.decompose()
        main = soup.find("article") or soup.find("main") or soup
        clean = trafilatura.extract(str(main), output_format="xml", include_comments=False,
                                    include_tables=False, include_links=False, favor_precision=True)
        soup = BeautifulSoup(clean, "xml") if clean else main
    sections, seen = [], set()
    heading = title
    for tag in soup.find_all(["head", "title", "h2", "h3", "p", "li", "item"]):
        value = " ".join(tag.stripped_strings)
        if tag.name in {"title", "head", "h2", "h3"}:
            heading = value or title
        elif value and value not in seen and not tag.find(["p", "li", "item"]):
            if re.search(r"ignore (?:all |previous |system )*instructions|<\|im_start\|>", value, re.I):
                continue
            seen.add(value)
            if not sections or sections[-1][0] != heading:
                sections.append([heading, []])
            sections[-1][1].append(value)
    if not sections:
        raise ValueError("no_reusable_text")
    meta = {"doc_id": source["id"], "org": source["org"], "title": title, "url": url, "credit": credit,
            "published": pub, "updated": updated, "retrieved": now()}
    meta["hash"] = digest(json.dumps([title, sections, url, credit, pub, updated], ensure_ascii=False))
    return {"meta": meta, "sections": sections}


def collect(previous):
    documents, outcomes = {}, {}
    with httpx.Client(timeout=20, headers={"User-Agent": AGENT + "/1.0"}, follow_redirects=False) as client:
        fetcher = Fetcher(client)
        for source in registry():
            key = source["id"]
            if source["kind"] == "permission":
                outcomes[key] = "permission_required"
                continue
            try:
                data, url = fetcher.fetch(source.get("feed", source["url"]))
                documents[key] = extract(source, data, url)
                outcomes[key] = "fetched"
            except Exception as exc:
                outcomes[key] = ("http_" + str(exc.response.status_code) if isinstance(exc, httpx.HTTPStatusError)
                                 else str(exc)[:100] if isinstance(exc, ValueError) else type(exc).__name__)
                if key in previous and outcomes[key] not in {"robots_disallowed", "cc_by_license_unverified"}:
                    documents[key] = previous[key]
    return documents, outcomes

