# সংবাদবেলা (Sangbad Bela)

একটি সম্পূর্ণ বাংলা ডিজিটাল সংবাদমাধ্যম — Flask + SQLite দিয়ে তৈরি।
A complete Bangladeshi online news portal built with Flask + SQLite.

## Features

- Dynamic homepage with lead story, breaking-news ticker, category blocks, popular rail
- Article pages with share buttons, related news, JSON-LD structured data
- Category pages with pagination
- Full-text search
- Admin dashboard: stats, 7-day trend chart, category doughnut chart (Chart.js)
- News editor: WYSIWYG-style HTML editor, image upload (JPG/PNG/WebP), draft/publish
- Category management (add / edit / reorder / delete)
- SEO: sitemap.xml, robots.txt, Open Graph, Twitter Card, canonical URLs, Bengali slugs
- Mobile-first responsive design (Hind Siliguri + Inter fonts)
- Logo variants: header logo, footer white logo, favicon, og-image

## Tech Stack

| Layer    | Technology |
|----------|------------|
| Backend  | Python 3 / Flask |
| Database | SQLite (auto-created on first run) |
| Frontend | Jinja2 templates, vanilla CSS + JS |
| Charts   | Chart.js 4 (CDN) |
| Fonts    | Hind Siliguri, Noto Sans Bengali, Inter (Google Fonts) |

## Quick Start

```bash
# 1. Install Flask
pip install -r requirements.txt

# 2. Run the app (DB + seed data auto-created on first run)
python app.py

# 3. Open in browser
#    http://127.0.0.1:5000/
```

## Admin Access

| Field    | Value |
|----------|-------|
| URL      | http://127.0.0.1:5000/admin |
| Email    | shariarahmedsadik99@gmail.com |
| Password | admin123 |

> **Note:** This is the preview password. For production, replace the SHA-256
> hash in `app.py` with a properly hashed password (e.g. `werkzeug.security`
> `generate_password_hash`) or move credentials to environment variables.

## Project Structure

```
sangbad-bela/
├── app.py                     # Flask app: routes, DB, admin, SEO
├── seed.py                    # Sample Bengali news articles
├── requirements.txt
├── .gitignore
├── static/
│   ├── css/
│   │   ├── style.css          # Frontend editorial stylesheet
│   │   └── admin.css          # Admin dashboard stylesheet
│   ├── js/
│   │   └── main.js            # Share buttons, back-to-top, lazy-load
│   └── images/
│       ├── logo.png           # Header logo
│       ├── logo-white.png     # Footer logo
│       ├── favicon.png        # 64px favicon
│       ├── favicon-256.png    # 256px apple-touch-icon
│       ├── favicon.svg
│       ├── logo.svg
│       ├── og-image.png       # Open Graph share image
│       └── placeholder.svg    # Default news image
└── templates/
    ├── base.html              # Layout: header, nav, ticker, footer
    ├── index.html             # Homepage
    ├── news.html              # Article detail page
    ├── category.html          # Category listing with pagination
    ├── search.html            # Search results
    ├── page.html              # Static pages (about, contact, etc.)
    ├── 404.html
    └── admin/
        ├── base.html          # Admin layout: sidebar + topbar
        ├── login.html
        ├── dashboard.html     # Stats + charts + recent activity
        ├── news.html          # News list with filters
        ├── news_edit.html     # News editor (create / edit)
        └── categories.html    # Category management
```

## Database Schema

Three tables, auto-created on first run:

- **categories** — id, name, slug, sort_order, created_at
- **admins** — id, name, email, password_hash, created_at
- **news** — id, title, slug, summary, body, category_id, image, author,
  is_breaking, is_featured, status (draft/published), views,
  publish_date, publish_time, created_at, updated_at

To re-seed sample data:
```bash
python seed.py
```

## Categories (pre-seeded)

প্রচ্ছদ · সর্বশেষ · জাতীয় · রাজনীতি · আন্তর্জাতিক · খেলাধুলা · অর্থনীতি ·
বিনোদন · প্রযুক্তি · শিক্ষা · সারাদেশ · অপরাধ · লাইফস্টাইল

## Deployment

This is a dynamic Flask app (not static), so it needs a server runtime:

- **PaaS (easiest):** PythonAnywhere, Railway, Render — connect this repo,
  set `app.py` as entry point, add custom domain in dashboard.
- **VPS (full control):** gunicorn + Nginx + Let's Encrypt (certbot) on
  Ubuntu. Point DNS A-record to your VPS IP.

## License

Personal project for সংবাদবেলা. All rights reserved.

---

Developed for Bangladeshi digital journalism.
