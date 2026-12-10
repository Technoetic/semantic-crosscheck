# v0.48.0 작업 노트 (DRAFT)

작성일: 2026-12-10. 로컬 작업만 완료. 커밋·태그·push 없음.

## 한 일

조사에서 나온 상위 5개 개선을 v0.48.0으로 구현했다. 전부 opt-in이며,
오라클이 없거나 답이 달라도 기존 판정을 바꾸지 않는다.

1. **Ontop** — `ontop.py` 어댑터 + `stage_ontop.py` 진단 단계 + `sxc.py ontop`
   서브커맨드 + `/xc-ontop` 명령. `.obda` 매핑·최소 Turtle 온톨로지 생성,
   엔터티별 SPARQL 멤버십 답변과 직접 SQL 키 대조(`ontop:<entity>`).
   Ontop 미번들(`SXC_ONTOP` 또는 PATH), JDBC properties 파일 필수
   (DSN 비밀번호를 Ontop에 넘기지 않음).
2. **pySHACL gold** — `pyshacl_gold.py`, `reason --shacl-gold`. 값 그룹을
   OWL-RL 추론 켜고 두 번째 스냅샷에서 재검증, `shacl:gold:<id>` 보고.
3. **ELK** — `owl_profile.py`(EL/DL 판별), `elk.py` 래퍼 계약,
   `reason --elk`로 `owl:elk` 보고. HermiT 교체 없음.
4. **OOPS!** — `oops.py`, `reason --oops`. REST API 업로드 후
   `oops:<code>`/`oops:scan` 보고. 네트워크 불가 시 `not_run`, 판정 유지.
   라이선스 미확인(문서에 명시).
5. **Trav-SHACL + shacl-engine** — `shacl_order.py`(아이디어만 차용,
   GPL-3.0 코드 복사·통합 없음): 값 그룹 싼 순서로 검증. `shacl_engine.py`
   (MIT) 대조 어댑터 계약 + `compare_with_pyshacl()`.

## 테스트

- 신규 `tests/test_v0480_external_oracles.py`: 51개 테스트, 전부 통과.
- 전체 스위트 최종 실행(2026-12-10, 이 VM: Python 3.12.3, Java 없음,
  PostgreSQL 없음, pySHACL/rdflib/owlready2/pg8000 없음):
  **2,531개 테스트, 실패 9개·오류 25개·스킵 547개**.
  베이스라인(v0.47.0, 같은 환경, 2,480개 테스트 기준 실패 16개·오류 27개·
  스킵 547개)과 대조해 **새 실패·오류 없음**. 남은 실패·오류는 전부
  기존 환경 실패(`test_security_db`의 pg8000 부재, git-hook leak 테스트,
  report-evidence 테스트 등)이며, 실행마다 개수가 흔들리는 노이즈성
  베이스라인이다. DB 통합 테스트 547개는 `SXC_TEST_ADMIN_DSN` 없이 스킵.
- `tools/check_doc_parity.py`: PASS. `tools/leak_scan.py --worktree`:
  0건. Antigravity 패키지 재생성 완료(292개 파일, 25개 스킬, 34개 문서),
  `build_antigravity_package.py check` 통과.

## 버전

v0.47.0 → v0.48.0. `__init__.py` VERSION, README(배지·설치 명령·
릴리스 노트 링크), CHANGELOG(2026-12-10 일자 항목), 매니페스트
(`.claude-plugin/`, `.codex-plugin/`, `antigravity/plugin.json`),
SECURITY.md(0.48.x), `docs/antigravity.md`(스킬 25개, 명령 24개) 일치.
릴리스 노트 `docs/releases/v0.48.0.md` 초안 작성(DRAFT 표시, CI·독립
검증은 push 후 보완 필요).

## 남은 일 (push 후에)

- 커밋·태그(v0.48.0)·push는 사용자가 따로 결정.
- CI 실행, 릴리스 ZIP/SHA256SUMS/verification.json 발행 후 릴리스 노트
  초안의 DRAFT 표시와 증거표 보완.
- reference-atlas: node-pg-defense 스냅샷 repin과 별도로 SXC 스냅샷
  v0.46.0 → v0.48.0 repin, Ontop·pySHACL·ELK·OOPS!·Trav-SHACL 신규
  registry 항목 추가.
- OOPS! 라이선스 저장소(https://github.com/oeg-upm/OOPS)에서 직접 확인.
- ELK 경로는 데모 설정이 DL이라 실제 ELK 실행으로 검증되지 않았음
  (EL 설정 단위 테스트로만 검증). Ontop/shacl-engine도 실제 실행 파일이
  없어 stub·mock 테스트로만 검증됨.
