# QueryAgent

**An Agentic Natural-Language Business Analytics System**

QueryAgent lets non-technical business users ask questions about their own PostgreSQL data in plain
language (text or voice), see results as tables, charts and dashboards, and keep a history of their
conversations. It uses a **single-agent** architecture.

This repository contains:

| Part | Folder | What it is |
|---|---|---|
| Application frontend | `frontend/` | HTML5, CSS3, vanilla JavaScript, Chart.js, Lucide icons (no build step) |
| Backend API | `backend/` | FastAPI, SQLAlchemy, PostgreSQL, Alembic |
| Marketing website | `website/` | Home, Features, How It Works, About Us, Contact Us |
| Browser smoke test | `tests/` | Playwright layout/navigation checks |

## Status of the features

| Feature | Status |
|---|---|
| Sign up, log in, log out, current user (`/me`), session cookie (JWT, HttpOnly) | Working: frontend and backend connected |
| Remember me, edit profile (name, username), change password | Working |
| Forgot password with a one-time code (OTP) sent by email | Working. Needs SMTP credentials to send real email (see below) |
| Companies: create, list, rename, delete (per user, ownership enforced) | Working |
| Customer PostgreSQL connection per company: test, save, edit, remove, encrypted password | Working |
| Chat that turns questions into SQL and answers (the agent), voice input | **Not built yet**: the chat page still has its pre-existing placeholder behaviour |
| Chart/dashboard generation from real data, See Data, schema analysis | **Not built yet** (pages exist, protected by login, no data backend) |
| Privacy & Permissions backend, Help assistant backend, chat history on the server, profile photo, e-mail change | **Not built yet** |

Nothing in the application fakes these: pages that have no backend say so instead of showing made-up data.
(Two pre-existing temporary demo hooks in `frontend/js/pages/chat.js` are marked in the code and are untouched.)

## Prerequisites (Windows)

- Python 3.12 or newer (tested target: 3.14)
- PostgreSQL (with pgAdmin) running locally
- Node.js (only for the optional browser smoke test)
- VS Code

## Project structure

```
queryAgent/
  index.html                 opens the website
  package.json               npm start / npm test
  backend/
    .env.example             copy to .env and fill in
    alembic.ini
    requirements.txt         what to install
    requirements-lock.txt    pinned versions of a working install
    pytest.ini
    app/
      main.py                FastAPI app, CORS, routers
      api/dependencies.py    current user + company ownership checks
      api/v1/auth.py         signup, login, logout, me, profile, change password, forgot/verify/reset (OTP)
      api/v1/companies.py    company CRUD
      api/v1/database_connections.py   customer PostgreSQL connection per company
      core/                  config, security (hashing, JWT), crypto (Fernet), otp, rate_limit
      db/                    engine/session, declarative base
      models/                User, Company, PasswordResetOTP, DatabaseConnection
      schemas/               Pydantic request/response models
      services/              email delivery, OTP rules, customer DB connection test
    migrations/versions/     Alembic migrations (never delete these)
    tests/                   pytest suite
  frontend/
    pages/                   login, signup, forgot-password, chat, database, see-data, dashboard-*, settings, privacy-permissions, help-support
    js/shared/config.js      API address (edit here if the backend is elsewhere)
    js/shared/api.js         fetch wrapper (cookies, errors)
    js/shared/session.js     login guard, profile, logout, status pill
    css/  js/  assets/
  website/                   marketing website (own HTML/CSS/JS per page)
```

## First-time setup (PowerShell)

Open the `queryAgent` folder in VS Code, then open a terminal (**Terminal > New Terminal**).

### 1. PostgreSQL database

In pgAdmin (or `psql`) create an empty database for the application, for example `queryagent_db`.
This is QueryAgent's **own** database (users, companies, saved connections). It is different from the
customer databases users connect later.

### 2. Backend environment

```powershell
cd backend

# create the virtual environment once (skip if .venv already exists on your machine)
py -m venv .venv

# activate it (if PowerShell blocks scripts, run this first:  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass)
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configuration (`backend/.env`)

If you already have a `backend/.env`, keep it and add the new keys from `.env.example`
(`ENCRYPTION_KEY` is required for database connections; the others have defaults).
Otherwise:

```powershell
Copy-Item .env.example .env
```

Generate the two secrets and paste them into `.env`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

- first value  -> `SECRET_KEY`
- second value -> `ENCRYPTION_KEY` (keep a backup; without it saved database passwords cannot be read)

Set `DATABASE_URL` to your database, for example
`postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/queryagent_db`.
If the password contains `@ : / # %`, URL-encode it (for example `@` becomes `%40`).

`.env` is ignored by git. Never share it and never put real secrets in this README.

### 4. Database migrations (safe procedure)

Migrations only **add** things (a nullable `users.username` column and two new tables). Nothing is dropped.

```powershell
# optional but recommended: a backup first (adjust the user name)
pg_dump -U postgres -h localhost -d queryagent_db -F c -f queryagent_backup.dump

alembic heads      # must show exactly one head: b3f1a9c2d7e4
alembic current    # shows where your database is now (e4f4e2150364 before this update)
alembic upgrade head
alembic current    # should now show b3f1a9c2d7e4 (head)
```

Rolling back only this update (removes the new tables and the new column, keeps users/companies):
`alembic downgrade e4f4e2150364`.

Never run `alembic downgrade base`, never drop the database, and never delete files in `migrations/versions/`.

### 5. Start the backend (terminal 1)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --port 8000
```

- API: <http://localhost:8000>
- Interactive API documentation: <http://localhost:8000/docs>
- Health check: <http://localhost:8000/health>

### 6. Start the frontend (terminal 2)

The frontend is static files. It runs on its **own port** (8080) and calls the API on port 8000.

```powershell
cd path\to\queryAgent        # the project root (the folder that contains frontend, backend, website)
py -m http.server 8080
```

(`npm start` does the same.)

- Website: <http://localhost:8080/website/index.html>
- Application login: <http://localhost:8080/frontend/pages/login.html>

Open the app with **`localhost`** (not `127.0.0.1`) if the backend is also reached as `localhost`:
the frontend calls the API on the same host name it was opened from, and the login cookie is only
sent between pages and APIs on the same host name. Both `localhost` and `127.0.0.1` work, just do not mix them.

## Environment variables (`backend/.env`)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | required | QueryAgent's own PostgreSQL database |
| `SECRET_KEY` | required | Signs login tokens, keys the OTP hashes. 32+ characters in production |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | 30 | Session length |
| `REMEMBER_ME_EXPIRE_DAYS` | 7 | Session length when "Remember me" is ticked |
| `APP_ENV` | development | `production` turns on secure cookies and disables the console email backend |
| `FRONTEND_ORIGINS` | localhost/127.0.0.1 on 8080 and 5500 | Browser origins allowed by CORS (comma separated) |
| `COOKIE_SECURE` | automatic | `true` for https. Automatic: on in production |
| `COOKIE_SAMESITE` | lax | `lax`, `strict`, or `none` (needs https + `COOKIE_SECURE=true`) |
| `COOKIE_DOMAIN` | empty | Only if you need a shared cookie domain |
| `ENCRYPTION_KEY` | empty | Fernet key(s), comma separated, for customer database passwords |
| `BLOCK_PRIVATE_DB_HOSTS` | false | Refuse customer databases on private/local addresses (recommended on a public server) |
| `DB_CONNECT_TIMEOUT_SECONDS` | 8 | Timeout for testing a customer database |
| `OTP_LENGTH` | 6 | Digits in the code (the form assumes 6) |
| `OTP_EXPIRE_MINUTES` | 10 | Code lifetime |
| `OTP_MAX_ATTEMPTS` | 5 | Wrong guesses before the code is destroyed |
| `OTP_RESEND_COOLDOWN_SECONDS` | 60 | Minimum time between two codes |
| `OTP_MAX_REQUESTS_PER_HOUR` | 5 | Codes per account per hour |
| `RESET_TOKEN_EXPIRE_MINUTES` | 10 | Time allowed to set the new password after the code is verified |
| `EMAIL_BACKEND` | auto | `auto`, `smtp`, or `console` (development only) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_TLS`, `SMTP_USE_SSL`, `SMTP_TIMEOUT_SECONDS` | see `.env.example` | Email delivery |
| `RATE_LIMIT_ENABLED`, `TRUST_PROXY_HEADERS` | true, false | Rate limiting (per client IP, in memory) |

## Authentication flow

1. `POST /api/v1/auth/signup` creates the account (password hashed with Argon2).
2. `POST /api/v1/auth/login` checks the password and sets an **HttpOnly** cookie `access_token` (a signed JWT).
   JavaScript cannot read it; the token never appears in a response body, `localStorage` or `sessionStorage`.
3. Every protected page asks `GET /api/v1/auth/me` before it is shown. No valid session means a redirect to
   `login.html` (with a message: *please log in*, or *your session has expired*). Any later `401` does the same.
4. `POST /api/v1/auth/logout` clears the cookie.
5. CORS only allows the origins in `FRONTEND_ORIGINS`, with credentials. The browser sends the cookie because the
   frontend uses `credentials: 'include'` and the page and API share the same host name (`localhost`).

Deployment: serve the frontend and API over https, set `APP_ENV=production`, set `FRONTEND_ORIGINS` to the real
frontend URL, and edit `frontend/js/shared/config.js` (`API_BASE_URL`) if the API is not on port 8000 of the same host.
If they are on different sites use `COOKIE_SAMESITE=none` with `COOKIE_SECURE=true`.

## Forgot password (OTP, not a reset link)

Flow (`frontend/pages/forgot-password.html`):

1. The user enters their **email or username**.
2. `POST /auth/forgot-password` generates a random 6-digit code and emails it to the account's address.
3. The user types the code. `POST /auth/verify-otp` checks it and returns a one-time reset token.
4. The user chooses a new password. `POST /auth/reset-password` stores the new Argon2 hash.

The recovery identifier is email or username. Phone numbers are not supported because the User model has no phone field.

Security properties: the code is random and stored only as an HMAC (never in clear text), expires after
`OTP_EXPIRE_MINUTES`, allows `OTP_MAX_ATTEMPTS` guesses, can be used once, a new request invalidates older codes,
resend cooldown and hourly limit are stored in the database, forgot/verify/reset are rate limited per client IP,
the answer never reveals whether an account exists, emails are sent after the response (no timing hint), and the
code is never in an API response or a production log.

### Sending real email (SMTP)

OTP delivery needs an SMTP account. Without one the code cannot reach a user's mailbox.

Gmail example (needs 2-Step Verification and an **App password**, not your normal password):

```
EMAIL_BACKEND=smtp
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USE_TLS=true
SMTP_USERNAME=your.address@gmail.com
SMTP_PASSWORD=your-16-character-app-password
SMTP_FROM_EMAIL=your.address@gmail.com
```

Restart the backend after editing `.env`. If SMTP fails, the backend log shows `Could not send password reset email`
(without the code) and the user still sees the same neutral message.

**Development without SMTP:** with `EMAIL_BACKEND=auto` and no `SMTP_HOST` in `APP_ENV=development`, the email is printed in
the backend terminal instead of being sent (the log says "DEVELOPMENT EMAIL"). This lets you test the flow locally.
It is refused when `APP_ENV=production`.

## Customer PostgreSQL connection

On **Database** the user picks (or creates) a company and connects that company's PostgreSQL database.

- `GET    /api/v1/companies/{id}/database` saved connection (never contains the password)
- `PUT    /api/v1/companies/{id}/database` create/update. The connection is **tested first**; it is saved only if it works
- `POST   /api/v1/companies/{id}/database/test` test details, or the saved connection when the body is empty
- `DELETE /api/v1/companies/{id}/database` remove

Rules: one connection per company; only the company's owner can use these routes (others get `404`); the password is
encrypted with Fernet (`ENCRYPTION_KEY`) before it is stored and is never sent back; connections are opened read-only
with a timeout; failure messages are friendly and never contain the password. "Use SSL connection" maps to `sslmode=require`
(unticked: `disable`). Untick it for a local PostgreSQL without SSL.

This is separate from `DATABASE_URL`, which is QueryAgent's own database.

Security note: the server connects to hosts that users type in. On a public server set `BLOCK_PRIVATE_DB_HOSTS=true`
so users cannot point it at your internal network.

## Testing

### Backend (pytest)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest
```

The tests use a throw-away SQLite file in your temp folder, never your real database, send no real email, and use a fake
customer database. They cover signup/login/logout/me, cookies, CORS, profile, change password, company CRUD and ownership,
the whole OTP flow (expiry, attempts, reuse, cooldown, rate limit, no enumeration), and database connections
(encryption, ownership, validation).

### Frontend layout smoke test

```powershell
npm install
npx playwright install chromium
npm test
```

This checks every page for console errors, horizontal overflow at four screen sizes, navigation and sidebar. It answers
`/api/v1/**` with a fixed fixture so it does not need the backend.

### Manual end-to-end check (real backend)

1. Sign up at `login.html` > *Sign up*, then log in.
2. Settings: change your name, change your password.
3. Database: create a company, connect a PostgreSQL database, edit it, test it, disconnect it, delete the company.
4. Log out; open `frontend/pages/chat.html` and confirm you are sent to the login page.
5. Forgot password: request a code (read it from the email, or the backend terminal in development), set a new password, log in.

## Troubleshooting

| Problem | Cause / fix |
|---|---|
| `Python was not found` | Use `py` instead of `python`/`python3`, or install Python and tick *Add to PATH* |
| `Activate.ps1 cannot be loaded` | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and activate again |
| The app shows *Cannot reach the QueryAgent server* | Backend not running, or not on port 8000. Start it, or set `API_BASE_URL` in `frontend/js/shared/config.js` |
| Browser console: CORS error | The page origin is not in `FRONTEND_ORIGINS` (check scheme, host and port, no trailing slash). Restart the backend after editing `.env` |
| Login works but you are sent back to login | The cookie is not being stored/sent: open the app and the API with the same host name (`localhost` with `localhost`) |
| `connection refused` / `password authentication failed` at startup or migration | Wrong `DATABASE_URL` or PostgreSQL stopped. Check the user, password and database name; URL-encode special characters |
| `alembic` says it cannot find the database revision | Run it from the `backend` folder; do not edit or delete files in `migrations/versions/` |
| Saving a database connection returns 503 *ENCRYPTION_KEY* | Add `ENCRYPTION_KEY` to `.env` (see step 3) and restart the backend |
| Saving a connection says *SSL settings were rejected* | Untick **Use SSL connection** if the server has no SSL (typical for local PostgreSQL) |
| Saving a connection says *could not reach* | Wrong host/port, PostgreSQL not listening on that address, firewall, or `BLOCK_PRIVATE_DB_HOSTS=true` |
| No OTP email arrives | SMTP is not configured or rejected the login. Check the backend log; use an app password; check spam. In development with no SMTP the code is printed in the backend terminal |
| `429 Too many requests` | Rate limit reached; wait and retry (limits are per client IP and per account) |
| `422` on company/connection forms | A field failed validation; the message appears under the field |
| Port already in use | Another program uses 8000/8080. Close it or choose another port and update `FRONTEND_ORIGINS` / `API_PORT` |

## Known limitations

- The AI agent (question to SQL), charts/dashboards from real data, See Data, schema analysis, server-side chat history and the other items marked *Not built yet* above.
- JWT sessions are stateless: after a password change or reset, already issued sessions stay valid until they expire (30 minutes, or 7 days with Remember me).
- The rate limiter is in memory (one process). With several workers use a shared store such as Redis.
- Email address changes and profile photos are not supported.
- Chat history and chat results are still kept in the browser (`localStorage`), not on the server, so people who share one browser profile share that history. Server-side chat history is part of the agent work that is not built yet.
