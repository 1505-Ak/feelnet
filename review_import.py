"""Bounded, direct HTTPS imports from supported public review pages."""

from urllib.parse import urlsplit
import json
import requests
from bs4 import BeautifulSoup

HOSTS = {
    "amazon.com": "Amazon",
    "amazon.co.uk": "Amazon",
    "imdb.com": "IMDb",
    "tripadvisor.com": "Tripadvisor",
    "tripadvisor.co.uk": "Tripadvisor",
}


def extract(html):
    soup = BeautifulSoup(html, "html.parser")
    texts = {}

    def collect(item):
        if isinstance(item, dict):
            body = item.get("reviewBody")
            if isinstance(body, str) and body.strip():
                texts[body.strip()] = None
            for child in item.values():
                collect(child)
        elif isinstance(item, list):
            for child in item:
                collect(child)

    for script in soup.select('script[type="application/ld+json"]'):
        try:
            collect(json.loads(script.get_text()))
        except (ValueError, RecursionError):
            continue
    for tag in soup.select(
        '[data-hook="review-body"],[itemprop="reviewBody"],.review-container .text.show-more__control,[data-testid="review-overflow"],[data-test-target="review-text"]'
    ):
        value = tag.get_text(" ", strip=True)
        if value:
            texts[value] = None
    return list(texts)


def fetch(url, limit):
    if (
        not isinstance(url, str)
        or len(url) > 2048
        or type(limit) != int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Provide a supported review URL and a limit of 1–100.")
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    if (
        parts.scheme != "https"
        or host not in HOSTS
        or parts.netloc.lower() not in {host, "www." + host}
    ):
        raise ValueError("Use an HTTPS link from Amazon, IMDb or Tripadvisor.")
    try:
        with requests.get(
            url, timeout=(4, 8), stream=True, allow_redirects=False
        ) as response:
            if response.status_code != 200 or "text/html" not in response.headers.get(
                "Content-Type", ""
            ):
                raise ValueError(
                    "This page is unavailable. Paste the reviews or upload a CSV instead."
                )
            html = bytearray()
            for chunk in response.iter_content(32768):
                html.extend(chunk)
                if len(html) > 4000000:
                    raise ValueError("Page too large. Use a CSV export.")
    except requests.RequestException as error:
        raise ValueError(
            "Could not load reviews. Check your URL or import CSV."
        ) from error
    texts = extract(bytes(html))[:limit]
    if not texts:
        raise ValueError(
            "No readable reviews on that page. Try a CSV or paste the reviews."
        )
    return HOSTS[host], texts
