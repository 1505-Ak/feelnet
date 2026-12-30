import io
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from app import create_app
from review_import import extract


class FeelNet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name) / "test.db")
        self.app.testing = True
        self.c = self.app.test_client()

    def history(self):
        return self.c.get("/api/history").json["history"]

    def test_models(self):
        for method in ("ensemble", "vader", "textblob"):
            for text, label in [
                ("I love this excellent product!", "positive"),
                ("The box is on the table", "neutral"),
                ("This was awful and terrible", "negative"),
            ]:
                result = self.c.post(
                    "/api/analyze", json=dict(text=text, method=method)
                ).json
                self.assertEqual(result["sentiment"], label)
                self.assertAlmostEqual(sum(result["scores"].values()), 1)

    def test_invalid(self):
        for payload in (
            {},
            {"text": None},
            {"text": " "},
            {"text": "x" * 5001},
            {"text": "a", "method": "unknown"},
        ):
            self.assertEqual(self.c.post("/api/analyze", json=payload).status_code, 400)
        for texts in ([], ["good", None], ["a"] * 101, "hi"):
            self.assertEqual(
                self.c.post("/api/analyze/batch", json=dict(texts=texts)).status_code,
                400,
            )
        self.assertFalse(self.history())

    def test_batch_and_isolation(self):
        rows = self.c.post(
            "/api/analyze/batch", json={"texts": ["excellent", "terrible"]}
        ).json["results"]
        self.assertEqual(len(rows), 2)
        second = self.app.test_client()
        second.delete("/api/history/" + str(rows[0]["id"]))
        self.assertFalse(second.get("/api/history").json["history"])
        self.assertEqual(len(self.history()), 2)
        self.c.delete("/api/history/" + str(rows[0]["id"]))
        self.assertEqual(len(self.history()), 1)
        self.c.post("/history/clear")
        self.assertFalse(self.history())

    def test_csv(self):
        data = {"file": (io.BytesIO(b'review\n"great, thanks"\n=2+3\n'), "test.csv")}
        self.assertEqual(self.c.post("/api/import", data=data).json["total_reviews"], 2)
        export = self.c.get("/history/export.csv").text
        self.assertIn("'=2+3", export)
        self.assertIn('"great, thanks"', export)
        self.assertEqual(
            self.c.post(
                "/api/import", data={"file": (io.BytesIO(b"id\n1"), "bad.csv")}
            ).status_code,
            400,
        )

    def test_import(self):
        html = '<script type="application/ld+json">{"reviewBody":"Terrible"}</script><span data-hook="review-body">Excellent</span>'
        self.assertEqual(extract(html), ["Terrible", "Excellent"])
        with patch("review_import.requests.get") as get:
            for bad in (
                "http://imdb.com/",
                "https://example.org",
                "https://amazon.com@example.org/",
            ):
                self.assertEqual(
                    self.c.post("/api/scrape", json={"url": bad}).status_code, 400
                )
            get.assert_not_called()
            page = get.return_value.__enter__.return_value
            page.status_code = 200
            page.headers = {"Content-Type": "text/html"}
            page.iter_content.return_value = [html.encode()]
            self.assertEqual(
                self.c.post(
                    "/api/scrape", json={"url": "https://www.imdb.com/title/example/"}
                ).json["total_reviews"],
                2,
            )
            page.status_code = 302
            self.assertEqual(
                self.c.post(
                    "/api/scrape", json={"url": "https://www.imdb.com/"}
                ).status_code,
                400,
            )
