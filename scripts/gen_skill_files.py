#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
CUSTOM scope 스킬의 scopeStr를 한글로 번역한 오버레이를 생성한다.

오버레이는 변경할 필드(scope/scopeStr)만 담는다. effectGroups는 절대 포함하지 않는다.
게임 머지 로더는 JSON 배열을 덮어쓰지 않고 append하므로, 오버레이가 effectGroups를
가지면 바닐라 effectGroups와 합쳐져 효과가 중복 적용된다(예: best_of_the_best의
최대 내장 선체 +1이 두 번 적용되어 4 대신 5가 됨). 따라서 effectGroups는 바닐라에서
머지로 상속받게 두고 주석만 남긴다.
"""

from pathlib import Path
import re
import json

SCRIPT_DIR = Path(__file__).parent.parent


def _resolve(p):
    if isinstance(p, str) and (p.startswith('./') or p.startswith('../') or p == '.'):
        return str((SCRIPT_DIR / p).resolve())
    return p


with open(SCRIPT_DIR / 'config.json', encoding='utf-8') as _f:
    _cfg = json.load(_f)
_p = _cfg['paths']

GAME_CORE = _resolve(_p['game_core'])
PATCHES = _resolve(_p['patches'])

GAME_SKILLS = Path(GAME_CORE) / 'data/characters/skills'
OUT_SKILLS = Path(PATCHES) / 'starsectorkorean/data/characters/skills'

# CUSTOM scope 스킬의 scopeStr 한글 번역
CUSTOM_SCOPE_KO = {
    'best_of_the_best': '함대',
    'neural_link': '신경 인터페이스 헐모드가 장착된 함선',
}

# 바닐라에서 보존할 스칼라 필드 (effectGroups 등 배열/효과는 제외)
SCALAR_FIELDS = ('id', 'governingAptitude', 'compressHullmods', 'elite')


def extract_field(content: str, field: str):
    """주석 밖에서 "field":value 추출. 없으면 None."""
    m = re.search(rf'(?<!#)\s*"{field}"\s*:\s*("?[^",\n}}]+"?)', content)
    return m.group(1).strip() if m else None


def build_overlay(content: str, korean: str) -> str:
    lines = ['{']
    for f in SCALAR_FIELDS:
        v = extract_field(content, f)
        if v is not None:
            lines.append(f'\t"{f}":{v},')
    # CUSTOM scope + 한글 scopeStr만 추가; effectGroups는 바닐라 머지로 상속
    lines.append('\t"scope":CUSTOM,')
    lines.append(f'\t"scopeStr":"{korean}",')
    lines.append('\t# effectGroups는 기본 게임 파일에서 상속됨')
    lines.append('}')
    return '\n'.join(lines) + '\n'


OUT_SKILLS.mkdir(parents=True, exist_ok=True)
created = 0

for skill_id, korean in CUSTOM_SCOPE_KO.items():
    game_path = GAME_SKILLS / f'{skill_id}.skill'
    if not game_path.exists():
        raise FileNotFoundError(f'바닐라 스킬 없음: {game_path}')

    content = game_path.read_text(encoding='utf-8')
    overlay = build_overlay(content, korean)

    out_path = OUT_SKILLS / f'{skill_id}.skill'
    out_path.write_text(overlay, encoding='utf-8')
    created += 1
    print(f'  생성 (CUSTOM): {skill_id}.skill -> scopeStr: {korean}')

print(f'\n생성된 스킬 파일: {created}개')
print(f'출력: {OUT_SKILLS}')
