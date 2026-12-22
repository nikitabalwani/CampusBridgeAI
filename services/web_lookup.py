"""Lightweight, SSRF-safe public web & academic directory lookup for institutional CRM."""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests

from services.validators import clean_str, validate_http_url

logger = logging.getLogger(__name__)

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

EMAIL_TEXT_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,10}")
PHONE_TEXT_RE = re.compile(
    r"(?:(?:\+|00)\d{1,3}[\s\-]?)?(?:\(?\d{2,5}\)?[\s\-]?)?\d{3,5}[\s\-]?\d{3,6}"
)
IGNORED_EMAIL_DOMAINS = (
    "example.com",
    "sentry.io",
    "wixpress.com",
    "w3.org",
    "schema.org",
    "googleapis.com",
)
IGNORED_EMAIL_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")

SITE_CONTACT_KEYWORDS = (
    "placement",
    "tpo",
    "training",
    "contact",
    "faculty",
    "staff",
    "department",
    "leadership",
    "governance",
    "principal",
    "director",
    "dean",
    "about",
)

COMMON_INSTITUTION_PATHS = (
    "/contact-us",
    "/contact",
    "/placements",
    "/training-and-placement",
    "/placement-cell",
    "/faculty",
    "/leadership",
)


def is_safe_public_url(url: str) -> bool:
    """Validate URL scheme and verify hostname does not resolve to private/local IPs."""
    cleaned, err = validate_http_url(url, "URL")
    if err or not cleaned:
        return False

    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname in {"localhost", "127.0.0.1", "::1"}:
        return False

    try:
        ip_obj = ipaddress.ip_address(hostname)
        return ip_obj.is_global
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except OSError:
        return False

    for info in infos:
        addr = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(addr)
            if not ip_obj.is_global:
                return False
        except ValueError:
            return False
    return True


def _is_valid_contact_email(email: str) -> bool:
    low = email.strip().lower()
    if "@" not in low or any(low.endswith(ext) for ext in IGNORED_EMAIL_EXTS):
        return False
    domain = low.split("@", 1)[1]
    return not any(bad in domain for bad in IGNORED_EMAIL_DOMAINS)


def _is_valid_contact_phone(raw_phone: str) -> bool:
    cleaned = " ".join(raw_phone.split())
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) < 8 or len(digits) > 13:
        return False
    # Filter obvious year ranges like 2024-2025 or 1990-2026
    if re.fullmatch(r"(?:19|20)\d{2}[\s\-](?:19|20)\d{2}", cleaned):
        return False
    # Filter repeated single-digit placeholders
    if len(set(digits)) <= 2:
        return False
    # Must contain separator or + or >=10 digits so random 8-digit IDs are ignored
    if len(digits) < 10 and not any(ch in cleaned for ch in ("+", "-", "(", " ")):
        return False
    return True


def _snippet_around(text: str, start: int, end: int, radius: int = 75) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return " ".join(text[left:right].split())


class _PageExtractor(HTMLParser):
    """Extract readable text, mailto/tel links, and candidate subpage links from HTML."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe"}

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self._skip_depth = 0
        self.text_parts: list[str] = []
        self.emails: list[str] = []
        self.phones: list[str] = []
        self.sublinks: list[tuple[str, str]] = []
        self._current_href = ""
        self._current_link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in self.SKIP_TAGS:
            self._skip_depth += 1
            return

        if tag_l == "a":
            attr_map = dict(attrs)
            href = clean_str(attr_map.get("href"))
            self._current_href = href
            self._current_link_text = []
            low = href.lower()
            if low.startswith("mailto:"):
                addr = href.split(":", 1)[1].split("?")[0].strip()
                if _is_valid_contact_email(addr) and addr not in self.emails:
                    self.emails.append(addr)
            elif low.startswith("tel:"):
                num = href.split(":", 1)[1].split("?")[0].strip()
                if _is_valid_contact_phone(num) and num not in self.phones:
                    self.phones.append(num)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if tag_l == "a" and self._current_href:
            label = " ".join(self._current_link_text).strip()
            abs_url = urljoin(self.base_url, self._current_href)
            self.sublinks.append((abs_url, label))
            self._current_href = ""
            self._current_link_text = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        stripped = " ".join(data.split())
        if stripped:
            self.text_parts.append(stripped)
            if self._current_href:
                self._current_link_text.append(stripped)


class _DuckDuckGoParser(HTMLParser):
    """Extract result titles, snippets, and URLs from html.duckduckgo.com."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title_link = False
        self._in_snippet = False
        self._cur_href = ""
        self._cur_title: list[str] = []
        self._cur_snippet: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title_link = True
            self._cur_href = attr_map.get("href") or ""
            self._cur_title = []
        elif tag in {"a", "div", "span", "td"} and "result__snippet" in cls:
            self._in_snippet = True
            self._cur_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title_link:
            self._in_title_link = False
            raw_href = self._cur_href
            parsed = urlparse(raw_href)
            if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
                uddg = parse_qs(parsed.query).get("uddg", [""])[0]
                raw_href = unquote(uddg) if uddg else raw_href
            self.results.append(
                {
                    "title": " ".join(self._cur_title).strip(),
                    "uri": raw_href.strip(),
                    "snippet": "",
                }
            )
        elif self._in_snippet and tag in {"a", "div", "span", "td"}:
            self._in_snippet = False
            if self.results:
                self.results[-1]["snippet"] = " ".join(self._cur_snippet).strip()

    def handle_data(self, data: str) -> None:
        if self._in_title_link:
            self._cur_title.append(data.strip())
        elif self._in_snippet:
            self._cur_snippet.append(data.strip())


def _fetch_wikipedia_context(query: str) -> tuple[str, dict[str, str] | None]:
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": 1,
                "format": "json",
            },
            headers=REQUEST_HEADERS,
            timeout=6,
        )
        if resp.status_code != 200:
            return "", None
        hits = (resp.json().get("query") or {}).get("search") or []
        if not hits:
            return "", None
        title = hits[0]["title"]
        summary_resp = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{requests.utils.quote(title)}",
            headers=REQUEST_HEADERS,
            timeout=6,
        )
        if summary_resp.status_code != 200:
            return "", None
        s_json = summary_resp.json()
        extract = clean_str(s_json.get("extract"))
        page_url = clean_str(
            ((s_json.get("content_urls") or {}).get("desktop") or {}).get("page")
        )
        if not extract:
            return "", None
        source = {"title": f"Wikipedia: {title}", "uri": page_url} if page_url else None
        return f"Wikipedia Summary ({title}):\n{extract[:1500]}", source
    except Exception as exc:
        logger.debug("Wikipedia lookup failed for %s: %s", query, exc)
        return "", None


def _fetch_wikidata_official_website(query: str) -> str:
    """Resolve an institution's official website via Wikidata (P856)."""
    try:
        search_resp = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={
                "action": "wbsearchentities",
                "search": query,
                "language": "en",
                "limit": 3,
                "format": "json",
            },
            headers=REQUEST_HEADERS,
            timeout=6,
        )
        if search_resp.status_code != 200:
            return ""
        hits = search_resp.json().get("search") or []
        for hit in hits:
            entity_id = hit.get("id")
            if not entity_id:
                continue
            ent_resp = requests.get(
                "https://www.wikidata.org/w/api.php",
                params={
                    "action": "wbgetentities",
                    "ids": entity_id,
                    "props": "claims",
                    "format": "json",
                },
                headers=REQUEST_HEADERS,
                timeout=6,
            )
            if ent_resp.status_code != 200:
                continue
            claims = (
                (ent_resp.json().get("entities") or {})
                .get(entity_id, {})
                .get("claims", {})
            )
            for claim in claims.get("P856") or []:
                val = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if isinstance(val, str):
                    safe, err = validate_http_url(val, "Official Website")
                    if not err and safe:
                        return safe
        return ""
    except Exception as exc:
        logger.debug("Wikidata lookup failed for %s: %s", query, exc)
        return ""


def _fetch_openalex_institution_and_faculty(
    institution_name: str,
) -> dict[str, Any]:
    """Query free OpenAlex API for institution metadata and affiliated faculty/researchers."""
    result: dict[str, Any] = {
        "homepage_url": "",
        "city": "",
        "state": "",
        "faculty": [],
        "source": None,
    }
    try:
        resp = requests.get(
            "https://api.openalex.org/institutions",
            params={"search": institution_name, "per-page": 1},
            headers=REQUEST_HEADERS,
            timeout=6,
        )
        if resp.status_code != 200:
            return result
        inst_hits = resp.json().get("results") or []
        if not inst_hits:
            return result
        inst = inst_hits[0]
        inst_id = (inst.get("id") or "").rsplit("/", 1)[-1]
        homepage, url_err = validate_http_url(inst.get("homepage_url"), "Homepage")
        geo = inst.get("geo") or {}
        result["homepage_url"] = "" if url_err else homepage
        result["city"] = clean_str(geo.get("city"))
        result["state"] = clean_str(geo.get("region"))
        if inst_id:
            result["source"] = {
                "title": f"OpenAlex: {inst.get('display_name', institution_name)}",
                "uri": f"https://openalex.org/institutions/{inst_id}",
            }
            authors_resp = requests.get(
                "https://api.openalex.org/authors",
                params={
                    "filter": f"last_known_institutions.id:{inst_id}",
                    "sort": "cited_by_count:desc",
                    "per-page": 6,
                },
                headers=REQUEST_HEADERS,
                timeout=6,
            )
            if authors_resp.status_code == 200:
                for auth in authors_resp.json().get("results") or []:
                    name = clean_str(auth.get("display_name"))
                    topics = auth.get("topics") or []
                    dept = ""
                    if topics and isinstance(topics[0], dict):
                        dept = clean_str((topics[0].get("field") or {}).get("display_name"))
                    if name:
                        result["faculty"].append(
                            {
                                "full_name": name,
                                "designation": "Professor",
                                "department": dept,
                            }
                        )
        return result
    except Exception as exc:
        logger.debug("OpenAlex lookup failed for %s: %s", institution_name, exc)
        return result


def _search_duckduckgo(query: str, limit: int = 5) -> list[dict[str, str]]:
    for endpoint, use_post in (
        ("https://html.duckduckgo.com/html/", True),
        ("https://lite.duckduckgo.com/lite/", True),
    ):
        try:
            resp = (
                requests.post(
                    endpoint, data={"q": query}, headers=REQUEST_HEADERS, timeout=8
                )
                if use_post
                else requests.get(
                    endpoint, params={"q": query}, headers=REQUEST_HEADERS, timeout=8
                )
            )
            if resp.status_code != 200:
                continue
            parser = _DuckDuckGoParser()
            parser.feed(resp.text)
            clean_results: list[dict[str, str]] = []
            for item in parser.results:
                uri, err = validate_http_url(item.get("uri"), "Result URL")
                if not err and uri:
                    item["uri"] = uri
                    clean_results.append(item)
                if len(clean_results) >= limit:
                    break
            if clean_results:
                return clean_results
        except Exception as exc:
            logger.debug("DuckDuckGo search failed at %s for %s: %s", endpoint, query, exc)
    return []


def _fetch_page_summary(url: str, max_chars: int = 3500) -> dict[str, Any] | None:
    if not is_safe_public_url(url):
        return None
    try:
        resp = requests.get(url, headers=REQUEST_HEADERS, timeout=6, stream=True)
        if resp.status_code != 200:
            return None
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            return None
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=16384):
            chunks.append(chunk)
            total += len(chunk)
            if total >= 450_000:
                break
        html = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
        parser = _PageExtractor(url)
        parser.feed(html)

        # Scan FULL extracted text (including footer!) before truncating body text
        full_text = " ".join(parser.text_parts)

        emails_with_ctx: list[dict[str, str]] = []
        seen_emails: set[str] = set()
        for addr in parser.emails:
            low = addr.lower()
            if low not in seen_emails and _is_valid_contact_email(addr):
                seen_emails.add(low)
                emails_with_ctx.append({"value": addr, "context": f"mailto link on {url}", "source": url})
        for match in EMAIL_TEXT_RE.finditer(full_text):
            addr = match.group(0)
            low = addr.lower()
            if low not in seen_emails and _is_valid_contact_email(addr):
                seen_emails.add(low)
                emails_with_ctx.append(
                    {
                        "value": addr,
                        "context": _snippet_around(full_text, match.start(), match.end()),
                        "source": url,
                    }
                )

        phones_with_ctx: list[dict[str, str]] = []
        seen_digits: set[str] = set()
        for num in parser.phones:
            digits = re.sub(r"\D", "", num)
            if digits not in seen_digits and _is_valid_contact_phone(num):
                seen_digits.add(digits)
                phones_with_ctx.append({"value": num, "context": f"tel link on {url}", "source": url})
        for match in PHONE_TEXT_RE.finditer(full_text):
            num = " ".join(match.group(0).split())
            digits = re.sub(r"\D", "", num)
            if digits not in seen_digits and _is_valid_contact_phone(num):
                seen_digits.add(digits)
                phones_with_ctx.append(
                    {
                        "value": num,
                        "context": _snippet_around(full_text, match.start(), match.end()),
                        "source": url,
                    }
                )

        # Keep head + tail of full_text so footer contact blocks are preserved in prompt
        if len(full_text) > max_chars:
            half = max_chars // 2
            excerpt = full_text[:half] + "\n...\n" + full_text[-half:]
        else:
            excerpt = full_text

        return {
            "url": url,
            "text": excerpt,
            "emails": emails_with_ctx[:15],
            "phones": phones_with_ctx[:15],
            "sublinks": parser.sublinks,
        }
    except Exception as exc:
        logger.debug("Page fetch failed for %s: %s", url, exc)
        return None


def _format_page_section(page: dict[str, Any]) -> str:
    lines = [f"Fetched Page ({page['url']}):"]
    if page.get("emails"):
        lines.append(
            "Emails extracted:\n"
            + "\n".join(f"  - {e['value']} | Context: {e['context']}" for e in page["emails"][:8])
        )
    if page.get("phones"):
        lines.append(
            "Phones extracted:\n"
            + "\n".join(f"  - {p['value']} | Context: {p['context']}" for p in page["phones"][:8])
        )
    lines.append(page.get("text", ""))
    return "\n".join(lines)


def _crawl_official_site(
    website_url: str,
    contact_name: str = "",
    max_subpages: int = 5,
) -> dict[str, Any]:
    """Crawl homepage, discovered contact/placement/faculty subpages, and standard paths."""
    safe_root, err = validate_http_url(website_url, "Website")
    if err or not safe_root:
        return {"sections": [], "sources": [], "emails": [], "phones": []}

    root_page = _fetch_page_summary(safe_root)
    if not root_page:
        return {"sections": [], "sources": [], "emails": [], "phones": []}

    sections = [_format_page_section(root_page)]
    sources = [{"title": f"Official Website ({urlparse(safe_root).netloc})", "uri": safe_root}]
    all_emails = list(root_page.get("emails") or [])
    all_phones = list(root_page.get("phones") or [])

    parsed_root = urlparse(safe_root)
    root_origin = f"{parsed_root.scheme}://{parsed_root.netloc}"
    root_host = parsed_root.netloc.lower().lstrip("www.")
    name_tokens = [t.lower() for t in clean_str(contact_name).split() if len(t) >= 3]

    scored_sublinks: list[tuple[int, str, str]] = []
    seen_urls = {safe_root.rstrip("/")}

    for abs_url, label in root_page.get("sublinks") or []:
        safe_sub, sub_err = validate_http_url(abs_url, "Subpage")
        if sub_err or not safe_sub:
            continue
        parsed_sub = urlparse(safe_sub)
        sub_host = parsed_sub.netloc.lower().lstrip("www.")
        if sub_host != root_host:
            continue
        norm = safe_sub.split("#")[0].rstrip("/")
        if norm in seen_urls or any(
            norm.lower().endswith(ext)
            for ext in (".pdf", ".jpg", ".jpeg", ".png", ".zip", ".doc", ".docx")
        ):
            continue

        combined = f"{parsed_sub.path} {label}".lower()
        score = 0
        for kw in SITE_CONTACT_KEYWORDS:
            if kw in combined:
                score += 3 if kw in ("placement", "tpo", "faculty", "contact") else 1
        for tok in name_tokens:
            if tok in combined:
                score += 5
        if score > 0:
            seen_urls.add(norm)
            scored_sublinks.append((score, norm, label or norm))

    scored_sublinks.sort(key=lambda item: item[0], reverse=True)
    candidate_urls: list[tuple[str, str]] = [
        (sub_url, label) for _, sub_url, label in scored_sublinks[:max_subpages]
    ]

    # Supplement with common official subpaths if fewer than max_subpages found
    for path in COMMON_INSTITUTION_PATHS:
        if len(candidate_urls) >= max_subpages:
            break
        probe_url = f"{root_origin}{path}"
        if probe_url.rstrip("/") not in seen_urls:
            seen_urls.add(probe_url.rstrip("/"))
            candidate_urls.append((probe_url, path.strip("/").replace("-", " ").title()))

    for sub_url, label in candidate_urls[:max_subpages]:
        sub_page = _fetch_page_summary(sub_url, max_chars=3000)
        if sub_page and sub_page.get("text"):
            sections.append(_format_page_section(sub_page))
            sources.append({"title": label[:80], "uri": sub_url})
            all_emails.extend(sub_page.get("emails") or [])
            all_phones.extend(sub_page.get("phones") or [])

    return {
        "sections": sections,
        "sources": sources,
        "emails": all_emails,
        "phones": all_phones,
    }


def gather_public_web_context(
    query: str,
    website_url: str = "",
    contact_name: str = "",
) -> dict[str, Any]:
    """Gather public web snippets, official site contacts, academic faculty, and source URLs."""
    sections: list[str] = []
    sources: list[dict[str, str]] = []
    seen_uris: set[str] = set()
    extracted_emails: list[dict[str, str]] = []
    extracted_phones: list[dict[str, str]] = []

    def _add_source(title: str, uri: str) -> None:
        safe, err = validate_http_url(uri, "Source")
        if not err and safe and safe not in seen_uris:
            seen_uris.add(safe)
            sources.append({"title": title or safe, "uri": safe})

    wiki_text, wiki_src = _fetch_wikipedia_context(query)
    if wiki_text:
        sections.append(wiki_text)
    if wiki_src:
        _add_source(wiki_src["title"], wiki_src["uri"])

    openalex = _fetch_openalex_institution_and_faculty(query)
    if openalex.get("source"):
        _add_source(openalex["source"]["title"], openalex["source"]["uri"])
    if openalex.get("faculty"):
        faculty_lines = [
            f"- {f['full_name']} ({f['designation']}"
            + (f", {f['department']}" if f.get("department") else "")
            + ")"
            for f in openalex["faculty"]
        ]
        sections.append(
            "OpenAlex Affiliated Professors/Researchers:\n" + "\n".join(faculty_lines)
        )

    resolved_website = (
        clean_str(website_url)
        or openalex.get("homepage_url", "")
        or _fetch_wikidata_official_website(query)
    )

    if resolved_website:
        crawled = _crawl_official_site(
            resolved_website, contact_name=contact_name, max_subpages=5
        )
        sections.extend(crawled["sections"])
        for src in crawled["sources"]:
            _add_source(src["title"], src["uri"])
        extracted_emails.extend(crawled["emails"])
        extracted_phones.extend(crawled["phones"])

    ddg_query = (
        f"{query} {contact_name} faculty contact email phone"
        if clean_str(contact_name)
        else f"{query} official website contact placement"
    )
    search_hits = _search_duckduckgo(ddg_query, limit=5)
    if search_hits:
        snippet_lines = []
        for hit in search_hits:
            _add_source(hit["title"], hit["uri"])
            snippet_lines.append(
                f"- {hit['title']} ({hit['uri']}): {hit.get('snippet', '')}"
            )
        sections.append("Web Search Results:\n" + "\n".join(snippet_lines))

        if not resolved_website:
            preferred = sorted(
                search_hits,
                key=lambda h: (
                    0
                    if any(
                        ext in urlparse(h["uri"]).netloc.lower()
                        for ext in (".edu", ".ac.", ".org")
                    )
                    else 1
                ),
            )
            for hit in preferred[:2]:
                page = _fetch_page_summary(hit["uri"])
                if page and page["text"]:
                    sections.append(_format_page_section(page))
                    extracted_emails.extend(page.get("emails") or [])
                    extracted_phones.extend(page.get("phones") or [])
                    break

    # Deduplicate extracted emails and phones across pages
    dedup_emails: list[dict[str, str]] = []
    seen_e: set[str] = set()
    for item in extracted_emails:
        low = item["value"].lower()
        if low not in seen_e:
            seen_e.add(low)
            dedup_emails.append(item)

    dedup_phones: list[dict[str, str]] = []
    seen_p: set[str] = set()
    for item in extracted_phones:
        digits = re.sub(r"\D", "", item["value"])
        if digits not in seen_p:
            seen_p.add(digits)
            dedup_phones.append(item)

    return {
        "context_text": "\n\n".join(sections),
        "sources": sources[:8],
        "extracted_emails": dedup_emails[:10],
        "extracted_phones": dedup_phones[:10],
        "openalex_faculty": openalex.get("faculty", []),
        "resolved_website": resolved_website,
    }
