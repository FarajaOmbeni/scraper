from __future__ import annotations

from urllib.parse import urlparse

from protego import Protego


class RobotsPolicy:
    """Parsed robots policy bound to one origin and crawler token."""

    def __init__(self, robots_url: str, body: str, user_agent: str) -> None:
        parsed = urlparse(robots_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("robots URL must be an absolute HTTP(S) URL")
        self._origin = f"{parsed.scheme}://{parsed.netloc}"
        self._policy = Protego.parse(body)
        self._user_agent = user_agent.split("/", maxsplit=1)[0]

    def can_fetch(self, url: str) -> bool:
        parsed = urlparse(url)
        if f"{parsed.scheme}://{parsed.netloc}" != self._origin:
            return False
        return self._policy.can_fetch(url, self._user_agent)
