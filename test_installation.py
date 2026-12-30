"""Basic installation check without contacting any external services."""

import tempfile
from pathlib import Path
from app import create_app

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        client = create_app(Path(folder) / "check.sqlite").test_client()
        assert client.get("/api/health").json["status"] == "ok"
        assert (
            client.post("/api/analyze", json={"text": "Excellent product!"}).json[
                "sentiment"
            ]
            == "positive"
        )
        print("FeelNet is ready. Run python app.py")
