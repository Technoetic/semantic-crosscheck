# semantic-crosscheck — Antigravity CLI 패키지

이 폴더는 [semantic-crosscheck](https://github.com/Technoetic/semantic-crosscheck)를 Antigravity CLI(`agy`)에 설치하는 플러그인 패키지다. 공용 스킬 `semantic-crosscheck`와 명령 스킬 36개(`xc-*`), 엔진 스크립트, Cube 어댑터, 의존성 고정 파일, 데모·예제와 연결된 문서를 포함한다.

설치(v0.66.0 태그 고정):

```text
agy plugin install https://github.com/Technoetic/semantic-crosscheck/tree/v0.66.0/antigravity
```

이 폴더는 생성물이다. 직접 고치지 말고 저장소 루트에서 `python tools/build_antigravity_package.py build`로 다시 만든다. 설치·확인 방법과 한계는 [docs/antigravity.md](https://github.com/Technoetic/semantic-crosscheck/blob/v0.66.0/docs/antigravity.md)에 있다.

## English

This folder is the Antigravity CLI (`agy`) plugin package of [semantic-crosscheck](https://github.com/Technoetic/semantic-crosscheck). It ships the shared `semantic-crosscheck` skill, 36 `xc-*` command skills, the Python engine scripts, the Cube and shacl-engine adapters, pinned requirement files, demo/example fixtures, and linked docs.

Install (pinned to the v0.66.0 tag):

```text
agy plugin install https://github.com/Technoetic/semantic-crosscheck/tree/v0.66.0/antigravity
```

This folder is generated; do not edit it. Rebuild it from the repository root with `python tools/build_antigravity_package.py build`. Installation, validation and limits: [docs/antigravity.md](https://github.com/Technoetic/semantic-crosscheck/blob/v0.66.0/docs/antigravity.md).
