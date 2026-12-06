"""
공백 포함 UI likely 문자열 필터 (클래스 컨텍스트 기반)
"""
import sys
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
METHOD_CALL_RE = re.compile(r'^[\w\s]+\(\.\.\.?\)$')

UI_CLASS_PATTERNS = [
    'intel', 'dialog', 'panel', 'screen', 'ui',
    'Intel', 'Dialog', 'Panel', 'Screen'
]


def load_json(p: Path) -> dict:
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def parse_constant_pool_strings(class_bytes: bytes) -> list[str]:
    if class_bytes[:4] != b'\xca\xfe\xba\xbe':
        return []
    pos = 8
    count = struct.unpack('>H', class_bytes[pos:pos+2])[0]
    pos += 2
    entries: dict[int, tuple] = {}
    i = 1
    while i < count:
        tag = class_bytes[pos]
        pos += 1
        if tag == 1:
            ln = struct.unpack('>H', class_bytes[pos:pos+2])[0]
            pos += 2
            raw = class_bytes[pos:pos+ln]
            pos += ln
            try:
                text = patch_utils.decode_java_utf8(raw)
            except Exception:
                text = None
            entries[i] = ('Utf8', text)
        elif tag == 8:
            idx = struct.unpack('>H', class_bytes[pos:pos+2])[0]
            pos += 2
            entries[i] = ('String', idx)
        elif tag in (9, 10, 11, 12):
            pos += 4
        elif tag == 7:
            pos += 2
        elif tag in (3, 4):
            pos += 4
        elif tag in (5, 6):
            pos += 8
            i += 1
        elif tag == 15:
            pos += 3
        elif tag in (16, 19, 20):
            pos += 2
        elif tag == 18:
            pos += 4
        else:
            break
        i += 1

    result = []
    for idx, entry in entries.items():
        if entry[0] == 'String':
            ui = entry[1]
            if ui in entries and entries[ui][0] == 'Utf8' and entries[ui][1] is not None:
                result.append(entries[ui][1])
    return result


def is_english_dominated(s: str) -> bool:
    if KOREAN_RE.search(s):
        return False
    return sum(1 for c in s if ord(c) < 128) / max(len(s), 1) >= 0.7


def is_safe(s: str, blocked_strings: set, blocked_jar: set) -> bool:
    t = s.strip()
    if not t or len(t) <= 3:
        return False
    if t.replace('.', '').replace('-', '').isdigit():
        return False
    if '/' in t:
        return False
    if '$' in t or '.class' in t:
        return False
    if UPPER_CONST_RE.match(t):
        return False
    if CAMEL_CASE_RE.match(t):
        return False
    if t.startswith('<') and t.endswith('>'):
        return False
    if re.match(r'^[\w]+\.[\w.]+$', t) and ' ' not in t:
        return False
    if '\x01' in t or '\x00' in t:
        return False
    if 'null cannot be cast' in t:
        return False
    if 'addScript(' in t or 'Lorem ipsum' in t:
        return False
    if METHOD_CALL_RE.match(t):
        return False
    words = re.findall(r'\b\w+\b', t.lower())
    for w in words:
        if w in blocked_jar:
            return False
    if t in blocked_strings:
        return False
    return True


def is_ui_class(class_entry: str) -> bool:
    return any(p in class_entry for p in UI_CLASS_PATTERNS)


def main() -> None:
    common = load_json(COMMON_TRANS)
    nex_t = load_json(NEX_TRANS)
    all_trans = {**common, **nex_t}

    excl = load_json(NEX_EXCL)
    blocked_strings = set(excl.get("blocked_strings", []))
    blocked_jar = BLOCKED_JAR_STRINGS | set(excl.get("blocked_jar_strings", []))

    all_str_classes: dict[str, list[str]] = {}
    with zipfile.ZipFile(JAR_PATH, 'r') as zf:
        for name in zf.namelist():
            if not name.endswith('.class'):
                continue
            data = zf.read(name)
            strs = parse_constant_pool_strings(data)
            for s in strs:
                if s not in all_str_classes:
                    all_str_classes[s] = []
                all_str_classes[s].append(name)

    # 안전 후보 중 공백 포함 (UI 텍스트 가능성)
    safe_with_space = {
        s: classes
        for s, classes in all_str_classes.items()
        if (is_english_dominated(s)
            and s not in all_trans
            and is_safe(s, blocked_strings, blocked_jar)
            and ' ' in s)
    }

    long_ui = sorted(
        [(s, c) for s, c in safe_with_space.items() if len(s) > 30],
        key=lambda x: -len(x[0])
    )
    mid_ui = sorted(
        [(s, c) for s, c in safe_with_space.items() if 15 <= len(s) <= 30],
        key=lambda x: -len(x[0])
    )

    print(f"공백 포함 후보: {len(safe_with_space)}개 (장문 {len(long_ui)}, 중간 {len(mid_ui)})")

    # UI 클래스 필터
    long_ui_f = [(s, c) for s, c in long_ui if any(is_ui_class(cls) for cls in c)]
    mid_ui_f = [(s, c) for s, c in mid_ui if any(is_ui_class(cls) for cls in c)]
    print(f"UI 클래스 장문: {len(long_ui_f)}개, 중간: {len(mid_ui_f)}개\n")

    print("=" * 80)
    print("장문 UI 후보 (>30자)")
    print("=" * 80)
    for s, classes in long_ui_f[:50]:
        cls = next((c for c in classes if is_ui_class(c)), classes[0])
        print(f"[{len(s)}] {repr(s)}")
        print(f"  {cls.removesuffix('.class')}")
        print()

    print("=" * 80)
    print("중간 길이 UI 후보 (15-30자)")
    print("=" * 80)
    for s, classes in mid_ui_f[:80]:
        cls = next((c for c in classes if is_ui_class(c)), classes[0])
        print(f"[{len(s)}] {repr(s)}")
        print(f"  {cls.removesuffix('.class')}")
        print()

    # UI가 아닌 클래스의 장문 후보도 일부 출력 (경고/오류 메시지 제외 후)
    non_ui_long = [
        (s, c) for s, c in long_ui
        if not any(is_ui_class(cls) for cls in c)
        and not any(keyword in s for keyword in [
            'Warning:', 'Error:', 'Failed to', 'Strategic AI',
            'Switch statement', 'Super calls', 'Attempting',
            'Debug:', 'Preparing', 'Estimating', '%s joining',
            'Blocking', 'Industry class', 'Picked nonexistent',
        ])
    ]
    print("=" * 80)
    print("비UI 클래스 장문 후보 (경고/오류 제외, 상위 20개)")
    print("=" * 80)
    for s, classes in non_ui_long[:20]:
        print(f"[{len(s)}] {repr(s)}")
        print(f"  {classes[0].removesuffix('.class')}")
        print()


if __name__ == "__main__":
    main()
