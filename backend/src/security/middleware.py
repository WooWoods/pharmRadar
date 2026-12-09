import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.security.guard import GuardDecision, SecurityGuard, security_guard


class AntiScrapeMiddleware:
    """Pure ASGI middleware enforcing anti-scraping, rate limits, and IP bans."""

    def __init__(self, app: ASGIApp, guard: SecurityGuard | None = None) -> None:
        self.app = app
        self.guard = guard or security_guard

    @staticmethod
    def _parse_headers(scope: Scope) -> dict[str, str]:
        parsed: dict[str, str] = {}
        for raw_name, raw_value in scope.get("headers", ()):
            name = raw_name.decode("latin-1").lower()
            value = raw_value.decode("latin-1")
            if name in parsed:
                parsed[name] = f"{parsed[name]}, {value}"
            else:
                parsed[name] = value
        return parsed

    @staticmethod
    async def _send_blocked_response(send: Send, decision: GuardDecision) -> None:
        body = json.dumps(
            {
                "error_code": decision.error_code,
                "message": decision.message,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        headers: list[tuple[bytes, bytes]] = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"x-robots-tag", b"noindex, nofollow, noarchive"),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
        ]
        if decision.retry_after is not None:
            headers.append((b"retry-after", str(decision.retry_after).encode("ascii")))

        await send(
            {
                "type": "http.response.start",
                "status": decision.status_code,
                "headers": headers,
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": body,
                "more_body": False,
            }
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "/")
        method: str = scope.get("method", "GET")
        raw_qs: bytes = scope.get("query_string", b"")
        query_string = raw_qs.decode("latin-1")
        headers = self._parse_headers(scope)
        client_ip = self.guard.extract_client_ip(scope, headers)

        decision = await self.guard.evaluate_request(
            ip=client_ip,
            method=method,
            path=path,
            query_string=query_string,
            headers=headers,
        )

        if not decision.allowed:
            await self._send_blocked_response(send, decision)
            return

        async def _send_with_security_headers(message: Message) -> None:
            if message.get("type") == "http.response.start" and not path.startswith("/static/"):
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                existing_names = {name.lower() for name, _ in raw_headers}

                extra: list[tuple[bytes, bytes]] = []
                if b"x-robots-tag" not in existing_names:
                    extra.append((b"x-robots-tag", b"noindex, nofollow, noarchive"))
                if b"x-content-type-options" not in existing_names:
                    extra.append((b"x-content-type-options", b"nosniff"))
                if b"x-frame-options" not in existing_names:
                    extra.append((b"x-frame-options", b"DENY"))

                if path.startswith("/api/") and decision.rate_limit_limit is not None:
                    extra.append(
                        (b"x-ratelimit-limit", str(decision.rate_limit_limit).encode("ascii"))
                    )
                    if decision.rate_limit_remaining is not None:
                        extra.append(
                            (
                                b"x-ratelimit-remaining",
                                str(decision.rate_limit_remaining).encode("ascii"),
                            )
                        )

                if extra:
                    message = {**message, "headers": [*raw_headers, *extra]}
            await send(message)

        await self.app(scope, receive, _send_with_security_headers)
