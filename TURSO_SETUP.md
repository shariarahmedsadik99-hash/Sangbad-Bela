# Turso Database Setup — সংবাদবেলা

এই গাইড অনুসরণ করে আপনি সংবাদবেলা-র database কে **Turso (libSQL)**-এ সরিয়ে নিতে পারবেন।
Turso হলো SQLite-compatible distributed database — edge-এ replicate হয়, ফ্রি tier-এ 500 DB + 9GB স্টোরেজ পাওয়া যায়।

## Architecture

```
  ┌─────────────────────────────────────────────┐
  │   Flask app (app.py)                        │
  │                                             │
  │   TURSO_DATABASE_URL set?                   │
  │     YES → libsql embedded replica           │
  │            (local reads + sync to Turso)    │
  │     NO  → local SQLite (sangbad_bela.db)    │
  └──────────────┬──────────────────────────────┘
                 │ sync()
                 ▼
  ┌─────────────────────────────────────────────┐
  │   Turso Cloud (libsql://....turso.io)       │
  │   - Primary write node                      │
  │   - Edge read replicas (auto)               │
  └─────────────────────────────────────────────┘
```

**Embedded replica** ব্যবহার করায় reads লোকাল ফাইল থেকে হয় (sub-millisecond),
writes Turso cloud-এ sync হয়। এতে production-এও দ্রুত response পাওয়া যায়।

## Step 1 — Turso account + database তৈরি

### 1a. Install Turso CLI

```bash
# macOS / Linux
curl -sSfL https://get.tur.so/install.sh | bash

# অথবা Homebrew দিয়ে
brew install tursodatabase/tap/turso
```

### 1b. Sign up + login

```bash
turso auth login
# ব্রাউজারে GitHub/Google দিয়ে sign up করুন
```

### 1c. Database তৈরি

```bash
# নতুন database তৈরি করুন
turso db create sangbad-bela

# Database তৈরি হলে URL দেখুন
turso db show sangbad-bela --url
# আউটপুট: libsql://sangbad-bela-<your-org>.turso.io

# Auth token তৈরি করুন
turso db tokens create sangbad-bela
# আউটপুট: eyJhbGciOiJFZERTQSIs...
```

দুটো value খাতায় লিখে রাখুন — পরে লাগবে।

### 1d. (ঐচ্ছিক) Turso web UI থেকেও করতে পারেন

https://turso.tech/app → New database → নাম দিন → Create।
তারপর Settings → Token থেকে auth token copy করুন।

## Step 2 — Environment variables সেট করুন

প্রজেক্ট রুটে `.env` ফাইল তৈরি করুন (`.env.example` থেকে copy করে):

```bash
cp .env.example .env
```

তারপর `.env` এডিট করে আপনার Turso URL ও token বসান:

```env
TURSO_DATABASE_URL=libsql://sangbad-bela-yourorg.turso.io
TURSO_AUTH_TOKEN=eyJhbGciOiJFZERTQSIsInR5cCI6IkpXVCJ9...

FLASK_SECRET_KEY=এখানে-একটি-র‍্যান্ডম-৬৪-ক্যারেক্টার-স্ট্রিং
SITE_URL=https://yourdomain.com
PORT=5000
```

> **গুরুত্বপূর্ণ:** `.env` ফাইল কখনো GitHub-এ push করবেন না (`.gitignore`-এ ইতিমধ্যে আছে)।

## Step 3 — Dependencies install + schema init

```bash
pip install -r requirements.txt
# Flask + libsql install হবে

# Database schema + sample data তৈরি করুন
python -c "from app import init_db; init_db(seed=True)"
```

প্রথমবার রান করলে local replica ফাইল তৈরি হবে, schema তৈরি হবে, sample news seed হবে,
এবং সব data Turso cloud-এ sync হবে।

## Step 4 — Run

```bash
python app.py
# → http://127.0.0.1:5000/
```

Turso চালু আছে কি না যাচাই করতে:
- https://turso.tech/app → আপনার database → **Tables** ট্যাব
- সেখানে `news`, `categories`, `admins` টেবিল দেখা যাবে
- `news` টেবিলে ১৩টি sample article থাকবে

## Local dev আবার SQLite দিয়ে চালাতে চাইলে

`.env` থেকে `TURSO_DATABASE_URL` ও `TURSO_AUTH_TOKEN` লাইন মুছে দিন বা empty করুন।
তাহলে app স্বয়ংক্রিয়ভাবে local `sangbad_bela.db` ব্যবহার করবে।

## Production deployment notes

### PythonAnywhere

1. **Web** tab → Add new web app → Manual config → Python 3.x
2. WSGI file (`/var/www/<user>_pythonanywhere_com_wsgi.py`):
   ```python
   import os, sys
   project_home = '/home/<user>/Sangbad-Bela'
   sys.path.insert(0, project_home)
   os.chdir(project_home)

   # Load .env
   from dotenv import load_dotenv
   load_dotenv(os.path.join(project_home, '.env'))

   from app import app as application
   ```
3. Install dependencies:
   ```bash
   pip install flask libsql python-dotenv
   ```
4. Set `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` in the **Environment variables** section (Web tab → Environment)

### Railway / Render

1. New project → connect GitHub repo `Sangbad-Bela` (merge `feature/turso-database` branch first)
2. Build command: `pip install -r requirements.txt`
3. Start command: `python app.py`
4. Environment variables: `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`, `FLASK_SECRET_KEY`, `SITE_URL`
5. Deploy

> **Note:** Railway/Render-এ filesystem ephemeral, তাই embedded replica প্রতি deploy-এ নতুন তৈরি হবে।
> এটা সমস্যা নয় — Turso remote থেকে data sync হয়ে যাবে। তবে `TURSO_LOCAL_REPLICA=/tmp/replica.db` সেট
> করলে writable path-এ রাখা যায়।

### VPS (gunicorn + Nginx)

```bash
pip install gunicorn libsql flask python-dotenv

# .env ফাইল রাখুন /etc/sangbad-bela/.env (systemd EnvironmentFile দিয়ে লোড করুন)

gunicorn -w 4 -b 127.0.0.1:5000 'app:app'
```

systemd service:
```ini
[Service]
WorkingDirectory=/opt/sangbad-bela
EnvironmentFile=/etc/sangbad-bela/.env
ExecStart=/opt/sangbad-bela/venv/bin/gunicorn -w 4 -b 127.0.0.1:5000 'app:app'
```

## How it works — code summary

`app.py`-তে database layer তিনটা অংশে বিভক্ত:

1. **Config detection** (lines ~30-37):
   ```python
   TURSO_URL = os.environ.get('TURSO_DATABASE_URL', '').strip()
   TURSO_TOKEN = os.environ.get('TURSO_AUTH_TOKEN', '').strip()
   USE_TURSO = bool(TURSO_URL)
   if USE_TURSO:
       import libsql
   ```

2. **Compatibility wrapper** (`_Row`, `_TursoCursor`, `_TursoConn`):
   libsql-এর `row_factory` implement করা নেই — row গুলো plain tuple আসে।
   wrapper class গুলো row-কে dict-like object-এ রূপান্তর করে যাতে `row['title']`
   এবং `row[0]` দুটোই কাজ করে (sqlite3.Row-এর মতো)।

3. **Connection factory** (`_connect()`):
   ```python
   def _connect():
       if USE_TURSO:
           conn = libsql.connect(local_path, sync_url=TURSO_URL, auth_token=TURSO_TOKEN)
           conn.sync()  # pull latest from remote
           return _TursoConn(conn)
       else:
           conn = sqlite3.connect(DB_PATH)
           conn.row_factory = sqlite3.Row
           return conn
   ```

Write operations-এর পর (`db.commit()` + `db.sync()`) data Turso-তে push হয়।
প্রতি request-এ নতুন connection তৈরি হয় + sync হয়, তাই data সবসময় fresh থাকে।

## Troubleshooting

### `ImportError: No module named 'libsql'`
```bash
pip install libsql
```

### `conn.sync() returns 404`
Database URL ভুল বা token expired। `turso db show sangbad-bela --url` দিয়ে URL verify করুন।

### `OperationalError: no such table: news`
Schema init হয়নি। Run:
```bash
python -c "from app import init_db; init_db(seed=True)"
```

### Embedded replica file grows too large
Turso automatically handles this — replica file-এ শুধু recent data থাকে।
মুছতে চাইলে `sangbad_bela.db` ফাইল delete করে app restart করুন (auto re-sync হবে)।

## Turso free tier limits

| Resource | Free tier |
|----------|-----------|
| Databases | 500 |
| Storage | 9 GB total |
| Rows read | 1 billion / month |
| Rows written | 25 million / month |
| Primary locations | 3 |
| Read replicas | unlimited |

সংবাদবেলা-র জন্য এটা অনেক বেশি — শত শত খবর পাবলিশ করলেও free tier-এ থাকবে।

---

সমস্যা হলে: https://docs.turso.tech/ অথবা Turso Discord (https://tur.so/discord)
