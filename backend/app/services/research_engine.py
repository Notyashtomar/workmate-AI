"""Public-source research.

A finding is included only when a source was actually retrieved. The engine
does not pad a company list to a requested number.
"""

from __future__ import annotations

import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from app.core.config import get_settings
from app.services.result import blank_result, fail, metric, table

USER_AGENT = "WorkmateAI/0.1 (research; local workspace)"
BLOCKED_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "noscript"}:
            self.skip += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if not self.skip:
            self.parts.append(data)


class _LinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href = ""
        self._capture = False
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag != "a":
            return
        attributes = dict(attrs)
        classes = attributes.get("class", "")
        if "result__a" in classes:
            self._href = attributes.get("href", "")
            self._capture = True
            self._text = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._capture:
            self.links.append((self._href, " ".join(self._text).strip()))
            self._capture = False

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._text.append(data.strip())


def assert_public_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only public http and https URLs can be fetched.")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are not allowed.")
    host = parsed.hostname
    if not host:
        raise ValueError("The URL has no host.")
    lowered = host.lower()
    if lowered in {"localhost", "metadata.google.internal"} or lowered.endswith(".local") or lowered.endswith(".internal"):
        raise ValueError("That host is not allowed.")
    try:
        addresses = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValueError(f"The host could not be resolved: {host}") from exc
    for info in addresses:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or any(ip in network for network in BLOCKED_NETWORKS):
            raise ValueError("Fetching private or local addresses is not allowed.")
    return url


def _decode_duckduckgo(href: str) -> str:
    if "uddg=" not in href:
        return href
    parsed = urlparse(href if href.startswith("http") else "https:" + href)
    values = parse_qs(parsed.query).get("uddg")
    return values[0] if values else href


def fetch_public(url: str) -> dict:
    current = assert_public_url(url)
    with httpx.Client(timeout=20, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(3):
            with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        break
                    current = assert_public_url(urljoin(current, location))
                    continue
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > 1_000_000:
                        break
                    chunks.append(chunk)
                content = b"".join(chunks)
                content_type = response.headers.get("content-type", "")
                return {"url": current, "status": response.status_code, "content_type": content_type, "content": content}
    raise ValueError("The URL redirected too many times.")


def html_to_text(content: bytes) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(content.decode("utf-8", errors="replace"))
    text = " ".join(part.strip() for part in parser.parts if part.strip())
    text = " ".join(text.split())
    return parser.title.strip(), text[:6000]


def search_tavily(query: str) -> list[dict]:
    settings = get_settings()
    if not settings.tavily_api_key:
        return []
    response = httpx.post(
        "https://api.tavily.com/search",
        json={"api_key": settings.tavily_api_key, "query": query, "max_results": 6},
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()
    results = []
    for item in payload.get("results") or []:
        if item.get("url"):
            results.append({"title": item.get("title") or item["url"], "url": item["url"], "snippet": item.get("content") or ""})
    return results


def search_duckduckgo(query: str) -> list[dict]:
    response = httpx.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        timeout=20,
        headers={"User-Agent": USER_AGENT},
    )
    response.raise_for_status()
    parser = _LinkExtractor()
    parser.feed(response.text)
    results = []
    for href, title in parser.links:
        url = _decode_duckduckgo(href)
        if url.startswith("http"):
            results.append({"title": title or url, "url": url, "snippet": ""})
        if len(results) >= 6:
            break
    return results


def search_web(query: str) -> tuple[list[dict], str]:
    settings = get_settings()
    if settings.tavily_api_key:
        return search_tavily(query), "Tavily"
    try:
        results = search_duckduckgo(query)
    except Exception as exc:
        raise RuntimeError(f"Public search failed ({exc}). Set TAVILY_API_KEY for a dedicated search API.") from exc
    return results, "DuckDuckGo HTML"


def investigate(question: str, source_urls: list[str] | None = None, search=search_web, fetch=fetch_public) -> dict:
    question = question.strip()
    if len(question) < 8:
        return fail("Research", "The research question is too short to search.")
    warnings = []
    provider = "supplied URLs"
    discovered: list[dict] = []
    if source_urls:
        discovered = [{"title": url, "url": url, "snippet": ""} for url in source_urls[:8]]
    else:
        try:
            discovered, provider = search(question)
        except Exception as exc:
            return fail("Research", f"No sources were retrieved. {exc} No citations were invented.")
    sources = []
    for item in discovered[:6]:
        try:
            fetched = fetch(item["url"])
        except Exception as exc:
            warnings.append(f"{item['url']}: {exc}")
            continue
        if fetched["status"] >= 400:
            warnings.append(f"{item['url']} returned HTTP {fetched['status']}.")
            continue
        title, text = html_to_text(fetched["content"]) if "html" in fetched["content_type"] or fetched["content"][:64].lstrip().startswith(b"<") else ("", fetched["content"].decode("utf-8", errors="replace")[:6000])
        snippet = (item.get("snippet") or text[:400]).strip()
        if not snippet:
            warnings.append(f"{item['url']} did not yield readable text.")
            continue
        sources.append({"title": title or item.get("title") or item["url"], "url": fetched["url"], "snippet": snippet[:700]})
    if not sources:
        result = fail("Research", "No readable public sources were retrieved, so no research report was generated.")
        result["warnings"] = warnings
        return result
    mentioned = []
    for source in sources:
        name = source["title"].split("|")[0].split(" - ")[0].strip()
        if name and name not in mentioned and len(name) < 120:
            mentioned.append(name)
    result = blank_result("Research digest")
    result["narrative"] = (
        f"Retrieved {len(sources)} public source(s) using {provider} for: {question}\n\n"
        "The notes below are excerpts, not an independently verified ranking. "
        f"{len(mentioned)} source title(s) were observed. The report was not padded to a requested count."
    )
    result["metrics"] = [metric("Sources retrieved", len(sources)), metric("Source titles observed", len(mentioned))]
    result["tables"] = [
        table("Sources", [{"title": source["title"], "url": source["url"], "excerpt": source["snippet"][:280]} for source in sources]),
        table("Names appearing in source titles", [{"name": name} for name in mentioned]),
    ]
    result["sources"] = sources
    result["methodology"] = [
        f"Search provider: {provider}.",
        "Pages were fetched over http or https after a private-address check.",
        "Excerpts are truncated page text. Claims that are not in an excerpt are not added.",
    ]
    result["assumptions"] = [
        "A name in a page title is evidence that the title contained that text, not that the organisation is a market leader.",
        "Source pages can be incomplete, biased, or out of date.",
    ]
    result["warnings"] = warnings
    result["signals"] = {"source_count": len(sources), "provider": provider}
    return result
