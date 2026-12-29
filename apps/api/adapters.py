"""Additional provider extension points. See live.py for the Twilio transport."""

from typing import Protocol


class TelephonyProvider(Protocol):
    def originate(self, *, reference: str, consent: str, destination: str) -> str: ...


class PrivateStorage(Protocol):
    def upload(self, *, tenant: str, content: bytes) -> str: ...
    def signed_url(self, *, tenant: str, key: str, seconds: int) -> str: ...
