"""공지 한입 — 긴 학교 공지를 붙여넣으면 Gemini가 3줄 요약과 마감일·대상·준비물을 뽑아주는 서비스."""
import io
import os
import re
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from flask import Flask, Response, abort, redirect, render_template, request, send_file, url_for

load_dotenv()

import ai  # noqa: E402  (.env를 먼저 읽은 뒤 import)
import db  # noqa: E402
import samples  # noqa: E402

KST = timezone(timedelta(hours=9))
MIN_LEN, MAX_LEN = 30, 8000
MAX_FILE_MB = 10

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = (MAX_FILE_MB + 1) * 1024 * 1024  # 파일 + 본문 텍스트 여유분
# 실행 위치와 상관없이 항상 이 파일 옆의 instance 폴더를 쓴다.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "instance", "notices.db"))
db.init(DB_PATH, samples.seed_rows())


def today():
    return datetime.now(KST).date()


def dday(deadline):
    """'2026-12-03' → ('D-4', 'soon') 같은 표시용 값."""
    if not deadline:
        return None, "none"
    left = (datetime.strptime(deadline, "%Y-%m-%d").date() - today()).days
    if left < 0:
        return "마감", "past"
    if left == 0:
        return "D-DAY", "urgent"
    return f"D-{left}", "urgent" if left <= 3 else "soon" if left <= 7 else "later"


@app.context_processor
def helpers():
    return {"dday": dday}


def sorted_for_list(notices):
    """마감 임박 → 마감일 없음 → 이미 지난 공지 순서."""
    t = today().isoformat()
    upcoming = sorted((n for n in notices if n["deadline"] and n["deadline"] >= t), key=lambda n: n["deadline"])
    no_deadline = [n for n in notices if not n["deadline"]]
    past = sorted((n for n in notices if n["deadline"] and n["deadline"] < t), key=lambda n: n["deadline"], reverse=True)
    return upcoming + no_deadline + past


def render_home(text="", error=None, status=200):
    return render_template(
        "index.html",
        notices=sorted_for_list(db.all_notices(DB_PATH)),
        text=text,
        error=error,
        demo_text=samples.demo_text(),
        min_len=MIN_LEN,
        max_len=MAX_LEN,
        max_file_mb=MAX_FILE_MB,
    ), status


@app.get("/")
def index():
    return render_home()


class UploadError(Exception):
    pass


def sniff_mime(data):
    """파일 확장자나 브라우저가 보낸 정보는 속일 수 있으니, 파일 앞부분(시그니처)으로 종류를 확인한다."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def read_upload():
    """첨부파일이 있으면 (이름, mime, bytes)를, 없으면 None을 돌려준다."""
    f = request.files.get("file")
    if not f or not f.filename:
        return None
    name = os.path.basename(f.filename.replace("\\", "/"))[:100]
    ext = os.path.splitext(name)[1].lower()
    if ext in (".hwp", ".hwpx"):
        raise UploadError("HWP 파일은 AI가 읽을 수 없어요. 한글에서 'PDF로 저장'한 뒤 올려 주세요.")
    if ext in (".xlsx", ".xls", ".csv", ".docx", ".pptx"):
        raise UploadError("PDF나 사진(JPG·PNG)만 올릴 수 있어요. 문서는 PDF로 저장해서 올려 주세요.")
    data = f.read()
    mime = sniff_mime(data)
    if not mime:
        raise UploadError("PDF나 사진(JPG·PNG·WEBP)만 올릴 수 있어요.")
    if len(data) > MAX_FILE_MB * 1024 * 1024:
        raise UploadError(f"파일이 너무 커요. {MAX_FILE_MB}MB 이하로 올려 주세요.")
    return name, mime, data


@app.post("/analyze")
def analyze():
    text = request.form.get("text", "").strip()
    try:
        upload = read_upload()
    except UploadError as e:
        return render_home(text, str(e), 400)

    if not upload and len(text) < MIN_LEN:
        return render_home(text, f"공지 본문을 {MIN_LEN}자 이상 붙여넣거나 PDF·사진을 첨부해 주세요.", 400)
    if len(text) > MAX_LEN:
        return render_home(text, f"공지가 너무 길어요. {MAX_LEN}자 이내로 줄여 주세요.", 400)

    try:
        result = ai.analyze_notice(text, (upload[2], upload[1]) if upload else None)
    except ai.AIError as e:
        # AI가 실패해도 화면은 그대로, 입력한 글도 지워지지 않게 다시 보여준다.
        hint = " (첨부파일은 다시 선택해 주세요.)" if upload else ""
        return render_home(text, str(e) + hint, 503)

    record = {**result, "original_text": text}
    if upload:
        record.update(attachment_name=upload[0], attachment_mime=upload[1], attachment_data=upload[2])
    notice_id = db.insert(DB_PATH, record)
    return redirect(url_for("detail", notice_id=notice_id))


@app.get("/notice/<int:notice_id>/attachment")
def attachment(notice_id):
    """AI 결과와 비교할 수 있게 올린 원본 파일을 그대로 보여준다."""
    a = db.get_attachment(DB_PATH, notice_id)
    if not a:
        abort(404)
    return send_file(io.BytesIO(a["attachment_data"]), mimetype=a["attachment_mime"],
                     download_name=a["attachment_name"], as_attachment=False)


@app.errorhandler(413)
def too_large(_):
    return render_home("", f"파일이 너무 커요. {MAX_FILE_MB}MB 이하로 올려 주세요.", 413)


# 주소에 쓰이는 ASCII 문자만 잡는다. 그래야 "https://forms.gle/abc까지"처럼 한글이 바로 붙어도 주소만 떨어진다.
URL_RE = re.compile(r"(?:https?://|www\.)[A-Za-z0-9\-._~:/?#@!$&*+,;=%]+", re.IGNORECASE)
LABEL_STRIP = " \t:：-–—→·•*▶►☞(（[【<"


def extract_links(text, limit=8):
    """원문에 적힌 링크를 그대로 찾아 [{label, url}]로 돌려준다.
    AI가 주소를 옮겨 적다 한 글자라도 틀리면 엉뚱한 페이지로 가므로, 링크는 AI를 거치지 않고 원문에서 뽑는다."""
    links, seen = [], set()
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        for m in URL_RE.finditer(line):
            url = m.group().rstrip(".,;:!?")
            if url.lower().startswith("www."):
                url = "https://" + url
            if url in seen or len(url) < 12:
                continue
            seen.add(url)
            # 이름은 같은 줄의 주소 앞부분("첫번째 설문 : https://…"), 없으면 바로 윗줄("두번째 설문\n: https://…")
            label = line[:m.start()].strip(LABEL_STRIP)
            if not label and i > 0 and not URL_RE.search(lines[i - 1]):
                label = lines[i - 1].strip(LABEL_STRIP)
            if not label or len(label) > 30:
                label = url.split("/")[2]  # 이름을 못 찾으면 도메인(forms.gle 등)
            links.append({"label": label, "url": url})
            if len(links) >= limit:
                return links
    return links


def hide_link_urls(text, links):
    """신청 방법에 AI가 주소를 그대로 적었으면, 링크 줄과 겹치지 않게 '아래 링크'로 바꾼다.
    프롬프트에 규칙을 넣어 봤더니 계절학기 마감일이 가끔 흔들려서(9회 중 2회 12/9), 화면에서만 바꾼다."""
    for link in links:
        url = link["url"]
        for form in (url, url.split("://", 1)[1]):
            text = text.replace(form, "아래 링크")
    return text


@app.get("/notice/<int:notice_id>")
def detail(notice_id):
    notice = db.get(DB_PATH, notice_id)
    if not notice:
        abort(404)
    links = extract_links(notice["original_text"])
    return render_template("detail.html", n=notice, links=links,
                           how_to_apply=hide_link_urls(notice["how_to_apply"] or "", links))


@app.get("/notice/<int:notice_id>/calendar.ics")
def calendar(notice_id):
    """마감일을 휴대폰·구글 캘린더에 넣을 수 있는 .ics 파일 (AI 없이 일반 로직)."""
    n = db.get(DB_PATH, notice_id)
    if not n or not n["deadline"]:
        abort(404)
    day = datetime.strptime(n["deadline"], "%Y-%m-%d").date()

    def esc(s):
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    body = "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//notice-bite//KO", "BEGIN:VEVENT",
        f"UID:notice-{n['id']}@notice-bite",
        f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
        f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
        f"SUMMARY:{esc('[마감] ' + n['title'])}",
        f"DESCRIPTION:{esc(chr(10).join(n['summary']) + chr(10) + n['deadline_note'])}",
        "BEGIN:VALARM", "TRIGGER:-P1D", "ACTION:DISPLAY", "DESCRIPTION:내일 마감", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR", "",
    ])
    return Response(body, mimetype="text/calendar",
                    headers={"Content-Disposition": f"attachment; filename=notice-{n['id']}.ics"})


@app.get("/healthz")
def healthz():
    return "ok"


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", message="찾는 공지가 없어요."), 404


@app.errorhandler(500)
def server_error(_):
    return render_template("error.html", message="일시적인 오류가 생겼어요. 잠시 후 다시 시도해 주세요."), 500


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
