# 🍙 공지 한입

> 긴 학교 공지를 붙여넣으면 Gemini AI가 **3줄 요약**과 **마감일 · 대상 · 준비물 · 신청 방법**을 정리해 주는 웹서비스

- 배포 URL: https://notice-bite.onrender.com
- GitHub: https://github.com/sjh224422442244-prog/notice-bite
- 기술 스택: Python 3.12, Flask, SQLite, Jinja2, Google Gemini API (`google-genai`), Gunicorn, Render

## 해결하려는 문제

학교 공지는 길고 형식이 제각각이라 학생들이 끝까지 읽지 않습니다. 그래서 **마감일이나 제출 서류를 놓치는 일**이 자주 생깁니다.
공지 한입은 공지를 "한입 크기"로 줄여서 *언제까지, 누가, 무엇을 준비해 어떻게 신청하는지*만 바로 보여줍니다.

## 주요 기능

1. **AI 공지 정리**: 공지 본문 또는 **첨부 안내문(PDF)·포스터 사진** → 3줄 요약, 마감일, 대상, 준비물, 신청 방법, "놓치면 손해" 주의사항
2. **마감 임박 순 목록**: D-day 배지(3일 이내 빨강, 7일 이내 주황), 지난 공지는 흐리게 표시
3. **캘린더 추가**: 마감일을 `.ics` 파일로 내려받아 휴대폰·구글 캘린더에 등록 (하루 전 알림 포함)

## AI 기능 설명

→ [docs/AI기능설명.md](docs/AI기능설명.md)

## 로컬 실행

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # .env 파일을 열어 GEMINI_API_KEY 입력
python app.py               # http://localhost:5000
```

## AI 정확도 평가

```powershell
python tests/run_eval.py 3    # 테스트 공지 12개 × 3회를 실제 Gemini로 돌려 정답률 출력
```

현재 결과: **36/36 (100%)** (기준일 2026-11-30). 자세한 내용은 [docs/검증기록.md](docs/검증기록.md)를 보세요.

## Render 배포

1. GitHub에 저장소를 올립니다. (`.env`는 `.gitignore`에 있어서 올라가지 않습니다.)
2. Render → **New → Web Service** → GitHub 저장소를 연결합니다.
3. 설정 값
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app --timeout 120`
   - Instance Type: Free
4. **Environment**에 `GEMINI_API_KEY`를 추가합니다.
5. 배포가 끝나면 `https://<이름>.onrender.com`으로 접속합니다.

> 무료 플랜은 15분 동안 접속이 없으면 잠듭니다. 발표 5~10분 전에 한 번 접속해 깨워 두세요.
> 무료 플랜은 재배포할 때 SQLite 데이터가 초기화됩니다. 그래도 빈 화면이 되지 않도록 시작할 때 예시 공지 2개가 자동으로 들어갑니다.

## 폴더 구조

```
app.py        Flask 라우트 (입력, 분석, 상세, 캘린더)
ai.py         Gemini 호출, 프롬프트, 응답 검증, 모델 자동 대체
db.py         SQLite 저장소
samples.py    시연용 예시 공지
templates/    화면 (Jinja2)
static/       스타일
docs/         제출 문서 (AI 기능 설명, 검증 기록, 발표 대본, 포트폴리오)
```
