#!/usr/bin/env python3
"""
find_untranslated_long.py

두 bak JAR에서 미번역 영어 장문 UI 후보 문자열을 발굴한다.
- CONSTANT_String literal만 추출 (name/descriptor 제외)
- 기존 번역 사전 및 제외 목록 적용
- 안전성 필터 적용 (런타임 ID 위험 제거)
- len >= 20인 것만 추출
- 출처 클래스 정보 보존
"""

import json
import re
import struct
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from patch_utils import decode_java_utf8, parse_constant_pool

# ──────────────────────────────────────────────────────────────────────────────
# 경로 설정
# ──────────────────────────────────────────────────────────────────────────────

WORK_DIR = Path("D:/Starsector/kr_work")
STARSECTOR_CORE = Path("D:/Starsector/starsector-core")

API_JAR = STARSECTOR_CORE / "starfarer.api.jar.bak"
OBF_JAR = STARSECTOR_CORE / "starfarer_obf.jar.bak"

COMMON_JSON = WORK_DIR / "patches/common.json"
API_JSON    = WORK_DIR / "patches/api_jar.json"
OBF_JSON    = WORK_DIR / "patches/obf_jar.json"
EXCLUSIONS  = WORK_DIR / "patches/exclusions.json"

MIN_LEN = 20


# ──────────────────────────────────────────────────────────────────────────────
# 데이터 로드
# ──────────────────────────────────────────────────────────────────────────────

def load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_translation_keys(*paths: Path) -> set[str]:
    keys: set[str] = set()
    for p in paths:
        if p.exists():
            data = load_json(p)
            keys.update(data.keys())
    return keys


def load_blocked(exclusions_path: Path) -> tuple[set[str], set[str]]:
    """(blocked_strings, blocked_jar_strings) 반환"""
    if not exclusions_path.exists():
        return set(), set()
    data = load_json(exclusions_path)
    return set(data.get("blocked_strings", [])), set(data.get("blocked_jar_strings", []))


# ──────────────────────────────────────────────────────────────────────────────
# CONSTANT_String 추출
# ──────────────────────────────────────────────────────────────────────────────

def extract_string_literals(jar_path: Path, blocked_classes_raw: list[str]) -> dict[str, list[str]]:
    """
    JAR에서 CONSTANT_String literal 추출.
    Returns: {string_value: [classname, ...]}
    """
    blocked_prefixes = [c for c in blocked_classes_raw if c.endswith("/")]
    blocked_exact    = {c for c in blocked_classes_raw if not c.endswith("/")}

    string_to_classes: dict[str, list[str]] = {}

    with zipfile.ZipFile(jar_path, "r") as zf:
        class_entries = [n for n in zf.namelist() if n.endswith(".class")]

        for class_entry in class_entries:
            # blocked_classes 체크
            if class_entry in blocked_exact:
                continue
            if any(class_entry.startswith(pfx) for pfx in blocked_prefixes):
                continue

            data = zf.read(class_entry)
            try:
                entries, _ = parse_constant_pool(data)
            except Exception:
                continue

            # CONSTANT_String이 참조하는 Utf8 인덱스 수집
            string_utf8_indices: set[int] = set()
            name_utf8_indices: set[int] = set()

            for entry in entries:
                if entry is None:
                    continue
                tag, val = entry
                if tag == 8:   # CONSTANT_String
                    string_utf8_indices.add(struct.unpack_from(">H", val)[0])
                elif tag == 7:  # CONSTANT_Class
                    name_utf8_indices.add(struct.unpack_from(">H", val)[0])
                elif tag == 12: # CONSTANT_NameAndType
                    name_utf8_indices.add(struct.unpack_from(">H", val)[0])

            # string literal만 (name 제외)
            translatable_indices = string_utf8_indices - name_utf8_indices

            for idx in translatable_indices:
                if idx < len(entries) and entries[idx] is not None:
                    etag, raw = entries[idx]
                    if etag != 1:
                        continue
                    try:
                        text = decode_java_utf8(raw)
                    except Exception:
                        continue
                    if text not in string_to_classes:
                        string_to_classes[text] = []
                    if class_entry not in string_to_classes[text]:
                        string_to_classes[text].append(class_entry)

    return string_to_classes


# ──────────────────────────────────────────────────────────────────────────────
# 필터링
# ──────────────────────────────────────────────────────────────────────────────

_CAMEL_SINGLE = re.compile(r'^[a-zA-Z][a-z]+(?:[A-Z][a-z]*)+$')
_ALL_UPPER    = re.compile(r'^[A-Z][A-Z0-9_]+$')
_FORMAT_ONLY  = re.compile(r'^[%\s\d.,a-z]+$')   # % s d 등만 있는 패턴
_EXTENSION    = re.compile(r'\.(class|jar|json|csv|xml|png|wav|ogg)(\b|$)', re.IGNORECASE)

def is_safe_candidate(text: str) -> bool:
    """True이면 번역 후보 (안전)"""
    if len(text) < MIN_LEN:
        return False
    # 한국어 포함 제외
    if re.search(r'[\uAC00-\uD7A3]', text):
        return False
    # 순수 숫자/숫자+공백
    if re.match(r'^[\d\s.,]+$', text):
        return False
    # 경로/클래스명/내부 참조 (슬래시, 달러)
    if '/' in text or '$' in text:
        return False
    # 파일 확장자 포함
    if _EXTENSION.search(text):
        return False
    # 점 포함 (패키지명, 파일명 등) — 단, 문장 부호로서 점은 허용
    # 연속 점이 없고 점 바로 뒤 소문자가 아닌 경우만 허용 (문장 끝 점)
    # 간단히: 점 뒤에 소문자가 오는 패턴(패키지명)은 제외
    if re.search(r'\.[a-z]', text):
        return False
    # 모두 대문자 상수
    if _ALL_UPPER.match(text):
        return False
    # camelCase 단일 단어 (공백 없음)
    if ' ' not in text and _CAMEL_SINGLE.match(text):
        return False
    # 공백 전혀 없는 단어 하나 (단 숫자 혼합 아닌)
    if ' ' not in text and len(text) >= MIN_LEN:
        # 예외: 문장부호가 있으면 허용 (콤마, 괄호 등)
        if not re.search(r'[,;:()!?\-\'\"]', text):
            return False
    # 영어 주도 확인: 라틴 문자가 50% 이상
    latin_count = len(re.findall(r'[a-zA-Z]', text))
    if latin_count < len(text) * 0.3:
        return False
    return True


def filter_candidates(
    string_to_classes: dict[str, list[str]],
    translated_keys: set[str],
    blocked_strings: set[str],
    blocked_jar_strings: set[str],
) -> list[tuple[str, list[str]]]:
    """(text, [class, ...]) 리스트 반환, 길이 내림차순"""
    results = []
    for text, classes in string_to_classes.items():
        if text in translated_keys:
            continue
        if text in blocked_strings:
            continue
        if text in blocked_jar_strings:
            continue
        if not is_safe_candidate(text):
            continue
        results.append((text, classes))
    results.sort(key=lambda x: -len(x[0]))
    return results


# ──────────────────────────────────────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────────────────────────────────────

def analyze_jar(
    jar_path: Path,
    label: str,
    translated_keys: set[str],
    blocked_strings: set[str],
    blocked_jar_strings: set[str],
    blocked_classes_raw: list[str],
) -> tuple[int, int, list[tuple[str, list[str]]]]:
    print(f"\n[{label}] 추출 중: {jar_path.name}", flush=True)
    string_map = extract_string_literals(jar_path, blocked_classes_raw)
    total = len(string_map)
    print(f"  전체 string literal: {total}개", flush=True)

    candidates = filter_candidates(string_map, translated_keys, blocked_strings, blocked_jar_strings)
    print(f"  미번역 안전 장문 후보: {len(candidates)}개", flush=True)
    return total, len(candidates), candidates


def main():
    exclusions_data = load_json(EXCLUSIONS) if EXCLUSIONS.exists() else {}
    blocked_classes_raw: list[str] = exclusions_data.get("blocked_classes", [])
    blocked_strings: set[str]      = set(exclusions_data.get("blocked_strings", []))
    blocked_jar_strings: set[str]  = set(exclusions_data.get("blocked_jar_strings", []))

    common_keys = load_translation_keys(COMMON_JSON)
    api_keys    = load_translation_keys(API_JSON)
    obf_keys    = load_translation_keys(OBF_JSON)

    api_translated = common_keys | api_keys
    obf_translated = common_keys | obf_keys

    api_total, api_cand_count, api_cands = analyze_jar(
        API_JAR, "api", api_translated, blocked_strings, blocked_jar_strings, blocked_classes_raw
    )
    obf_total, obf_cand_count, obf_cands = analyze_jar(
        OBF_JAR, "obf", obf_translated, blocked_strings, blocked_jar_strings, blocked_classes_raw
    )

    # 통계 출력
    print("\n" + "=" * 70)
    print("통계 요약")
    print("=" * 70)
    print(f"api.jar: 전체 string {api_total}개 | 미번역 안전 장문 후보 {api_cand_count}개")
    print(f"obf.jar: 전체 string {obf_total}개 | 미번역 안전 장문 후보 {obf_cand_count}개")

    # 두 JAR 모두에 있는 문자열 → common.json 후보
    api_texts = {t for t, _ in api_cands}
    obf_texts = {t for t, _ in obf_cands}
    common_both = api_texts & obf_texts

    # 결과를 JSON으로 저장
    out = {
        "stats": {
            "api_total_strings": api_total,
            "api_untranslated_safe_long": api_cand_count,
            "obf_total_strings": obf_total,
            "obf_untranslated_safe_long": obf_cand_count,
        },
        "api_candidates": [
            {"text": t, "len": len(t), "classes": cs}
            for t, cs in api_cands[:200]
        ],
        "obf_candidates": [
            {"text": t, "len": len(t), "classes": cs}
            for t, cs in obf_cands[:200]
        ],
        "common_both": sorted(common_both, key=lambda x: -len(x))[:100],
    }

    out_path = WORK_DIR / "output/untranslated_long_candidates.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n결과 저장: {out_path}")

    # 상위 30개 미리보기
    print("\n[api.jar] 상위 30개 미번역 장문 후보:")
    for i, (text, classes) in enumerate(api_cands[:30], 1):
        src = classes[0] if classes else "?"
        print(f"  {i:2d}. [{len(text):3d}자] {text!r}")
        print(f"       출처: {src}")

    print("\n[obf.jar] 상위 30개 미번역 장문 후보:")
    for i, (text, classes) in enumerate(obf_cands[:30], 1):
        src = classes[0] if classes else "?"
        print(f"  {i:2d}. [{len(text):3d}자] {text!r}")
        print(f"       출처: {src}")

    print(f"\n두 JAR 공통 후보: {len(common_both)}개")


if __name__ == "__main__":
    main()
