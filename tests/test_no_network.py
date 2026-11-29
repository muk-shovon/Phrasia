"""The local engine must never open a network connection."""
from __future__ import annotations

import http.client
import socket
import urllib.request

from backend.core import humanizer
from backend.engine import humanize


def test_no_outbound_network_and_deterministic(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def blocked(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network call attempted")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    monkeypatch.setattr(http.client, "HTTPConnection", blocked)
    monkeypatch.setattr(http.client, "HTTPSConnection", blocked)

    text = "It is important to note that this is a very simple plan. It works well."
    first = humanize.rewrite(text, variation=7, strength="heavy")
    second = humanize.rewrite(text, variation=7, strength="heavy")
    assert first["text"] == second["text"]

    result = humanizer.humanize(text, variation=7)
    assert result["meta"]["mode"] == "offline"

    sentence = humanizer.humanize_sentence("It is important to note that this works.")
    assert sentence["text"]
