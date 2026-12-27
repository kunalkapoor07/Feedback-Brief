# Feedback Brief

Upload a CSV of reviews, survey answers or support tickets, ask a question, and get an answer with the records behind it. It works without an API key.

**Live demo:** https://feedback-brief-nine.vercel.app

## Features

- **Answers to everyday questions**: complaints, praise, what to fix first, ratings, trends, comparisons between topics, facts about the file (rows, customers, columns, dates), and any subject such as "delivery". Every number is counted from the records and every point links to its sources. If nobody mentions the subject, the answer says so. Common Hinglish questions work too ("kya dikkat hai?").
- **Any CSV**: columns are recognized from their names and contents, and a report appears right after upload. Commas, semicolons, tabs, blank or repeated headers, Excel's Windows encoding and incomplete rows are handled, and anything skipped is reported. **Change columns** corrects a wrong guess.
- **Dashboard**: sentiment, themes, rating distribution, negative share over time, priorities and a searchable record list.
- **Claude analysis**: opt-in cited answers, proposed next steps, validation measures, and a grounded follow-up conversation. Full analysis sends records in at most eight batches (larger datasets are sampled evenly), validates claim citations and per-record AI sentiment, and discloses partial results separately.
- **Comparison**: aggregate-only snapshots for historical comparison in the user's browser. No original records or provider credentials are saved in history.
- **Exports**: genuine XLSX analytics workbook, downloadable analytics PDF, Markdown briefs, evidence CSV, and browser print/PDF. Formula-like spreadsheet values are neutralized.
- **Action plan CSV**: suggested owner, next step, measure, cited customers and source IDs. Treat it as a review queue.
- **Workspace access**: server-side access codes, signed HttpOnly session cookies, optional named workspace accounts, and configurable process-local quotas.

## Run locally

Python 3.12+:

```bash
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
python -m unittest -v
```

Visit http://127.0.0.1:8000, upload a CSV and ask "What are the main complaints?"

## CSV format

Up to 5,000 rows and 2 MB, with column names in the first row. Only a feedback text column is required.

| Field | Used for | Names recognized, for example |
|---|---|---|
| Feedback | Everything | `feedback`, `review`, `comment`, `reviewText`, "What can we improve?" |
| Rating | Average, distribution, clearer sentiment | `rating`, `stars`, `score`, `overall`, `nps` |
| Date | Trend | `date`, `created_at`, `timestamp` |
| Topic | Filters and comparisons | `topic`, `category`, `product` |
| Customer | Distinct customer counts | `user_id`, `customer_id`, `name` |
| Team, record ID | Search and citations | `team`, `store`, `id` |

Ratings may be 1 to 5, 0 to 10 or 0 to 100, and higher must mean better. Dates such as 03/04/2026 are read as day/month/year unless the column shows otherwise. Remove personal details before uploading, including from the feedback text.

## Deploy and configure Claude

Import the repository into Vercel as a FastAPI project. Key-free features work without environment variables. Health: `/health`.

Configure server-side environment variables in Vercel Project Settings → Environment Variables (mark secrets sensitive; configure Preview separately if desired, then redeploy):

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Anthropic workspace API key, never exposed to the browser. |
| `CLAUDE_DEMO_ACCESS_CODE` | Separate strong random value, 24–256 characters. Default workspace login. |
| `ANTHROPIC_MODEL` | A supported Claude model available to your account. Existing fallback: `claude-haiku-5-5`. |
| `FEEDBACK_ACCOUNTS` | Optional JSON object of named workspace accounts and strong access codes. |
| `FEEDBACK_SESSION_SECRET` | Optional separate random session signing secret (minimum 32 characters). If absent, key derived from configured account codes. |
| `CLAUDE_CLIENT_CALLS_PER_MINUTE` | Default 12 provider calls per workspace account per process. |
| `CLAUDE_CLIENT_CALLS_PER_DAY` | Default 120. |
| `CLAUDE_GLOBAL_CALLS_PER_MINUTE` | Default 60. |
| `CLAUDE_GLOBAL_CALLS_PER_DAY` | Default 800. |

Sign in to Claude AI analysis with the workspace code (or use a configured named account). For uploaded datasets explicitly confirm that feedback is anonymized and permitted to be shared with Anthropic. Claude receives the question and selected record IDs/text, not separate user IDs or team fields. Full analysis may make multiple model calls. Local answers stay available when credentials are unavailable, limits are reached, or the provider fails. Configure provider-side budget limits; local quota state is **not durable or shared across Vercel instances**. For production, use a shared rate-limit store and a real identity provider.

## What the results mean

- Exact counts describe records and **supplied identifiers** in scope, not a representative sample of customers.
- Local sentiment uses the [VADER](https://github.com/cjhutto/vaderSentiment) lexicon with added product and Hinglish words. A clear customer rating settles vague text, and text that contradicts its rating is labeled mixed. On 1,000 held-out Amazon and Yelp sentences from the UCI Sentiment Labelled Sentences set, 79% of labels were right (the earlier word list: 44%). It still misses sarcasm and unusual wording.
- Themes come from keyword rules, then from words that other records share. Priority is directional: complaint volume relative to the largest theme (50%), adverse share (30%) and severe complaint share (20%). It does not predict business impact.
- Questions are read by rules, not by a language model. A question outside the listed types is treated as a search for its words.
- Answers count every matching record and list up to eight of them. The summary lists up to twelve. Full mode sends batches of at most 50 rows and 24 KB to Claude, with up to four calls at once. A failed batch is disclosed, and headline findings are picked across batches rather than ranked by a model.
- Claude labels are validated separately from claim coverage. Citation validation checks ID membership, not semantic truth: human review remains necessary.
- Follow-up context includes at most three prior user questions, never previous AI assertions as evidence.
- No server-side persistence for feedback. CSV data is kept in the open tab and sent to the server for each requested analysis. Aggregate comparison snapshots are browser-local; users control retention.

## Automated checks

`python -m unittest -v` covers CSV constraints, mapping, question answering, every-record analytics, sentiment/priority, ratings, trends, batches, partial failures, AI label coverage, quota reservations, session login/logout, export file integrity, formula-injection prevention and mocked provider behavior. Live Claude verification needs the actual configured API key and workspace authorization.

## API

- `GET /health`, `GET /api/overview`
- `POST /api/columns`, `POST /api/dataset`, `POST /api/analytics`
- `POST /api/ask` (question, overview, full; optional Claude/session and consent)
- `GET/POST/DELETE /api/auth/session`
- `POST /api/export/xlsx`, `POST /api/export/pdf`

This project demonstrates product analytics and grounded AI workflows; it does not claim validated real-world forecasting or enterprise security certification.
