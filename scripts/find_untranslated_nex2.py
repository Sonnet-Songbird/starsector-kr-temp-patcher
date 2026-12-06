"""
ExerelinCore.jar에서 아직 번역되지 않은 영어 UI 문자열 발굴 스크립트 (CFR 없이)
"""
import sys
import os
import json
import zipfile
import re
import struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import patch_utils

WORK_DIR = Path("D:/Starsector/kr_work")
JAR_PATH = WORK_DIR / "output/mods/Nexerelin/jars/ExerelinCore.jar"
COMMON_TRANS = WORK_DIR / "patches/common.json"
NEX_TRANS = WORK_DIR / "patches/Nexerelin/translations.json"
NEX_EXCL = WORK_DIR / "patches/Nexerelin/exclusions.json"

BLOCKED_JAR_STRINGS = {
    "invasions", "neutral", "marine", "heavy", "militia", "rebel",
    "attacker", "defender", "relief", "repression", "patrol", "warship",
    "carrier", "phase", "disband", "withdraw", "starting", "success",
    "friendly", "colony", "station"
}

CAMEL_CASE_RE = re.compile(r'^[a-z][a-zA-Z0-9]+$')
UPPER_CONST_RE = re.compile(r'^[A-Z][A-Z0-9_]+$')
KOREAN_RE = re.compile(r'[\uAC00-\uD7A3]')


def load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def parse_constant_pool_strings(class_bytes: bytes) -> list[str]:
    if class_bytes[:4] != b'\xca\xfe\xba\xbe':
        return []
    pos = 8
    count = struct.unpack('>H', class_bytes[pos:pos+2])[0]
    pos += 2

    entries: dict[int, object] = {}
    i = 1
    while i < count:
        tag = class_bytes[pos]
        pos += 1
        if tag == 1:  # Utf8
            length = struct.unpack('>H', class_bytes[pos:pos+2])[0]
            pos += 2
            raw = class_bytes[pos:pos+length]
            pos += length
            try:
                text = patch_utils.decode_java_utf8(raw)
            except Exception:
                text = None
            entries[i] = ('Utf8', text)
        elif tag == 8:  # String
            idx = struct.unpack('>H', class_bytes[pos:pos+2])[0]
            pos += 2
            entries[i] = ('String', idx)
        elif tag in (9, 10, 11):
            pos += 4
        elif tag == 12:
            pos += 4
        elif tag == 7:
            pos += 2
        elif tag == 3 or tag == 4:
            pos += 4
        elif tag == 5 or tag == 6:
            pos += 8
            i += 1
        elif tag == 15:
            pos += 3
        elif tag == 16:
            pos += 2
        elif tag == 18:
            pos += 4
        elif tag == 19 or tag == 20:
            pos += 2
        else:
            break
        i += 1

    result = []
    for idx, entry in entries.items():
        if entry[0] == 'String':
            utf8_idx = entry[1]
            if utf8_idx in entries and entries[utf8_idx][0] == 'Utf8':
                text = entries[utf8_idx][1]
                if text is not None:
                    result.append(text)
    return result


def is_english_dominated(s: str) -> bool:
    if KOREAN_RE.search(s):
        return False
    ascii_count = sum(1 for c in s if ord(c) < 128)
    return ascii_count / max(len(s), 1) >= 0.7


def is_safe_candidate(s: str, blocked_strings: set, blocked_jar_strings: set) -> bool:
    stripped = s.strip()

    if not stripped:
        return False
    if len(stripped) <= 3:
        return False
    if stripped.replace('.', '').replace('-', '').isdigit():
        return False
    if '/' in stripped or '\\' in stripped:
        return False
    if '$' in stripped:
        return False
    if '.class' in stripped:
        return False
    if UPPER_CONST_RE.match(stripped):
        return False
    if CAMEL_CASE_RE.match(stripped):
        return False
    if stripped.startswith('<') and stripped.endswith('>'):
        return False
    # 점으로만 구성된 ID (공백 없음)
    if re.match(r'^[\w]+\.[\w.]+$', stripped) and ' ' not in stripped:
        return False
    # 제어문자 포함
    if '\x01' in stripped or '\x00' in stripped:
        return False
    # "null cannot be cast" 같은 런타임 예외 메시지 (번역 불필요)
    if 'null cannot be cast' in stripped:
        return False
    # Java 스택 트레이스/코드 조각
    if 'addScript(' in stripped or '.class' in stripped:
        return False
    # Lorem ipsum 더미 텍스트
    if 'Lorem ipsum' in stripped:
        return False

    words = re.findall(r'\b\w+\b', stripped.lower())
    for w in words:
        if w in blocked_jar_strings:
            return False

    if stripped in blocked_strings:
        return False

    return True


def extract_all_strings_from_jar(jar_path: Path) -> dict[str, list[str]]:
    result = {}
    with zipfile.ZipFile(jar_path, 'r') as zf:
        for name in zf.namelist():
            if not name.endswith('.class'):
                continue
            data = zf.read(name)
            strings = parse_constant_pool_strings(data)
            if strings:
                result[name] = strings
    return result


def format_class(class_entry: str) -> str:
    return class_entry.removesuffix('.class')


def main():
    print("=== ExerelinCore.jar 미번역 문자열 발굴 ===\n")

    common = load_json(COMMON_TRANS)
    nex_trans = load_json(NEX_TRANS)
    all_translations = {**common, **nex_trans}

    excl = load_json(NEX_EXCL)
    blocked_strings = set(excl.get("blocked_strings", []))
    blocked_jar_strings = BLOCKED_JAR_STRINGS | set(excl.get("blocked_jar_strings", []))

    print(f"번역 사전: common {len(common)}개 + Nexerelin {len(nex_trans)}개 = {len(all_translations)}개")
    print(f"blocked_strings: {len(blocked_strings)}개, blocked_jar_strings: {len(blocked_jar_strings)}개")

    print(f"\nJAR 분석 중: {JAR_PATH}")
    class_strings = extract_all_strings_from_jar(JAR_PATH)

    all_string_occurrences: dict[str, list[str]] = {}
    total_count = 0
    for class_entry, strings in class_strings.items():
        for s in strings:
            total_count += 1
            if s not in all_string_occurrences:
                all_string_occurrences[s] = []
            all_string_occurrences[s].append(class_entry)

    print(f"전체 string literal: {total_count}개 ({len(all_string_occurrences)}개 고유)")

    english_strings = {s: classes for s, classes in all_string_occurrences.items()
                       if is_english_dominated(s)}
    print(f"영어 주도 문자열: {len(english_strings)}개")

    untranslated = {s: classes for s, classes in english_strings.items()
                    if s not in all_translations}
    print(f"미번역 후보: {len(untranslated)}개")

    safe_candidates = {s: classes for s, classes in untranslated.items()
                       if is_safe_candidate(s, blocked_strings, blocked_jar_strings)}
    print(f"안전 후보: {len(safe_candidates)}개")

    long_candidates = sorted(
        [(s, classes) for s, classes in safe_candidates.items() if len(s) > 30],
        key=lambda x: -len(x[0])
    )
    mid_candidates = sorted(
        [(s, classes) for s, classes in safe_candidates.items() if 15 <= len(s) <= 30],
        key=lambda x: -len(x[0])
    )
    short_candidates = [(s, classes) for s, classes in safe_candidates.items() if len(s) < 15]

    print(f"\n  장문(>30): {len(long_candidates)}개")
    print(f"  중간(15-30): {len(mid_candidates)}개")
    print(f"  단문(<15): {len(short_candidates)}개")

    print("\n" + "="*80)
    print("장문 안전 후보 (>30자) — 상위 60개")
    print("="*80)
    for s, classes in long_candidates[:60]:
        print(f"[{len(s):3d}] {repr(s)}")
        print(f"       {format_class(classes[0])}")
        print()

    print("="*80)
    print("중간 길이 안전 후보 (15-30자)")
    print("="*80)
    for s, classes in mid_candidates[:100]:
        print(f"[{len(s):3d}] {repr(s)}")
        print(f"       {format_class(classes[0])}")
        print()

    print("="*80)
    print("단문 안전 후보 (<15자)")
    print("="*80)
    for s, classes in short_candidates[:60]:
        print(f"[{len(s):3d}] {repr(s)}")
        print(f"       {format_class(classes[0])}")
        print()


if __name__ == "__main__":
    main()
