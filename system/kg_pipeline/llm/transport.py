"""Single-turn JSON chat over HTTPS. Never follow redirects or pass remote errors to logs."""

from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
from urllib.parse import urlsplit

from ..contracts.cli import reject_constant, unique_object
from .engine import ProviderError


class ChatClient:
    def __init__(self, endpoint, key):
        url = urlsplit(endpoint)
        local = url.scheme == "http" and url.hostname == "127.0.0.1" and key is None
        if (not url.hostname or url.username is not None or url.query or url.fragment
                or not url.path.startswith("/") or not url.path.isascii()
                or any(ord(ch) <= 32 for ch in endpoint)):
            raise ValueError("invalid provider endpoint")
        if not local and (url.scheme != "https" or not key or not key.isascii()
                          or not key.isprintable() or any(c.isspace() for c in key)):
            raise ValueError("HTTPS and a valid API key are required")
        self.connection = HTTPConnection if local else HTTPSConnection
        self.host, self.port, self.path = url.hostname, url.port, url.path
        self.headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if key:
            self.headers["Authorization"] = f"Bearer {key}"

    def __call__(self, body, timeout):
        conn = self.connection(self.host, self.port, timeout=timeout)
        try:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
            conn.request("POST", self.path, data, self.headers)
            response = conn.getresponse()
            if response.status != 200:
                detail = None
                try:
                    raw = response.read(4096)
                    payload = json.loads(raw.decode("utf-8", "replace"))
                    error = payload.get("error") if isinstance(payload, dict) else None
                    if isinstance(error, dict):
                        fields = [str(error[key]) for key in ("code", "message") if error.get(key) is not None]
                        detail = ": ".join(fields)[:240] or None
                    elif isinstance(error, str):
                        detail = error[:240]
                except (ValueError, HTTPException, OSError, UnicodeError):
                    detail = None
                raise ProviderError(f"http_{response.status}",
                                    response.status in (408, 429) or response.status >= 500, detail)
            content = response.read(4_194_305)
            if len(content) > 4_194_304:
                raise ProviderError("response_too_large", False)
            return json.loads(content, object_pairs_hook=unique_object, parse_constant=reject_constant)
        except (ValueError, HTTPException, RecursionError):
            raise ProviderError("invalid_provider_response") from None
        finally:
            conn.close()
