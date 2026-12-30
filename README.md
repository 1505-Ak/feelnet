# FeelNet

Analyze English reviews and survey responses, inspect how models score individual comments, and compare sentiment across a batch. The Flask web app serves a responsive vanilla JavaScript dashboard and a JSON API from one process.

![FeelNet batch analysis with three example reviews](docs/dashboard.png)

## Run locally

Use Python 3.11 or 3.12. The default models run locally after installation without API keys, downloaded corpora or a separate JavaScript build.

```sh
git clone https://github.com/1505-Ak/feelnet.git
cd feelnet
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [FeelNet](http://127.0.0.1:5080), select **Batch**, click **Try an example**, then **Analyze**. On Windows use `.venv\Scripts\Activate.ps1` to activate the environment.

## How it works

- **Text and batch** accept up to 100 reviews with 5,000 characters each. Batch mode treats each nonblank line as one review.
- **CSV** accepts UTF-8 files under 2 MB with a text, review or content column. Quoted multiline fields are supported.
- **Review URL** reads structured review data or visible review markup on supported Amazon, IMDb and Tripadvisor pages. Direct HTTPS only. Redirects, sign-ins, dynamic pages and access restrictions may prevent imports. Use authorized data and switch to CSV when needed.
- **Insights** shows the distribution and daily activity for the last seven UTC dates. Filters apply to the chart and review list.
- **History** supports search, individual removal, clearing and CSV export of the browser workspace. Expand a row to see the full comment and model scores.

## Scoring

VADER uses its compound score and TextBlob uses polarity. Ensemble averages both values. Scores of +0.05 and higher are positive, −0.05 and lower are negative, and the rest are neutral. Scores indicate strength of tone. They are not calibrated probabilities. Sarcasm, mixed reviews and specialist language can mislead these models.

An optional transformer uses the English DistilBERT SST-2 classifier. Install torch and transformers separately and set FEELNET_ENABLE_TRANSFORMER=1 before startup. The first run downloads model weights. That binary model is not part of the default ensemble.

## API

```sh
curl -c cookies.txt -H 'Content-Type: application/json' \
  -d '{"texts":["Excellent support!","The delivery was terrible."],"method":"ensemble"}' \
  http://127.0.0.1:5080/api/analyze/batch
curl -b cookies.txt http://127.0.0.1:5080/api/history
```

| Method | Path | Input |
| --- | --- | --- |
| POST | /api/analyze | JSON text and optional method |
| POST | /api/analyze/batch | JSON texts array and optional method |
| POST | /api/import | Multipart file and optional method |
| POST | /api/scrape | JSON url, optional max_reviews and method |
| GET | /api/health, /api/platforms | Model availability and supported domains |
| GET | /api/history, /history/export.csv | Browser history or CSV |
| DELETE | /api/history/{id} | One review |
| POST | /history/clear | All reviews in the current workspace |

## Storage and deployment

SQLite stores review text and scores in instance/feelnet.sqlite. Set FEELNET_DB to change the path. A random HTTP-only browser cookie separates workspaces. Clearing cookies loses access but does not erase server data. Delete sensitive reviews before closing a session. Use a persistent volume, HTTPS with FEELNET_HTTPS=1, authentication and request limits before exposing the service to untrusted users. The supplied Procfile uses Gunicorn. The src directory contains earlier standalone experiments and is separate from the web runtime.

## Tests

```sh
python test_installation.py
python -m unittest discover -s tests -v
python demo.py
```

The tests use temporary databases and mocked review pages. They cover scoring, validation, import limits, safe CSV export, isolation and deletion.
