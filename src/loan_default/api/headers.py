"""Safety headers on every answer: pages, data, refusals and unexpected errors.

A route or file that sets one of these itself keeps its own value (pages.py does).
"""

# Answers with data. A browser must not guess their type, show them in a frame or keep a copy.
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
DOCS = ("/docs", "/redoc")  # FastAPI's own pages load a script from another site


class SafeHeaders:
    """Wraps the whole app, also the request log, which answers unexpected errors."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                there = {name.lower() for name, _ in message["headers"]}
                message["headers"] = [*message["headers"], *(
                    (name.lower().encode(), value.encode()) for name, value in HEADERS.items()
                    if name.lower().encode() not in there
                    and not (name == "Content-Security-Policy" and scope["path"] in DOCS)
                )]
            await send(message)

        await self.app(scope, receive, send_with_headers)
