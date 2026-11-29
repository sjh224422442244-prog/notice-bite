"""실제 Gemini로 테스트 공지들을 여러 번 돌려 정확도를 잰다.

사용법 (notice-bite 폴더에서):  python tests/run_eval.py [반복 횟수, 기본 3]
무료 한도를 아끼려고 호출 사이에 잠깐 쉰다.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
import ai  # noqa: E402
from eval_cases import CASES, TODAY  # noqa: E402


def judge(result, expect):
    """틀린 점 목록을 돌려준다. 빈 목록이면 정답."""
    if expect.get("not_notice"):
        return ["공지가 아닌데 정리함"] if result is not None else []
    if result is None:
        return ["공지인데 거절함"]
    problems = []
    got = result["deadline"] or ""
    if got != expect["deadline"]:
        problems.append(f"마감일 {got or '없음'} (정답 {expect['deadline'] or '없음'})")
    blob = json.dumps(result, ensure_ascii=False)
    problems += [f"'{w}' 빠짐" for w in expect.get("must", []) if w not in blob]
    problems += [f"'{w}' 들어감" for w in expect.get("must_not", []) if w in blob]
    return problems


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    total = passed = 0
    for case in CASES:
        marks, notes = [], []
        for _ in range(runs):
            try:
                result = ai.analyze_notice(case["text"], today=TODAY)
            except ai.AIError as e:
                result = None if "공지사항으로 보이지" in str(e) else e
            if isinstance(result, ai.AIError):
                problems = [f"AI 오류: {result}"]
            else:
                problems = judge(result, case["expect"])
            total += 1
            passed += not problems
            marks.append("O" if not problems else "X")
            notes += problems
            time.sleep(1.5)
        line = f"{''.join(marks):<5} {case['name']}"
        if notes:
            line += "  ← " + " / ".join(sorted(set(notes)))
        print(line, flush=True)
    print(f"\n정답률: {passed}/{total} ({passed / total:.0%})  · 기준일 {TODAY} · 케이스 {len(CASES)}개 × {runs}회")


if __name__ == "__main__":
    main()
