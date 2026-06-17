# Instagram Cold DM AI Assistant

Personal-use Instagram cold DM assistant for market validation. The system receives Instagram DM replies through the official Meta webhook, buffers burst messages, generates AI replies with Google AI Platform-compatible Gemma calls, stores all conversation state in Supabase, and provides a lightweight FastAPI/Jinja2 dashboard.

## What is implemented

- FastAPI webhook receiver at `/instagram/webhook`
- Per-prospect burst message buffering before AI reply generation
- Supabase persistence for prospects, messages, templates, analytics, and dashboard metrics
- Google AI Platform-compatible chat engine for live replies
- Typing indicator and human-like delay simulation before sending replies
- Manual analytics AI job separated from the live chat pipeline
- Dashboard with market validation summary, prospect list, conversation view, template manager, and analytics controls
- Context files loaded fresh on every AI request

## Setup

1. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Copy the environment template:

   ```bash
   cp .env.example .env
   ```

4. Fill in `.env` with your Supabase, Meta/Instagram, webhook, and Google AI credentials. Never commit `.env`.

## Environment variables

| Variable | Purpose |
|---|---|
| `APP_ENV` | Runtime environment, for example `development` or `production`. |
| `DEBUG` | Enables debug behavior when set to `true`. |
| `BASE_URL` | Public base URL for the deployed app. |
| `WEBHOOK_VERIFY_TOKEN` | Token used to verify Instagram webhook subscription requests. |
| `WEBHOOK_PATH` | Local webhook path. Default is `/instagram/webhook`. |
| `SUPABASE_URL` | Supabase project URL. |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service role key. Keep this private. |
| `META_APP_ID` | Meta Developer App ID used by Instagram webhooks and Graph API setup. |
| `INSTAGRAM_PAGE_ID` | Facebook Page ID connected to the Instagram Business Account. |
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | Instagram Business Account ID. |
| `INSTAGRAM_VERIFY_TOKEN` | Meta webhook verify token. The dashboard settings form also mirrors this value to `WEBHOOK_VERIFY_TOKEN`. |
| `INSTAGRAM_PAGE_ACCESS_TOKEN` | Meta Page access token for Instagram messaging APIs. |
| `INSTAGRAM_APP_SECRET` | Meta app secret used to verify webhook POST signatures. |
| `GOOGLE_API_KEY` | Google AI Platform API key. |
| `GOOGLE_AI_ENDPOINT` | Optional generateContent endpoint template. Default is `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`. |
| `GOOGLE_AI_MODEL` | AI model name. Default is `gemma-4-31b`. |
| `AI_MAX_OUTPUT_TOKENS` | Maximum AI reply tokens. |
| `AI_TEMPERATURE` | AI temperature. |
| `BURST_WAIT_SECONDS` | Per-prospect burst grouping wait window. |
| `BURST_MAX_MESSAGES` | Maximum messages to group before forcing a burst flush. |
| `TYPING_DELAY_MIN_SECONDS` | Minimum simulated typing delay. |
| `TYPING_DELAY_MAX_SECONDS` | Maximum simulated typing delay. |
| `DASHBOARD_USERNAME` | Optional Basic Auth username for the dashboard. If omitted, dashboard access is limited to localhost/private IPs. |
| `DASHBOARD_PASSWORD` | Optional Basic Auth password for the dashboard. Set with `DASHBOARD_USERNAME` to require credentials. |

## Database migration

Apply `migrations/supabase_schema.sql` in the Supabase SQL Editor for your project.

The schema creates tables for:

- `prospects`
- `messages`
- `templates`
- `template_versions`
- `analytics_results`
- `analytics_jobs`
- `dashboard_metrics`

It also adds `prospects.ai_reply_failed` for live AI failure tracking.

## Context files

The live AI assistant loads these files fresh on every request:

- `context/system_prompt.txt`
- `context/knowledge_base.md`
- `context/conversation_examples.md`

Replace placeholder content with verified business details before enabling live AI replies. The knowledge base is the only approved source for factual claims about products, pricing, FAQs, guarantees, timelines, and availability.

## Running the app

Run the FastAPI app with Uvicorn:

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Local routes:

- Dashboard: `http://localhost:8000/dashboard`
- Instagram webhook: `http://localhost:8000/instagram/webhook`
- Health check: `http://localhost:8000/health`

For local development, run the app behind a tunnel and set `BASE_URL` to the public tunnel URL. Configure the Meta App webhook callback URL as:

```text
https://YOUR_DOMAIN/instagram/webhook
```

The dashboard is protected when `DASHBOARD_USERNAME` and `DASHBOARD_PASSWORD` are set. If those are omitted, dashboard access is limited to localhost/private IP requests.

## Smoke test

Run the reusable smoke test using smoke environment values. It does not intentionally mutate `.env` or real Supabase data:

```bash
python scripts/smoke_test.py
```

The script starts Uvicorn on `127.0.0.1:8010`, runs `compileall` and module imports, verifies `/health`, dashboard login/session flow, `/dashboard/settings`, static CSS/JS assets, webhook GET verification, valid and invalid Meta webhook signatures, and burst message grouping.

## Dashboard workflow

Use the dashboard to manually track the two-step outreach flow from the PRD:

1. Create a prospect record when you start a conversation.
2. Use **Mark greeting sent** after manually sending `Hi` or `Hello`.
3. Create or select a template version.
4. After you manually send the actual cold DM, use **Mark template sent**.
5. When the prospect replies to the outreach message, the live AI pipeline can take over.
6. Open any prospect to view the full conversation, override status, update tags, and add notes.

The system intentionally does not send the first cold DM automatically.

## Template management

Templates are logical containers. Editing template copy creates a new immutable `template_versions` row so historical attribution remains accurate.

Dashboard template actions:

- Create a new template
- Create a new version for an existing template
- Archive a template
- View sends, seen count, replies, reply rate, conversions, and conversion rate per version

## Analytics

Live chat never performs analytics. Analytics is a separate manual job.

Run from CLI:

```bash
python -m jobs.analytics_job --batch-size 25 --max-prospects 100
```

The analytics job caps prospects at 100 by default. Use `--max-prospects` to set a different cap.

Or use the **Run analytics** button in the dashboard. The job analyzes stored conversations, writes `analytics_results`, updates prospect classifications, and recalculates `dashboard_metrics`.

## Project structure

```text
.
├── main.py
├── config.py
├── requirements.txt
├── .env.example
├── context/
│   ├── knowledge_base.md
│   ├── conversation_examples.md
│   └── system_prompt.txt
├── instagram/
│   ├── webhook.py
│   ├── sender.py
│   └── status_handler.py
├── burst/
│   └── handler.py
├── ai/
│   ├── context_builder.py
│   ├── chat_engine.py
│   ├── analytics_engine.py
│   ├── response_sender.py
│   └── pipeline.py
├── db/
│   ├── client.py
│   ├── prospects.py
│   ├── messages.py
│   ├── templates.py
│   ├── analytics.py
│   └── metrics.py
├── dashboard/
│   ├── routes.py
│   ├── templates/
│   └── static/
├── jobs/
│   └── analytics_job.py
├── utils/
│   ├── logger.py
│   ├── auto_reply_detector.py
│   └── delay.py
└── migrations/
    └── supabase_schema.sql
```
