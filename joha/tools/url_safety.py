"""URL 安全校验：阻止 SSRF / 内网访问。"""
import contextlib
import ipaddress
import socket
from urllib.parse import urlparse

_BLOCKED_HOSTS = {"localhost", "localhost.localdomain"}


def _is_blocked_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return any((
        addr.is_private,
        addr.is_loopback,
        addr.is_link_local,
        addr.is_multicast,
        addr.is_reserved,
        addr.is_unspecified,
    ))


def validate_public_http_url(url: str) -> tuple[bool, str]:
    """校验 URL 是否为公网 http/https 地址。"""
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"}:
            return False, "仅支持 http/https URL"
        if not parsed.hostname:
            return False, "URL 缺少主机名"

        host = parsed.hostname.lower().rstrip(".")
        if host in _BLOCKED_HOSTS or host.endswith(".localhost"):
            return False, "禁止访问 localhost"

        # host 不是 IP 字面量（如域名）时 ValueError，留给下方 getaddrinfo 解析后
        # 对每个解析出的 IP 再做内网校验，此处不应作为拒绝。
        with contextlib.suppress(ValueError):
            if _is_blocked_ip(host):
                return False, "禁止访问内网/本机地址"

        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except socket.gaierror:
            return False, "域名解析失败"

        for info in infos:
            ip = info[4][0]
            if _is_blocked_ip(ip):
                return False, "禁止访问解析到内网/本机的地址"
        return True, ""
    except Exception as e:
        return False, f"URL 校验失败: {e}"
