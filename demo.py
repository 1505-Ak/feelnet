"""Run a small batch through the same interface as the dashboard."""

import tempfile
from pathlib import Path
from app import create_app

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        client = create_app(Path(folder) / "demo.sqlite").test_client()
        rows = client.post(
            "/api/analyze/batch",
            json={
                "texts": [
                    "Excellent service!",
                    "The box arrived today.",
                    "Awful experience.",
                ]
            },
        ).json["results"]
        for row in rows:
            print(row["sentiment"], row["polarity"], row["text"])
