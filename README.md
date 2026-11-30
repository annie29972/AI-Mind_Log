AI 마인드 로그 (AI Mind Log)
: 일상과 감정을 기록하면 AI가 일기 내용을 분석해 따뜻한 위로와 회고 메시지를 생성해 주고, 주간·월간·연간 감정 흐름과 리포트를 한눈에 보여주는 스마트 멘탈 케어 웹 서비스입니다.

주요 기능
1. 회원 인증 및 개인화 설정: 회원가입(signup), 로그인(login), 비밀번호 변경 및 계정 관리(settings)를 통한 개인 일기 공간 관리
2. 감정 이모지 및 사진 일기 작성: 직관적인 감정 이모지 선택, 클라우드 스토리지(Supabase Storage) 기반 사진 업로드 및 AI 이미지 태그 분석, 일기 작성(write), 상세 조회(detail), 통합 검색·필터(list) 및 수정(edit)
3. AI 감정 분석 및 맞춤 회고 (ai_helper.py): Google Gemini API를 활용해 작성된 일기의 맥락과 감정을 분석하고 맞춤형 공감 메시지, 힐링 행동 추천 및 주간·월간 회고 편지 제공
4. 감정 통계 및 리포트 (statistics, report): 주간·월간·연간 감정 변화 추이 차트와 활동 태그별 감정 상관관계 리포트 시각화
5. 데이터 백업: 작성한 일기 및 감정 기록을 JSON 및 TXT 형태로 스트리밍 내보내기(백업) 지원

기술 스택 (Tech Stack)
- Backend: Python, Flask (Main_App.py), psycopg2-binary, supabase-py
- Database & Storage: PostgreSQL (Supabase), Supabase Storage (database.py)
- Frontend: HTML5, CSS3 (static/css/style.css), JavaScript, Jinja2 (page/), Chart.js
- AI: Google Gemini API (ai_helper.py)
- Deployment: Render (Web Service)

프로젝트 구조

├── page/                  # Jinja2 HTML 템플릿 디렉토리
│   ├── base.html          # 공통 레이아웃 템플릿
│   ├── index.html         # 메인 대시보드 및 홈 화면
│   ├── login.html         # 로그인 페이지
│   ├── signup.html        # 회원가입 페이지
│   ├── write.html         # 일기 작성 페이지
│   ├── list.html          # 일기 목록 조회 및 검색 페이지
│   ├── detail.html        # 일기 상세 및 AI 피드백 확인 페이지
│   ├── edit.html          # 일기 수정 페이지
│   ├── statistics.html    # 감정 통계 시각화 페이지
│   ├── report.html        # 감정 분석 리포트 및 AI 회고 편지 페이지
│   └── settings.html      # 사용자 설정 및 데이터 백업 페이지
├── static/                # 정적 리소스 디렉토리
│   ├── css/
│   │   └── style.css      # 통합 스타일시트
│   └── uploads/           # 이미지 바이너리 검증용 임시 버퍼 경로
├── Main_App.py            # Flask 메인 서버 및 라우팅 로직
├── ai_helper.py           # Gemini API 연동 및 프롬프트 처리 모듈
├── database.py            # Supabase PostgreSQL 연결 및 테이블 초기화 모듈
├── .env                   # API 키 및 DB 연결 환경 변수 (Git 제외)
├── .env.example           # 환경 변수 설정 구조 예시 파일
├── .gitignore             # Git 추적 제외 설정
├── README.md              # 프로젝트 소개 문서
└── requirements.txt       # 프로젝트 의존성 패키지 목록

환경 변수 설정 (.env)

로컬 실행 및 배포 환경에서는 프로젝트 루트에 .env 파일을 생성하거나 호스팅 환경 변수에 아래 항목을 등록해야 합니다.
FLASK_SECRET_KEY=
GEMINI_API_KEY=
DATABASE_URL=
SUPABASE_URL=
SUPABASE_KEY=
