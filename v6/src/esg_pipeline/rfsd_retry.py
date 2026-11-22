"""Only retry technical failures with unchanged execution inputs."""
from urllib.error import HTTPError, URLError

def retryable(exc):
    if isinstance(exc, HTTPError):
        return exc.code in {408,429,500,502,503,504}
    return isinstance(exc, (OSError, TimeoutError, URLError))
