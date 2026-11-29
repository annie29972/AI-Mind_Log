# AI 마인드 로그 (AI Mind Log)

일상과 감정을 기록하면 AI가 일기 내용을 분석해 따뜻한 위로와 회고 메시지를 생성해 주고, 주간·월간·연간 감정 흐름과 리포트를 한눈에 보여주는 스마트 멘탈 케어 웹 서비스입니다.

---

## 주요 기능

- **회원 인증 및 개인화 설정:** 회원가입(`signup`), 로그인(`login`), 사용자 맞춤 환경 설정(`settings`)을 통한 개인 일기 공간 관리
- **감정 이모지 및 사진 일기 작성:** 직관적인 감정 이모지 선택, 사진 업로드(`static/uploads`), 일기 작성(`write`), 상세 조회(`detail`), 목록 검색(`list`) 및 수정(`edit`)
- **AI 감정 분석 및 맞춤 회고 (`ai_helper.py`):** Google Gemini API를 활용해 작성된 일기의 맥락과 감정을 분석하고 맞춤형 위로 편지 및 피드백 제공
- **감정 통계 및 리포트 (`statistics`, `report`):** 주간·월간 감정 변화 추이 차트와 종합 감정 리포트, 연간 감정 흐름 시각화
- **데이터 백업:** 작성한 일기 및 감정 기록을 JSON 형태로 내보내기(백업) 지원

---

## 기술 스택 (Tech Stack)

- **Backend:** Python, Flask (`Main_App.py`)
- **Database:** SQLite3 (`database.py`)
- **Frontend:** HTML5, CSS3 (`static/css/style.css`), JavaScript, Jinja2 (`page/`), Chart.js
- **AI:** Google Gemini API (`ai_helper.py`)

---

## 프로젝트 구조

```text
├── docs/                  # 프로젝트 분석 및 기획 문서
│   └── project-analysis.md
├── page/                  # Jinja2 HTML 템플릿 디렉토리
│   ├── base.html          # 공통 레이아웃 템플릿
│   ├── index.html         # 메인 대시보드 및 홈 화면
│   ├── login.html         # 로그인 페이지
│   ├── signup.html        # 회원가입 페이지
│   ├── write.html         # 일기 작성 페이지
│   ├── list.html          # 일기 목록 조회 페이지
│   ├── detail.html        # 일기 상세 및 AI 피드백 확인 페이지
│   ├── edit.html          # 일기 수정 페이지
│   ├── statistics.html    # 감정 통계 시각화 페이지
│   ├── report.html        # 감정 분석 리포트 페이지
│   └── settings.html      # 사용자 설정 페이지
├── static/                # 정적 리소스 디렉토리
│   ├── css/
│   │   └── style.css      # 통합 스타일시트
│   └── uploads/           # 일기 첨부 이미지 저장 경로 (.gitkeep 유지)
├── Main_App.py            # Flask 메인 서버 및 라우팅 로직
├── ai_helper.py           # Gemini API 연동 및 프롬프트 처리 모듈
├── database.py            # SQLite DB 연결 및 테이블 초기화 모듈
├── diary.db               # SQLite 데이터베이스 파일 (Git 제외, 실행 시 생성)
├── .env                   # API 키 및 환경 변수 (Git 제외)
├── .env.example           # API 키 설정 구조 예시 파일
├── .gitignore             # Git 추적 제외 설정
├── README.md              # 프로젝트 소개 문서
└── requirements.txt       # 프로젝트 의존성 패키지 목록