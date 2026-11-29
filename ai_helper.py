import os
import json
import time
import random
import mimetypes
from google import genai
from google.genai import types
from google.genai.errors import APIError
from dotenv import load_dotenv

# 프로덕션 환경이 아닐 때만 .env 파일을 로드해 운영 환경 변수와 명확히 분리
if os.getenv("FLASK_ENV", "development").lower() != "production":
    load_dotenv()

# API 키 존재 여부를 초기화 시점에 명시적으로 검증하여 런타임 중 None 참조 오류 예방
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise RuntimeError("GEMINI_API_KEY 환경 변수가 설정되지 않았습니다. (.env 또는 시스템 환경 변수를 확인하세요.)")

client = genai.Client(api_key=api_key)
PRIMARY_MODEL_ID = "gemini-3.5-flash-lite"      # 기본 고성능 AI 분석 모델
FALLBACK_MODEL_ID = "gemini-3.8-flash"    # 주 모델 과부하 시 대체할 경량 안정화 모델

def _generate_with_retry(contents, config=None, max_retries=3):
    """503/429 일시적 과부하 시 지수 백오프 재시도 및 보조 모델로 전환하는 공통 호출 함수"""
    base_delay = 1.0

    for attempt in range(max_retries):
        current_model = PRIMARY_MODEL_ID if attempt < max_retries - 1 else FALLBACK_MODEL_ID

        try:
            return client.models.generate_content(
                model=current_model,
                contents=contents,
                config=config
            )
        except APIError as e:
            if e.code in (503, 429) and attempt < max_retries - 1:
                sleep_time = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
                print(f"⚠️ [{current_model}] 과부하({e.code}). {sleep_time:.1f}초 후 재시도... ({attempt + 1}/{max_retries})")
                time.sleep(sleep_time)
            else:
                raise e

def analyze_text(content, selected_emotion="평온"):
    """일기 내용을 바탕으로 감정, 요약, 피드백, 힐링 추천을 JSON으로 반환"""
    try:
        prompt = f"""
        사용자가 오늘의 감정을 '{selected_emotion}'(으)로 선택하고 아래 일기를 작성했습니다.
        반드시 주어진 JSON 키값에 맞춰 작성하세요.
        
        1. emotion: 반드시 "{selected_emotion}" 값을 그대로 출력할 것
        2. summary: 원본 내용을 그대로 복사하지 말고, 제3자의 관점에서 30자 이내로 핵심 사건만 '새로운 문장'으로 요약
        3. feedback: '{selected_emotion}' 감정을 느낀 친구를 위로하고 공감해주듯 따뜻하고 다정한 조언 1문장
        4. empathy_message: 일기 내용과 '{selected_emotion}' 감정에 깊이 공감하는 따뜻한 1~2문장의 위로 메시지
        5. healing_action: 오늘의 '{selected_emotion}' 감정과 상황에 맞는 가벼운 행동 추천 1가지 (예: 따뜻한 차 마시기, 5분 스트레칭 등)
        
        일기 내용: {content}
        """

        response = _generate_with_retry(
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        result = json.loads(response.text)

        return {
            "emotion": selected_emotion,
            "summary": result.get("summary", "요약 내용을 생성하지 못했습니다."),
            "feedback": result.get("feedback", "오늘 하루도 수고 많으셨습니다."),
            "empathy_message": result.get("empathy_message", "따뜻한 하루 보내세요."),
            "healing_action": result.get("healing_action", "가볍게 심호흡을 해보세요.")
        }

    except Exception as e:
        print(f"❌ Gemini 분석 API 오류 발생: {e}")
        return {
            "emotion": selected_emotion,
            "summary": "서버 통신 문제로 AI 요약을 생성하지 못했습니다.",
            "feedback": "오늘 하루도 정말 고생 많으셨습니다.",
            "empathy_message": "당신의 하루를 응원합니다.",
            "healing_action": "편안하게 휴식을 취해보세요."
        }

def analyze_image(image_path):
    """Gemini Vision API를 활용해 실제 이미지 내용을 분석하고 핵심 태그 반환"""
    if not image_path or not os.path.exists(image_path):
        return "일상 사진"

    try:
        mime_type, _ = mimetypes.guess_type(image_path)
        if not mime_type or not mime_type.startswith("image/"):
            mime_type = "image/jpeg"

        with open(image_path, "rb") as img_file:
            image_bytes = img_file.read()

        prompt = (
            "이 사진에 담긴 주요 사물, 장소, 분위기를 파악해서 "
            "일기 사진 태그로 쓰기 좋은 핵심 키워드 2~4개를 쉼표(,)로 구분해 한 줄로만 출력해줘. "
            "(예: 따뜻한 카페, 아메리카노, 오후 햇살) "
            "부연 설명이나 특수문자, 마침표 없이 키워드만 출력해."
        )

        response = _generate_with_retry(
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt
            ]
        )
        if response and response.text:
            cleaned_tags = response.text.strip().replace('"', "").replace("\n", " ")
            return cleaned_tags if cleaned_tags else "일상 사진"
    except Exception as e:
        print(f"❌ Gemini 이미지 분석 오류 발생: {e}")

    return "일상 사진"

def generate_daily_prompt(last_diary_content):
    """과거 일기 내용을 바탕으로 오늘의 질문 텍스트 생성"""
    if not last_diary_content:
        return "오늘 하루는 어떤 일들이 있었나요?"

    prompt = f"""
    사용자의 가장 최근 일기 내용이야: "{last_diary_content}"
    이 내용을 바탕으로, 오늘 일기 작성을 유도할 수 있는 다정하고 자연스러운 질문 딱 1개만 생성해줘.
    
    [중요 규칙]
    1. 사용자의 이전 일기 내용을 바탕으로 하되, "어제"라는 직접적인 단어 대신 "이전 일기"나 "지난번에" 같은 표현을 사용하거나, 오늘 날짜 기준으로 자연스럽게 연결해줘. (예: "지난번 일기에서 하루가 길었다고 하셨는데, 오늘은 좀 편안한 하루를 보내셨나요?")
    2. 인사말, 특수문자, 따옴표, 부연 설명 없이 딱 질문 1문장만 평문으로 출력해.
    """

    try:
        response = _generate_with_retry(contents=prompt)
        if response and response.text:
            return response.text.strip().replace('"', "")
    except Exception as e:
        print(f"❌ 질문 생성 실패: {e}")

    return "오늘 하루는 어떤 일들이 있었나요?"

def generate_period_review(diaries_summary_list, period_label="이번 주", nickname="사용자"):
    """최근 일기 기록들을 모아 다정한 AI 주간/월간 마음 회고 편지 생성"""
    if not diaries_summary_list:
        return f"{period_label}에는 아직 작성된 일기가 충분하지 않아요. 오늘의 작은 순간부터 기록해 볼까요?"

    records_text = "\n".join(diaries_summary_list)
    prompt = f"""
    당신은 {nickname}님의 마음을 세심하게 살피는 다정한 심리 카운슬러이자 오랜 친구입니다.
    아래는 {nickname}님의 {period_label} 일기 기록 요약입니다.

    [일기 기록]
    {records_text}

    이 기록들을 바탕으로 {nickname}님에게 보내는 따뜻한 '{period_label} 마음 결산 편지'를 작성해 주세요.

    [작성 규칙]
    1. "{nickname}님에게,"로 시작해서 따뜻한 맺음말로 마무리하는 3~4문단(총 250~400자 내외) 분량의 편지 형식으로 작성하세요.
    2. {period_label} 동안 두드러졌던 감정 흐름과 주요 활동(태그나 사건)을 자연스럽게 언급하며 구체적으로 공감해 주세요.
    3. 고생한 부분을 진심으로 격려하고, 다가오는 날들을 위한 부드러운 응원 한마디를 담아주세요.
    4. 마크다운 기호(*, # 등) 없이 읽기 편한 순수 텍스트와 줄바꿈으로만 출력하세요.
    """

    try:
        response = _generate_with_retry(contents=prompt)
        if response and response.text:
            return response.text.strip()
    except Exception as e:
        print(f"❌ 회고 편지 생성 오류: {e}")

    return f"{period_label} 동안 기록해 주신 소중한 마음들을 잘 살펴보았어요. 크고 작은 감정들을 마주하며 하루하루를 채워온 {nickname}님, 정말 수고 많으셨습니다. 다가오는 시간도 {nickname}님만의 속도로 편안하게 걸어가시길 진심으로 응원합니다."