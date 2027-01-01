import re
from logging import info
from urllib.parse import urlparse

from gitlab.base import RESTObject

_STATUS_ICONS = {
    "finished": "✅",
    "started": "⏳",
    "scheduled": "📅",
    "failed": "❌",
    "canceled": "🚫",
    "none": "⚪",
}

_AUTHORITY_START = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:)?//")


def normalize_mirror_url_for_comparison(url: str) -> str:
    """Strip credentials from a mirror URL, so that a config URL with
    credentials matches the masked URL returned by GitLab
    (e.g. 'https://*****:*****@host/repo.git').
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        # this value is logged, so it must not keep the credentials
        return strip_mirror_url_credentials(url)
    clean_netloc = parsed.netloc.split("@")[-1]
    return parsed._replace(netloc=clean_netloc).geturl()


def strip_mirror_url_credentials(url: str) -> str:
    """Strip credentials from a mirror URL for printing it.

    Everything up to the last '@' counts as credentials, also when they
    contain characters that should have been percent-encoded. A URL with an
    '@' in its path therefore loses more than its credentials.
    """
    url = url.strip()
    match = _AUTHORITY_START.match(url)
    if not match:
        return url
    return match.group() + url[match.end() :].rpartition("@")[2]


def report_mirror_details(mirror: RESTObject) -> None:
    """Prints every attribute of the mirror object, one per line."""
    for key, value in sorted(mirror.asdict().items()):
        if key == "update_status":
            icon = _STATUS_ICONS.get(value, "❓")
            info(f"    - {key}: {icon} {value}")
        elif key == "last_error" and value:
            info(f"    - {key}: ⚠️ {value}")
        else:
            info(f"    - {key}: {value}")
