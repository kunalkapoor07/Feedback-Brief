# Feedback Brief

Feedback Brief is a business analysis demo for a fictional invoicing product. Explore 20 synthetic feedback records across onboarding, reporting, billing, and collaboration. Filter by topic, ask a question, inspect the original records, and compare record counts with distinct users.

## Run locally

From this folder, use Python 3.12 or newer.

```sh
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000). Try “What problems appear in CSV exports?” in Reporting. That topic contains five records from four distinct users.

## Retrieval and generation

- LangChain Core indexes one Document per record in an InMemoryVectorStore. The default local embeddings use hashed, normalized word counts and a short alias list. This is lexical ranking, with limited recall on paraphrases.
- Evidence mode runs credential-free. It returns up to four matches and their record IDs. The count panel independently aggregates the complete selected topic.
- To try generated summaries locally, set ENABLE_MODEL=1, OPENAI_MODEL to a model available to your account, and OPENAI_API_KEY in the server environment. Restart the app. Each matching query sends the question and retrieved synthetic records to the provider. Use this mode only with fictional inputs.
- Generated claims must contain retrieved record IDs. The app checks those IDs and falls back to raw evidence on provider errors or invalid output. Citation checking identifies which records were retrieved. Reviewers still need to verify whether the records support each claim.
- Questions and feedback are held in memory. The demo has a fixed dataset and does not accept file uploads.

## Checks

```sh
python -m unittest -v
```

The fixtures cover ranking, topic scope, no-match handling, request validation, distinct-user counts, citation checks, and mocked model calls. These tests exercise the current synthetic dataset. They do not measure reliability on real customer research.

## Deploy

Import this repository into Vercel as a FastAPI project. The Python version and framework are set in the repo. The hosted demo always uses evidence mode, requires no environment variables or API keys, and has a health check at `/health`. The optional summary runs locally.
