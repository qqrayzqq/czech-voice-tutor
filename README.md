# 🇨🇿 Czech Voice Tutor

### Everyday Czech conversation practice in Telegram

Write or speak Czech, get a reply from an AI conversation partner, and review your mistakes in a Telegram Mini App. The project combines free conversation, everyday role-play, and exercises based on your own dialogue.

**Text & voice · Russian, Ukrainian and English explanations · Closed beta**

[Open in Telegram](https://t.me/czech_tutor_voice_bot) · [Project website](https://czech-voice-tutor.vercel.app/) · [Features](#features) · [How it works](#how-it-works) · [Tech stack](#tech-stack) · [Architecture](#architecture) · [Getting started](#local-setup)

---

## Who it is for

Czech Voice Tutor is for learners who want to use Czech more often: talk about their day, order a coffee, discuss work, or make an appointment. The main learning scenario is regular conversation practice on the way from A2 to B1/B2.

Choose your level and preferred reply length, then chat in Telegram. The tutor replies in Czech; detailed corrections and explanations open separately, so you can keep the conversation going. You can mix Czech with Russian, Ukrainian or English when a word is missing.

## Features

| Feature | What you can do |
| :--- | :--- |
| 💬 **Free conversation** | Chat by text or voice with context from your profile and recent exchanges. |
| 🎙️ **Spoken replies** | Listen to Czech responses and read their text. If speech synthesis fails, receive a text reply. |
| ✍️ **Corrections and explanations** | Review your original phrase, corrected fragments, and explanations in Russian, Ukrainian or English. Errors and optional style advice are kept distinct. |
| 🌍 **On-demand translation** | Select a word or passage in a saved response and translate it through DeepL. |
| 🎭 **Everyday situations** | Start with one of nine topics: introductions, work, cafés, shopping, housing, medical appointments, transport, documents, or the post office. |
| 📝 **Practice recaps** | Get a conversation summary and a follow-up exercise with hints and an explanation. |
| ⚙️ **Personal preferences** | Set your level, reply length, text or voice output, and Russian, Ukrainian or English interface and explanation language. Each setting saves independently. |
| 📅 **Practice habits** | Track activity and day streaks, with optional reminders that respect your time zone. |

An owner-only **beta dashboard** provides access requests, participant management, feedback, issue reports, quotas, spending, and technical events.

## How it works

1. Open the bot and choose your language and level. Closed-beta participants need approval first.
2. Start a free conversation or choose an everyday situation in the Mini App.
3. Send a text or voice message. Clear transcripts continue the conversation without an extra confirmation step; the tutor asks a follow-up question if the meaning is unclear.
4. Receive a reply in Czech. Open corrections, explanations, or a translation when you need them.
5. Keep chatting or use `/finish` to review the session. AI-generated recaps become available after three exchanges.

```mermaid
flowchart LR
    Text["Text message"] --> Dialogue["Conversation in Czech"]
    Voice["Voice message"] --> ASR["Soniox transcription"]
    ASR --> Dialogue
    Dialogue --> Reply["Text or spoken reply"]
    Reply --> Review["Corrections and translation in Mini App"]
    Review --> Practice["Next exchange or practice recap"]
```

> **Voice recognition has limits.** When needed, you can edit the transcript in the Mini App and confirm it in chat. ASR may change what it hears, so a transcript is not proof of what the learner actually pronounced. The project does not assess pronunciation at the phoneme level.

## Tech stack

| Area | Technologies | Purpose |
| :--- | :--- | :--- |
| Backend | **Python 3.12**, `asyncio`, **FastAPI**, Uvicorn | Async processing, HTTP API, and Telegram webhook. |
| Telegram | **aiogram 3** | Messages, commands, buttons, and Mini App entry points. |
| Persistence | **PostgreSQL**, **SQLAlchemy Async**, Psycopg 3, **Alembic** | Profiles, conversations, corrections, processing jobs, quotas, and migrations. |
| Contracts & HTTP | **Pydantic 2**, **HTTPX** | External JSON validation and provider requests. |
| Conversation & feedback | **OpenAI Chat Completions**, `gpt-6-luna` | Czech replies, structured corrections, recaps, and optional context compaction. |
| Speech recognition | **Soniox**, `stt-async-v6` | Asynchronous voice-message transcription. |
| Speech synthesis | **HeyGen via OpenRouter**, `lameenc` | `heygen/heygen-voice-1-turbo:free`, with in-memory MP3 encoding. |
| Translation | **DeepL API** | Translation of selected passages on request. |
| Mini App | **HTML, CSS, JavaScript / ES Modules**, Telegram WebApp API | Buildless UI with locally hosted Inter fonts and Lucide icons. |
| Hosting | **Vercel** | HTTP application, static pages, and reminder scheduling. |
| Development | **uv**, **pytest**, **pytest-asyncio**, **Ruff**, **Node.js test runner** | Dependency management, Python checks, and client-module tests. |

See [pyproject.toml](pyproject.toml) for dependencies and CLI entry points, and [uv.lock](uv.lock) for pinned versions. The model identifiers above match the adapters in the current code.

## Architecture

The application is a **modular monolith**. Telegram handlers and HTTP routes call shared application services. Those services coordinate access, context, generation, and persistence; database queries and provider calls live in separate packages.

```mermaid
flowchart TB
    Telegram["Telegram Bot"] --> Handlers["telegram/ — handlers"]
    MiniApp["Mini App — HTML, CSS, JavaScript"] --> API["api/ — FastAPI"]
    Handlers --> Tutor["tutor/ — use cases and policies"]
    API --> Tutor
    Tutor --> Persistence["persistence/ — SQLAlchemy"]
    Persistence --> DB[("PostgreSQL")]
    Tutor --> Integrations["integrations/ — HTTP adapters"]
    Integrations --> LLM["OpenAI — conversation, corrections, recaps"]
    Integrations --> ASR["Soniox — speech recognition"]
    Integrations --> TTS["OpenRouter / HeyGen — speech synthesis"]
    Integrations --> Translation["DeepL — translation"]
```

### Implementation decisions

- **Structured model output.** JSON Schema and Pydantic define the response contract for Czech replies, corrections, and explanations. The Mini App reads saved feedback without generating it again.
- **Short transactions.** External AI calls run outside database transactions. Generation, storage, and delivery have separate states.
- **Duplicate protection.** Telegram IDs, unique constraints, revisions, and processing leases limit duplicate message and button processing. External delivery does not have an exactly-once guarantee.
- **Spending controls.** Pilot mode reserves budget before paid stages, enforces personal quotas, and limits concurrent work. Unknown costs retain their reservations.
- **Access checks.** The bot operates in private chats. The Mini App sends `initData` in `X-Telegram-Init-Data`; the server validates its signature, age, access rights, and ownership of requested data.
- **Bounded context.** The model receives a selected portion of conversation history. Optional memory combines an older-dialogue summary, source quotes, and recent exchanges; it is disabled by default.
- **Reply recovery.** `/recover` returns a saved, undelivered text reply from the current context without another LLM or TTS call.

### Project structure

```text
src/czech_tutor/
├── main.py           # Local polling entry point
├── config.py         # Environment settings and validation
├── telegram/         # Handlers, commands, buttons, Mini App authentication
├── api/              # FastAPI webhook and HTTP routes
│   └── static/       # Public entry page and Mini App HTML, CSS, JS, fonts, icons
├── tutor/            # Conversation, practice, voice, memory, access, quotas
├── integrations/     # OpenAI, OpenRouter, Soniox, DeepL adapters
└── persistence/      # SQL queries, transactions, and ORM models
    └── models/
migrations/           # Alembic migrations
pyproject.toml        # Dependencies, CLI entry points, tool configuration
uv.lock               # Pinned dependency versions
vercel.json           # Hosting and schedule configuration
.env.example          # Environment template
```

## Local setup

You need **Python 3.12**, **uv**, an available **PostgreSQL** database, a Telegram bot token, and an OpenAI API key. For text-only use, disable speech synthesis and leave the other provider keys unset.

### 1. Install dependencies

Run from the project root:

```bash
uv sync --locked
cp -n .env.example .env
```

### 2. Configure the environment

Minimum `.env` configuration for a text bot:

```dotenv
TELEGRAM_BOT_TOKEN=<your_bot_token>
ALLOWED_USER_IDS=<your_numeric_Telegram_ID>
OPENAI_API_KEY=<your_OpenAI_key>
DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/czech_tutor
TTS_ENABLED=false
```

Create the `czech_tutor` database first; Alembic creates its tables. `ALLOWED_USER_IDS` accepts comma-separated positive numeric IDs. Keep real keys and passwords in `.env` or your hosting environment.

### 3. Apply migrations and start the bot

```bash
uv run alembic upgrade head
uv run czech-tutor
```

Open a private chat with your bot and send `/start`. Stop the local process with `Ctrl+C`.

> Migrations modify the database in `DATABASE_URL`. Polling receives real Telegram messages, and replies use a paid API. Run one polling process per bot with no active webhook. Use `czech-tutor-webhook --status` to inspect the registered webhook.

### Optional configuration

| Variable | Purpose |
| :--- | :--- |
| `SONIOX_API_KEY` | Enables incoming voice transcription. Without it, text input remains available. |
| `OPENROUTER_API_KEY` | Required when `TTS_ENABLED=true` for HeyGen speech synthesis. |
| `TTS_VOICE` | Speech voice; defaults to `nadine`. |
| `DEEPL_API_KEY` | Enables on-demand translation of saved responses. |
| `MINI_APP_URL` | Public HTTPS Mini App URL, such as `https://<your-domain>/mini-app/`. |
| `TELEGRAM_WEBHOOK_SECRET` | Secret used to authenticate incoming webhook requests. |
| `TELEGRAM_WEBHOOK_MAX_CONNECTIONS` | Webhook connection count; defaults to `4`. Re-register the webhook after changing it. |
| `PILOT_ENABLED` / `ADMIN_USER_IDS` | Enable the closed pilot with admission, quotas, and budgets; administrator IDs are required. |
| `PILOT_DAILY_BUDGET_USD` / `PILOT_MONTHLY_BUDGET_USD` | Shared pilot AI budgets; default to `2` / `12` USD. |
| `MEMORY_ENABLED` | Enables older-context compaction; requires `PILOT_ENABLED=true`, defaults to `false`. |
| `CRON_SECRET` | Protects the reminder endpoint; 16–256 characters. Configure it separately; it is not yet listed in `.env.example`. |

See [.env.example](.env.example). Incoming voice recognition and spoken replies use different keys: `SONIOX_API_KEY` and `OPENROUTER_API_KEY`.

<details>
<summary><strong>HTTP API, public page, Mini App, and Vercel</strong></summary>

Start the HTTP application locally:

```bash
uv run uvicorn czech_tutor.api.asgi:app --host 127.0.0.1 --port 8000
```

- `GET /` serves the public introduction and links to Telegram and GitHub, without Telegram authentication or user-data queries.
- `GET /health` reports application status; it does not check the database or AI providers.
- `/mini-app/` serves the UI. Personal data requires a Telegram launch and valid `initData`.
- `POST /telegram/webhook` accepts Telegram updates and validates the webhook secret.

Local polling handles chat messages; the Mini App also needs an HTTP server. Configure a public HTTPS address accessible from the learner's device.

For deployment, the project uses Vercel: `pyproject.toml` defines the entry point, and `vercel.json` defines the reminder schedule. Set the hosting environment, apply migrations to the intended database, and deploy. Once deployment is ready, register the webhook:

```bash
uv run czech-tutor-webhook "https://<your-domain>/telegram/webhook"
uv run czech-tutor-webhook --status
uv run czech-tutor-menu
```

These CLI commands use your current environment, which must match the deployed bot. Registration accepts messages and button callbacks while preserving pending updates. `czech-tutor-menu` updates commands and the Mini App button without AI calls.

Reminders are opt-in. The scheduler calls `/api/internal/reminders/run`; sending is disabled without `CRON_SECRET`.

</details>

## Bot commands

| Command | Action |
| :--- | :--- |
| `/start` | Start onboarding, choose a language, and refresh the menu. |
| `/profile` | Open Mini App preferences. |
| `/finish` | Finish the current practice session and review its results. |
| `/usage` | Check remaining personal quotas and reset time. |
| `/voice` | Return to a voice job and saved, undelivered replies. |
| `/reset` | Start a new context while keeping the profile and previous feedback. |
| `/recover` | Get a copy of the latest saved, undelivered text reply. |
| `/delete_history` | Delete learning history after confirmation. |
| `/help` | Open usage instructions. |

The menu reflects enabled features: `/voice` requires Soniox, while practice recaps and quotas require pilot mode. The owner can open `/admin` when pilot mode and the Mini App are enabled.

## Closed beta and data

With `PILOT_ENABLED=false`, access is limited to `ALLOWED_USER_IDS`. Pilot mode adds requests, manual admission, personal quotas, and a shared budget. Pilot capacity is 15 ordinary participants; revoking access does not release a used place.

<details>
<summary><strong>Default pilot limits</strong></summary>

| Resource | First 24 hours | Next 6 days, per day | Afterwards, per day |
| :--- | ---: | ---: | ---: |
| Incoming voice messages | 15 / 1200 seconds | 6 / 480 seconds | 6 / 480 seconds |
| Model replies | 25 | 10 | 8 |
| Spoken replies | 25 | 10 | 8 |

The trial begins with the first confirmed reply delivery. Both the voice-message count and total-duration limit apply. Daily quotas reset at midnight in Prague; `/reset` and history deletion do not reset them. Administrators are accounted for separately.

Application limits: voice messages up to **90 seconds / 5 MiB**, text up to **2000 characters**, up to **4** concurrent heavy operations, and up to **20** speech-synthesis starts per 60 seconds in pilot mode.

Application budgets control admission to new AI stages. Hosting and provider bills need their own spending limits.

</details>

PostgreSQL stores profiles, messages, corrections, and practice results. Processing sends the required data to the corresponding provider: conversation text to the model, audio to Soniox, Czech replies to speech synthesis, and selected passages to DeepL.

`/delete_history` deletes application learning content while retaining access, quotas, the spending ledger, and technical deduplication records. It does not delete messages in Telegram or data held by providers. The Mini App's privacy and contact page explains data handling.

## Checks

The main checks use fake external services and do not require paid generations:

```bash
uv run pytest -q
uv run ruff check src tests
uv run ruff format --check src tests
node --test tests/api/*.mjs
```

Client checks require Node.js. In the current working copy, `tests/` is locally excluded from Git; these commands require that directory to be present.

<details>
<summary><strong>Integration checks with local PostgreSQL</strong></summary>

Set `PILOT_TEST_DATABASE_URL` to a separate local PostgreSQL instance, then run:

```bash
uv run pytest -q tests/persistence/test_pilot_postgresql.py
```

This suite checks migrations and concurrent resource reservations through independent connections. It only permits `localhost`, `127.0.0.1`, and `::1`; the connection needs permission to create schemas. Each test creates and removes its own temporary schema.

Without the variable, the suite is skipped. A skipped run does not verify PostgreSQL behavior.

</details>

## Current limitations

- The project is in closed beta. Access depends on approval and available quotas.
- AI can make mistakes in Czech, corrections, and explanations. Practice recaps are not a language-level certification or proof of mastery.
- Spoken replies depend on the configured HeyGen model. If it fails, the application uses text without switching to a paid speech model.
- A new explicit `/recover` command can return a copy of an already delivered reply if delivery confirmation was lost.
- Flashcards and quizzes are marked as upcoming in the UI. Current practice includes conversations and exercises based on their recaps.
