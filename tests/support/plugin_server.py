import http.client
import json
import secrets
import threading
from contextlib import contextmanager

from meridian_provider_fii.runtime import PluginServer


class Client:
    def __init__(self, port: int, token: str) -> None:
        self.port = port
        self.token = token

    def request(
        self, method: str, path: str, body: object = None, headers: dict | None = None
    ) -> tuple[int, dict, str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        sent = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
        if data is not None:
            sent["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=data, headers=sent)
            response = connection.getresponse()
            raw = response.read()
            media_type = response.getheader("Content-Type", "")
            return response.status, json.loads(raw), media_type
        finally:
            connection.close()

    def fund(self, ticker: str) -> tuple[int, dict]:
        status, payload, _ = self.request("POST", "/v1/fund_fundamentals", {"ticker": ticker})
        return status, payload


@contextmanager
def running(cache_dir: str):
    token = secrets.token_hex(32)
    server = PluginServer(token, cache_dir)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield Client(server.port, token)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
