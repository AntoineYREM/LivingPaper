"""What the clients that reach a provider share.

The base URL is user input and this server calls it (a risk of server-side request forgery): only http and https are accepted.
Private addresses (localhost, 192.168.x.x, host.docker.internal) are allowed on purpose, so local models work; the application is
meant to be run by one person and must not be exposed to the Internet without protection (see the README). No redirect is followed:
a provider that answers "go to another address" would otherwise receive the API key there. Nothing here logs an address: a base URL
can carry credentials."""

from urllib.parse import urlsplit, urlunsplit


def address_of(base_url: str | None, path: str) -> str | None:
    """{base_url}/{path}, the path added after the last segment ("…/v1" and "…/v1/" both work). None when the base URL is not an
    absolute http or https URL with a host; the text is never repeated, it may carry a password."""
    try:
        parts = urlsplit((base_url or "").strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return None
    base_path = parts.path if parts.path.endswith("/") else parts.path + "/"
    return urlunsplit((parts.scheme, parts.netloc, base_path + path, "", ""))
