"""Decoders turn captured hex payloads into raw game data.

FribbelsDecoder uses the decoding server of Fribbels' Epic 7 Optimizer, the same request the
optimizer's own importer makes. That server belongs to Fribbels, can change without notice,
and was not built for other apps: fine for personal use, ask Fribbels before sharing this.
Any other decoder only needs a decode(list_of_hex) -> dict method.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

FRIBBELS_DECODER_URL = "https://krivpfvxi0.execute-api.us-west-2.amazonaws.com/dev/getItems"


class DecodeError(RuntimeError):
    pass


class FribbelsDecoder:
    def __init__(self, url: str = FRIBBELS_DECODER_URL, timeout: float = 120):
        self.url = url
        self.timeout = timeout

    def decode(self, hex_payloads: list[str]) -> dict:
        body = json.dumps({"data": hex_payloads}).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise DecodeError(f"The decoding server answered with an error ({e.code}).") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise DecodeError(f"Could not reach the decoding server: {e}") from e
        except ValueError as e:
            raise DecodeError("The decoding server sent something unreadable.") from e
