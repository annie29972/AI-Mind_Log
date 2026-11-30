import os
import re
import json
import secrets
#import sqlite3
import uuid
import psycopg2
from supabase import create_client, Client
import calendar
from collections import defaultdict, Counter
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, abort, Response, stream_with_context
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_db_connection, init_db
from ai_helper import analyze_text, analyze_image, generate_daily_prompt, generate_period_review

# 실제 이미지 바이너리 헤더 검증을 위한 Pillow 임포트
try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# 실행 경로 변화에 영향받지 않도록 프로젝트 루트 기준 절대 경로 설정
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# 이모지-감정 상호 매핑 딕셔너리
EMOJI_TO_EMOTION = {
    "😊": "기쁨",
    "🥰": "행복",
    "😐": "평온",
    "😢": "슬픔",
    "😡": "화남",
    "😴": "지침"
}

EMOTION_TO_EMOJI = {
    "기쁨": "😊",
    "행복": "🥰",
    "평온": "😐",
    "슬픔": "😢",
    "화남": "😡",
    "지침": "😴"
}

# 허용 이미지 확장자 화이트리스트
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "page"))

# FLASK_SECRET_KEY 환경 변수 우선 사용 (프로덕션 환경에서는 필수 강제, 개발 환경에서는 경고 후 임시 키 폴백)
secret_key = os.getenv("FLASK_SECRET_KEY")
if not secret_key:
    if os.getenv("FLASK_ENV", "development").lower() == "production":
        raise RuntimeError("프로덕션 환경에서는 FLASK_SECRET_KEY 환경 변수를 반드시 설정해야 합니다.")
    app.logger.warning("⚠️ FLASK_SECRET_KEY가 설정되지 않아 개발용 임시 시크릿 키를 사용합니다. (.env 설정 권장)")
    secret_key = os.urandom(32).hex()
app.secret_key = secret_key

app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "static", "uploads")
# 업로드 파일 최대 크기 제한 (10MB)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
# DB 초기화는 1회만 수행 (기존 중복 호출 제거)
init_db()

def init_review_table():
    """AI 마음 회고 편지 보관함 테이블 자동 생성"""
    conn = get_db_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS period_reviews (
                review_id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                range_type TEXT NOT NULL,
                period_label TEXT NOT NULL,
                diary_count INTEGER DEFAULT 0,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()

init_review_table()

# --- 유틸리티 함수 ---
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

SUPABASE_BUCKET = "diary-images"
_supabase_client = None

def get_supabase() -> Client:
    global _supabase_client
    if _supabase_client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_KEY")
        if not url or not key:
            raise RuntimeError("SUPABASE_URL 또는 SUPABASE_KEY 환경 변수가 설정되지 않았습니다.")
        _supabase_client = create_client(url, key)
    return _supabase_client

def validate_and_save_image(file_storage):
    """
    1. 확장자 + Pillow 바이너리 검증
    2. 로컬 임시 폴더에 저장 후 AI 이미지 분석용 경로 확보
    3. Supabase Storage('diary-images')에 업로드하고 영구 공개 URL 반환
    """
    if not allowed_file(file_storage.filename):
        raise ValueError("허용되지 않는 파일 형식입니다. (png, jpg, jpeg, gif, webp만 가능)")

    if HAS_PIL:
        try:
            img = Image.open(file_storage.stream)
            img.verify()
        except Exception:
            raise ValueError("손상되었거나 올바른 이미지 파일이 아닙니다.")
        finally:
            file_storage.stream.seek(0)

    ext = file_storage.filename.rsplit(".", 1)[1].lower()
    unique_name = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}_{secure_filename(file_storage.filename)}"
    temp_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)

    try:
        file_storage.save(temp_path)
        with open(temp_path, "rb") as f:
            file_bytes = f.read()

        sb = get_supabase()
        sb.storage.from_(SUPABASE_BUCKET).upload(
            path=unique_name,
            file=file_bytes,
            file_options={"content-type": file_storage.content_type or f"image/{ext}"}
        )
        public_url = sb.storage.from_(SUPABASE_BUCKET).get_public_url(unique_name)
    except Exception as e:
        raise RuntimeError(f"클라우드 이미지 업로드 중 오류가 발생했습니다: {e}")

    # 반환값: (DB에 저장될 영구 URL, AI 분석용 임시 로컬 경로)
    return public_url, temp_path

def remove_uploaded_file(image_path_or_url):
    """Supabase Storage 및 임시 로컬 폴더의 이미지 파일 안전 삭제"""
    if not image_path_or_url:
        return
    # URL이든 파일명이든 맨 뒤 파일명만 추출
    filename = image_path_or_url.split("?")[0].rstrip("/").split("/")[-1]
    try:
        sb = get_supabase()
        sb.storage.from_(SUPABASE_BUCKET).remove([filename])
    except Exception as e:
        app.logger.warning(f"⚠️ Supabase 스토리지 파일 삭제 실패 ({filename}): {e}")

    local_path = os.path.join(app.config["UPLOAD_FOLDER"], os.path.basename(filename))
    if os.path.exists(local_path):
        try:
            os.remove(local_path)
        except OSError:
            pass

# CSRF 토큰 생성 및 전역 템플릿 등록
def generate_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]

app.jinja_env.globals["csrf_token"] = generate_csrf_token

@app.before_request
def csrf_protect():
    """모든 POST 요청에 대해 CSRF 토큰 검증"""
    if request.method == "POST":
        token = session.get("_csrf_token")
        form_token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
        if not token or not form_token or not secrets.compare_digest(token, form_token):
            abort(403, description="유효하지 않은 요청입니다. (CSRF 토큰 오류)")

@app.errorhandler(413)
def request_entity_too_large(error):
    flash("업로드 가능한 최대 파일 크기(10MB)를 초과했습니다.")
    return redirect(request.referrer or url_for("index"))

# --- 회원 인증 라우트 ---
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        nickname = request.form["nickname"].strip()

        if len(username) < 4:
            flash("아이디는 4자 이상 입력해 주세요.")
            return redirect(url_for("signup"))

        # 비밀번호 유효성 검증 (최소 8자, 영문+숫자 조합)
        if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
            flash("비밀번호는 영문과 숫자를 포함하여 8자 이상 입력해 주세요.")
            return redirect(url_for("signup"))

        hashed_pw = generate_password_hash(password)

        conn = get_db_connection()
        try:
            conn.execute(
                "INSERT INTO users (username, password, nickname) VALUES (?, ?, ?)",
                (username, hashed_pw, nickname)
            )
            conn.commit()
            flash("회원가입이 완료되었습니다. 로그인해 주세요!")
            return redirect(url_for("login"))
        except psycopg2.IntegrityError:
            flash("이미 사용 중인 아이디입니다.")
            return redirect(url_for("signup"))
        except Exception as e:
            app.logger.error(f"❌ 회원가입 오류: {e}")
            flash("회원가입 처리 중 오류가 발생했습니다.")
            return redirect(url_for("signup"))
        finally:
            conn.close()

    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]

        conn = get_db_connection()
        try:
            user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        finally:
            conn.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["user_id"]
            session["nickname"] = user["nickname"]
            return redirect(url_for("index"))
        else:
            flash("아이디 또는 비밀번호가 올바르지 않습니다.")
            return redirect(url_for("login"))

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# --- 메인 대시보드 ---
@app.route("/")
def index():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    now = datetime.now()
    year = request.args.get("year", default=now.year, type=int)
    month = request.args.get("month", default=now.month, type=int)

    if month == 1:
        prev_year, prev_month = year - 1, 12
        next_year, next_month = year, 2
    elif month == 12:
        prev_year, prev_month = year, 11
        next_year, next_month = year + 1, 1
    else:
        prev_year, prev_month = year, month - 1
        next_year, next_month = year, month + 1

    first_weekday, last_day = calendar.monthrange(year, month)
    first_weekday = (first_weekday + 1) % 7

    start_date = f"{year}-{month:02d}-01"
    end_date = f"{year}-{month:02d}-{last_day}"

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT diary_id, entry_date, ai_emotion, emoji, title 
            FROM diaries 
            WHERE entry_date BETWEEN ? AND ? AND user_id = ?
        """, (start_date, end_date, user_id))
        month_diaries = cursor.fetchall()

        cursor.execute("""
            SELECT diary_id, entry_date, ai_emotion, emoji, title, content 
            FROM diaries 
            WHERE user_id = ? 
            ORDER BY entry_date DESC LIMIT 3
        """, (user_id,))
        raw_recent = cursor.fetchall()
    finally:
        conn.close()

    diary_dict = defaultdict(list)
    for d in month_diaries:
        day_num = int(d[1].split("-")[2])
        user_emoji = d[3] or EMOTION_TO_EMOJI.get(d[2] or "", "😊")
        diary_dict[day_num].append({
            "id": d[0],
            "emotion": EMOJI_TO_EMOTION.get(user_emoji, d[2]),
            "emoji": user_emoji,
            "title": d[4]
        })

    recent_diaries = []
    for d in raw_recent:
        diary_id, entry_date, ai_emotion, user_emoji, title, content = d
        display_emoji = user_emoji or EMOTION_TO_EMOJI.get(ai_emotion or "", "😊")
        display_emotion = EMOJI_TO_EMOTION.get(display_emoji, ai_emotion)
        recent_diaries.append((diary_id, entry_date, display_emotion, display_emoji, title, content))

    return render_template(
        "index.html",
        diary_dict=diary_dict,
        recent_diaries=recent_diaries,
        year=year,
        month=month,
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
        first_weekday=first_weekday,
        last_day=last_day,
        today_day=now.day if (now.year == year and now.month == month) else None
    )

@app.route("/write", methods=["GET", "POST"])
def write():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        raw_date = request.form.get("entry_date", "").strip()
        # 날짜 형식(YYYY-MM-DD) 엄격 파싱 검증
        try:
            parsed_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
        except ValueError:
            flash("날짜 형식이 올바르지 않습니다. (YYYY-MM-DD)")
            return redirect(url_for("write"))

        if parsed_date > datetime.now().date():
            flash("미래 날짜에는 일기를 작성할 수 없습니다.")
            return redirect(url_for("write"))

        entry_date = parsed_date.strftime("%Y-%m-%d")
        emoji = request.form.get("emoji", "😊")
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        activity_tags = request.form.get("activity_tags", "")

        if not title or not content:
            flash("제목과 일기 내용을 모두 입력해 주세요.")
            return redirect(url_for("write"))

        file = request.files.get("image")
        filename = None
        image_tags = ""

        if file and file.filename != "":
            try:
                filename, save_path = validate_and_save_image(file)
                image_tags = analyze_image(save_path)
            except (ValueError, RuntimeError) as e:
                flash(str(e))
                return redirect(url_for("write"))

        user_selected_emotion = EMOJI_TO_EMOTION.get(emoji, "기쁨")
        ai_data = analyze_text(content, selected_emotion=user_selected_emotion)

        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO diaries 
                (user_id, entry_date, emoji, title, content, image_path, 
                 ai_emotion, ai_summary, ai_feedback, ai_image_tags,
                 empathy_message, healing_action, activity_tags)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                session["user_id"], entry_date, emoji, title, content, filename,
                ai_data.get("emotion", "평온"),
                ai_data.get("summary", ""),
                ai_data.get("feedback", ""),
                image_tags,
                ai_data.get("empathy_message", ""),
                ai_data.get("healing_action", ""),
                activity_tags
            ))
            new_diary_id = cursor.lastrowid
            conn.commit()
        except Exception as e:
            remove_uploaded_file(filename)
            app.logger.error(f"❌ DB 저장 오류: {e}")
            flash("일기 저장 중 오류가 발생했습니다.")
            return redirect(url_for("write"))
        finally:
            conn.close()

        flash("일기가 저장되고 AI 마음 분석이 완료되었습니다!")
        return redirect(url_for("detail", diary_id=new_diary_id))

    default_date = request.args.get("date", datetime.now().strftime("%Y-%m-%d"))
    return render_template("write.html", today=default_date)

@app.route("/api/daily_prompt")
def get_daily_prompt_api():
    if "user_id" not in session:
        return jsonify({"prompt": "오늘 하루는 어떤 일들이 있었나요?"})

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT content FROM diaries WHERE user_id = ? ORDER BY entry_date DESC LIMIT 1",
            (session["user_id"],)
        )
        last_diary = cursor.fetchone()
    finally:
        conn.close()

    if last_diary and last_diary["content"]:
        daily_prompt = generate_daily_prompt(last_diary["content"])
        return jsonify({"prompt": daily_prompt})

    return jsonify({"prompt": "오늘 하루는 어떤 일들이 있었나요?"})

@app.route("/detail/<int:diary_id>")
def detail(diary_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    try:
        diary = conn.execute(
            "SELECT * FROM diaries WHERE diary_id = ? AND user_id = ?",
            (diary_id, session["user_id"])
        ).fetchone()
    finally:
        conn.close()

    if not diary:
        flash("존재하지 않거나 접근 권한이 없는 일기입니다.")
        return redirect(url_for("index"))

    return render_template("detail.html", diary=diary)

@app.route("/edit/<int:diary_id>", methods=["GET", "POST"])
def edit(diary_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    try:
        diary = conn.execute(
            "SELECT * FROM diaries WHERE diary_id = ? AND user_id = ?",
            (diary_id, session["user_id"])
        ).fetchone()

        if not diary:
            flash("권한이 없거나 존재하지 않는 일기입니다.")
            return redirect(url_for("index"))

        if request.method == "POST":
            emoji = request.form.get("emoji", diary["emoji"])
            title = request.form.get("title", "").strip() or diary["title"]
            content = request.form.get("content", "").strip()
            activity_tags = request.form.get("activity_tags", "")
            delete_image = request.form.get("delete_image") == "1"

            if not content:
                flash("일기 내용을 입력해 주세요.")
                return redirect(url_for("edit", diary_id=diary_id))

            file = request.files.get("image")
            old_filename = diary["image_path"]
            filename = old_filename
            image_tags = diary["ai_image_tags"]
            new_file_saved = False
            should_remove_old = False

            # 확장자 + 실제 이미지 바이너리 헤더 검증 후 안전 저장
            if file and file.filename != "":
                try:
                    filename, save_path = validate_and_save_image(file)
                    new_file_saved = True
                    image_tags = analyze_image(save_path)
                    if old_filename and old_filename != filename:
                        should_remove_old = True
                except (ValueError, RuntimeError) as e:
                    flash(str(e))
                    return redirect(url_for("edit", diary_id=diary_id))

            # 새 이미지 업로드 없이 "기존 사진 삭제"만 체크한 경우
            elif delete_image and old_filename:
                filename = None
                image_tags = ""
                should_remove_old = True

            user_selected_emotion = EMOJI_TO_EMOTION.get(emoji, "기쁨")
            ai_data = analyze_text(content, selected_emotion=user_selected_emotion)

            conn.execute("""
                UPDATE diaries 
                SET emoji = ?, title = ?, content = ?, image_path = ?, ai_emotion = ?, ai_summary = ?, ai_feedback = ?, ai_image_tags = ?, empathy_message = ?, healing_action = ?, activity_tags = ?
                WHERE diary_id = ? AND user_id = ?
            """, (
                emoji, title, content, filename,
                ai_data.get("emotion", "평온"),
                ai_data.get("summary", ""),
                ai_data.get("feedback", ""),
                image_tags,
                ai_data.get("empathy_message", ""),
                ai_data.get("healing_action", ""),
                activity_tags,
                diary_id, session["user_id"]
            ))
            conn.commit()

            # 중복 삭제를 방지하기 위해 elif 분기로 기존 이미지 1회만 정리
            if new_file_saved and old_filename and old_filename != filename:
                remove_uploaded_file(old_filename)
            elif should_remove_old and old_filename:
                remove_uploaded_file(old_filename)

            flash("일기가 성공적으로 수정되고 재분석되었습니다.")
            return redirect(url_for("detail", diary_id=diary_id))

        return render_template("edit.html", diary=diary)
    finally:
        conn.close()

@app.route("/delete/<int:diary_id>", methods=["POST"])
def delete(diary_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    try:
        diary = conn.execute(
            "SELECT * FROM diaries WHERE diary_id = ? AND user_id = ?",
            (diary_id, session["user_id"])
        ).fetchone()

        if diary:
            image_to_delete = diary["image_path"]
            conn.execute("DELETE FROM diaries WHERE diary_id = ? AND user_id = ?", (diary_id, session["user_id"]))
            conn.commit()
            remove_uploaded_file(image_to_delete)
            flash("일기가 삭제되었습니다.")
        else:
            flash("삭제 권한이 없습니다.")
    finally:
        conn.close()

    return redirect(url_for("index"))

@app.route("/report")
def report():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    try:
        # 1. 감정 분포는 DB 레벨 GROUP BY로 사전 집계하여 메모리 사용량 절감
        emotion_rows = conn.execute("""
            SELECT COALESCE(NULLIF(TRIM(emoji), ''), '') AS user_emoji,
                   COALESCE(NULLIF(TRIM(ai_emotion), ''), '평온') AS fallback_emo,
                   COUNT(*) AS cnt
            FROM diaries
            WHERE user_id = ?
            GROUP BY user_emoji, fallback_emo
        """, (session["user_id"],)).fetchall()

        # 2. 활동 태그가 존재하는 행만 조회하여 상관관계 분석
        tag_rows = conn.execute("""
            SELECT emoji, ai_emotion, activity_tags
            FROM diaries
            WHERE user_id = ? AND activity_tags IS NOT NULL AND TRIM(activity_tags) != ''
        """, (session["user_id"],)).fetchall()

        saved_reviews = conn.execute("""
            SELECT review_id, range_type, period_label, diary_count, content, created_at
            FROM period_reviews
            WHERE user_id = ?
            ORDER BY review_id DESC
        """, (session["user_id"],)).fetchall()
    finally:
        conn.close()

    emotion_counter = Counter()
    for r in emotion_rows:
        emotion = EMOJI_TO_EMOTION.get(r["user_emoji"]) or r["fallback_emo"]
        emotion_counter[emotion] += r["cnt"]

    tag_emotion_counter = defaultdict(Counter)
    tag_total_counter = Counter()
    positive_tag_counter = Counter()
    tired_tag_counter = Counter()

    for r in tag_rows:
        user_emoji = (r["emoji"] or "").strip()
        emotion = EMOJI_TO_EMOTION.get(user_emoji) or (r["ai_emotion"] or "평온").strip()
        tags = [t.strip() for t in r["activity_tags"].split(",") if t.strip()]
        for tag in tags:
            tag_emotion_counter[tag][emotion] += 1
            tag_total_counter[tag] += 1
            if emotion in ("기쁨", "행복"):
                positive_tag_counter[tag] += 1
            elif emotion in ("지침", "슬픔", "화남"):
                tired_tag_counter[tag] += 1

    sorted_emotions = emotion_counter.most_common()
    labels = [emo for emo, _ in sorted_emotions]
    counts = [cnt for _, cnt in sorted_emotions]

    activity_summary = []
    for tag, total in tag_total_counter.most_common():
        top_emotion, top_cnt = tag_emotion_counter[tag].most_common(1)[0]
        ratio = round((top_cnt / total) * 100)
        activity_summary.append({
            "tag": tag,
            "total": total,
            "top_emotion": top_emotion,
            "top_emoji": EMOTION_TO_EMOJI.get(top_emotion, "✨"),
            "ratio": ratio
        })

    happy_top3 = positive_tag_counter.most_common(3)
    tired_top = tired_tag_counter.most_common(1)[0] if tired_tag_counter else None

    return render_template(
        "report.html",
        labels=labels,
        counts=counts,
        activity_summary=activity_summary,
        happy_top3=happy_top3,
        tired_top=tired_top,
        saved_reviews=saved_reviews
    )

# AI 주간/월간 마음 회고 편지 생성 API
@app.route("/api/period_review")
def api_period_review():
    if "user_id" not in session:
        return jsonify({"error": "로그인이 필요합니다."}), 401

    range_type = request.args.get("range", "weekly")
    days = 30 if range_type == "monthly" else 7
    period_label = "최근 한 달(30일)" if range_type == "monthly" else "최근 일주일(7일)"
    since_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT entry_date, ai_emotion, ai_summary, activity_tags
            FROM diaries
            WHERE user_id = ? AND entry_date >= ?
            ORDER BY entry_date ASC, diary_id ASC
        """, (session["user_id"], since_date)).fetchall()
    finally:
        conn.close()

    summary_lines = []
    for r in rows:
        tags_str = f" (활동: {r['activity_tags']})" if r["activity_tags"] else ""
        summary_lines.append(f"- {r['entry_date']} [{r['ai_emotion']}]{tags_str}: {r['ai_summary']}")

    nickname = session.get("nickname", "사용자")
    review_text = generate_period_review(summary_lines, period_label=period_label, nickname=nickname)

    return jsonify({
        "range_type": range_type,
        "period_label": period_label,
        "count": len(rows),
        "review": review_text
    })

@app.route("/api/period_review/save", methods=["POST"])
def save_period_review():
    if "user_id" not in session:
        return jsonify({"error": "로그인이 필요합니다."}), 401

    data = request.get_json(silent=True) or {}
    range_type = data.get("range_type", "weekly")
    period_label = data.get("period_label", "최근 일주일(7일)")
    diary_count = int(data.get("count", 0))
    content = (data.get("review") or "").strip()

    if not content:
        return jsonify({"error": "저장할 편지 내용이 없습니다."}), 400

    created_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO period_reviews (user_id, range_type, period_label, diary_count, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (session["user_id"], range_type, period_label, diary_count, content, created_at))
        new_id = cursor.lastrowid
        conn.commit()
    finally:
        conn.close()

    return jsonify({
        "success": True,
        "review_id": new_id,
        "range_type": range_type,
        "period_label": period_label,
        "diary_count": diary_count,
        "content": content,
        "created_at": created_at
    })

@app.route("/api/period_review/delete/<int:review_id>", methods=["POST"])
def delete_period_review(review_id):
    if "user_id" not in session:
        return jsonify({"error": "로그인이 필요합니다."}), 401

    conn = get_db_connection()
    try:
        conn.execute(
            "DELETE FROM period_reviews WHERE review_id = ? AND user_id = ?",
            (review_id, session["user_id"])
        )
        conn.commit()
    finally:
        conn.close()

    return jsonify({"success": True})

# --- 감정 캘린더 (다중 일기 지원 & 요약 통계 포함) ---
@app.route("/statistics")
def statistics():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user_id = session["user_id"]

    period = request.args.get("period", "monthly")
    today = datetime.now()
    year = request.args.get("year", default=today.year, type=int)
    month = request.args.get("month", default=today.month, type=int)

    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)

    first_weekday, last_day = calendar.monthrange(year, month)
    first_weekday = (first_weekday + 1) % 7

    idx = (today.weekday() + 1) % 7
    start_of_week = today - timedelta(days=idx)
    week_dates = [start_of_week + timedelta(days=i) for i in range(7)]

    if period == "weekly":
        start_date = week_dates[0].strftime("%Y-%m-%d")
        end_date = week_dates[-1].strftime("%Y-%m-%d")
    elif period == "yearly":
        start_date = f"{year}-01-01"
        end_date = f"{year}-12-31"
    else:
        start_date = f"{year}-{month:02d}-01"
        end_date = f"{year}-{month:02d}-{last_day}"

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT entry_date, ai_emotion, diary_id, title, emoji, ai_summary
            FROM diaries 
            WHERE entry_date BETWEEN ? AND ? AND user_id = ?
            ORDER BY entry_date ASC, diary_id ASC
        """, (start_date, end_date, user_id))
        data = cursor.fetchall()
    finally:
        conn.close()

    emotion_map = defaultdict(list)
    period_emotion_counter = Counter()

    for row in data:
        date_str, ai_emo, d_id, title, user_emoji, ai_summary = row
        display_emoji = user_emoji or EMOTION_TO_EMOJI.get(ai_emo or "", "😊")
        display_emotion = EMOJI_TO_EMOTION.get(display_emoji, ai_emo)
        emotion_map[date_str].append({
            "id": d_id,
            "emotion": display_emotion,
            "emoji": display_emoji,
            "title": title,
            "summary": ai_summary or ""
        })
        if display_emotion:
            period_emotion_counter[display_emotion] += 1

    top_emotion_info = None
    if period_emotion_counter:
        top_emo, top_cnt = period_emotion_counter.most_common(1)[0]
        top_emotion_info = {
            "emotion": top_emo,
            "emoji": EMOTION_TO_EMOJI.get(top_emo, "✨"),
            "count": top_cnt
        }

    return render_template(
        "statistics.html",
        period=period,
        emotion_map=emotion_map,
        total_records=len(data),
        recorded_days=len(emotion_map),
        top_emotion_info=top_emotion_info,
        current_date=today,
        today_str=today.strftime("%Y-%m-%d"),
        year=year,
        month=month,
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
        first_weekday=first_weekday,
        last_day=last_day,
        week_dates=week_dates
    )

# 통합 검색 + 감정 필터 + 활동 태그 필터 적용
@app.route("/list", methods=["GET"])
def diary_list():
    if "user_id" not in session:
        return redirect(url_for("login"))

    now = datetime.now()
    year = request.args.get("year", type=int, default=now.year)
    month = request.args.get("month", type=int, default=now.month)

    q = request.args.get("q", "").strip()
    emotion_filter = request.args.get("emotion", "").strip()
    tag_filter = request.args.get("tag", "").strip()
    is_filtering = bool(q or emotion_filter or tag_filter)

    prev_month = month - 1
    prev_year = year
    if prev_month < 1:
        prev_month = 12
        prev_year -= 1

    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    date_prefix = f"{year}-{month:02d}"

    conn = get_db_connection()
    try:
        monthly_diaries = conn.execute("""
            SELECT diary_id, entry_date, emoji, title 
            FROM diaries 
            WHERE user_id = ? AND entry_date LIKE ?
            ORDER BY entry_date ASC, diary_id ASC
        """, (session["user_id"], f"{date_prefix}%")).fetchall()

        query = """
            SELECT diary_id, entry_date, ai_emotion, emoji, title, content, activity_tags
            FROM diaries
            WHERE user_id = ?
        """
        params = [session["user_id"]]

        if not is_filtering:
            query += " AND entry_date LIKE ?"
            params.append(f"{date_prefix}%")

        if q:
            query += " AND (title LIKE ? OR content LIKE ?)"
            params.extend([f"%{q}%", f"%{q}%"])

        if emotion_filter:
            target_emoji = EMOTION_TO_EMOJI.get(emotion_filter)
            if target_emoji:
                query += " AND emoji = ?"
                params.append(target_emoji)
            else:
                query += " AND ai_emotion = ?"
                params.append(emotion_filter)

        if tag_filter:
            query += " AND activity_tags LIKE ?"
            params.append(f"%{tag_filter}%")

        query += " ORDER BY entry_date DESC"
        raw_diaries = conn.execute(query, tuple(params)).fetchall()
    finally:
        conn.close()

    diaries = []
    for row in raw_diaries:
        user_emoji = row["emoji"] or EMOTION_TO_EMOJI.get(row["ai_emotion"] or "", "😊")
        matched_emotion = EMOJI_TO_EMOTION.get(user_emoji, row["ai_emotion"] or "평온")
        diaries.append((
            row["diary_id"],
            row["entry_date"],
            matched_emotion,
            user_emoji,
            row["title"],
            row["content"],
            row["activity_tags"]
        ))

    diary_dict = {row["entry_date"]: row for row in monthly_diaries}

    first_weekday, last_day = calendar.monthrange(year, month)
    today_day = now.day if (year == now.year and month == now.month) else 0

    return render_template(
        "list.html",
        year=year,
        month=month,
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
        first_weekday=first_weekday,
        last_day=last_day,
        today_day=today_day,
        diary_dict=diary_dict,
        diaries=diaries
    )

# --- 데이터 백업 및 계정 관리 (마이페이지) ---
@app.route("/settings")
def settings():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    try:
        user = conn.execute(
            "SELECT user_id, username, nickname FROM users WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
        diary_count = conn.execute(
            "SELECT COUNT(*) FROM diaries WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()[0]
    finally:
        conn.close()

    return render_template("settings.html", user=user, diary_count=diary_count)

@app.route("/export/<fmt>")
def export_data(fmt):
    """대용량 기록에서도 메모리 점유를 최소화하기 위해 스트리밍 응답(stream_with_context)으로 백업 파일 생성"""
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    nickname = session.get("nickname", "사용자")
    today_tag = datetime.now().strftime("%Y%m%d")

    if fmt == "json":
        def generate_json():
            conn = get_db_connection()
            try:
                cursor = conn.execute("""
                    SELECT entry_date, emoji, title, content, ai_emotion, ai_summary,
                           ai_feedback, empathy_message, healing_action, activity_tags, ai_image_tags
                    FROM diaries
                    WHERE user_id = ?
                    ORDER BY entry_date ASC, diary_id ASC
                """, (user_id,))
                exported_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                yield f'{{"exported_at": {json.dumps(exported_at)}, "nickname": {json.dumps(nickname, ensure_ascii=False)}, "diaries": ['
                first = True
                for r in cursor:
                    if not first:
                        yield ","
                    else:
                        first = False
                    yield json.dumps(dict(r), ensure_ascii=False)
                yield "]}"
            finally:
                conn.close()

        return Response(
            stream_with_context(generate_json()),
            mimetype="application/json; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename=mind_diary_backup_{today_tag}.json"}
        )

    elif fmt == "txt":
        def generate_txt():
            conn = get_db_connection()
            try:
                cursor = conn.execute("""
                    SELECT entry_date, emoji, title, content, ai_emotion, ai_summary,
                           ai_feedback, empathy_message, healing_action, activity_tags, ai_image_tags
                    FROM diaries
                    WHERE user_id = ?
                    ORDER BY entry_date ASC, diary_id ASC
                """, (user_id,))
                yield (
                    f"==========================================\n"
                    f"🌿 AI 마인드 로그 - 일기 백업 파일\n"
                    f"작성자: {nickname} | 추출일: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                    f"==========================================\n\n"
                )
                for idx, r in enumerate(cursor, 1):
                    yield f"[{idx}] {r['entry_date']} {r['emoji']} ({r['ai_emotion'] or '-'})\n"
                    yield f"제목: {r['title']}\n"
                    if r["activity_tags"]:
                        yield f"활동 태그: {r['activity_tags']}\n"
                    yield f"내용:\n{r['content']}\n"
                    if r["ai_summary"]:
                        yield f"💡 AI 요약: {r['ai_summary']}\n"
                    if r["empathy_message"]:
                        yield f"💌 AI 공감: {r['empathy_message']}\n"
                    if r["healing_action"]:
                        yield f"🌱 추천 행동: {r['healing_action']}\n"
                    yield "-" * 42 + "\n\n"
            finally:
                conn.close()

        return Response(
            stream_with_context(generate_txt()),
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename=mind_diary_backup_{today_tag}.txt"}
        )

    flash("지원하지 않는 내보내기 형식입니다.")
    return redirect(url_for("settings"))

@app.route("/account/password", methods=["POST"])
def change_password():
    if "user_id" not in session:
        return redirect(url_for("login"))

    current_pw = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")

    if new_pw != confirm_pw:
        flash("새 비밀번호와 비밀번호 확인이 일치하지 않습니다.")
        return redirect(url_for("settings"))

    if len(new_pw) < 8 or not re.search(r"[A-Za-z]", new_pw) or not re.search(r"\d", new_pw):
        flash("새 비밀번호는 영문과 숫자를 포함하여 8자 이상 입력해 주세요.")
        return redirect(url_for("settings"))

    conn = get_db_connection()
    try:
        user = conn.execute("SELECT password FROM users WHERE user_id = ?", (session["user_id"],)).fetchone()
        if not user or not check_password_hash(user["password"], current_pw):
            flash("현재 비밀번호가 올바르지 않습니다.")
            return redirect(url_for("settings"))

        hashed_pw = generate_password_hash(new_pw)
        conn.execute("UPDATE users SET password = ? WHERE user_id = ?", (hashed_pw, session["user_id"]))
        conn.commit()
        flash("비밀번호가 안전하게 변경되었습니다.")
    finally:
        conn.close()

    return redirect(url_for("settings"))

@app.route("/account/delete", methods=["POST"])
def delete_account():
    if "user_id" not in session:
        return redirect(url_for("login"))

    confirm_pw = request.form.get("delete_password", "")
    user_id = session["user_id"]

    conn = get_db_connection()
    try:
        user = conn.execute("SELECT password FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not user or not check_password_hash(user["password"], confirm_pw):
            flash("비밀번호가 일치하지 않아 회원 탈퇴가 취소되었습니다.")
            return redirect(url_for("settings"))

        images = conn.execute(
            "SELECT image_path FROM diaries WHERE user_id = ? AND image_path IS NOT NULL",
            (user_id,)
        ).fetchall()

        conn.execute("DELETE FROM diaries WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM period_reviews WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        conn.commit()

        for img in images:
            try:
                remove_uploaded_file(img["image_path"])
            except OSError as e:
                app.logger.warning(f"계정 탈퇴 후 잔여 이미지 삭제 실패: {e}")

        session.clear()
        flash("회원 탈퇴가 완료되었습니다. 그동안 이용해 주셔서 감사합니다.")
        return redirect(url_for("login"))
    finally:
        conn.close()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "False").lower() == "true"
    app.run(host="0.0.0.0", port=4500, debug=debug_mode)