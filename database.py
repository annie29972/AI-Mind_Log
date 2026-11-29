import os
import sqlite3

# 실행 위치(작업 디렉터리)가 바뀌어도 항상 프로젝트 루트의 diary.db를 가리키도록 절대 경로 고정
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_NAME = os.path.join(BASE_DIR, "diary.db")

def get_db_connection():
    """SQLite DB 연결 객체를 생성하고, 컬럼명으로 접근 가능하도록 Row 팩토리를 설정합니다."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """기본 테이블(users, diaries) 생성 및 PRAGMA 기반 안전 스키마 마이그레이션을 수행합니다."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()

        # 1. 사용자 계정(users) 테이블 생성
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                nickname TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # 2. 일기 및 AI 분석 데이터(diaries) 테이블 생성 (하루 다중 일기 허용)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS diaries (
                diary_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                entry_date DATE NOT NULL,
                emoji TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                image_path TEXT,
                ai_emotion TEXT,
                ai_summary TEXT,
                ai_feedback TEXT,
                ai_image_tags TEXT,
                empathy_message TEXT,
                healing_action TEXT,
                activity_tags TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (user_id)
            );
        """)

        # 3. PRAGMA table_info로 기존 컬럼 목록을 먼저 조회한 뒤 누락된 컬럼만 안전하게 추가
        existing_cols = {
            col[1] for col in cursor.execute("PRAGMA table_info(diaries)").fetchall()
        }
        for col_name in ("empathy_message", "healing_action", "activity_tags", "created_at"):
            if col_name not in existing_cols:
                cursor.execute(f"ALTER TABLE diaries ADD COLUMN {col_name} TEXT;")

        # 4. 과거 버전의 '하루 1개 일기(UNIQUE)' 제약 조건이 남아있는 경우 무중단 마이그레이션
        table_sql_row = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='diaries'"
        ).fetchone()
        index_list = cursor.execute("PRAGMA index_list('diaries')").fetchall()
        has_unique_index = any(idx["unique"] == 1 for idx in index_list)

        if (table_sql_row and "UNIQUE" in (table_sql_row["sql"] or "").upper()) or has_unique_index:
            cursor.execute("ALTER TABLE diaries RENAME TO diaries_old;")
            cursor.execute("""
                CREATE TABLE diaries (
                    diary_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    entry_date DATE NOT NULL,
                    emoji TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    image_path TEXT,
                    ai_emotion TEXT,
                    ai_summary TEXT,
                    ai_feedback TEXT,
                    ai_image_tags TEXT,
                    empathy_message TEXT,
                    healing_action TEXT,
                    activity_tags TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (user_id)
                );
            """)
            cursor.execute("""
                INSERT INTO diaries (
                    diary_id, user_id, entry_date, emoji, title, content, image_path,
                    ai_emotion, ai_summary, ai_feedback, ai_image_tags,
                    empathy_message, healing_action, activity_tags, created_at
                )
                SELECT
                    diary_id, user_id, entry_date, emoji, title, content, image_path,
                    ai_emotion, ai_summary, ai_feedback, ai_image_tags,
                    empathy_message, healing_action, activity_tags, created_at
                FROM diaries_old;
            """)
            cursor.execute("DROP TABLE diaries_old;")

        conn.commit()
    finally:
        conn.close()

if __name__ == "__main__":
    init_db()
    print("데이터베이스 및 테이블이 성공적으로 초기화되었습니다.")