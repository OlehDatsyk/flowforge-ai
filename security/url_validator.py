"""
FlowForge AI - SSRF protection for the HTTP Request node.

Blocks requests to loopback, private, link-local, and cloud-metadata
addresses by default. Validates DNS resolution (not just the literal
hostname) and re-validates every redirect hop, since an attacker-controlled
DNS name or a redirect is a classic SSRF bypass.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

from config import settings

ALLOWED_SCHEMES = {"http", "https"}

BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
}

# Cloud metadata endpoints (AWS/GCP/Azure/DigitalOcean etc. all use this address)
METADATA_IP = ipaddress.ip_address("169.254.169.254")


@dataclass
class URLValidationResult:
    allowed: bool
    reason: str = ""
    resolved_ip: str | None = None


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if ip == METADATA_IP:
        return "cloud metadata endpoint"
    if ip.is_loopback:
        return "loopback address"
    if ip.is_private:
        return "private network address"
    if ip.is_link_local:
        return "link-local address"
    if ip.is_multicast:
        return "multicast address"
    if ip.is_reserved:
        return "reserved address"
    if ip.is_unspecified:
        return "unspecified address"
    # IPv4-mapped IPv6 (::ffff:127.0.0.1 etc.)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return _is_blocked_ip(ip.ipv4_mapped)
    return None


def validate_url(url: str, allow_private: bool | None = None) -> URLValidationResult:
    """Validate a URL is safe to request. Resolves DNS and checks the IP."""
    allow_private = settings.ALLOW_PRIVATE_HTTP_REQUESTS if allow_private is None else allow_private

    try:
        parsed = urlparse(url)
    except Exception:
        return URLValidationResult(False, "Could not parse URL.")

    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        return URLValidationResult(False, f"Scheme '{parsed.scheme}' is not allowed. Use http or https.")

    hostname = parsed.hostname
    if not hostname:
        return URLValidationResult(False, "URL has no hostname.")

    if hostname.lower() in BLOCKED_HOSTNAMES and not allow_private:
        return URLValidationResult(False, f"Host '{hostname}' is blocked.")

    if hostname.lower().endswith(".internal") and not allow_private:
        return URLValidationResult(False, "Internal hostnames are blocked.")

    if allow_private:
        return URLValidationResult(True, "Private network requests allowed by configuration.")

    # If hostname is already a literal IP, validate directly.
    try:
        literal_ip = ipaddress.ip_address(hostname.strip("[]"))
        blocked_reason = _is_blocked_ip(literal_ip)
        if blocked_reason:
            return URLValidationResult(False, f"Blocked: {blocked_reason} ({hostname}).")
        return URLValidationResult(True, resolved_ip=str(literal_ip))
    except ValueError:
        pass  # not a literal IP, resolve via DNS below

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return URLValidationResult(False, f"Could not resolve hostname '{hostname}'.")
    except Exception as exc:  # pragma: no cover
        return URLValidationResult(False, f"DNS resolution failed: {exc}")

    if not infos:
        return URLValidationResult(False, "DNS resolution returned no addresses.")

    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        reason = _is_blocked_ip(ip)
        if reason:
            return URLValidationResult(False, f"Blocked: {hostname} resolves to a {reason} ({addr}).")

    resolved = str(ipaddress.ip_address(infos[0][4][0]))
    return URLValidationResult(True, resolved_ip=resolved)
