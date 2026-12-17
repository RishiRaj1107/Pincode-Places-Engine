"""Best-effort published business email discovery (no email guessing).

Only public HTTPS websites, pinned DNS, TLS verification, restricted redirects,
robots checks, response limits, and timeouts. Never sends a user's API key.
"""
import asyncio
import ipaddress
import logging
import re
import socket
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin
from urllib.robotparser import RobotFileParser

import httpx

from app.services.contact_rows import clean_email

logger = logging.getLogger(__name__)
AGENT = "PincodePlacesContact/1.0"
MAX_BYTES = 1024 * 1024
SKIP_DOMAINS = ("instagram.com", "facebook.com", "fb.com", "zomato.com",
                "swiggy.com", "justdial.com", "wa.me", "whatsapp.com",
                "maps.google.com", "maps.app.goo.gl", "google.com", "linktr.ee",
                "practo.com", "magicpin.in")
REDIRECTS = {301, 302, 303, 307, 308}
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def _url(value: str) -> httpx.URL:
    if len(value) > 2048:
        raise ValueError("URL too long")
    url = httpx.URL(value)
    if (url.scheme != "https" or not url.host or url.port not in (None, 443)
            or url.userinfo or "%" in url.host or "." not in url.host):
        raise ValueError("Only public HTTPS website URLs are supported")
    return url.copy_with(query=None, fragment=None)


def _skip(url: httpx.URL) -> bool:
    host = url.host.lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in SKIP_DOMAINS)


def _same_site(a: httpx.URL, b: httpx.URL) -> bool:
    # Permit only exact host or the ordinary www/non-www counterpart.
    return a.host.lower().rstrip(".").removeprefix("www.") == b.host.lower().rstrip(".").removeprefix("www.")


def _public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_loopback


async def _resolve(host: str) -> str:
    addresses = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    candidates = {entry[4][0] for entry in addresses}
    if not candidates or not all(_public_ip(s) for s in candidates):
        raise ValueError("Non-public website address")
    ipv4 = sorted(s for s in candidates if ipaddress.ip_address(s).version == 4)
    if not ipv4:
        raise ValueError("No public IPv4 address")
    return ipv4[0]


async def _fetch(url: httpx.URL, ip: str) -> tuple[int, str]:
    # Redirects are never followed by the HTTP client itself.
    async with httpx.AsyncClient(timeout=4.0, trust_env=False, follow_redirects=False) as client:
        async with client.stream(
            "GET", url.copy_with(host=ip),
            headers={"Host": url.host, "User-Agent": AGENT,
                     "Accept": "text/html,text/plain,application/xhtml+xml", "Accept-Encoding": "identity"},
            extensions={"sni_hostname": url.host},
        ) as response:
            status = response.status_code
            logger.debug("Website response %s: HTTP %d", url.host, status)
            if status in REDIRECTS:
                return status, response.headers.get("location", "")
            if status != 200:
                return status, ""
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                logger.debug("Skipped encoded website response")
                return 422, ""
            ctype = response.headers.get("content-type", "").lower()
            if not any(ctype.startswith(x) for x in ("text/html", "text/plain", "application/xhtml+xml")):
                logger.debug("Skipped unsupported website content type")
                return 422, ""
            chunks = bytearray()
            async for chunk in response.aiter_raw(chunk_size=8192):
                chunks.extend(chunk)
                if len(chunks) > MAX_BYTES:
                    logger.debug("Website response exceeds size limit")
                    return 413, ""
            return status, chunks.decode("utf-8", errors="replace")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.emails = []
        self.text_emails = []
        self.contacts = []
        self._ignored = []
        self._hidden_tags = {"script", "style", "template", "noscript"}

    def _add(self, value, target):
        email = clean_email(value)
        if email and email.casefold() not in {e.casefold() for e in target}:
            target.append(email)

    def handle_starttag(self, tag, attrs):
        if tag in self._hidden_tags:
            self._ignored.append(tag)
            return
        if self._ignored or tag != "a":
            return
        href = dict(attrs).get("href") or ""
        if href.lower().startswith("mailto:"):
            for value in unquote(href[7:].split("?", 1)[0]).split(","):
                self._add(value, self.emails)
        elif any(word in href.lower() for word in ("contact", "get-in-touch", "getintouch")):
            self.contacts.append(href)

    def handle_endtag(self, tag):
        if self._ignored and self._ignored[-1] == tag:
            self._ignored.pop()

    def handle_data(self, data):
        if not self._ignored:
            for email in EMAIL_PATTERN.findall(data):
                self._add(email, self.text_emails)


def _links(html: str) -> _Links:
    p = _Links()
    p.feed(html)
    p.close()
    # Prefer explicit clickable business contact links to text matches.
    for email in p.text_emails:
        p._add(email, p.emails)
    return p


async def find_website_email(website: str) -> tuple[str, str] | None:
    """Return a published email and the source URL, or None."""
    try:
        async with asyncio.timeout(10):
            # Provider may list a legacy HTTP link; try HTTPS only.
            if website.lower().startswith("http://"):
                website = "https://" + website[7:]
            start = _url(website)
            if _skip(start):
                return None

            ips = {}
            rules_by_host = {}

            async def request(url):
                if url.host not in ips:
                    ips[url.host] = await _resolve(url.host)
                return await _fetch(url, ips[url.host])

            def redirect(url, location):
                try:
                    target = _url(urljoin(str(url), location))
                    if location and _same_site(start, target) and not _skip(target):
                        return target
                except (ValueError, httpx.InvalidURL):
                    pass
                logger.debug("Skipped unsafe or unrelated redirect")
                return None

            async def rules_for(url):
                if url.host in rules_by_host:
                    return rules_by_host[url.host]
                rurl = url.copy_with(path="/robots.txt")
                for _ in range(3):
                    status, text = await request(rurl)
                    if status in REDIRECTS:
                        target = redirect(rurl, text)
                        if target is None:
                            break
                        rurl = target
                        continue
                    rules = RobotFileParser()
                    if status == 200:
                        rules.parse(text.splitlines())
                    elif status in (404, 410):
                        rules.parse([])
                    else:
                        logger.debug("Robots unavailable: HTTP %d", status)
                        break
                    if rules.crawl_delay(AGENT) or rules.request_rate(AGENT):
                        logger.debug("Skipped website with crawl restrictions")
                        break
                    rules_by_host[url.host] = rules
                    return rules
                rules_by_host[url.host] = None
                return None

            async def page(url):
                for _ in range(3):
                    rules = await rules_for(url)
                    if rules is None or not rules.can_fetch(AGENT, str(url)):
                        logger.debug("Website access not permitted or unknown")
                        return None
                    status, html = await request(url)
                    if status in REDIRECTS:
                        target = redirect(url, html)
                        if target is None:
                            return None
                        url = target
                        continue
                    if status == 200:
                        return url, _links(html)
                    logger.debug("Page unavailable: HTTP %d", status)
                    return None
                return None

            result = await page(start)
            if result is None:
                return None
            actual, links = result
            if links.emails:
                return links.emails[0], str(actual)

            # Follow one linked contact page, if present; otherwise try a
            # standard contact URL. Every request still checks robots.txt.
            candidates = links.contacts or ["/contact", "/contact-us"]
            checked = {str(actual)}
            count = 0
            for href in candidates:
                try:
                    candidate = _url(urljoin(str(actual), href))
                except (ValueError, httpx.InvalidURL):
                    continue
                if not _same_site(start, candidate) or str(candidate) in checked or _skip(candidate):
                    continue
                checked.add(str(candidate))
                count += 1
                contact = await page(candidate)
                if contact and contact[1].emails:
                    return contact[1].emails[0], str(contact[0])
                if count >= 2:
                    break
            logger.debug("No published email found")
    except (TimeoutError, OSError, ValueError, httpx.HTTPError, httpx.InvalidURL) as exc:
        logger.debug("Website lookup ended: %s", type(exc).__name__)
    return None


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Test a public business website without using Google API calls.")
    parser.add_argument("website")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    logger.setLevel(logging.DEBUG)
    print(asyncio.run(find_website_email(args.website)))
