from html.parser import HTMLParser

import httpx
import pytest

from czech_tutor.api.app import create_app


class PublicPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


@pytest.fixture
async def public_client():
    # No lifespan, settings, database, Telegram bot or provider clients are supplied.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        yield client


@pytest.mark.parametrize("headers", [{}, {"X-Telegram-Init-Data": "invalid"}])
async def test_root_is_public_html_without_application_state(public_client, headers):
    response = await public_client.get("/", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Czech Voice Tutor" in response.text
    assert "Open in Telegram" in response.text
    assert not response.is_redirect
    page = PublicPage()
    page.feed(response.text)
    assert ("html", {"lang": "en"}) in page.tags
    assert not any(tag == "script" for tag, _ in page.tags)
    assert not any(attrs.get("http-equiv", "").lower() == "refresh" for _, attrs in page.tags)


async def test_root_links_and_social_metadata(public_client):
    response = await public_client.get("/")
    page = PublicPage()
    page.feed(response.text)
    links = {attrs.get("href") for tag, attrs in page.tags if tag == "a"}
    assert "https://t.me/czech_tutor_voice_bot" in links
    assert "https://github.com/qqrayzqq/czech-voice-tutor" in links
    meta = {
        attrs.get("name", attrs.get("property")): attrs.get("content")
        for tag, attrs in page.tags
        if tag == "meta"
    }
    assert "Czech Voice Tutor" in response.text.split("<title>")[1].split("</title>")[0]
    assert meta["description"]
    assert meta["og:title"]
    assert meta["og:description"] == meta["description"]
    assert meta["og:type"] == "website"
    assert meta["og:url"] == "https://czech-voice-tutor.vercel.app/"
    assert meta["viewport"] == "width=device-width, initial-scale=1"
    # Any later social image must resolve to an actual public resource.
    if "og:image" in meta:
        path = httpx.URL(meta["og:image"]).path
        image = await public_client.get(path)
        assert image.status_code == 200
        assert image.headers["content-type"].startswith("image/")
    for tag, attrs in page.tags:
        if tag == "link" and attrs.get("rel") == "stylesheet":
            asset = await public_client.get(attrs["href"])
            assert asset.status_code == 200
            assert "text/css" in asset.headers["content-type"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/profile",
        "/api/replies/1/feedback",
        "/api/practice/summary",
        "/api/admin/beta/dashboard",
    ],
)
async def test_public_page_does_not_open_private_api(public_client, path):
    assert (await public_client.get("/")).status_code == 200
    assert (await public_client.get(path)).status_code == 401


async def test_root_keeps_health_and_mini_app_routes(public_client):
    assert (await public_client.get("/health")).json() == {"status": "ok"}
    for path in ("/mini-app/", "/mini-app/profile.html", "/mini-app/voice.html"):
        response = await public_client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
    assert (await public_client.get("/unknown-public-page")).status_code == 404
