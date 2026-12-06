"""
সংবাদবেলা (Sangbad Bela) — Flask + SQLite/Turso (libSQL).

Database backend is selected by environment variables:
  - TURSO_DATABASE_URL + TURSO_AUTH_TOKEN  → Turso cloud (libSQL)
  - (neither set)                          → local SQLite file

For Turso:
  - On Vercel/serverless (VERCEL=1 or TURSO_REMOTE_ONLY=1): remote-only
    (all queries over network — no local file, since filesystem is ephemeral)
  - Otherwise: embedded replica (local file mirrors remote, reads are
    sub-millisecond, writes sync to cloud)

Run:  python app.py     →  http://127.0.0.1:5000/
Admin login: shariarahmedsadik99@gmail.com / admin123  (preview only)
"""
import os, re, html, hashlib, secrets, json, unicodedata, sqlite3
from datetime import datetime, date, time as dtime
from functools import wraps
from flask import (Flask, request, redirect, url_for, session, g,
                   render_template, send_from_directory, Response, abort)

BASE = os.path.dirname(os.path.abspath(__file__))
PHP_ASSETS = os.path.join(BASE, '..', 'download', 'sangbad-bela', 'php', 'assets')
DB_PATH = os.path.join(BASE, 'sangbad_bela.db')

# ---------------------------------------------------------------- Turso config
TURSO_URL = os.environ.get('TURSO_DATABASE_URL', '').strip()   # libsql://<db>-<org>.turso.io
TURSO_TOKEN = os.environ.get('TURSO_AUTH_TOKEN', '').strip()   # eyJ...
TURSO_LOCAL_REPLICA = os.environ.get('TURSO_LOCAL_REPLICA', '').strip()  # path or empty
USE_TURSO = bool(TURSO_URL)

if USE_TURSO:
    import libsql

app = Flask(__name__, template_folder='templates', static_folder='static')
app.secret_key = os.environ.get('FLASK_SECRET_KEY') or secrets.token_hex(32)
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024

SITE = dict(
    name='সংবাদবেলা', name_en='Sangbad Bela',
    tagline='বিশ্বস্ত খবরের ঠিকানা',
    url=os.environ.get('SITE_URL', 'http://127.0.0.1:5000'),
    email='info@sangbadbela.example.com',
    phone='+880 0000-000000',
    address='ঢাকা, বাংলাদেশ',
    default_author='সংবাদবেলা প্রতিবেদক',
)
ADMIN_EMAIL = 'shariarahmedsadik99@gmail.com'
ADMIN_PASS  = 'admin123'  # preview-only; real deployment uses password_hash()

# ---------------------------------------------------------------- Turso compat
class _Row(dict):
    """sqlite3.Row-compatible row: supports row['col'] and row[int]."""
    __slots__ = ('_cols', '_vals')
    def __init__(self, columns, values):
        super().__init__()
        self._cols = list(columns) if columns else []
        self._vals = tuple(values) if values is not None else ()
        for c, v in zip(self._cols, self._vals):
            super().__setitem__(c, v)
    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return super().__getitem__(key)
    def keys(self):
        return self._cols
    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, IndexError):
            return default

class _TursoCursor:
    """Wraps a libsql cursor so fetchone/fetchall return _Row objects."""
    def __init__(self, cur):
        self._cur = cur
        self._cols = None
    def _cols_of(self):
        if self._cols is None:
            desc = getattr(self._cur, 'description', None) or []
            self._cols = [d[0] for d in desc]
        return self._cols
    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        return _Row(self._cols_of(), row)
    def fetchall(self):
        rows = self._cur.fetchall()
        cols = self._cols_of()
        return [_Row(cols, r) for r in rows]
    def fetchmany(self, size=1):
        rows = self._cur.fetchmany(size)
        cols = self._cols_of()
        return [_Row(cols, r) for r in rows]
    @property
    def lastrowid(self):
        return getattr(self._cur, 'lastrowid', None)
    @property
    def rowcount(self):
        return getattr(self._cur, 'rowcount', -1)
    @property
    def description(self):
        return getattr(self._cur, 'description', None)
    def close(self):
        pass

class _TursoConn:
    """Adapts a libsql connection to the sqlite3-style interface used here."""
    def __init__(self, conn):
        self._conn = conn
        self.row_factory = None  # accepted, ignored — _Row handles it
    def execute(self, sql, params=()):
        cur = self._conn.execute(sql, params if isinstance(params, (list, tuple)) else [params])
        return _TursoCursor(cur)
    def executemany(self, sql, seq):
        self._conn.executemany(sql, [list(p) for p in seq])
    def executescript(self, sql):
        # libsql cursor.executescript may exist; fall back to splitting on ';'
        try:
            cur = self._conn.cursor()
            cur.executescript(sql)
        except Exception:
            clean = re.sub(r'--[^\n]*', '', sql)
            for stmt in clean.split(';'):
                stmt = stmt.strip()
                if stmt:
                    self._conn.execute(stmt)
            self._conn.commit()
    def commit(self):
        self._conn.commit()
    def rollback(self):
        try:
            self._conn.rollback()
        except Exception:
            pass
    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass
    def sync(self):
        if hasattr(self._conn, 'sync'):
            self._conn.sync()

# ---------------------------------------------------------------- DB connection
def _remote_only():
    """True when running on a serverless platform (Vercel/Netlify/Lambda)
    where the filesystem is ephemeral and a local replica file can't persist."""
    return (
        os.environ.get('TURSO_REMOTE_ONLY', '').strip().lower() in ('1', 'true', 'yes')
        or os.environ.get('VERCEL') == '1'
    )

def _connect():
    """Create a DB connection — Turso (remote-only or embedded replica) or local SQLite.

    - Vercel / serverless: remote-only (all queries over network to Turso cloud)
    - Local / VPS with TURSO_*: embedded replica (local file + sync to cloud)
    - No TURSO_* vars: local SQLite file
    """
    if USE_TURSO:
        if _remote_only():
            # Serverless: no local file, every query hits Turso remote directly
            conn = libsql.connect(TURSO_URL, auth_token=TURSO_TOKEN)
            return _TursoConn(conn)
        else:
            # Embedded replica: local reads (fast) + writes sync to Turso
            local_path = TURSO_LOCAL_REPLICA or DB_PATH
            conn = libsql.connect(
                local_path,
                sync_url=TURSO_URL,
                auth_token=TURSO_TOKEN,
            )
            try:
                conn.sync()
            except Exception:
                pass  # first run: remote may be empty
            return _TursoConn(conn)
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        return conn

def get_db():
    if 'db' not in g:
        g.db = _connect()
    return g.db

@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db: db.close()

SCHEMA_SQL = '''
DROP TABLE IF EXISTS news;
DROP TABLE IF EXISTS categories;
DROP TABLE IF EXISTS admins;
CREATE TABLE categories(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
    sort_order INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE admins(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE news(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
    summary TEXT NOT NULL DEFAULT '', body TEXT NOT NULL,
    category_id INTEGER NOT NULL,
    image TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '',
    is_breaking INTEGER NOT NULL DEFAULT 0,
    is_featured INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft',
    views INTEGER NOT NULL DEFAULT 0,
    publish_date TEXT NOT NULL, publish_time TEXT NOT NULL DEFAULT '00:00',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(category_id) REFERENCES categories(id));
'''

def init_db(seed=True):
    db = _connect()
    db.executescript(SCHEMA_SQL)
    db.commit()
    cats = [
        ('প্রচ্ছদ','prochchhad',1), ('সর্বশেষ','sorboshesh',2),
        ('জাতীয়','jatiyo',3), ('রাজনীতি','rajnoitik',4),
        ('আন্তর্জাতিক','antorjatrik',5), ('খেলাধুলা','kheladhula',6),
        ('অর্থনীতি','orthoniti',7), ('বিনোদন','binodon',8),
        ('প্রযুক্তি','projukti',9), ('শিক্ষা','shikkha',10),
        ('সারাদেশ','saradesh',11), ('অপরাধ','oporadh',12),
        ('লাইফস্টাইল','lifestyle',13),
    ]
    db.executemany('INSERT INTO categories(name,slug,sort_order) VALUES(?,?,?)', cats)
    ph = hashlib.sha256(ADMIN_PASS.encode()).hexdigest()
    db.execute('INSERT INTO admins(name,email,password_hash) VALUES(?,?,?)',
               ('Shariar Ahmed Sadik', ADMIN_EMAIL, ph))
    db.commit()
    if seed:
        _seed_news(db)
        db.commit()  # commit seeded news rows
    # Push local replica state to Turso remote
    if USE_TURSO and hasattr(db, 'sync'):
        db.sync()
    db.close()

def _seed_news(db):
    """Inline sample seeder — same data as seed.py, works for both backends."""
    import datetime as _dt
    SAMPLE = [
      ('rajnoitik',
       'জাতীয় সংসদে বাজেট উপস্থাপন: স্বাস্থ্য ও শিক্ষায় বরাদ্দ বৃদ্ধি',
       'চলতি অর্থবছরের বাজেটে স্বাস্থ্য ও শিক্ষা খাতে বরাদ্দ উল্লেখযোগ্যভাবে বৃদ্ধি করা হয়েছে।',
       '<p>জাতীয় সংসদে আজ চলতি অর্থবছরের জাতীয় বাজেট উপস্থাপন করা হয়েছে। বাজেটে স্বাস্থ্য ও শিক্ষা খাতে গত বছরের তুলনায় বরাদ্দ বৃদ্ধি করা হয়েছে।</p><h2>মূল বৈশিষ্ট্য</h2><p>অর্থমন্ত্রী তাঁর বাজেট বক্তৃতায় বলেন, এবারের বাজেটের মূল লক্ষ্য হলো কর্মসংস্থান সৃষ্টি এবং মানুষের জীবনমান উন্নয়ন।</p><blockquote>আমরা চাই প্রতিটি নাগরিক সাশ্রয়ী মূল্যে মানসম্মত স্বাস্থ্যসেবা পাক।</blockquote>',
       1, 1, 1250, 0, '10:30', 'রাজনৈতিক প্রতিবেদক'),
      ('jatiyo',
       'দেশে বিদ্যুৎ উৎপাদনে নতুন মাইলফলক: ২৫ হাজার মেগাওয়াট ছুঁইছুই',
       'নবায়নযোগ্য জ্বালানি ও কয়লাভিত্তিক বিদ্যুৎকেন্দ্রের সম্প্রসারণে দেশের বিদ্যুৎ উৎপাদন সক্ষমতা ছুঁইছুই ২৫ হাজার মেগাওয়াট।',
       '<p>বিদ্যুৎ, জ্বালানি ও খনিজ সম্পদ বিভাগের সর্বশেষ প্রতিবেদন অনুযায়ী, দেশের মোট বিদ্যুৎ উৎপাদন সক্ষমতা ২৫ হাজার মেগাওয়াটের কাছাকাছি পৌঁছেছে।</p><h2>উৎপাদন কাঠামো</h2><ul><li>গ্যাসভিত্তিক: ৫২%</li><li>কয়লাভিত্তিক: ২১%</li><li>নবায়নযোগ্য: ৪%</li></ul>',
       1, 0, 890, 0, '09:15', 'জাতীয় প্রতিবেদক'),
      ('kheladhula',
       'ক্রিকেটে সিরিজ জয়: টাইগারদের দারুণ জয়ে দেশজুড়ে উৎসব',
       'তৃতীয় ও শেষ ওয়ানডেতে বড় ব্যবধানে জয়ী হয়ে সিরিজ নিজেদের করে নিল বাংলাদেশ।',
       '<p>শেষ ওয়ানডেতে দুর্দান্ত ব্যাটিং ও বোলিংয়ের সংমিশ্রণে সিরিজ জয় নিশ্চিত করল বাংলাদেশ দল।</p><blockquote>এই জয় আমাদের আগামী বিশ্বকাপের প্রস্তুতিতে বড় ভূমিকা রাখবে।</blockquote>',
       1, 1, 2100, 1, '18:45', 'ক্রীড়া প্রতিবেদক'),
      ('antorjatrik',
       'আন্তর্জাতিক জলবায়ু সম্মেলনে নতুন অঙ্গীকার: কার্বন নিঃসরণ কমাতে ঐকমত্য',
       'উন্নত ও উন্নয়নশীল দেশগুলোর মধ্যে নতুন চুক্তিতে স্বাক্ষর হলো যা ২০৩৫ সালের মধ্যে কার্বন নিঃসরণ অর্ধেকে নামিয়ে আনার লক্ষ্য নির্ধারণ করেছে।',
       '<p>বিশ্বের প্রায় ১৯০টি দেশের অংশগ্রহণে অনুষ্ঠিত আন্তর্জাতিক জলবায়ু পরিবর্তন সম্মেলনে নতুন এক চুক্তিতে স্বাক্ষর হয়েছে।</p><h2>মূল সিদ্ধান্ত</h2><ul><li>নবায়নযোগ্য জ্বালানিতে বিনিয়োগ ত্বরান্বিত করা</li><li>জীবাশ্ম জ্বালানি ভর্তুকি ধাপে ধাপে বাতিল</li></ul>',
       0, 0, 540, 1, '14:00', 'আন্তর্জাতিক ডেস্ক'),
      ('orthoniti',
       'রপ্তানি আয়ে রেকর্ড: বৈদেশিক মুদ্রার রিজার্ভে ইতিবাচক প্রভাব',
       'চলতি প্রান্তিকে রপ্তানি আয় বেড়েছে ১২ শতাংশ, যা বৈদেশিক মুদ্রার রিজার্ভে ইতিবাচক প্রভাব ফেলেছে।',
       '<p>রপ্তানি উন্নয়ন ব্যুরোর সর্বশেষ প্রতিবেদনে দেখা গেছে, চলতি প্রান্তিকে মোট রপ্তানি আয় দাঁড়িয়েছে ৪৫ বিলিয়ন ডলারে।</p><h2>খাতভিত্তিক অবস্থা</h2><ul><li>তৈরি পোশাক: ৬৫%</li><li>চামড়াজাত: ৮%</li></ul>',
       0, 0, 670, 2, '11:20', 'অর্থনীতি ডেস্ক'),
      ('binodon',
       'চলচ্চিত্র উৎসবে দেশীয় ছবির জয়: শ্রেষ্ঠ চলচ্চিত্রের পুরস্কার',
       'আন্তর্জাতিক চলচ্চিত্র উৎসবে বাংলাদেশের একটি ছবি শ্রেষ্ঠ চলচ্চিত্রের পুরস্কার অর্জন করেছে।',
       '<p>আন্তর্জাতিক চলচ্চিত্র উৎসবে বাংলাদেশের একটি ছবি শ্রেষ্ঠ চলচ্চিত্রের পুরস্কার অর্জন করেছে।</p><h2>পুরস্কারের তালিকা</h2><ul><li>শ্রেষ্ঠ চলচ্চিত্র</li><li>শ্রেষ্ঠ পরিচালক</li></ul>',
       0, 1, 3400, 2, '20:10', 'বিনোদন প্রতিবেদক'),
      ('projukti',
       'প্রযুক্তিতে নতুন অগ্রগতি: দেশীয় এআই মডেলের সফল পরীক্ষা',
       'স্থানীয় গবেষকরা বাংলা ভাষায় কাজ করতে সক্ষম একটি এআই মডেলের সফল পরীক্ষা সম্পন্ন করেছেন।',
       '<p>স্থানীয় প্রযুক্তি প্রতিষ্ঠানের গবেষকরা বাংলা ভাষায় কাজ করতে সক্ষম একটি এআই মডেলের সফল পরীক্ষা সম্পন্ন করেছেন।</p><h2>প্রযুক্তিগত বৈশিষ্ট্য</h2><ul><li>বাংলা ভাষা বোঝাপড়ার নির্ভুলতা ৯৪%</li><li>প্রতিক্রিয়া সময় ০.৩ সেকেন্ড</li></ul>',
       0, 0, 980, 3, '16:30', 'প্রযুক্তি ডেস্ক'),
      ('shikkha',
       'এইচএসসি ফল প্রকাশ: পাশের হার বেড়েছে, জিপিএ-৫ কমেছে',
       'চলতি বছরের এইচএসসি পরীক্ষার ফল প্রকাশ করা হয়েছে।',
       '<p>শিক্ষা বোর্ড থেকে চলতি বছরের এইচএসসি পরীক্ষার ফল প্রকাশ করা হয়েছে। সারাদেশে গড় পাশের হার বেড়ে দাঁড়িয়েছে ৭৮ শতাংশ।</p><h2>পরিসংখ্যান</h2><ul><li>অংশগ্রহণকারী: ১৩.৬ লক্ষ</li><li>পাশকৃত: ১০.৬ লক্ষ</li></ul>',
       0, 0, 420, 3, '12:00', 'শিক্ষা প্রতিবেদক'),
      ('saradesh',
       'নদী ভাঙনে উদ্বাস্তু হলো শতাধিক পরিবার, ত্রাণ বিতরণ শুরু',
       'উপজেলার দুই ইউনিয়নে নদী ভাঙনে শতাধিক পরিবার গৃহহীন হয়ে পড়েছে।',
       '<p>শহরের এক উপজেলার দুই ইউনিয়নে টানা বন্যার পর নদী ভাঙন শুরু হয়েছে।</p><h2>প্রশাসনের পদক্ষেপ</h2><ul><li>আশ্রয়কেন্দ্র খোলা হয়েছে</li><li>শুকনো খাবার ও পানীয় জল বিতরণ</li></ul>',
       1, 0, 310, 4, '08:45', 'সারাদেশ প্রতিবেদক'),
      ('oporadh',
       'পুলিশের অভিযানে চোরাচালানের বড় চক্র ধরা, পাঁচ গাড়ি জব্দ',
       'রাতের অন্ধকারে চোরাচালানের চেষ্টায় পাঁচটি গাড়ি জব্দ করেছে পুলিশ।',
       '<p>রাতের অন্ধকারে চোরাচালানের চেষ্টায় পাঁচটি গাড়ি জব্দ করেছে পুলিশ।</p><h2>জব্দকৃত পণ্য</h2><ul><li>বিদেশি মদ: ৪০০ বোতল</li><li>ইলেকট্রনিক্স: আনুমানিক ৫০ লক্ষ টাকা</li></ul>',
       0, 0, 230, 4, '22:15', 'অপরাধ প্রতিবেদক'),
      ('lifestyle',
       'শীতে ত্বকের যত্ন: ঘরোয়া উপায়ে রুক্ষতা দূর করার ৭ টিপস',
       'শীতকালে ত্বকের রুক্ষতা দূর করতে কিছু সহজ ঘরোয়া উপায় অনুসরণ করা যেতে পারে।',
       '<p>শীতকালে আর্দ্রতা কমে যাওয়ায় ত্বকের রুক্ষতা ও ফেটে যাওয়া একটি সাধারণ সমস্যা।</p><h2>কার্যকর টিপস</h2><ol><li>প্রতিদিন অন্তত ৮ গ্লাস পানি পান</li><li>ময়েশ্চারাইজার নিয়মিত ব্যবহার</li><li>গ্লিসারিন ও লেবুর রস মেশানো মিশ্রণ</li></ol>',
       0, 0, 560, 5, '10:00', 'লাইফস্টাইল ডেস্ক'),
      ('rajnoitik',
       'বিরোধী দলের নতুন কর্মসূচি: পরবর্তী মাসে জনসভার ঘোষণা',
       'বিরোধী দল আগামী মাসে সারাদেশে কয়েকটি জনসভার ঘোষণা দিয়েছে।',
       '<p>বিরোধী দল আগামী মাসে সারাদেশে কয়েকটি জনসভার ঘোষণা দিয়েছে।</p><h2>ঘোষিত স্থান</h2><ul><li>রাজধানীর কেন্দ্রীয় ময়দান</li><li>বিভাগীয় শহর তিনটি</li></ul>',
       0, 0, 410, 5, '15:30', 'রাজনৈতিক ডেস্ক'),
      ('kheladhula',
       'ফুটবলে যুব দলের সাফল্য: আন্তর্জাতিক টুর্নামেন্টে সেমিফাইনালে',
       'অনূর্ধ্ব-১৯ ফুটবল দল আন্তর্জাতিক টুর্নামেন্টে সেমিফাইনালে উঠেছে।',
       '<p>অনূর্ধ্ব-১৯ ফুটবল দল চলমান আন্তর্জাতিক টুর্নামেন্টে সেমিফাইনালে উঠেছে।</p><h2>ম্যাচের গোল</h2><ul><li>প্রথম গোল: ৩৪ মিনিটে</li><li>দ্বিতীয় গোল: ৬৭ মিনিটে</li></ul>',
       0, 0, 720, 6, '19:20', 'ক্রীড়া ডেস্ক'),
    ]
    today = _dt.date.today()
    for slug, title, summary, body, brk, feat, views, days_ago, t, author in SAMPLE:
        cat = db.execute('SELECT id FROM categories WHERE slug=?', (slug,)).fetchone()
        if not cat: continue
        cid = cat['id']
        s = unicodedata.normalize('NFC', title.strip())
        s = re.sub(r'[^\u0980-\u09FF\w\s-]', '', s, flags=re.UNICODE)
        slug_s = re.sub(r'[\s-]+', '-', s).strip('-').lower() or 'news'
        i = 1; base = slug_s
        while db.execute('SELECT id FROM news WHERE slug=?', (slug_s,)).fetchone():
            i += 1; slug_s = f'{base}-{i}'
        pdate = (today - _dt.timedelta(days=days_ago)).isoformat()
        db.execute(
            '''INSERT INTO news(title,slug,summary,body,category_id,image,author,
               is_breaking,is_featured,status,views,publish_date,publish_time)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (title, slug_s, summary, body, cid, '', author, brk, feat,
             'published', views, pdate, t+':00'))

# ---------------------------------------------------------------- helpers
def e(s): return html.escape(str(s) if s is not None else '', quote=True)

def slugify(text):
    text = unicodedata.normalize('NFC', text.strip())
    text = re.sub(r'[^\u0980-\u09FF\w\s-]', '', text, flags=re.UNICODE)
    text = re.sub(r'[\s-]+', '-', text).strip('-').lower()
    return text or 'news-' + secrets.token_hex(3)

def unique_slug(base, table, ignore=0):
    slug, i = base, 1
    db = get_db()
    while True:
        row = db.execute(f'SELECT id FROM {table} WHERE slug=? AND id<>?', (slug, ignore)).fetchone()
        if not row: return slug
        i += 1; slug = f'{base}-{i}'

def bn_digits(s): return str(s).translate(str.maketrans('0123456789','০১২৩৪৫৬৭৮৯'))
def bn_date(d):
    try: return bn_digits(datetime.strptime(str(d), '%Y-%m-%d').strftime('%d.%m.%Y'))
    except: return bn_digits(d)
def bn_time(t):
    try: return bn_digits(datetime.strptime(str(t)[:5], '%H:%M').strftime('%I:%M %p'))
    except: return bn_digits(t)

def bn_today():
    months=['জানুয়ারি','ফেব্রুয়ারি','মার্চ','এপ্রিল','মে','জুন','জুলাই','আগস্ট','সেপ্টেম্বর','অক্টোবর','নভেম্বর','ডিসেম্বর']
    days=['রবিবার','সোমবার','মঙ্গলবার','বুধবার','বৃহস্পতিবার','শুক্রবার','শনিবার']
    n=datetime.now()
    return f"{bn_digits(n.day)} {months[n.month-1]} {bn_digits(n.year)}, {days[n.weekday()]}"

def categories_all():
    return get_db().execute('SELECT * FROM categories ORDER BY sort_order, id').fetchall()

def breaking_news(limit=10):
    return get_db().execute(
        '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
           JOIN categories c ON c.id=n.category_id
           WHERE n.status='published' AND n.is_breaking=1
           ORDER BY n.publish_date DESC, n.publish_time DESC LIMIT ?''', (limit,)).fetchall()

def featured_news():
    return get_db().execute(
        '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
           JOIN categories c ON c.id=n.category_id
           WHERE n.status='published' AND n.is_featured=1
           ORDER BY n.publish_date DESC, n.publish_time DESC LIMIT 1''').fetchone()

def latest_news(limit=8, exclude=0):
    sql = '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
             JOIN categories c ON c.id=n.category_id WHERE n.status='published' '''
    args=[]
    if exclude: sql += 'AND n.id<>? '; args.append(exclude)
    sql += 'ORDER BY n.publish_date DESC, n.publish_time DESC, n.id DESC LIMIT ?'
    args.append(limit)
    return get_db().execute(sql, args).fetchall()

def news_by_category(cid, limit=6, exclude=0):
    sql = '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
             JOIN categories c ON c.id=n.category_id
             WHERE n.status='published' AND n.category_id=? '''
    args=[cid]
    if exclude: sql += 'AND n.id<>? '; args.append(exclude)
    sql += 'ORDER BY n.publish_date DESC, n.publish_time DESC, n.id DESC LIMIT ?'
    args.append(limit)
    return get_db().execute(sql, args).fetchall()

def popular_news(limit=5):
    return get_db().execute(
        '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
           JOIN categories c ON c.id=n.category_id WHERE n.status='published'
           ORDER BY n.views DESC, n.publish_date DESC LIMIT ?''', (limit,)).fetchall()

def news_by_slug(slug):
    return get_db().execute(
        '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
           JOIN categories c ON c.id=n.category_id WHERE n.slug=? LIMIT 1''', (slug,)).fetchone()

def related_news(cid, exclude, limit=4):
    return get_db().execute(
        '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
           JOIN categories c ON c.id=n.category_id
           WHERE n.status='published' AND n.category_id=? AND n.id<>?
           ORDER BY n.publish_date DESC LIMIT ?''', (cid, exclude, limit)).fetchall()

def search_news(q, limit=50):
    like=f'%{q}%'
    return get_db().execute(
        '''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
           JOIN categories c ON c.id=n.category_id WHERE n.status='published'
           AND (n.title LIKE ? OR n.summary LIKE ? OR n.body LIKE ? OR c.name LIKE ?)
           ORDER BY n.publish_date DESC, n.id DESC LIMIT ?''',
        (like, like, like, like, limit)).fetchall()

def upload_url(f):
    return ('/static/uploads/' + f) if f else '/static/images/placeholder.svg'

# ---------------------------------------------------------------- context
@app.context_processor
def inject():
    return dict(SITE=SITE, e=e, bn_date=bn_date, bn_time=bn_time, bn_today=bn_today,
                bn_digits=bn_digits, upload_url=upload_url, url=lambda p='': '/' + p.lstrip('/'),
                asset_url=lambda p: '/static/' + p.lstrip('/'),
                categories_all=categories_all, breaking_news=breaking_news,
                intnow=int(datetime.now().timestamp()), datetime=datetime)

# ---------------------------------------------------------------- auth
def login_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        if not session.get('admin_id'):
            return redirect('/admin/login')
        return f(*a, **kw)
    return wrap

# ---------------------------------------------------------------- routes: public
@app.route('/')
def home():
    lead = featured_news() or (latest_news(1)[0] if latest_news(1) else None)
    lead_id = lead['id'] if lead else 0
    sides = latest_news(4, lead_id)
    latest = latest_news(6, lead_id)
    popular = popular_news(5)
    home_slugs = ['rajnoitik','kheladhula','antorjatrik','jatiyo','binodon','projukti','orthoniti']
    cats = {c['slug']: c for c in categories_all()}
    blocks = []
    for s in home_slugs:
        if s not in cats: continue
        rows = news_by_category(cats[s]['id'], 5)
        if not rows: continue
        cf = rows[0]; rest = rows[1:]
        extra = news_by_category(cats[s]['id'], 3)[1:]
        blocks.append(dict(cat=cats[s], cf=cf, rest=rest, extra=extra))
    return render_template('index.html', page='prochchhad',
                           title=SITE['name'],
                           meta_desc=SITE['tagline'],
                           lead=lead, sides=sides, latest=latest,
                           popular=popular, blocks=blocks)

@app.route('/news/<slug>')
def news_detail(slug):
    n = news_by_slug(slug)
    if not n or n['status'] != 'published':
        abort(404)
    vk = 'v_%d' % n['id']
    if not session.get(vk):
        get_db().execute('UPDATE news SET views=views+1 WHERE id=?', (n['id'],))
        get_db().commit()
        session[vk] = 1
    n = get_db().execute('SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n JOIN categories c ON c.id=n.category_id WHERE n.id=?', (n['id'],)).fetchone()
    related = related_news(n['category_id'], n['id'], 4)
    popular = popular_news(5)
    json_ld = json.dumps({
        '@context':'https://schema.org','@type':'NewsArticle',
        'headline':n['title'],'description':n['summary'],
        'image':[SITE['url']+upload_url(n['image'])],
        'datePublished':f"{n['publish_date']}T{n['publish_time']}+06:00",
        'author':{'@type':'Person','name':n['author'] or SITE['default_author']},
        'publisher':{'@type':'Organization','name':SITE['name_en']},
        'articleSection':n['cat_name'],
    }, ensure_ascii=False)
    return render_template('news.html', page=n['cat_slug'], n=n,
                           related=related, popular=popular, json_ld=json_ld,
                           title=n['title']+' — '+SITE['name'], meta_desc=n['summary'],
                           og_image=SITE['url']+upload_url(n['image']))

@app.route('/category/<slug>')
def category(slug):
    db=get_db()
    cat=db.execute('SELECT * FROM categories WHERE slug=?', (slug,)).fetchone()
    if not cat: abort(404)
    page=int(request.args.get('p',1) or 1); per=12
    off=(page-1)*per
    if cat['slug']=='sorboshesh':
        rows=db.execute('''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
            JOIN categories c ON c.id=n.category_id WHERE n.status='published'
            ORDER BY n.publish_date DESC, n.publish_time DESC, n.id DESC LIMIT ? OFFSET ?''',(per,off)).fetchall()
        total=db.execute("SELECT COUNT(*) FROM news WHERE status='published'").fetchone()[0]
    else:
        rows=db.execute('''SELECT n.*, c.name cat_name, c.slug cat_slug FROM news n
            JOIN categories c ON c.id=n.category_id WHERE n.status='published' AND n.category_id=?
            ORDER BY n.publish_date DESC, n.publish_time DESC, n.id DESC LIMIT ? OFFSET ?''',(cat['id'],per,off)).fetchall()
        total=db.execute("SELECT COUNT(*) FROM news WHERE status='published' AND category_id=?",(cat['id'],)).fetchone()[0]
    pages=max(1,(total+per-1)//per)
    return render_template('category.html', page=cat['slug'], cat=cat, rows=rows,
                           page_no=page, total_pages=pages,
                           title=f"{cat['name']} খবর — {SITE['name']}",
                           meta_desc=f"{cat['name']} বিভাগের সর্বশেষ সংবাদ — {SITE['name']}")

@app.route('/search')
def search():
    q=request.args.get('q','').strip()
    results=search_news(q,50) if q else []
    return render_template('search.html', q=q, results=results,
                           title=('«'+q+'» অনুসন্ধান — ' if q else 'অনুসন্ধান — ')+SITE['name'],
                           meta_desc='সংবাদবেলায় খবর অনুসন্ধান করুন।')

PAGES={
 'about':('পরিচিতি — '+SITE['name'],'পরিচিতি',f"<p>{SITE['name']} একটি আধুনিক ও নিরপেক্ষ বাংলা ডিজিটাল সংবাদমাধ্যম। আমরা দেশ ও বিদেশের সর্বশেষ খবর, রাজনীতি, অর্থনীতি, খেলা, প্রযুক্তি, বিনোদন ও জীবনযাত্রার নির্ভরযোগ্য প্রতিবেদন প্রকাশ করি।</p><p>আমাদের লক্ষ্য — সঠিক তথ্য, দ্রুত প্রতিবেদন এবং স্বচ্ছ সাংবাদিকতা। পাঠকের আস্থাই আমাদের পুঁজি।</p><p>ঠিকানা: {SITE['address']}<br>ইমেইল: {SITE['email']}<br>ফোন: {SITE['phone']}</p>"),
 'contact':('যোগাযোগ — '+SITE['name'],'যোগাযোগ',f"<p>আমাদের সাথে যোগাযোগ করুন:</p><ul><li>ঠিকানা: {SITE['address']}</li><li>ইমেইল: {SITE['email']}</li><li>ফোন: {SITE['phone']}</li></ul><p>সংবাদ, মতামত বা বিজ্ঞাপন সংক্রান্ত যেকোনো প্রশ্নে আমরা সাড়া দিতে প্রস্তুত।</p>"),
 'privacy':('গোপনীয়তা নীতি — '+SITE['name'],'গোপনীয়তা নীতি',f"<p>{SITE['name']} পাঠকের গোপনীয়তাকে গুরুত্ব দেয়। আমরা শুধুমাত্র সাইট পরিচালনা ও পাঠকের অভিজ্ঞতা উন্নত করতে প্রয়োজনীয় তথ্য সংগ্রহ করি।</p><p>আমরা কুকিজ ব্যবহার করি যাতে সাইট দ্রুত ও নিরাপদে কাজ করে। তৃতীয় পক্ষের বিজ্ঞাপন নেটওয়ার্ক আপনার ব্রাউজিং তথ্য সংগ্রহ করতে পারে।</p><p>আপনার কোনো প্রশ্ন থাকলে {SITE['email']} ঠিকানায় যোগাযোগ করুন।</p>"),
 'terms':('শর্তাবলী — '+SITE['name'],'শর্তাবলী',f"<p>{SITE['name']} ব্যবহার করে আপনি নিম্নলিখিত শর্তাবলীতে সম্মত হচ্ছেন।</p><p>সাইটের সব কনটেন্ট {SITE['name']}-এর সম্পদ। অনুমতি ছাড়া কোনো কনটেন্ট পুনঃপ্রকাশ করা নিষিদ্ধ। মন্তব্যে আপনি যা লেখেন তার দায় আপনার।</p><p>প্রশ্নের জন্য: {SITE['email']}</p>"),
}
@app.route('/page/<p>')
def static_page(p):
    title, h, body = PAGES.get(p, PAGES['about'])
    return render_template('page.html', h=h, body=body, title=title, meta_desc=SITE['tagline'])

@app.route('/sitemap.xml')
def sitemap():
    db=get_db()
    urls=[f"{SITE['url']}/"]
    for c in categories_all(): urls.append(f"{SITE['url']}/category/{c['slug']}")
    for r in db.execute("SELECT slug FROM news WHERE status='published'").fetchall():
        urls.append(f"{SITE['url']}/news/{r['slug']}")
    xml=['<?xml version="1.0" encoding="UTF-8"?>','<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        xml.append(f'  <url><loc>{html.escape(u)}</loc><changefreq>daily</changefreq><priority>0.7</priority></url>')
    xml.append('</urlset>')
    return Response('\n'.join(xml), mimetype='application/xml')

@app.route('/robots.txt')
def robots():
    return Response('User-agent: *\nAllow: /\nDisallow: /admin\nSitemap: '+SITE['url']+'/sitemap.xml',
                    mimetype='text/plain')

# ---------------------------------------------------------------- admin
@app.route('/admin/login', methods=['GET','POST'])
@app.route('/admin', methods=['GET','POST'])
def admin_login():
    if session.get('admin_id'):
        return redirect('/admin/dashboard')
    err=''
    if request.method=='POST':
        email=request.form.get('email','').strip()
        pw=request.form.get('password','')
        db=get_db()
        a=db.execute('SELECT * FROM admins WHERE email=?',(email,)).fetchone()
        if a and hashlib.sha256(pw.encode()).hexdigest()==a['password_hash']:
            session['admin_id']=a['id']; session['admin_name']=a['name']; session['admin_email']=a['email']
            return redirect('/admin/dashboard')
        err='ভুল ইমেইল বা পাসওয়ার্ড।'
    return render_template('admin/login.html', err=err)

@app.route('/admin/logout')
def admin_logout():
    session.clear(); return redirect('/admin/login')

@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    db=get_db()
    stats=dict(
        published=db.execute("SELECT COUNT(*) FROM news WHERE status='published'").fetchone()[0],
        drafts=db.execute("SELECT COUNT(*) FROM news WHERE status='draft'").fetchone()[0],
        cats=db.execute("SELECT COUNT(*) FROM categories").fetchone()[0],
        views=db.execute("SELECT COALESCE(SUM(views),0) FROM news").fetchone()[0],
        breaking=db.execute("SELECT COUNT(*) FROM news WHERE status='published' AND is_breaking=1").fetchone()[0],
        featured=db.execute("SELECT COUNT(*) FROM news WHERE status='published' AND is_featured=1").fetchone()[0],
    )
    recent=db.execute('''SELECT n.*, c.name cat_name FROM news n
        JOIN categories c ON c.id=n.category_id ORDER BY n.created_at DESC LIMIT 6''').fetchall()
    rows=db.execute("SELECT date(created_at) d, COUNT(*) c FROM news WHERE created_at>=date('now','-6 days') GROUP BY date(created_at) ORDER BY d").fetchall()
    days=[]; counts=[]
    for i in range(6,-1,-1):
        d=(datetime.now().date().toordinal()-i)
        dd=date.fromordinal(d).isoformat()
        days.append(date.fromordinal(d).strftime('%d %b'))
        counts.append(next((r['c'] for r in rows if r['d']==dd),0))
    cat_rows=db.execute('''SELECT c.name, COUNT(n.id) n FROM categories c
        LEFT JOIN news n ON n.category_id=c.id AND n.status='published'
        GROUP BY c.id ORDER BY n DESC LIMIT 8''').fetchall()
    return render_template('admin/dashboard.html', page='dashboard', title='ড্যাশবোর্ড',
                           stats=stats, recent=recent, days=days, counts=counts, cat_rows=cat_rows)

@app.route('/admin/news')
@login_required
def admin_news():
    db=get_db()
    q=request.args.get('q','').strip(); cat=int(request.args.get('cat',0) or 0)
    status=request.args.get('status',''); ddate=request.args.get('date','')
    sql='''SELECT n.*, c.name cat_name FROM news n JOIN categories c ON c.id=n.category_id WHERE 1=1 '''
    args=[]
    if q: sql+='AND n.title LIKE ? '; args.append(f'%{q}%')
    if cat: sql+='AND n.category_id=? '; args.append(cat)
    if status in ('published','draft'): sql+='AND n.status=? '; args.append(status)
    if ddate: sql+='AND n.publish_date=? '; args.append(ddate)
    sql+='ORDER BY n.created_at DESC LIMIT 200'
    news=db.execute(sql, args).fetchall()
    cats=categories_all()
    return render_template('admin/news.html', page='news', title='সব খবর',
                           news=news, cats=cats, q=q, cat=cat, status=status, ddate=ddate)

@app.route('/admin/news-edit', methods=['GET','POST'])
@app.route('/admin/news-edit/<int:nid>', methods=['GET','POST'])
@login_required
def admin_news_edit(nid=0):
    db=get_db(); err=ok=''
    cats=categories_all()
    blank=dict(id=0,title='',slug='',summary='',body='',category_id=cats[0]['id'],
               image='',author='',is_breaking=0,is_featured=0,status='draft',views=0,
               publish_date=date.today().isoformat(),publish_time=datetime.now().strftime('%H:%M'))
    if nid:
        row=db.execute('SELECT * FROM news WHERE id=?',(nid,)).fetchone()
        if not row: abort(404)
        n=dict(row)
    else:
        n=blank
    if request.method=='POST':
        title=request.form.get('title','').strip()
        summary=request.form.get('summary','').strip()
        body=request.form.get('body','')
        catId=int(request.form.get('category_id',0))
        author=request.form.get('author','').strip()
        pdate=request.form.get('publish_date',date.today().isoformat())
        ptime=request.form.get('publish_time',datetime.now().strftime('%H:%M'))
        breaking=1 if request.form.get('is_breaking') else 0
        featured=1 if request.form.get('is_featured') else 0
        action=request.form.get('action','save')
        status='published' if action=='publish' else ('draft' if action=='draft' else request.form.get('status','draft'))
        if action=='publish': status='published'
        if not title: err='শিরোনাম দিন।'
        elif not summary: err='সারাংশ দিন।'
        elif not body: err='সম্পূর্ণ বিবরণ লিখুন।'
        elif not catId: err='বিভাগ নির্বাচন করুন।'
        image=n.get('image','')
        f=request.files.get('image')
        if not err and f and f.filename:
            ext=f.filename.rsplit('.',1)[-1].lower()
            if ext not in ('jpg','jpeg','png','webp'): err='শুধুমাত্র JPG, PNG ও WebP অনুমোদিত।'
            else:
                os.makedirs(os.path.join(BASE,'static','uploads',datetime.now().strftime('%Y/%m')),exist_ok=True)
                fname=datetime.now().strftime('%Y/%m/')+secrets.token_hex(8)+'.'+ext
                f.save(os.path.join(BASE,'static','uploads',fname))
                if image and os.path.exists(os.path.join(BASE,'static','uploads',image)):
                    os.remove(os.path.join(BASE,'static','uploads',image))
                image=fname
        if not err:
            slug=unique_slug(slugify(title),'news',nid)
            if nid:
                db.execute('''UPDATE news SET title=?,slug=?,summary=?,body=?,category_id=?,image=?,
                    author=?,is_breaking=?,is_featured=?,status=?,publish_date=?,publish_time=?,updated_at=CURRENT_TIMESTAMP WHERE id=?''',
                    (title,slug,summary,body,catId,image,author,breaking,featured,status,pdate,ptime,nid))
                ok='খবর আপডেট করা হয়েছে।'
            else:
                cur=db.execute('''INSERT INTO news(title,slug,summary,body,category_id,image,author,
                    is_breaking,is_featured,status,publish_date,publish_time,views)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)''',
                    (title,slug,summary,body,catId,image,author,breaking,featured,status,pdate,ptime))
                nid=cur.lastrowid
                ok='খবর প্রকাশিত হয়েছে!' if status=='published' else 'খসড়া হিসেবে সংরক্ষিত হয়েছে।'
            db.commit()
            if USE_TURSO and hasattr(db,'sync'):
                try: db.sync()
                except Exception: pass
            n=dict(db.execute('SELECT * FROM news WHERE id=?',(nid,)).fetchone())
    return render_template('admin/news_edit.html', page=('news' if nid else 'add'),
                           title=('খবর সম্পাদনা' if nid else 'নতুন খবর যোগ করুন'),
                           n=n, cats=cats, err=err, ok=ok)

@app.route('/admin/news-delete/<int:nid>', methods=['POST'])
@login_required
def admin_news_delete(nid):
    db=get_db()
    img=db.execute('SELECT image FROM news WHERE id=?',(nid,)).fetchone()
    if img and img['image'] and os.path.exists(os.path.join(BASE,'static','uploads',img['image'])):
        os.remove(os.path.join(BASE,'static','uploads',img['image']))
    db.execute('DELETE FROM news WHERE id=?',(nid,)); db.commit()
    if USE_TURSO and hasattr(db,'sync'):
        try: db.sync()
        except Exception: pass
    return redirect('/admin/news')

@app.route('/admin/news-toggle/<int:nid>', methods=['POST'])
@login_required
def admin_news_toggle(nid):
    db=get_db()
    db.execute("UPDATE news SET status=CASE WHEN status='published' THEN 'draft' ELSE 'published' END WHERE id=?",(nid,))
    db.commit()
    if USE_TURSO and hasattr(db,'sync'):
        try: db.sync()
        except Exception: pass
    return redirect('/admin/news')

@app.route('/admin/categories', methods=['GET','POST'])
@login_required
def admin_categories():
    db=get_db(); err=ok=''
    if request.method=='POST':
        do=request.form.get('do','')
        if do=='add':
            name=request.form.get('name','').strip()
            order=int(request.form.get('sort_order',0) or 0)
            if not name: err='বিভাগের নাম দিন।'
            else:
                slug=unique_slug(slugify(name),'categories')
                db.execute('INSERT INTO categories(name,slug,sort_order) VALUES(?,?,?)',(name,slug,order))
                db.commit(); ok='বিভাগ যোগ হয়েছে।'
        elif do=='edit':
            cid=int(request.form.get('id',0)); name=request.form.get('name','').strip()
            order=int(request.form.get('sort_order',0) or 0)
            if not name: err='নাম দিন।'
            else:
                db.execute('UPDATE categories SET name=?,sort_order=? WHERE id=?',(name,order,cid))
                db.commit(); ok='বিভাগ আপডেট হয়েছে।'
        elif do=='delete':
            cid=int(request.form.get('id',0))
            cnt=db.execute('SELECT COUNT(*) FROM news WHERE category_id=?',(cid,)).fetchone()[0]
            if cnt: err='এই বিভাগে খবর থাকায় মুছা যাচ্ছে না।'
            else:
                db.execute('DELETE FROM categories WHERE id=?',(cid,)); db.commit(); ok='বিভাগ মুছে ফেলা হয়েছে।'
        if USE_TURSO and hasattr(db,'sync'):
            try: db.sync()
            except Exception: pass
    cats=categories_all()
    counts={c['id']:db.execute('SELECT COUNT(*) FROM news WHERE category_id=?',(c['id'],)).fetchone()[0] for c in cats}
    return render_template('admin/categories.html', page='categories', title='বিভাগ ব্যবস্থাপনা',
                           cats=cats, counts=counts, err=err, ok=ok)

# ---------------------------------------------------------------- static
@app.route('/static/images/<path:p>')
def static_images(p):
    local = os.path.join(BASE, 'static', 'images')
    if os.path.isfile(os.path.join(local, p)):
        return send_from_directory(local, p)
    return send_from_directory(os.path.join(PHP_ASSETS,'images'), p)

@app.errorhandler(404)
def nf(e):
    return render_template('404.html', title='খবর পাওয়া যায়নি — '+SITE['name']), 404

if __name__=='__main__':
    if USE_TURSO:
        # For Turso: check if tables exist, init if not
        db = _connect()
        try:
            db.execute('SELECT COUNT(*) FROM categories').fetchone()
        except Exception:
            db.close()
            init_db(seed=True)
        else:
            db.close()
    else:
        if not os.path.exists(DB_PATH):
            init_db(seed=True)
    app.run(host='127.0.0.1', port=int(os.environ.get('PORT', 5000)), debug=False)
