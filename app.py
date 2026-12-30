"""FeelNet web application. Each browser receives a separate review workspace."""

import csv, io, json, os, secrets, sqlite3, time
from collections import Counter
from pathlib import Path
from functools import lru_cache
from hashlib import sha256
from flask import Flask, jsonify, render_template, request, g, Response, abort
from textblob import TextBlob
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
from review_import import fetch, HOSTS

vader = SentimentIntensityAnalyzer()
methods = ["ensemble", "vader", "textblob"]
if os.getenv("FEELNET_ENABLE_TRANSFORMER") == "1":
    methods.append("transformer")


@lru_cache(maxsize=1)
def model():
    from transformers import pipeline

    return pipeline(
        "sentiment-analysis",
        model="distilbert/distilbert-base-uncased-finetuned-sst-2-english",
    )


def score(text, method):
    start = time.perf_counter()
    values = {}
    if method in ("ensemble", "vader"):
        values["vader"] = vader.polarity_scores(text)["compound"]
    if method in ("ensemble", "textblob"):
        values["textblob"] = round(TextBlob(text).sentiment.polarity, 4)
    if method == "transformer":
        try:
            prediction = model()(text, truncation=True, max_length=512)[0]
            values[method] = prediction["score"] * (
                1 if prediction["label"] == "POSITIVE" else -1
            )
        except Exception:
            abort(503)
    polarity = round(sum(values.values()) / len(values), 4)
    label = (
        "positive"
        if polarity >= 0.05
        else "negative" if polarity <= -0.05 else "neutral"
    )
    scores = dict(
        positive=max(0, polarity),
        negative=max(0, -polarity),
        neutral=round(1 - abs(polarity), 4),
    )
    return dict(
        text=text,
        method=method,
        sentiment=label,
        polarity=polarity,
        components=values,
        scores=scores,
        confidence=scores[label],
        processing_time=round(time.perf_counter() - start, 6),
    )


def create_app(database=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 2_000_000
    path = Path(database or os.getenv("FEELNET_DB", "instance/feelnet.sqlite"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, payload TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS workspace ON reviews(owner,id)")
    db.close()

    @app.before_request
    def workspace():
        if (
            request.method != "GET"
            and request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            abort(403)
        token = request.cookies.get("feelnet")
        if not token or len(token) != 43:
            token = g.new_token = secrets.token_urlsafe(32)
        g.owner = sha256(token.encode()).hexdigest()
        g.db = sqlite3.connect(path, timeout=8)

    @app.teardown_request
    def close(error):
        if "db" in g:
            g.db.close()

    @app.after_request
    def secure(response):
        if "new_token" in g:
            response.set_cookie(
                "feelnet",
                g.new_token,
                httponly=True,
                samesite="Lax",
                secure=os.getenv("FEELNET_HTTPS") == "1",
                max_age=60 * 60 * 24 * 90,
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    @app.errorhandler(ValueError)
    def invalid(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(413)
    def too_large(e):
        return jsonify(error="Keep uploads below 2 MB."), 413

    @app.errorhandler(503)
    def unavailable(e):
        return (
            jsonify(
                error="The optional transformer is unavailable. Choose a local model."
            ),
            503,
        )

    @app.get("/")
    @app.get("/dashboard")
    @app.get("/history")
    @app.get("/scrape")
    def home():
        return render_template("index.html", methods=methods)

    @app.get("/api/health")
    def health():
        g.db.execute("SELECT 1")
        return jsonify(status="ok", methods=methods)

    @app.get("/api/platforms")
    def platforms():
        return jsonify(platforms=HOSTS)

    def analyze(texts, method, platform="Text", url=None):
        if method not in methods:
            raise ValueError("Choose an available model.")
        if not isinstance(texts, list) or not 1 <= len(texts) <= 100:
            raise ValueError("Submit 1–100 reviews at a time.")
        if any(not isinstance(t, str) or not t.strip() or len(t) > 5000 for t in texts):
            raise ValueError("Each review needs 1–5,000 characters.")
        results = [
            dict(score(t.strip(), method), platform=platform, source_url=url)
            for t in texts
        ]
        with g.db:
            for result in results:
                cur = g.db.execute(
                    "INSERT INTO reviews(owner,payload) VALUES (?,?)",
                    (g.owner, json.dumps(result)),
                )
                result["id"] = cur.lastrowid
        return results

    @app.post("/api/analyze")
    @app.post("/api/analyze/batch")
    @app.post("/api/scrape")
    @app.post("/api/import")
    def submit():
        if request.path == "/api/import":
            file = request.files.get("file")
            if not file:
                raise ValueError("Choose a CSV file.")
            try:
                reader = csv.DictReader(
                    io.StringIO(file.read().decode("utf-8-sig")), strict=True
                )
                column = next(
                    (
                        k
                        for k in reader.fieldnames or []
                        if k.strip().lower() in ("text", "review", "content")
                    ),
                    None,
                )
                if not column:
                    raise ValueError("CSV needs a text, review or content column.")
                texts = []
                for row in reader:
                    texts.append(row[column])
                    if len(texts) > 100:
                        raise ValueError("Import up to 100 rows at a time.")
            except (csv.Error, UnicodeError):
                raise ValueError("Use a valid UTF-8 CSV file.")
            rows = analyze(texts, request.form.get("method", "ensemble"), "CSV")
        else:
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                raise ValueError("Send a JSON object.")
            method = body.get("method", "ensemble")
            if request.path == "/api/analyze":
                return jsonify(analyze([body.get("text")], method)[0])
            if request.path == "/api/scrape":
                url = body.get("url")
                platform, texts = fetch(url, body.get("max_reviews", 25))
                rows = analyze(texts, method, platform, url)
            else:
                rows = analyze(body.get("texts"), method, "Batch")
        return jsonify(
            results=rows,
            statistics=Counter(r["sentiment"] for r in rows),
            method=rows[0]["method"],
            total_reviews=len(rows),
        )

    def history():
        for key, raw, date in g.db.execute(
            "SELECT id,payload,created FROM reviews WHERE owner=? ORDER BY id DESC",
            (g.owner,),
        ):
            yield dict(json.loads(raw), id=key, timestamp=date)

    @app.get("/api/history")
    def records():
        return jsonify(history=list(history()))

    @app.delete("/api/history/<int:key>")
    @app.post("/history/clear")
    def remove(key=None):
        with g.db:
            if key is None:
                g.db.execute("DELETE FROM reviews WHERE owner=?", (g.owner,))
            else:
                g.db.execute(
                    "DELETE FROM reviews WHERE owner=? AND id=?", (g.owner, key)
                )
        return jsonify(ok=True)

    @app.get("/history/export.csv")
    def export():
        output = io.StringIO()
        writer = csv.writer(output)
        headers = ["timestamp", "text", "sentiment", "polarity", "method", "platform"]
        writer.writerow(headers)
        for item in history():
            row = [item[k] for k in headers]
            if row[1].lstrip().startswith(("=", "+", "-", "@")):
                row[1] = "'" + row[1]
            writer.writerow(row)
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=feelnet.csv"},
        )

    return app


app = create_app()
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5080")))
