"""Best-effort, opt-in discovery of explicitly published business mailto links.

Never sends the user's Google API key. HTTPS only, public DNS addresses only,
DNS pinned for the actual connection, no redirects, no proxies, strict sizes
and timeouts. Not an email-verification service.
"""
import asyncio
import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin
from urllib.robotparser import RobotFileParser

import httpx

from app.services.contact_rows import clean_email

AGENT = "PincodePlacesContact/1.0"
MAX_BYTES = 256 * 1024


def _url(value: str) -> httpx.URL:
    if len(value) > 2048:
        raise ValueError("URL too long")
    url = httpx.URL(value)
    if (url.scheme != "https" or not url.host or url.port not in (None, 443)
            or url.userinfo or "%" in url.host or "." not in url.host):
        raise ValueError("Only public HTTPS website URLs are supported")
    # Drop query strings/fragments; never follow arbitrary query endpoints.
    return url.copy_with(query=None, fragment=None)


def _public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_loopback


async def _resolve(host: str) -> str:
    addresses = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    candidates = {entry[4][0] for entry in addresses}
    if not candidates or not all(_public_ip(s) for s in candidates):
        raise ValueError("Non-public website address")
    # Use IPv4 only to avoid IPv6 transition/tunnelling address ranges.
    ipv4 = sorted(s for s in candidates if ipaddress.ip_address(s).version == 4)
    if not ipv4:
        raise ValueError("No public IPv4 address")
    return ipv4[0]


async def _fetch(url: httpx.URL, ip: str) -> tuple[int, str]:
    # Connecting by validated IP prevents DNS changes between check and connect.
    # Host and TLS SNI retain the original hostname (certificate verification on).
    async with httpx.AsyncClient(timeout=3.0, trust_env=False, follow_redirects=False) as client:
        async with client.stream(
            "GET", url.copy_with(host=ip),
            headers={"Host": url.host, "User-Agent": AGENT,
                     "Accept": "text/html,text/plain", "Accept-Encoding": "identity"},
            extensions={"sni_hostname": url.host},
        ) as response:
            status = response.status_code
            if status != 200:
                return status, ""
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                return 422, ""
            ctype = response.headers.get("content-type", "").lower()
            if not any(ctype.startswith(x) for x in ("text/html", "text/plain", "application/xhtml+xml")):
                return 422, ""
            chunks = bytearray()
            async for chunk in response.aiter_raw(chunk_size=8192):
                chunks.extend(chunk)
                if len(chunks) > MAX_BYTES:
                    return 413, ""
            return status, chunks.decode("utf-8", errors="replace")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.emails = []
        self.contacts = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = dict(attrs).get("href") or ""
        if href.lower().startswith("mailto:"):
            for value in unquote(href[7:].split("?", 1)[0]).split(","):
                email = clean_email(value)
                if email and email not in self.emails:
                    self.emails.append(email)
        elif any(token in href.lower() for token in ("contact", "get-in-touch", "getintouch")):
            self.contacts.append(href)


def _links(html: str) -> _Links:
    p = _Links()
    p.feed(html)
    return p


async def find_website_email(website: str) -> tuple[str, str] | None:
    """Returns a published address and its page URL, or None. No email guessed."""
    try:
        async with asyncio.timeout(6):
            url = _url(website)
            ip = await _resolve(url.host)
            origin = url.copy_with(path="/")
            robots_url = origin.copy_with(path="/robots.txt")
            status, text = await _fetch(robots_url, ip)
            rules = RobotFileParser()
            if status == 200:
                rules.parse(text.splitlines())
            elif status in (404, 410):
                rules.parse([])
            else:
                # On uncertainty, do not crawl.
                return None
            if not rules.can_fetch(AGENT, str(url)):
                return None
            # Honor a site's crawl-delay by not performing automated discovery.
            if rules.crawl_delay(AGENT) or rules.request_rate(AGENT):
                return None
            status, html = await _fetch(url, ip)
            if status != 200:
                return None
            links = _links(html)
            if links.emails:
                return links.emails[0], str(url)
            for href in links.contacts:
                try:
                    page = _url(urljoin(str(url), href))
                except (ValueError, httpx.InvalidURL):
                    continue
                if page.host != url.host or page == url or not rules.can_fetch(AGENT, str(page)):
                    continue
                status, html = await _fetch(page, ip)
                if status == 200:
                    emails = _links(html).emails
                    if emails:
                        return emails[0], str(page)
                break  # at most one contact page
    except (TimeoutError, OSError, ValueError, httpx.HTTPError, httpx.InvalidURL):
        pass
    return None
