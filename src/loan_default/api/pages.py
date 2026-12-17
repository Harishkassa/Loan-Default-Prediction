"""The web page: one HTML file with its script and style, which use the same API as everyone."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

WEB = Path(__file__).resolve().parents[1] / "web"

HEADERS = {
    # Only our own script and style may run, and no other site may show this page in a frame.
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none';"
        " form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # The browser asks every time, so nobody keeps an old script after an update.
    "Cache-Control": "no-cache",
}


class WebFiles(StaticFiles):
    async def get_response(self, path, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(HEADERS)
        return response


def add_pages(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(WEB / "index.html", headers=HEADERS)

    app.mount("/static", WebFiles(directory=WEB), name="static")
