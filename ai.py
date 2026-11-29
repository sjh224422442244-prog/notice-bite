"""Gemini로 공지 원문을 읽고 학생에게 필요한 정보만 구조화해서 돌려준다.

흐름: 공지 원문 → 프롬프트(역할 + 규칙 + 출력 형식) → Gemini 호출 → JSON 파싱 → 값 검증
"""
import json
import os
from datetime import datetime, timedelta, timezone

from google import genai
from google.genai import errors, types

KST = timezone(timedelta(hours=9))
CATEGORIES = ["장학", "학사", "행사", "취업", "기타"]

# 앞에서부터 시도한다. 모델이 없어졌거나(404), 무료 한도를 다 썼거나(429), 과부하(503/504)면 다음 모델로 넘어간다.
# 2026-11-29 실측: flash-lite는 1~2초, 일반 flash는 무료 등급에서 28~40초(시간 초과)라 lite를 앞에 둔다.
# gemini-2.5-flash 계열은 신규 사용자에게 막혀 있어서(404) 뺐다.
DEFAULT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash"]

SYSTEM_PROMPT = """너는 대학 공지사항을 학생 입장에서 빠르게 정리해 주는 도우미다.
규칙:
1. 원문에 적힌 정보만 사용한다. 원문에 없는 내용은 절대 지어내지 않는다.
2. 원문에 없는 항목은 빈 문자열("") 또는 빈 배열([])로 둔다.
3. summary는 정확히 3개의 문장이다. 각 문장은 50자 이내, "~함/~임" 같은 간결체로 쓴다.
   1번째: 무엇에 관한 공지인지, 2번째: 누가 무엇을 해야 하는지, 3번째: 놓치면 안 되는 주의사항.
4. deadline은 학생이 행동을 끝내야 하는 '마감일'을 YYYY-MM-DD로 쓴다. 연도가 없으면 오늘 날짜를 기준으로 추론한다.
   - "11.30 ~ 12.03"처럼 기간이 있으면 시작일이 아니라 끝나는 날(12.03)이 마감일이다. 시작일을 deadline에 쓰지 않는다.
   - 신청 → 등록처럼 단계가 여러 개면, 오늘 기준으로 아직 끝나지 않은 첫 번째 단계의 끝나는 날을 쓴다.
   - 운영 기간, 근로 기간, 발표일, 행사일처럼 학생이 신청·제출하는 일이 아닌 날짜는 deadline이 아니다.
   - deadline_note에는 마감 시각과 함께, 공지에 나온 다른 단계(면접, 발표, 등록, 납부 등)의 날짜를 하나도 빼지 않고
     "서류 ~12/3 18:00, 면접 12/8, 발표 12/15"처럼 짧게 이어 쓴다.
5. documents는 제출 서류·준비물만 짧은 명사로 나열한다.
   how_to_apply에는 '신청' 단계의 방법·경로만 원문 표기 그대로 쓴다. 신청, 등록(납부), 서류 제출처럼 단계마다
   사이트나 메뉴가 다르면 서로 섞지 않는다. (예: 신청은 홈페이지, 납부는 포털이면 how_to_apply에는 홈페이지 경로만)
6. 입력이 공지사항이 아니면(잡담, 의미 없는 글 등) is_notice를 false로 한다.
7. cautions에는 학생이 놓치면 손해를 보는 조건·기한을 최대 4개, 각 40자 이내로 쓴다.
   (예: 환불·취소 마감일, 폐강 조건, 성적 인정 한도, 수강 불가 대상). summary와 같은 내용은 반복하지 않는다.
   "마감 시각 엄수"처럼 원문에 구체적 근거가 없는 당연한 말은 쓰지 않는다. 해당하는 내용이 없으면 빈 배열로 둔다.
8. 첨부 파일(PDF·사진)이 있으면 본문 텍스트와 함께 모두 읽고 정리한다. 표, 굵은 글씨, 색 강조도 꼼꼼히 본다.
   본문과 첨부의 내용이 다르면 첨부(공식 안내문)를 따른다.
9. 사진이 흐리거나 기울어져 글자를 확실히 읽을 수 없으면, 그 내용은 추측하지 말고 넣지 않는다.
   특히 '가능/불가', '이상/이하', 날짜 숫자처럼 뜻을 바꾸는 글자를 확신할 수 없으면 해당 문장을 빼는 편이 낫다."""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_notice": {"type": "boolean"},
        "title": {"type": "string", "description": "공지 제목, 25자 이내"},
        "category": {"type": "string", "enum": CATEGORIES},
        "summary": {"type": "array", "items": {"type": "string"}},
        "deadline": {"type": "string", "description": "YYYY-MM-DD 또는 빈 문자열"},
        "deadline_note": {"type": "string"},
        "target": {"type": "string", "description": "신청·참여 대상과 자격 조건(학년, 성적 기준 등)"},
        "documents": {"type": "array", "items": {"type": "string"}},
        "how_to_apply": {"type": "string"},
        "contact": {"type": "string"},
        "cautions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["is_notice", "title", "category", "summary", "deadline", "deadline_note",
                 "target", "documents", "how_to_apply", "contact", "cautions"],
}


class AIError(Exception):
    """화면에 그대로 보여줄 수 있는 안내 문구를 담는 예외."""


def _models():
    env = os.environ.get("GEMINI_MODEL", "").strip()
    return [env] + [m for m in DEFAULT_MODELS if m != env] if env else DEFAULT_MODELS


def fix_year(deadline, source_text, today):
    """원문에 연도가 안 적혀 있는데 AI가 엉뚱한 연도를 붙인 경우를 바로잡는다.

    실측: "12월 5일(토)"를 4번 중 1번은 2025-12-05로 답함 (오늘은 2026-11-30).
    공지 마감일은 보통 '조금 지났거나 앞으로 다가올' 날짜이므로, 같은 월·일 중
    오늘로부터 60일 전 이후의 가장 이른 날짜를 고른다. (12/5 → 올해, 1/15 → 내년)
    """
    if str(deadline.year) in source_text:  # 원문에 연도가 직접 적혀 있으면 AI 답을 믿는다
        return deadline
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = deadline.replace(year=year)
        except ValueError:  # 2월 29일 같은 날짜
            continue
        if candidate >= today - timedelta(days=60):
            return candidate
    return deadline


def _clean(raw, source_text="", today=None):
    """Gemini 응답을 그대로 믿지 않고, 형식이 맞는 값만 남긴다."""
    if not raw.get("is_notice", True):
        raise AIError("공지사항으로 보이지 않아요. 학교 공지 본문을 붙여넣어 주세요.")

    summary = [s.strip() for s in raw.get("summary", []) if isinstance(s, str) and s.strip()][:3]
    if not summary:
        raise AIError("요약을 만들지 못했어요. 공지 본문을 조금 더 길게 붙여넣어 주세요.")

    deadline = (raw.get("deadline") or "").strip()
    try:
        parsed = datetime.strptime(deadline, "%Y-%m-%d").date()
        deadline = fix_year(parsed, source_text, today or datetime.now(KST).date()).isoformat()
    except ValueError:
        deadline = None  # 날짜 형식이 아니면 버린다 (잘못된 D-day 표시 방지)

    category = raw.get("category") if raw.get("category") in CATEGORIES else "기타"

    def text(key, limit=300):
        value = raw.get(key)
        return value.strip()[:limit] if isinstance(value, str) else ""

    def str_list(key, limit, count):
        items = raw.get(key) or []
        return [s.strip()[:limit] for s in items if isinstance(s, str) and s.strip()][:count]

    documents = str_list("documents", 40, 10)
    cautions = str_list("cautions", 80, 4)

    return {
        "title": text("title", 60) or "제목 없는 공지",
        "category": category,
        "summary": summary,
        "deadline": deadline,
        "deadline_note": text("deadline_note", 120),
        "target": text("target"),
        "documents": documents,
        "how_to_apply": text("how_to_apply"),
        "contact": text("contact", 120),
        "cautions": cautions,
    }


def analyze_notice(notice_text, attachment=None, today=None):
    """notice_text: 붙여넣은 본문(없으면 ""), attachment: (파일 bytes, mime 타입) 또는 None
    today: 테스트할 때 기준 날짜(date)를 고정하려고 둔 값. 평소에는 한국 시간 오늘."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise AIError("서버에 Gemini API 키가 설정되지 않았어요. (GEMINI_API_KEY)")

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000))
    day = today or datetime.now(KST).date()
    today = f"{day.isoformat()} ({'월화수목금토일'[day.weekday()]}요일)"
    body = notice_text.strip() or "(본문 없음: 첨부 파일만 있음)"
    prompt = f"오늘 날짜: {today}\n\n아래 공지를 규칙에 맞게 정리해 줘.\n\n[공지 원문]\n{body}"
    if attachment:
        data, mime = attachment
        prompt += "\n\n[첨부 파일]\n함께 보낸 파일이 공지의 첨부 안내문이다."
        contents = [types.Part.from_bytes(data=data, mime_type=mime), prompt]
    else:
        contents = prompt
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_json_schema=RESPONSE_SCHEMA,
        temperature=0.2,  # 정보 추출이라 창의성보다 일관성이 중요
    )

    last_error = None
    for model in _models():
        try:
            response = client.models.generate_content(model=model, contents=contents, config=config)
            raw = json.loads(response.text)
            result = _clean(raw, notice_text, day)
            result["model"] = model
            return result
        except AIError:
            raise
        except Exception as e:
            print(f"[ai] {model} 실패: {type(e).__name__} {str(e)[:150]}", flush=True)
            last_error = e
            if not _should_try_next(e):
                raise AIError(_user_message(e)) from e

    print(f"[ai] 모든 모델 실패: {last_error!r}", flush=True)
    raise AIError("AI가 지금 응답하지 않아요. 잠시 후 다시 시도해 주세요.")


def _should_try_next(e):
    """다른 모델로 바꾸면 해결될 수 있는 오류인가?"""
    if isinstance(e, errors.ClientError):
        return e.code in (404, 429)  # 모델 없음 / 무료 한도 초과
    return True  # 서버 오류(503/504), JSON 파싱 실패, 네트워크·타임아웃


def _user_message(e):
    if isinstance(e, errors.ClientError) and e.code in (400, 401, 403) and "API key" in str(e):
        return "Gemini API 키가 올바르지 않아요. 관리자에게 알려주세요."
    return "AI가 요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요."

