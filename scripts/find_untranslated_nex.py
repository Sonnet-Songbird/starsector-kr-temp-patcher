"""
ExerelinCore.jar에서 아직 번역되지 않은 영어 UI 문자열 발굴 스크립트
"""
import sys
import os
import json
import zipfile
import re
import struct
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import patch_utils

WORK_DIR = Path("D:/Starsector/kr_work")
JAR_PATH = WORK_DIR / "output/mods/Nexerelin/jars/ExerelinCore.jar"
COMMON_TRANS = WORK_DIR / "patches/common.json"
NEX_TRANS = WORK_DIR / "patches/Nexerelin/translations.json"
NEX_EXCL = WORK_DIR / "patches/Nexerelin/exclusions.json"
CFR_JAR = WORK_DIR / "tools/cfr.jar"
JAVA_BIN = "D:/Starsector/jre/bin/java"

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
    """클래스 바이트에서 CONSTANT_String이 가리키는 Utf8 문자열 추출"""
    if class_bytes[:4] != b'\xca\xfe\xba\xbe':
        return []
    pos = 8  # magic(4) + minor(2) + major(2)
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
        elif tag in (9, 10, 11):  # Fieldref, Methodref, InterfaceMethodref
            pos += 4
        elif tag == 12:  # NameAndType
            pos += 4
        elif tag == 7:  # Class
            pos += 2
        elif tag == 3 or tag == 4:  # Integer, Float
            pos += 4
        elif tag == 5 or tag == 6:  # Long, Double
            pos += 8
            i += 1  # long/double은 2슬롯
        elif tag == 15:  # MethodHandle
            pos += 3
        elif tag == 16:  # MethodType
            pos += 2
        elif tag == 18:  # InvokeDynamic
            pos += 4
        elif tag == 19 or tag == 20:  # Module, Package (Java 9+)
            pos += 2
        else:
            break
        i += 1

    # CONSTANT_String이 가리키는 Utf8 수집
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
    """한국어 미포함, ASCII 주도 문자열인지"""
    if KOREAN_RE.search(s):
        return False
    ascii_count = sum(1 for c in s if ord(c) < 128)
    return ascii_count / max(len(s), 1) >= 0.7


def is_safe_candidate(s: str, blocked_strings: set, blocked_jar_strings: set) -> bool:
    """안전한 번역 후보인지 판단"""
    stripped = s.strip()

    # 빈 문자열
    if not stripped:
        return False

    # 너무 짧음
    if len(stripped) <= 3:
        return False

    # 숫자로만 구성
    if stripped.replace('.', '').replace('-', '').isdigit():
        return False

    # 슬래시 포함 (경로/클래스명)
    if '/' in stripped or '\\' in stripped:
        return False

    # $ 포함 (내부 클래스)
    if '$' in stripped:
        return False

    # .class 포함
    if '.class' in stripped:
        return False

    # 모두 대문자
    if UPPER_CONST_RE.match(stripped):
        return False

    # camelCase 단어 하나
    if CAMEL_CASE_RE.match(stripped):
        return False

    # XML/HTML 태그
    if stripped.startswith('<') and stripped.endswith('>'):
        return False

    # 포맷 지정자만 있는 문자열
    if re.match(r'^[%\s\d\w,.:;]+$', stripped) and '%' in stripped and len(stripped) < 10:
        return False

    # 점으로만 구성된 ID (e.g., "exerelin_core.someKey")
    if re.match(r'^[\w]+\.[\w.]+$', stripped) and not ' ' in stripped:
        return False

    # blocked_jar_strings에 있는 단어 포함 여부 (소문자 비교)
    words = re.findall(r'\b\w+\b', stripped.lower())
    for w in words:
        if w in blocked_jar_strings:
            return False

    # blocked_strings에 있음
    if stripped in blocked_strings:
        return False

    return True


def extract_all_strings_from_jar(jar_path: Path) -> dict[str, list[str]]:
    """JAR에서 클래스별 string literal 추출 → {class_entry: [str]}"""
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


def decompile_class(jar_path: Path, class_entry: str) -> str:
    """CFR로 클래스 디컴파일"""
    # class_entry: "exerelincore/Something.class"
    class_name = class_entry.replace('/', '.').removesuffix('.class')
    cmd = [JAVA_BIN, "-jar", str(CFR_JAR), str(jar_path), "--outputdir", "/dev/null",
           "--clobber", "true", class_name]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return result.stdout + result.stderr
    except Exception as e:
        return f"ERROR: {e}"


def main():
    print("=== ExerelinCore.jar 미번역 문자열 발굴 ===\n")

    # 번역 사전 로드
    common = load_json(COMMON_TRANS)
    nex_trans = load_json(NEX_TRANS)
    all_translations = {**common, **nex_trans}

    # 제외 목록 로드
    excl = load_json(NEX_EXCL)
    blocked_strings = set(excl.get("blocked_strings", []))
    blocked_jar_strings = BLOCKED_JAR_STRINGS | set(excl.get("blocked_jar_strings", []))

    print(f"번역 사전: common {len(common)}개 + Nexerelin {len(nex_trans)}개 = {len(all_translations)}개")
    print(f"blocked_strings: {len(blocked_strings)}개")
    print(f"blocked_jar_strings: {len(blocked_jar_strings)}개")

    # JAR에서 모든 string literal 추출
    print(f"\nJAR 분석 중: {JAR_PATH}")
    class_strings = extract_all_strings_from_jar(JAR_PATH)

    # 전체 string 집계 (중복 포함, 클래스 정보 유지)
    all_string_occurrences: dict[str, list[str]] = {}  # string → [class_entry]
    total_count = 0
    for class_entry, strings in class_strings.items():
        for s in strings:
            total_count += 1
            if s not in all_string_occurrences:
                all_string_occurrences[s] = []
            all_string_occurrences[s].append(class_entry)

    print(f"\n전체 string literal: {total_count}개 ({len(all_string_occurrences)}개 고유)")

    # 영어 주도 필터
    english_strings = {s: classes for s, classes in all_string_occurrences.items()
                       if is_english_dominated(s)}
    print(f"영어 주도 문자열: {len(english_strings)}개")

    # 미번역 후보
    untranslated = {s: classes for s, classes in english_strings.items()
                    if s not in all_translations}
    print(f"미번역 후보: {len(untranslated)}개")

    # 안전 후보
    safe_candidates = {s: classes for s, classes in untranslated.items()
                       if is_safe_candidate(s, blocked_strings, blocked_jar_strings)}
    print(f"안전 후보: {len(safe_candidates)}개")

    # 우선순위 정렬
    long_candidates = [(s, classes) for s, classes in safe_candidates.items() if len(s) > 30]
    mid_candidates = [(s, classes) for s, classes in safe_candidates.items() if 15 <= len(s) <= 30]
    short_candidates = [(s, classes) for s, classes in safe_candidates.items() if len(s) < 15]

    long_candidates.sort(key=lambda x: -len(x[0]))
    mid_candidates.sort(key=lambda x: -len(x[0]))

    print(f"\n  장문(>30): {len(long_candidates)}개")
    print(f"  중간(15-30): {len(mid_candidates)}개")
    print(f"  단문(<15): {len(short_candidates)}개")

    # 장문 후보 출력
    print("\n" + "="*80)
    print("장문 안전 후보 (>30자)")
    print("="*80)

    display_long = long_candidates[:100]
    for s, classes in display_long:
        first_class = classes[0].replace('/', '.').removesuffix('.class')
        print(f"[{len(s):3d}] {repr(s)}")
        print(f"       클래스: {first_class}")
        print()

    # 중간 길이 출력
    print("="*80)
    print("중간 길이 안전 후보 (15-30자)")
    print("="*80)

    display_mid = mid_candidates[:100]
    for s, classes in display_mid:
        first_class = classes[0].replace('/', '.').removesuffix('.class')
        print(f"[{len(s):3d}] {repr(s)}")
        print(f"       클래스: {first_class}")
        print()

    # 상위 후보 샘플링 CFR 컨텍스트 확인
    print("="*80)
    print("CFR 컨텍스트 확인 (장문 상위 20개)")
    print("="*80)

    sampled = long_candidates[:20]
    for s, classes in sampled:
        first_class = classes[0]
        print(f"\n문자열: {repr(s)}")
        print(f"클래스: {first_class}")
        decompiled = decompile_class(JAR_PATH, first_class)
        # 해당 문자열 주변 컨텍스트 추출
        lines = decompiled.split('\n')
        context_lines = []
        for i, line in enumerate(lines):
            if s[:20] in line or (len(s) > 10 and s[5:25] in line):
                start = max(0, i-2)
                end = min(len(lines), i+3)
                context_lines.extend(lines[start:end])
                context_lines.append("---")
        if context_lines:
            print("  컨텍스트:")
            for cl in context_lines[:20]:
                print(f"    {cl}")
        else:
            print("  (컨텍스트 직접 매칭 없음)")


if __name__ == "__main__":
    main()
