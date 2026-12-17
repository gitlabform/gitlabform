import re
from urllib.parse import urlparse

MASK = "*****"

_AUTHORITY_START = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:)?//")


def normalize_mirror_url_for_comparison(url: str) -> str:
    """Strip credentials from a mirror URL, so that a config URL with
    credentials matches the masked URL returned by GitLab
    (e.g. 'https://*****:*****@host/repo.git').
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    clean_netloc = parsed.netloc.split("@")[-1]
    return parsed._replace(netloc=clean_netloc).geturl()


def mask_mirror_url_credentials(url: str) -> str:
    """Replace credentials in a mirror URL with the same masked form that
    GitLab returns ('*****:*****@host', or '*****@host' when there is only a
    username), for displaying the URL.

    Everything up to the last '@' counts as credentials, also when they
    contain characters that should have been percent-encoded.
    """
    match = _AUTHORITY_START.match(url)
    if not match:
        return url
    credentials, at, rest = url[match.end() :].rpartition("@")
    if not at:
        return url
    masked = f"{MASK}:{MASK}" if ":" in credentials else MASK
    return f"{match.group()}{masked}@{rest}"
