# Feedback Brief

The **Action plan CSV** exports suggested owners, follow-up steps, measures, cited user counts and source IDs from the current report. Repeat feedback from the same cited user counts once. Use the export as a review queue. The displayed owner is a suggestion, and cited counts describe the linked records only.

A Voice of Customer (VoC) intelligence workspace for turning anonymized customer feedback into evidence-linked product decisions. The synthetic sample includes 20 records across onboarding, reporting, billing, and collaboration. No API key is needed for local analytics and evidence search.

## Features

- **Full dataset analytics**: exact record/user counts, positive/negative/neutral/mixed sentiment, automatically discovered primary themes, directional priority scores, actionable next checks, searchable feedback.
- **Flexible CSV ingestion**: canonical or common alias headers, manual mapping, natural-language mapping such as `Comment as feedback; Category as topic`, clear validation and metadata warnings.
- **Evidence search**: question retrieval using local hashed word-count embeddings via LangChain, with original record citations and no-match fallback.
- **Claude analysis**: opt-in cited answers, proposed next steps, validation measures, and a grounded follow-up conversation. Full analysis submits every selected record in bounded batches, validates claim citations and per-record AI sentiment, and discloses partial results separately.
- **Comparison**: aggregate-only snapshots for historical comparison in the user's browser. No original records or provider credentials are saved in history.
- **Exports**: genuine XLSX analytics workbook, downloadable analytics PDF, Markdown briefs, evidence CSV, and browser print/PDF. Formula-like spreadsheet values are neutralized.
- **Workspace access**: server-side access codes, signed HttpOnly session cookies, optional named workspace accounts, and configurable process-local quotas.

## Run locally

Python 3.12+:

```bash
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
python -m unittest -v
```

Visit http://127.0.0.1:8000. Try exploring the demo topics, uploading the included CSV template, or asking what problems appear in CSV exports.

## CSV format

UTF-8, up to 300 rows and 120 KB. Recommended columns: `user_id`, `topic`, `feedback`; optional `feedback_id` and `team`. Other column names can be mapped. Explicit mapping can omit user/topic columns: generated row identifiers do **not** establish unique customers; missing topics become uncategorized. Explicit IDs must be unique, up to 40 ASCII letters, digits, dashes or underscores. Feedback text is limited to 1200 characters per row. Remove confidential/personal details even from record IDs, questions and feedback text.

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

Sign in to Claude AI analysis with the workspace code (or use a configured named account). For uploaded datasets explicitly confirm that feedback is anonymized and permitted to be shared with Anthropic. Claude receives the question and selected record IDs/text, not separate user IDs or team fields. Full analysis may make multiple model calls. Existing evidence search stays available when credentials are unavailable, limits are reached, or the provider fails. Configure provider-side budget limits; local quota state is **not durable or shared across Vercel instances**. For production, use a shared rate-limit store and a real identity provider.

## What the results mean

- Exact counts describe records and **supplied identifiers** in scope, not a representative sample of customers.
- Local sentiment uses English lexical signals and negation; it can miss irony, context and domain language. Local themes use keyword rules and weighted-term clustering. Priority is directional: adverse share (45%), affected scope share (30% scoped user identifiers), severe complaint share (25%); mixed sentiment contributes half adverse weight. This is not an AI-predicted business-impact score.
- Question mode selects up to four lexical matches. Overview chooses up to twelve topic-balanced records. Full mode uses all scoped rows, in batches capped at 50 rows and 24KB of raw input with up to four concurrent calls. A failed batch is disclosed; successful batches' headline findings are selected across batches rather than a model-generated global ranking.
- Claude labels are validated separately from claim coverage. Citation validation checks ID membership, not semantic truth: human review remains necessary.
- Follow-up context includes at most three prior user questions, never previous AI assertions as evidence.
- No server-side persistence for feedback. CSV data is kept in the open tab and sent to the server for each requested analysis. Aggregate comparison snapshots are browser-local; users control retention.

## Automated checks

`python -m unittest -v` covers CSV constraints, mapping, source retrieval, every-record analytics, sentiment/priority, 300-record batches, partial failures, AI label coverage, quota reservations, session login/logout, export file integrity, formula-injection prevention and mocked provider behavior. Live Claude verification needs the actual configured API key and workspace authorization.

## API

- `GET /health`, `GET /api/overview`
- `POST /api/columns`, `POST /api/dataset`, `POST /api/analytics`
- `POST /api/ask` (question, overview, full; optional Claude/session and consent)
- `GET/POST/DELETE /api/auth/session`
- `POST /api/export/xlsx`, `POST /api/export/pdf`

This project demonstrates product analytics and grounded AI workflows; it does not claim validated real-world forecasting or enterprise security certification.
