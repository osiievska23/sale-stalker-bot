from __future__ import annotations

import re
from urllib.parse import urlparse

URL_RE = re.compile(r"https?://\S+", re.I)


def domain(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def shop_label(url: str) -> str:
    host = urlparse(url).hostname or url
    return host.removeprefix("www.").split(".")[0].capitalize()
