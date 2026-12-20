"""Fetch a public web page for the knowledge base, safely.

Server-side request forgery protection: only http(s) on the standard ports, no credentials in the
URL, and every address the hostname resolves to must be public (no private, loopback, link-local,
cloud-metadata or reserved ranges). The connection is made to the address that was checked (the
Host header and TLS name stay the original hostname), so DNS cannot change the answer between the
check and the request. Redirects are followed by hand, at most 3, each one checked again.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from supportai.knowledge.parsing import ParseError

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 3
USER_AGENT = "SupportAI-KnowledgeBot/1.0 (+imports pages added by workspace staff)"
HTML_TYPES = ("text/html", "application/xhtml+xml")

Resolver = Callable[[str, int], Awaitable[list[str]]]


@dataclass(slots=True)
class FetchedPage:
    url: str  # final URL after redirects
    html: str


class UnsafeUrl(ParseError):
    pass


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ParseError("The web address could not be found.") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def check_url(url: str) -> tuple[str, str, int]:
    """Validate the shape of a URL. Returns (scheme, host, port)."""
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise UnsafeUrl("This is not a valid web address.") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeUrl("Use a full web address starting with https:// or http://.")
    if parts.username or parts.password:
        raise UnsafeUrl("Web addresses with a user name or password are not allowed.")
    default = 443 if parts.scheme == "https" else 80
    try:
        port = parts.port or default
    except ValueError as exc:
        raise UnsafeUrl("This is not a valid web address.") from exc
    if port != default:
        raise UnsafeUrl("Only standard web ports (80 and 443) are allowed.")
    return parts.scheme, parts.hostname.lower(), port


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def _vetted_address(host: str, port: int, resolver: Resolver) -> str:
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
        addresses = [str(literal)]
    except ValueError:
        addresses = await resolver(host, port)
    if not addresses:
        raise ParseError("The web address could not be found.")
    if not all(is_public_address(a) for a in addresses):
        raise UnsafeUrl("This address points to a private or internal network.")
    return addresses[0]


async def fetch_page(
    url: str,
    *,
    resolver: Resolver = system_resolver,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FetchedPage:
    current = url.strip()
    async with httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(TIMEOUT_SECONDS),
        follow_redirects=False,
        trust_env=False,  # never route through a proxy from the environment
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            scheme, host, port = check_url(current)
            address = await _vetted_address(host, port, resolver)
            parts = urlsplit(current)
            ip_host = f"[{address}]" if ":" in address else address
            target = urlunsplit((scheme, ip_host, parts.path or "/", parts.query, ""))
            request = client.build_request(
                "GET",
                target,
                headers={
                    "Host": host,
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                },
                extensions={"sni_hostname": host},
            )
            try:
                response = await client.send(request, stream=True)
            except httpx.TimeoutException as exc:
                raise ParseError("The page took too long to respond.") from exc
            except httpx.HTTPError as exc:
                raise ParseError("The page could not be reached.") from exc
            try:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise ParseError("The page redirected without a destination.")
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise ParseError(f"The page returned an error (HTTP {response.status_code}).")
                content_type = response.headers.get("content-type", "").split(";")[0].strip()
                if content_type.lower() not in HTML_TYPES:
                    raise ParseError("Only HTML web pages can be imported.")
                body = bytearray()
                async for piece in response.aiter_bytes():
                    body.extend(piece)
                    if len(body) > MAX_BYTES:
                        raise ParseError("The page is larger than 5 MB.")
                encoding = response.encoding or "utf-8"
                return FetchedPage(url=current, html=body.decode(encoding, errors="replace"))
            finally:
                await response.aclose()
    raise ParseError("The page redirected too many times.")
