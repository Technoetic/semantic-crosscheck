# Antigravity CLI에서 쓰기

semantic-crosscheck v0.43.0부터 저장소의 `antigravity/` 폴더에 Google Antigravity CLI(`agy`)용 플러그인 패키지가 들어 있습니다. 이 폴더는 `tools/build_antigravity_package.py`가 저장소의 공용 스킬·명령·엔진 스크립트·Cube 어댑터·고정 요구사항·데모·예제·연결 문서에서 결정적으로 생성한 산출물입니다. 저장소 루트는 기존처럼 Claude Code·Codex 플러그인으로 유지됩니다.

## 설치

터미널에서 릴리스 태그와 `antigravity` 하위 폴더를 고정해 설치합니다.

```text
agy plugin install https://github.com/Technoetic/semantic-crosscheck/tree/v0.58.0/antigravity
```

Release ZIP을 풀었거나 저장소를 복제했다면 로컬 `antigravity` 폴더를 지정할 수도 있습니다. 경로는 실제 위치로 바꿉니다.

```text
agy plugin install /path/to/semantic-crosscheck/antigravity
```

설치 후 `agy plugin list --json`에서 `semantic-crosscheck` 항목의 버전이 `0.58.0`이고 스킬 31개(공용 스킬 `semantic-crosscheck` 1개 + 명령 스킬 `xc-*` 30개)가 로드됐는지 확인합니다.

저장소 루트 주소로는 설치하지 않습니다. `agy`는 저장소 루트를 Claude Code 플러그인으로 자동 변환해 설치하므로 `${CLAUDE_PLUGIN_ROOT}`·`$ARGUMENTS` 자리표시자와 24,000바이트를 넘는 스킬 본문 경고가 그대로 남을 수 있습니다.

## 패키지 구성

| 구성 | 내용 |
|---|---|
| `plugin.json` | Antigravity 네이티브 매니페스트(`https://antigravity.google/schemas/v1/plugin.json`), 이름 `semantic-crosscheck`, 버전 `0.58.0`, 제안 프롬프트 3개 |
| 스킬 31개 | 공용 스킬 `semantic-crosscheck`와 30개 명령(`commands/xc-*.md`)을 일대일 변환한 `skills/xc-*/SKILL.md`(`disable-model-invocation: true`) |
| 엔진·어댑터 | `skills/semantic-crosscheck/scripts/`의 Python 엔진 전체와 `skills/semantic-crosscheck/adapters/cube/`의 Cube 1.8.41 어댑터 파일 |
| 실행 지원 파일 | `requirements/`(4개 고정 파일), `demo/`, `examples/`, `docs/setup-roles.sql`, 스킬·명령이 링크한 `docs/` 문서 사본 |

- **스킬 본문 크기 분기:** `agy plugin validate --strict`는 24,000바이트를 넘는 스킬 본문에 경고합니다. 생성기는 `skills/semantic-crosscheck/SKILL.md`의 선택 단계 절(`## Optional data rules` 이후)을 `skills/semantic-crosscheck/references/optional-stages.md`로 분리해 본문을 한도 안에 유지합니다.
- **자리표시자 치환:** 패키지 안의 `skills/**/*.md`에서는 `${CLAUDE_PLUGIN_ROOT}`를 `<PLUGIN_ROOT>`로, `$ARGUMENTS`를 `<ARGUMENTS>`로 치환합니다. `<PLUGIN_ROOT>`는 설치된 플러그인 루트(각 `SKILL.md`에서 두 단계 상위 폴더, 보통 `~/.gemini/config/plugins/semantic-crosscheck`)입니다.
- **링크 재작성:** 패키지 안에 포함된 대상은 상대 링크로 유지하고, 릴리스 노트 등 패키지 밖 저장소 파일은 같은 릴리스 태그(`v0.58.0`)의 GitHub 주소로 바꿉니다.
- **호스트 훅 없음:** semantic-crosscheck는 Claude Code/Antigravity 세션 훅을 사용하지 않으므로 `hooks.json`을 포함하지 않습니다.

## 설치 후 환경 준비

플러그인은 스킬과 스크립트를 제공합니다. 실행 환경(Python 3.11 이상, PostgreSQL 17 이상, Java 11 이상, Node.js 22 이상)은 Claude Code·Codex와 동일하게 준비합니다.

```bash
python -m pip install -r "<PLUGIN_ROOT>/requirements/reason.txt"
python "<PLUGIN_ROOT>/skills/semantic-crosscheck/scripts/sxc.py" cube-install
python "<PLUGIN_ROOT>/skills/semantic-crosscheck/scripts/sxc.py" doctor --require core,reason,cube
```

데이터베이스 역할 템플릿은 `<PLUGIN_ROOT>/docs/setup-roles.sql`, 데모 설정은 `<PLUGIN_ROOT>/demo/`에 들어 있습니다. 데모 실행 전에는 `demo/`를 작업 디렉터리로 복사해 결과가 플러그인 설치 폴더에 쓰이지 않도록 합니다.

## 제거와 갱신

- **갱신:** 새 릴리스 태그로 `agy plugin install` 명령을 다시 실행합니다.
- **제거:** `agy plugin uninstall semantic-crosscheck`

## 검증 범위와 한계

- `python tools/build_antigravity_package.py check`가 `antigravity/` 폴더의 바이트 동일성과 복사 파일의 git index 모드를 CI `hygiene` 작업에서 검사합니다.
- 릴리스 전 로컬에서 실제 `agy plugin validate antigravity --strict --json`으로 오류 0건·경고 0건을 확인합니다(릴리스 ZIP 압축 해제본에도 동일하게 검증).
- 실제 유료/계정 로그인 기반 `agy` 대화 세션 안에서의 모델 호출과 슬래시 명령 인자 전달 동작은 자동 CI로 확인하지 않았습니다.
- 보안 모델과 DB/Cube 실행 한계는 [SECURITY.md](../SECURITY.md)와 [README](../README.md#limitations-and-not-proven)를 따릅니다.
