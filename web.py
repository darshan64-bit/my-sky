"""Small requests to other computers, with Python's own tools."""

import http.client
import urllib.error
import urllib.parse
import urllib.request

import settings


def fetch(address, data=None, timeout=15):
    """The status and the content of a web address. Whatever goes wrong on the way is an OSError."""
    request = urllib.request.Request(address, data, settings.AGENT)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, b""
    except http.client.HTTPException as error:
        raise OSError(type(error).__name__) from error


def leads_to(address):
    """Where a web address sends you on, without going there. Whatever goes wrong on the way is an OSError."""
    parts = urllib.parse.urlsplit(address)
    connection = http.client.HTTPSConnection(parts.netloc, timeout=10)
    try:
        connection.request("HEAD", parts.path, headers=settings.AGENT)
        return connection.getresponse().headers.get("Location", "")
    except http.client.HTTPException as error:
        raise OSError(type(error).__name__) from error
    finally:
        connection.close()
