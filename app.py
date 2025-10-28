from flask import Flask, request, session, render_template, redirect
import pandas as pd, sqlite3, time, uuid, os, random, re, markdown
from markupsafe import Markup

app = Flask(__name__)
app.secret_key = "change-me"
UPLOAD_FOLDER = "uploads"
DB_PATH = "./quiz.db"
TIMER_SECONDS = 60

def init_db():
    with sqlite3.connect(DB_PATH) as con:
        con.execute('''CREATE TABLE IF NOT EXISTS responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT, q_index INTEGER, question TEXT,
            correct TEXT, user_answer TEXT, is_correct INTEGER, response_ms INTEGER,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP)''')
init_db()

def md_inline(text):
    if not isinstance(text, str):
        text = str(text)
    text = text.replace(r"\n", "<br/>")
    text = re.sub(r"_(.+?)_", r"<u>\1</u>", text)
    html = markdown.markdown(text, extensions=[])
    if html.startswith("<p>") and html.endswith("</p>"):
        html = html[3:-4]
    return Markup(html)

def md_block(text):
    if not isinstance(text, str):
        text = str(text)
    text = text.replace("\\n", "<br/>")
    text = re.sub(r"_(.+?)_", r"<u>\1</u>", text)
    html = markdown.markdown(text, extensions=[])
    return Markup(html)

def load_questions(path):
    df = pd.read_csv(path, sep=None, engine='python')
    cols = list(df.columns)
    for c in ["Textul întrebării", "Răspuns corect", "Explicația răspunsului corect"]:
        if c not in cols:
            raise ValueError(f"Coloana '{c}' lipsește din fișier.")
    option_cols = [c for c in cols if c.startswith("Varianta")]
    if not option_cols:
        raise ValueError("Nu există coloane cu 'Varianta'.")
    qs = []
    for _, r in df.iterrows():
        opts = []
        for c in option_cols:
            raw = str(r[c])
            opts.append({"raw": raw, "html": md_inline(raw)})
        q = {
            "text": md_block(r["Textul întrebării"]),
            "options": opts,
            "correct": str(r["Răspuns corect"]),
            "explain": str(r["Explicația răspunsului corect"])
        }
        qs.append(q)
    return qs

@app.route('/')
def index(): return render_template('base.html')

@app.route('/setup')
def setup(): return render_template('setup.html', error=None)

@app.route('/upload', methods=['POST'])
def upload():
    file = request.files.get('file')
    if not file:
        return render_template('base.html', inner_template='setup.html', error='Nu ai selectat fișierul.')
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    fname = os.path.join(UPLOAD_FOLDER, f"quiz_{uuid.uuid4().hex}{os.path.splitext(file.filename or '')[1] or '.tsv'}")
    file.save(fname)
    try:
        questions = load_questions(fname)
    except Exception as e:
        try: os.remove(fname)
        except Exception: pass
        return render_template('base.html', inner_template='setup.html', error=f'Fișier invalid: {e}')
    session.clear()
    session['questions_file'] = fname
    n = int(request.form.get('num_questions', len(questions)))
    session['num_questions'] = max(1, min(n, len(questions)))
    session['randomize'] = 'randomize' in request.form
    session['no_timer'] = 'no_timer' in request.form
    session['sid'] = str(uuid.uuid4())
    session['q_index'] = 0
    return redirect('/intro')

@app.route('/intro')
def intro():
    qfile = session.get('questions_file')
    if not qfile or not os.path.exists(qfile): return redirect('/setup')
    qs = load_questions(qfile)
    if session.get('randomize'): random.shuffle(qs)
    limit = min(session.get('num_questions', len(qs)), len(qs))
    session['questions'] = qs[:limit]
    return render_template('base.html', inner_template='intro.html', total=limit)

@app.route('/question')
def question():
    qs = session.get('questions', [])
    idx = int(session.get('q_index', 0))
    if idx >= len(qs): return redirect('/result')
    q = qs[idx]
    session['started'] = time.time()
    return render_template('base.html', inner_template='question.html', idx=idx, total=len(qs), q=q, timer=TIMER_SECONDS, no_timer=session.get('no_timer', False))

@app.route('/submit', methods=['POST'])
def submit():
    qs = session.get('questions', [])
    idx = int(request.form.get('q_index', 0))
    if idx >= len(qs): return redirect('/result')
    q = qs[idx]
    ans = request.form.get('answer', '')
    dur = int((time.time()-session.get('started',time.time()))*1000)
    correct = ans == q['correct']
    with sqlite3.connect(DB_PATH) as con:
        con.execute('INSERT INTO responses (session_id,q_index,question,correct,user_answer,is_correct,response_ms) VALUES (?,?,?,?,?,?,?)',
                    (session.get('sid',''), idx, str(q['text']), q['correct'], ans, int(correct), dur))
    session['q_index'] = idx + 1
    more = (idx+1)<len(qs)
    return render_template('feedback.html', q=q, is_correct=correct, user_answer=ans, duration=dur, more=more)

@app.route('/result')
def result():
    with sqlite3.connect(DB_PATH) as con:
        con.row_factory = sqlite3.Row
        rows = con.execute('SELECT * FROM responses WHERE session_id=? ORDER BY q_index', (session.get('sid',''),)).fetchall()
    cleaned = []
    for r in rows:
        question_clean = re.sub('<.*?>', '', r['question'])
        d = dict(r)
        d['question_clean'] = question_clean
        cleaned.append(d)
    total = len(session.get('questions',[]))
    correct = sum(1 for r in rows if r['is_correct'])
    pct = round(100*correct/total,1) if total else 0
    return render_template('result.html', rows=cleaned, total=total, correct_count=correct, percent=pct)

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
