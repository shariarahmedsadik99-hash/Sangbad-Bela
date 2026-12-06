# Vercel Deployment Guide — সংবাদবেলা + Turso

এই গাইড অনুসরণ করে আপনি সংবাদবেলা-কে **Vercel**-এ deploy করে **Turso** database-এর সাথে connect করতে পারবেন।

## Architecture (Vercel + Turso)

```
  ┌──────────────────────────────────────────────────┐
  │  Vercel Serverless Function (api/index.py)       │
  │  - Flask app runs per-request (stateless)        │
  │  - VERCEL=1 env var → remote-only Turso mode     │
  │  - No local file (filesystem ephemeral)          │
  └────────────────┬─────────────────────────────────┘
                   │ HTTPS (libsql protocol)
                   ▼
  ┌──────────────────────────────────────────────────┐
  │  Turso Cloud (libsql://....turso.io)             │
  │  - Primary: aws-ap-south-1 (Mumbai)              │
  │  - Schema + data persisted in cloud              │
  └──────────────────────────────────────────────────┘
```

Vercel-এ filesystem read-only হওয়ায় **embedded replica** (local file) ব্যবহার করা যায় না।
তাই `app.py` স্বয়ংক্রিয়ভাবে **remote-only mode** ব্যবহার করে যখন `VERCEL=1` env var detect হয় —
প্রতিটি query সরাসরি Turso cloud-এ যায়।

## Prerequisites

1. ✅ GitHub repo: `Sangbad-Bela` (already pushed)
2. ✅ Turso database তৈরি (`sangbad-bela`)
3. ⬜ Valid Turso auth token (আগেরটা signature verify হয়নি — নতুন generate করুন)
4. ⬜ Vercel account (https://vercel.com — GitHub দিয়ে sign up)

## Step 1 — Turso-তে schema + data push (LOCAL-এ একবার)

Vercel-এ deploy করার আগে **একবার local থেকে** Turso-তে schema + sample data push করতে হবে।

```bash
# Repo clone করুন (যদি না করে থাকেন)
git clone https://github.com/shariarahmedsadik99-hash/Sangbad-Bela.git
cd Sangbad-Bela

# Dependencies install
pip install -r requirements.txt

# .env তৈরি করুন
cp .env.example .env
```

`.env` এডিট করে আপনার **valid** Turso URL ও token বসান:
```env
TURSO_DATABASE_URL=libsql://sangbad-bela-shariarahmed0.aws-ap-south-1.turso.io
TURSO_AUTH_TOKEN=<নতুন valid token এখানে>
FLASK_SECRET_KEY=any-random-string-for-now
SITE_URL=http://localhost:5000
```

তারপর schema + seed data initialize করুন:
```bash
python -c "from app import init_db; init_db(seed=True)"
```

**আউটপুট চেক:** কোনো error না থাকলে schema + ১৩টি category + ১৩টি news + ১ admin Turso-তে push হয়ে গেছে।

Verify করুন:
```bash
python -c "
from app import get_db
db = get_db()
print('categories:', db.execute('SELECT COUNT(*) FROM categories').fetchone()[0])
print('news:', db.execute('SELECT COUNT(*) FROM news').fetchone()[0])
"
```

> ⚠️ **Token signature error হলে:** আগের token-এ একটি character পরিবর্তন হয়েছিল।
> নতুন token generate করুন: `turso db tokens create sangbad-bela`
> এবং সাবধানে copy করুন (হয়তো `| pbcopy` বা `> token.txt` ব্যবহার করুন)।

## Step 2 — Vercel-এ project import করুন

1. https://vercel.com খুলুন → **"Add New..." → "Project"**
2. **"Import Git Repository"** → `shariarahmedsadik99-hash/Sangbad-Bela` খুঁজে বের করুন → **"Import"**
3. Configure page-এ:
   - **Framework Preset:** Other (auto-detect হবে)
   - **Root Directory:** `./` (default)
   - **Build Command:** খালি রাখুন (Vercel auto-detect)
   - **Output Directory:** খালি রাখুন
   - **Install Command:** `pip install -r requirements.txt`
4. **"Environment Variables"** section-এ এই ৪টি যোগ করুন:

| Name | Value | Environments |
|------|-------|--------------|
| `TURSO_DATABASE_URL` | `libsql://sangbad-bela-shariarahmed0.aws-ap-south-1.turso.io` | Production, Preview, Development |
| `TURSO_AUTH_TOKEN` | `<আপনার valid token>` | Production, Preview, Development |
| `FLASK_SECRET_KEY` | `<৬৪-ক্যারেক্টার র‍্যান্ডম স্ট্রিং>` | Production, Preview, Development |
| `SITE_URL` | `https://sangbad-bela.vercel.app` (deploy হওয়ার পর actual URL বসাবেন) | Production |

> `VERCEL=1` স্বয়ংক্রিয়ভাবে set হয়ে যায় — manually দিতে হবে না।

5. **"Deploy"** ক্লিক করুন

## Step 3 — Deploy হওয়ার পর যাচাই করুন

Deploy complete হলে (২-৩ মিনিট):
- Vercel একটা URL দেবে: `https://sangbad-bela-<hash>.vercel.app`
- সেই URL খুলুন → homepage দেখা যাবে with sample news
- `/admin` → login: `shariarahmedsadik99@gmail.com` / `admin123`
- Dashboard-এ stats দেখা যাবে (১৩ published, ১৩ categories)

## Step 4 — Custom domain যোগ করুন (ঐচ্ছিক)

1. Vercel project → **Settings → Domains**
2. আপনার domain লিখুন (যেমন `sangbadbela.com`)
3. DNS provider-এ Vercel-এর দেওয়া CNAME/A record যোগ করুন
4. SSL স্বয়ংক্রিয়ভাবে configure হবে (Let's Encrypt)
5. `SITE_URL` env var আপডেট করে আপনার domain বসান

## গুরুত্বপূর্ণ সীমাবদ্ধতা (Vercel serverless)

### ❌ Image upload কাজ করবে না
Vercel-এ filesystem read-only হওয়ায় admin panel থেকে image upload (`static/uploads/`) কাজ করবে না।

**সমাধান (যেকোনো একটা):**
1. **External image hosting:** Cloudinary / ImgBB / AWS S3-তে image upload করে URL paste করুন news editor-এ
2. **Image URL field:** Admin-এ image upload না করে সরাসরি image URL input করতে পারেন (code change দরকার)
3. **VPS-এ deploy করুন** যদি image upload দরকার (gunicorn + Nginx — `TURSO_SETUP.md`-এ আছে)

### ⏱️ Cold starts
Vercel serverless function কিছুক্ষণ idle থাকার পর প্রথম request-এ ~১-২ সেকেন্ড বেশি নেয় (cold start)।
পরের requests দ্রুত হবে।

### 📁 Static files
CSS/JS/SVG/images গুলো Flask দিয়ে serve হয় (serverless function দিয়ে)। এটা কাজ করে কিন্তু
CDN-এর মতো দ্রুত নয়। পরে চাইলে `public/` directory-তে move করে Vercel CDN-এ serve করাতে পারেন।

## Local আবার SQLite দিয়ে test করতে চাইলে

`.env` থেকে `TURSO_DATABASE_URL` ও `TURSO_AUTH_TOKEN` লাইন empty করুন বা মুছুন।
তাহলে app local `sangbad_bela.db` ব্যবহার করবে (embedded replica ছাড়া)।

## Troubleshooting

### `ModuleNotFoundError: No module named 'app'`
Vercel build-এ project root ঠিকমতো detect হয়নি। `vercel.json`-এ `includeFiles`-এ `app.py` আছে কিনা যাচাই করুন।

### `401 Unauthorized` (Turso)
Token expired বা corrupted। নতুন token generate করুন:
```bash
turso db tokens create sangbad-bela
```
Vercel Settings → Environment Variables-এ আপডেট করে **Redeploy** করুন।

### `no such table: news`
Step 1 (local init_db) ঠিকমতো হয়নি। Local-ে `.env` সহ আবার চালান:
```bash
python -c "from app import init_db; init_db(seed=True)"
```

### Function timeout (10s)
Vercel Hobby plan-এ max 10s। যদি timeout হয়:
- Pro plan-এ upgrade করুন (60s timeout)
- অথবা query optimize করুন

### Deploy হচ্ছে না / build error
Vercel deploy logs চেক করুন → project → Deployments → সর্বশেষ deploy → "Logs"

---

**সহায়তা:**
- Vercel docs: https://vercel.com/docs/functions/python-functions
- Turso docs: https://docs.turso.tech
- Repo: https://github.com/shariarahmedsadik99-hash/Sangbad-Bela
