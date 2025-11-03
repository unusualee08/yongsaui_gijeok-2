\
from datetime import date, datetime, timedelta
import os, random
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy

try:
    import openai
    OPENAI_AVAILABLE = True
except Exception:
    openai = None
    OPENAI_AVAILABLE = False

app = Flask(__name__, static_folder='static', template_folder='templates')
app.secret_key = os.environ.get('FLASK_SECRET', 'change-me-secret')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///yongsaui_gijeok_all.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

class Goal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    base_point = db.Column(db.Integer, default=10, nullable=False)
    total_score = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    entries = db.relationship('DayEntry', backref='goal', cascade="all, delete-orphan", lazy='dynamic')

class DayEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    goal_id = db.Column(db.Integer, db.ForeignKey('goal.id'), nullable=False)
    entry_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(10), nullable=False)  # 'success','fail','ongoing'
    points = db.Column(db.Integer, default=0, nullable=False)
    note = db.Column(db.Text, nullable=True)
    regret = db.Column(db.Text, nullable=True)
    subquest = db.Column(db.Text, nullable=True)
    target_seconds = db.Column(db.Integer, default=0)
    elapsed_seconds = db.Column(db.Integer, default=0)
    status_timer = db.Column(db.String(20), default='idle')  # idle, ongoing, paused, completed, failed
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('goal_id', 'entry_date', name='_goal_date_uc'),)

def get_entry(goal, target_date):
    return DayEntry.query.filter_by(goal_id=goal.id, entry_date=target_date).first()

def compute_consecutive_streak_before(goal, target_date):
    streak = 0
    d = target_date - timedelta(days=1)
    while True:
        e = get_entry(goal, d)
        if e and e.status == 'success':
            streak += 1
            d -= timedelta(days=1)
        else:
            break
    return streak

def total_successes(goal):
    return DayEntry.query.filter_by(goal_id=goal.id, status='success').count()

def sum_points_last_n_days(goal, target_date, n=7):
    start = target_date - timedelta(days=n)
    entries = DayEntry.query.filter(
        DayEntry.goal_id == goal.id,
        DayEntry.entry_date >= start,
        DayEntry.entry_date < target_date
    ).all()
    return sum(e.points for e in entries)

def get_level_info(goal):
    successes = total_successes(goal)
    level = successes // 5 + 1  # every 5 successes = +1 level
    exp = successes % 5
    progress = int((exp / 5) * 100)
    return level, exp, 5, progress

def generate_subquest_ai(regret_text):
    try:
        api_key = os.environ.get('OPENAI_API_KEY') or os.environ.get('OPENAI_KEY')
        if OPENAI_AVAILABLE and api_key:
            openai.api_key = api_key
            prompt = f\"\"\"You are a kind fantasy quest master. Read the player's short 'regret' and create one short, gentle and actionable sub-quest sentence for tomorrow. Tone: heroic but calm. End with one emoji.

Regret: \"{regret_text}\"
Subquest:
\"\"\"
            try:
                resp = openai.ChatCompletion.create(model='gpt-4o-mini', messages=[{'role':'user','content':prompt}], temperature=0.7, max_tokens=60)
                return resp['choices'][0]['message']['content'].strip()
            except Exception:
                resp = openai.Completion.create(model='text-davinci-003', prompt=prompt, temperature=0.7, max_tokens=60)
                return resp['choices'][0]['text'].strip()
    except Exception:
        pass
    if not regret_text or not regret_text.strip():
        return "내일은 작은 모험 하나 시작해보자 ✨"
    r = regret_text.lower()
    if "운동" in r: return "내일은 15분 가벼운 운동으로 몸을 깨워보자 ⚔️"
    if "집중" in r: return "내일은 25분 집중 후 5분 휴식 시도해보기 ⏱️"
    if "수면" in r: return "내일은 잠들기 전 휴식 루틴 30분 지켜보기 🌙"
    return "내일은 작은 목표 하나 완수해보자 ✨"

@app.route('/')
def index():
    goals = Goal.query.order_by(Goal.created_at.desc()).all()
    today = date.today()
    return render_template('start.html', goals=goals, today=today)

@app.route('/hero/<int:goal_id>')
def hero_screen(goal_id):
    goal = Goal.query.get_or_404(goal_id)
    today = date.today()
    days = []
    for i in range(29, -1, -1):
        d = today - timedelta(days=i)
        e = get_entry(goal, d)
        days.append((d, e))
    level, exp, nex, progress = get_level_info(goal)
    streak = compute_consecutive_streak_before(goal, today)
    return render_template('hero.html', goal=goal, days=days, level=level, exp=exp, progress=progress, streak=streak, today=today)

@app.route('/goal/create', methods=['POST'])
def create_goal():
    name = request.form.get('name','').strip()
    base_point = int(request.form.get('base_point') or 10)
    if not name:
        flash('목표 이름을 입력하세요.', 'error')
        return redirect(url_for('index'))
    g = Goal(name=name, base_point=base_point)
    db.session.add(g); db.session.commit()
    flash(f'퀘스트 \"{name}\" 생성됨', 'success')
    return redirect(url_for('index'))

@app.route('/api/start_timer', methods=['POST'])
def api_start_timer():
    data = request.get_json() or {}
    goal_id = data.get('goal_id'); date_str = data.get('date'); target_seconds = int(data.get('target_seconds',0))
    goal = Goal.query.get_or_404(goal_id); target_date = datetime.strptime(date_str,'%Y-%m-%d').date()
    entry = get_entry(goal, target_date)
    if not entry:
        entry = DayEntry(goal_id=goal.id, entry_date=target_date, status='ongoing', target_seconds=target_seconds, elapsed_seconds=0, status_timer='ongoing')
        db.session.add(entry)
    else:
        entry.target_seconds = target_seconds; entry.status_timer='ongoing'
    db.session.commit()
    return jsonify({'status':'ok'})

@app.route('/api/update_timer', methods=['POST'])
def api_update_timer():
    data = request.get_json() or {}
    goal_id = data.get('goal_id'); date_str = data.get('date'); elapsed = int(data.get('elapsed_seconds',0)); status = data.get('status_timer','ongoing')
    goal = Goal.query.get_or_404(goal_id); target_date = datetime.strptime(date_str,'%Y-%m-%d').date()
    entry = get_entry(goal, target_date)
    if not entry: return jsonify({'status':'error'}),404
    entry.elapsed_seconds = elapsed; entry.status_timer = status; db.session.commit()
    return jsonify({'status':'ok'})

@app.route('/api/complete_timer', methods=['POST'])
def api_complete_timer():
    data = request.get_json() or {}
    goal_id = data.get('goal_id'); date_str = data.get('date')
    goal = Goal.query.get_or_404(goal_id); target_date = datetime.strptime(date_str,'%Y-%m-%d').date()
    entry = get_entry(goal,target_date)
    if not entry: return jsonify({'status':'error'}),404
    prev = compute_consecutive_streak_before(goal,target_date)
    pts = goal.base_point * (prev+1)
    entry.status='success'; entry.points=pts; entry.status_timer='completed'
    if not entry.subquest: entry.subquest = generate_subquest_ai(entry.regret or "")
    goal.total_score += pts; db.session.commit()
    return jsonify({'status':'ok','points':pts,'subquest':entry.subquest})

@app.route('/api/fail_timer', methods=['POST'])
def api_fail_timer():
    data = request.get_json() or {}
    goal_id = data.get('goal_id'); date_str = data.get('date')
    goal = Goal.query.get_or_404(goal_id); target_date = datetime.strptime(date_str,'%Y-%m-%d').date()
    entry = get_entry(goal,target_date)
    if not entry:
        entry = DayEntry(goal_id=goal.id, entry_date=target_date, status='fail', points=0, status_timer='failed'); db.session.add(entry); db.session.commit(); return jsonify({'status':'ok'})
    entry.status='fail'; entry.status_timer='failed'; penalty = sum_points_last_n_days(goal,target_date,7); goal.total_score = max(0, goal.total_score-penalty); db.session.commit()
    return jsonify({'status':'ok','penalty':penalty})

@app.route('/goal/<int:goal_id>/mark', methods=['POST'])
def mark_day(goal_id):
    goal = Goal.query.get_or_404(goal_id); action = request.form.get('action'); day_str = request.form.get('date')
    if not day_str: flash('날짜 필요','error'); return redirect(url_for('hero_screen', goal_id=goal_id))
    target_date = datetime.strptime(day_str,'%Y-%m-%d').date()
    existing = get_entry(goal,target_date)
    if existing:
        goal.total_score = max(0, goal.total_score - existing.points); db.session.delete(existing); db.session.commit()
    if action=='success':
        note = request.form.get('note','').strip(); regret = request.form.get('regret','').strip(); target_minutes = int(request.form.get('target_minutes') or 0)
        if not note: flash('일기 필요','error'); return redirect(url_for('hero_screen', goal_id=goal_id))
        prev = compute_consecutive_streak_before(goal,target_date); pts = goal.base_point * (prev+1); sub = generate_subquest_ai(regret)
        entry = DayEntry(goal_id=goal.id, entry_date=target_date, status='success', points=pts, note=note, regret=regret, subquest=sub, target_seconds=target_minutes*60, elapsed_seconds=target_minutes*60, status_timer='completed')
        db.session.add(entry); goal.total_score += pts; db.session.commit(); flash(f'퀘스트 기록 완료 +{pts}점','success')
    elif action=='fail':
        entry = DayEntry(goal_id=goal.id, entry_date=target_date, status='fail', points=0); db.session.add(entry); penalty = sum_points_last_n_days(goal,target_date,7); goal.total_score = max(0, goal.total_score-penalty); db.session.commit(); flash('실패 처리','warning')
    return redirect(url_for('hero_screen', goal_id=goal_id))

@app.cli.command('initdb')
def initdb():
    db.create_all(); print('DB initialized.')

if __name__=='__main__':
    db.create_all(); app.run(debug=True)
