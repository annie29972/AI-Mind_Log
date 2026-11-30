import os
import psycopg2
from psycopg2.extras import DictCursor
from dotenv import load_dotenv

load_dotenv()

class PostgresCursorWrapper:
    """SQLite 커서와 동일하게 '?' 플레이스홀더 및 lastrowid를 지원하는 래퍼"""
    def __init__(self, cursor):
        self.cursor = cursor
        self.lastrowid = None

    def execute(self, query, params=()):
        # SQLite의 '?' 플레이스홀더를 PostgreSQL의 '%s'로 변환
        pg_query = query.replace("?", "%s")

        # INSERT 문인 경우 lastrowid 지원을 위해 RETURNING 절 자동 추가
        stripped = pg_query.strip().rstrip(";")
        upper_q = stripped.upper()
        is_insert = upper_q.startswith("INSERT INTO") and "RETURNING" not in upper_q

        if is_insert:
            if "INTO USERS" in upper_q:
                pg_query = stripped + " RETURNING user_id;"
            elif "INTO DIARIES" in upper_q:
                pg_query = stripped + " RETURNING diary_id;"
            elif "INTO PERIOD_REVIEWS" in upper_q:
                pg_query = stripped + " RETURNING review_id;"

        self.cursor.execute(pg_query, params)

        if is_insert:
            row = self.cursor.fetchone()
            if row:
                self.lastrowid = row[0]

        return self

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()

    def __iter__(self):
        return iter(self.cursor)


class PostgresConnectionWrapper:
    """sqlite3.Connection과 동일한 인터페이스(conn.execute, conn.cursor) 제공"""
    def __init__(self, conn):
        self.conn = conn

    def cursor(self):
        # DictCursor는 row['컬럼명']과 row[0] 인덱스 접근을 모두 지원함
        return PostgresCursorWrapper(self.conn.cursor(cursor_factory=DictCursor))

    def execute(self, query, params=()):
        cur = self.cursor()
        return cur.execute(query, params)

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()


def get_db_connection():
    """Supabase PostgreSQL 연결 객체를 반환합니다."""
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL 환경 변수가 설정되지 않았습니다.")
    conn = psycopg2.connect(db_url)
    return PostgresConnectionWrapper(conn)


def init_db():
    """Supabase PostgreSQL 기본 테이블(users, diaries) 생성"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()

        # 1. 사용자 계정(users) 테이블 생성
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                nickname TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # 2. 일기 및 AI 분석 데이터(diaries) 테이블 생성
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS diaries (
                diary_id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                entry_date TEXT NOT NULL,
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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print("Supabase PostgreSQL 테이블이 성공적으로 초기화되었습니다.")