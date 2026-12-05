"""
সংবাদবেলা (Sangbad Bela) — Flask + SQLite preview mirror.

This is a faithful, runnable mirror of the PHP/MySQL production code in
../download/sangbad-bela/php/. It exists so the design and full feature
set can be verified in this sandbox (no PHP/MySQL here). On real hosting
you deploy the PHP version; behaviour matches.

Run:  python app.py     →  http://127.0.0.1:5000/
Admin login: shariarahmedsadik99@gmail.com / admin123  (preview only)
"""
import os, re, html, sqlite3, hashlib, secrets, json, unicodedata
from datetime import datetime, date, time as dtime
from functools import wraps
from flask import (Flask, request, redirect, url_for, session, g,
                   render_template, send_from_directory, Response, abort)

BASE = os.path.dirname(os.path.abspath(__file__))
PHP_ASSETS = os.path.join(BASE, '..', 'download', 'sangbad-bela', 'php', 'assets')
DB_PATH = os.path.join(BASE, 'sangbad_bela.db')

app = Flask(__name__, template_folder='templates', static_folder='static')
app.secret_key = secrets.token_hex(32)
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024

SITE = dict(
    name='সংবাদবেলা', name_en='Sangbad Bela',
    tagline='বিশ্বস্ত খবরের ঠিকানা',
    url='http://127.0.0.1:5000',
    email='info@sangbadbela.example.com',
    phone='+880 0000-000000',
    address='ঢাকা, বাংলাদেশ',
    default_author='সংবাদবেলা প্রতিবেদক',
)
ADMIN_EMAIL = 'shariarahmedsadik99@gmail.com'
ADMIN_PASS  = 'admin123'  # preview-only; real deployment uses password_hash()

# ---------------------------------------------------------------- DB
def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db

@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db: db.close()

def init_db(seed=True):
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript('''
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
    ''')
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
    if seed:
        seed_news(db)
    db.commit(); db.close()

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
    return redirect('/admin/news')

@app.route('/admin/news-toggle/<int:nid>', methods=['POST'])
@login_required
def admin_news_toggle(nid):
    db=get_db()
    db.execute("UPDATE news SET status=CASE WHEN status='published' THEN 'draft' ELSE 'published' END WHERE id=?",(nid,))
    db.commit()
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
    if not os.path.exists(DB_PATH):
        init_db(seed=True)
    app.run(host='127.0.0.1', port=5000, debug=False)
