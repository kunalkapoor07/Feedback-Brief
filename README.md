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
- The key-free summary quotes up to three matching records. Suggested next checks use transparent topic rules with source links and a metric to track. They are proposals based on a small result set. They do not estimate how common an issue is.
- To try generated summaries locally, set ENABLE_MODEL=1, OPENAI_MODEL to a model available to your account, and OPENAI_API_KEY in the server environment. Restart the app. Each matching query sends the question and retrieved synthetic records to the provider. Use this mode only with fictional inputs.
- Generated claims must contain retrieved record IDs. The app checks those IDs and falls back to raw evidence on provider errors or invalid output. Citation checking identifies which records were retrieved. Reviewers still need to verify whether the records support each claim.
- Questions and feedback are processed in memory. The browser keeps the active CSV for the current tab and resends it when you search it. The app does not save uploads. Uploaded feedback stays in evidence mode unless a user explicitly authorizes sharing selected excerpts with Claude and provides the workspace access code.

## CSV and reports

Download the template from the workspace. Use UTF-8 CSV with `user_id`, `topic`, and `feedback`. The `feedback_id` and `team` columns are optional. A missing ID is generated from row order. Explicit IDs must be unique and contain only letters, numbers, dashes, or underscores. Use at most 300 records and 120 KB. Topic matching is case-insensitive. Use fictional or anonymized feedback.

The Markdown report contains the question, dataset, scope, exact record and distinct-user counts, and original source excerpts. Evidence CSV includes the displayed sources and neutralizes spreadsheet formulas. Download buttons apply to the last completed analysis. Changing the dataset or filter clears the previous report. The candidate sources shown are a ranked subset and do not establish how common an issue is.

The workspace opens in light mode and remembers a theme choice in the browser. Select a topic in the breakdown to rerun the current question in that topic. Copy a quote with its record ID, or use **Print / PDF** to save the completed report through your browser’s print dialog.

## Checks

```sh
python -m unittest -v
```

The fixtures cover ranking, topic scope, no-match handling, request validation, distinct-user counts, citation checks, and mocked model calls. These tests exercise the current synthetic dataset. They do not measure reliability on real customer research.

## Deploy

Import this repository into Vercel as a FastAPI project. The Python version and framework are set in the repo. Ordinary demo requests use evidence mode, require no environment variables or API keys, and have a health check at `/health`.

To turn on private Claude summaries, open the project's **Settings → Environment Variables** and add these server-side variables for **Production**:

| Variable | Value |
|---|---|
| `ANTHROPIC_API_KEY` | Your Claude API key from the Anthropic Console. Mark it Sensitive. |
| `CLAUDE_DEMO_ACCESS_CODE` | A separate, strong random value of at least 24 characters. Mark it Sensitive. Use it only in Feedback Brief's Claude form. |
| `ANTHROPIC_MODEL` | Optional override. Defaults to `claude-haiku-5-5`. |

Redeploy the project after saving. Open **Claude AI analysis**, enter the workspace access code, and explicitly generate an analysis. The key stays on the server. Claude receives the question and selected record IDs and feedback text; user IDs and team fields are not sent separately. For CSV uploads, remove personal/confidential information from the question, feedback text and record IDs first, then confirm the data-sharing permission. Evidence mode does not call Claude. Use a project or workspace API key with a spending limit in the Anthropic Console. The deployment falls back to the key-free brief when Claude is unavailable or returns citations outside the retrieved set.



## Analysis modes

- **Ask a question:** up to four relevant records, with exact scope counts.
- **Summarize dataset:** up to twelve records, selected in topic round-robin order. This is a bounded sample, not a full-dataset review or statistically representative sample. Small scopes can include all records.
- **Claude AI analysis:** cited answers and proposed actions with validation measures. Unknown citations or malformed claims trigger evidence fallback; malformed AI actions fall back to rule-based suggestions. Citations must still be reviewed for semantic correctness. Model choice is configurable via `ANTHROPIC_MODEL`; verify it against the models available to your Anthropic account.
- Download Markdown and evidence CSV or print a report. Exports include the analysis mode, selection method and generated recommendations when available.

Before a public rollout, add authenticated user accounts, per-account quotas/rate limiting, a retention policy, and a larger representative evaluation dataset. Avoid uploading sensitive customer data.
