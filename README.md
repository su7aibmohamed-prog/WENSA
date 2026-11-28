# WENSA · وَنَسَة 🇸🇩

**A Telegram community platform for Sudanese youth worldwide.** Anonymous confessions, a Sudanese lounge,
quizzes and competitions, opportunities, a moderated marketplace, culture, community discovery, a
directory, points/streaks/badges, referrals, and a role-based admin panel. User-facing text is in
Sudanese Arabic.

Stack: Python 3.12+ · aiogram 3 · PostgreSQL 16 · SQLAlchemy 2 (async) · Alembic · Redis · APScheduler ·
Pydantic Settings · structlog · pytest · Docker.

---

## 1. Architecture

```
Telegram ──► aiogram Dispatcher
               │  outer middlewares (per update, in order)
               │   1. ThrottlingMiddleware  – Redis anti-flood (25 updates / 10 s / user)
               │   2. DbSessionMiddleware   – one DB transaction per update (commit / rollback)
               │   3. UserMiddleware        – upsert user, resolve role by numeric ID, block banned users
               ▼
            Routers (order matters)
               errors → start/commands → forms engine → user sections → admin (IsStaff) → fallbacks
               ▼
            Services (business rules, transactions, idempotency)  ──► Repositories / ORM ──► PostgreSQL
               ▼                                                    Redis (FSM state + rate limits)
            Publisher ──► Telegram channels          Scheduler ──► daily question, ad expiry, competitions
```

```
wensa/
├── app/
│   ├── __main__.py            # entrypoint: python -m app (startup, seeding, polling, graceful shutdown)
│   ├── core/                  # config (Pydantic), logging (structlog + secret redaction), enums/RBAC, Arabic texts, constants
│   ├── database/              # declarative base (naming conventions), async engine/session
│   ├── models/                # 27 tables: users, content, quiz, catalog, admin
│   ├── repositories/          # user data access
│   ├── services/              # points, referrals, achievements, confessions, moderation, quizzes,
│   │                          # marketplace, catalog, publisher, ratelimit, content_filter, broadcast,
│   │                          # scheduler, audit, admins (RBAC), settings_store, stats, seed, demo_content
│   ├── bot/
│   │   ├── handlers/          # one router per main-menu section + reports + fallbacks/errors
│   │   ├── keyboards/         # consistent keyboards (every screen has back + home)
│   │   ├── middlewares/       # throttling, DB session, user/ban
│   │   ├── filters/           # HasPermission / IsStaff (numeric-ID RBAC)
│   │   ├── forms.py           # generic FSM form wizard (validation, preview/confirm, permission re-check)
│   │   ├── callbacks.py       # typed CallbackData factories for every button
│   │   └── factory.py         # dispatcher assembly
│   └── admin/                 # admin panel: home/stats/logs/admins/channels/words/broadcast, moderation & reports,
│                              # users & points, generic content CRUD, quizzes & competitions
├── migrations/                # Alembic (async) — initial schema
├── tests/                     # 66 tests on real PostgreSQL + Redis (see §9)
├── scripts/                   # seed.py, backup.sh, restore.sh
├── docker/entrypoint.sh       # runs `alembic upgrade head` then starts the bot
├── Dockerfile · docker-compose.yml · requirements*.txt · alembic.ini · pyproject.toml · .env.example
```

### Key design decisions
| Concern | How it is handled |
|---|---|
| **Points integrity** | Append-only `points_transactions` ledger with a unique `(user_id, reason, ref_key)` key → every award is idempotent. Cached `users.points` updated atomically in the same transaction; `CHECK points >= 0`. |
| **Quiz manipulation** | Unique `(user_id, question_id)` on `quiz_answers` — one attempt per question, enforced by the DB (tested with 5 concurrent submissions). Future questions and inactive competitions are rejected. |
| **Referral abuse** | Only brand-new users can be attributed; self/bot/banned referrals rejected; one referral per user (DB unique); reward only after the friend **picks a country and actually participates** (answer/vote); idempotent ledger key; max 10 rewarded referrals per referrer per day. Opening the bot never earns points. |
| **Anonymity** | Confession sender is stored only for moderation/abuse handling. Public posts and the moderator review screen contain **no identity**. Moderators can ban a sender without seeing who it is. Only a Super Admin can reveal a sender, and every reveal is audit-logged. |
| **Admin auth** | Roles (`super_admin`, `admin`, `moderator`) resolved strictly from numeric Telegram IDs (`ADMIN_IDS` + `admins` table). Permission re-checked when a form is submitted (revoked roles can't finish). Staff can only act on users with a lower role. |
| **Moderation** | Row-locked (`SELECT … FOR UPDATE`) and idempotent approve/reject. If channel publishing fails, the item stays pending and the admin sees the reason. Owners are notified after commit. |
| **Spam** | Redis rate limits (global + per action: 3 confessions/h, 3 ads/day, 10 reports/day, 5 seller contacts/h); link/@mention/phone blocking in anonymous content and ads (incl. Eastern-Arabic digits); banned-word list with Arabic normalisation (tashkeel, letter variants, elongation) editable from the admin panel; 7-day duplicate detection. Invalid submissions don't consume quota. |
| **Privacy in marketplace** | Seller chooses "show my @username" or "contact via bot". Relay contact requires the buyer's explicit consent to share their account with the seller. |
| **Photos** | Stored as Telegram `file_id` (no media stored on our servers). Only compressed photos are accepted — image *files* are refused because they can carry EXIF metadata such as GPS location; Telegram strips EXIF from compressed photos. Users are warned not to include faces/names in anonymous photos, and moderators see the photo before anything is published. Captions are kept under Telegram's 1024-char limit (≤900 chars of text with a confession photo; long ad descriptions are shortened in the caption). Albums: the first photo is used, the rest ignored silently. |
| **Concurrency** | Per-user event isolation (Redis lock in production) serialises a user's updates so rapid double-taps can't race on conversation state. |
| **Errors** | Telegram errors handled per call (Forbidden → user marked `blocked_bot`; RetryAfter → backoff); global error handler replies politely and logs; secrets/tokens and message content are redacted from logs. |

---

## 2. Implemented features

**Main menu (11 sections, all functional):** 💬 الفضفضة والاعترافات · ☕ الونسة السودانية · 🏆 التحديات والمسابقات ·
💼 فرصتك · 🛍 السوق السوداني · 🎵 الفن والطرب · 👥 مجتمعنا · 📍 دليلك · 👤 حسابي · ⭐ نقاطي · 📢 شارك البوت.
Every screen has 🔙 back and 🏠 home; navigation edits the message in place (no chat clutter).

- **Confessions:** confession / story / question / anonymous message, with an optional photo → preview → moderation queue → admin approve/reject (with reason) → published to the confessions channel with a 🚩 report button; "my submissions" with status.
- **Lounge:** jokes, Sudanese expressions, cultural questions, daily discussion (latest + "🔄 another"), daily poll with live results, approved member stories, "share your story".
- **Challenges:** question of the day, general & Sudanese-culture quizzes (random unanswered), competitions with leaderboards, competition history with winners, weekly & monthly leaderboards.
- **Opportunities:** jobs, scholarships, free courses, remote, training, volunteering — title, description, location, deadline, apply link; expired deadlines hidden.
- **Marketplace:** 5 categories, guided ad form with an optional product photo, admin review, 30-day expiry, privacy-respecting contact, reporting, withdraw own ads.
- **Culture:** artists, music recommendations, poetry, literary quotes, cultural facts — links to official sources only (no media redistribution).
- **Community:** interest selection, suggested communities (by interests/city), all communities with invite links, aggregate-only city discovery (opt-in, no identities), upcoming events.
- **Directory:** services / initiatives / organizations / businesses, browse by country → city, text search.
- **Profile & gamification:** country, city, interests, visibility, badges (9 achievements), streaks with 7-day bonus, points history, referral link with share button.
- **Admin panel (`/admin`):** statistics · moderation queue · reports (remove from channel / dismiss) · user search, ban/unban, points adjust · question builder & QOTD scheduling/publishing · competitions (create/end/announce winner) · CRUD + publish for opportunities, lounge, polls, culture, directory, communities, events · broadcast (rate-limited, background, report) · audit log · banned words · channel config + permission check · admin/moderator management.
- **Scheduler:** auto-posts today's question at `DAILY_POST_HOUR` (with retries), expires ads, starts/ends competitions and announces winners.

---

## 3. Installation (local development)

Requirements: Python 3.12+, PostgreSQL 14+, Redis 6+.

```bash
git clone <your-repo> wensa && cd wensa
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # then edit: BOT_TOKEN, ADMIN_IDS, DATABASE_URL (localhost), REDIS_URL (localhost)
```

## 4. Database setup

```bash
# create role + database (example)
sudo -u postgres psql -c "CREATE USER wensa PASSWORD 'strong-password';"
sudo -u postgres psql -c "CREATE DATABASE wensa OWNER wensa;"

alembic upgrade head                 # create schema (27 tables)
python -m scripts.seed               # reference data (also runs automatically at startup)
python -m scripts.seed --demo        # optional Sudanese starter content; samples are marked «تجريبي»
```

Backups: `DATABASE_URL=... BACKUP_DIR=./backups scripts/backup.sh` (gzip, `chmod 600`, 14-day rotation);
restore with `scripts/restore.sh backups/wensa_<timestamp>.sql.gz`. docker-compose runs a nightly backup service.

New migration after model changes: `alembic revision --autogenerate -m "describe change"` then `alembic upgrade head`.

## 5. Telegram BotFather configuration

1. Open **@BotFather** → `/newbot` → name `WENSA | وَنَسَة`, choose a username (e.g. `wensa_sd_bot`). Put the token in `BOT_TOKEN`.
2. `/setdescription` → `مساحتك السودانية للونسة والتواصل والفرص والترفيه 🇸🇩`
3. `/setabouttext` → `وَنَسَة — مجتمع الشباب السوداني حول العالم ❤️`
4. `/setuserpic` → brand avatar (see §11 for colours).
5. `/setjoingroups` → **Disable** (WENSA is private-chat only; it ignores group messages anyway).
6. `/setprivacy` → leave **Enabled**. Inline mode is not used.
7. Commands are registered automatically at startup (`/start /profile /points /help /cancel`, plus `/admin` for staff).
8. Get your numeric user ID (e.g. from **@userinfobot**) and put it in `ADMIN_IDS` (comma-separated for several super admins).

## 6. Channel configuration

Create four channels (public or private): **WENSA Main** (ads, events), **WENSA Confessions**, **WENSA Opportunities**,
**WENSA Entertainment** (lounge, polls, question of the day, competition results).

For each channel:
1. Add the bot as **Administrator** with **Post messages**, **Edit messages** and **Delete messages**.
2. Get the channel ID: use `@channelusername` for public channels, or the numeric `-100…` ID (forward a channel post to a bot such as @userinfobot / @RawDataBot to read it).
3. Put it in `.env` (`MAIN_CHANNEL_ID`, `CONFESSIONS_CHANNEL_ID`, `OPPORTUNITIES_CHANNEL_ID`, `ENTERTAINMENT_CHANNEL_ID`) **or** set it at runtime: `/admin → ⚙️ القنوات → ✏️` (stored in DB, overrides env).
4. Press **🔎 فحص صلاحيات البوت** in the same screen — it verifies the bot can post and delete in each channel.

## 7. Commands to run locally

```bash
python -m app                        # run the bot (long polling)
pytest -q                            # full test suite (needs PostgreSQL + Redis, see §9)
ruff check app tests scripts         # lint
alembic upgrade head / alembic check # migrate / verify models == migrations
```

## 8. Deployment (Docker Compose)

```bash
cp .env.example .env                 # set BOT_TOKEN, ADMIN_IDS, POSTGRES_PASSWORD and the same password in DATABASE_URL
docker compose up -d --build         # bot + postgres + redis + nightly backup
docker compose logs -f bot           # JSON logs
docker compose exec bot python -m scripts.seed --demo   # optional starter content
```

The bot container runs `alembic upgrade head` on every start, runs as a non-root user, and restarts
automatically. Postgres/Redis data live in named volumes; backups land in `./backups`.
On any other host (VPS, Railway, Fly.io…): provide the env vars, run `alembic upgrade head`, then `python -m app`.
Run **exactly one** bot instance per token (long polling). Optional `TELEGRAM_API_URL` targets a self-hosted Bot API server.

## 9. Testing

```bash
createdb wensa_test   # owned by the DB user in TEST_DATABASE_URL
TEST_DATABASE_URL=postgresql+asyncpg://wensa:wensa@localhost:5432/wensa_test \
TEST_REDIS_URL=redis://localhost:6379/15 pytest -q
```

The suite builds the schema by running the real Alembic migrations, uses real PostgreSQL and Redis, and
feeds genuine Telegram `Update` objects through the full dispatcher with a recorded mock Bot API. It covers:
registration, referrals (activation rules, self/invalid/banned/bot, daily cap, DB uniqueness), points
(idempotency, ledger = balance, streaks & bonus, non-negative adjustments, leaderboards), quizzes (single
attempt, concurrent double submit, unavailable/future/inactive, competitions & winners), confessions (E2E flow,
filters, duplicates, rate limit), moderation (anonymous publishing, idempotent approval, rejection reasons,
publish failure keeps pending, ban without reveal, audited reveal), reports (dedupe, threshold alert, removal),
marketplace (E2E form, review, relay contact with consent, expiry, withdraw, ownership), admin authorization
(non-staff, username impostor, moderator/admin limits, revoked role mid-form, env super-admin protection),
rate limiting & throttling, content filter, admin content CRUD + channel publish/edit, scheduler jobs,
broadcast, commands during forms, group-chat isolation, photo attachments (review, publishing, caption limits,
image-file refusal, albums), concurrent taps from the same user, and two **button crawlers** that click every reachable
inline button as a user (~150) and as a super admin (~340). One test launches the real `python -m app`
process against a local fake Bot API server (polling, Redis FSM, graceful SIGTERM shutdown).

## 10. Environment variables

See `.env.example` (every variable documented). Required: `BOT_TOKEN`, `ADMIN_IDS`, `DATABASE_URL`, `REDIS_URL`.
Optional: channel IDs, `TIMEZONE` (default `Africa/Khartoum`), `DAILY_POST_HOUR`, `AD_TTL_DAYS`, `LOG_LEVEL`,
`LOG_JSON`, `USE_REDIS_STORAGE`, `TELEGRAM_API_URL`.

## 11. Brand

Deep navy `#0B1F3A` (primary), Sudanese red `#D21034` (accents), white `#FFFFFF`, subtle green `#007229`.
Use them for the bot avatar and channel covers. Tone: short, warm Sudanese Arabic; consistent emoji per section.

## 12. Known limitations / next steps

- Not yet exercised against the live Telegram servers from this build environment (no outbound access to `api.telegram.org`); verify with a real token before launch (§5–6).
- One photo per confession/ad (no multi-photo albums); photos are reviewed by humans, not scanned automatically.
- Moderation is rules + human review (no ML classifier).
- Quiz questions can be disabled but not edited after creation.
- Expired ads are hidden and contact is disabled, but the original channel post is not edited.
- Long polling, single instance; add a webhook mode for horizontal scaling.
