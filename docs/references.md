# 참고 문헌 (v0.50.0–v0.53.0)

v0.50.0에서 새로 참고한 다섯 건이다. 각 항목은 어떤 모듈·단계가
무엇을 차용했는지, 라이선스가 무엇인지, 코드나 데이터를 가져왔는지
아닌지를 적는다. 기존 참고 문헌은 각 기능 문서와
`skills/semantic-crosscheck/references/`에 있다.

## ROBOT

- Matentzoglu, N., et al. "ROBOT: A Tool for Automating Ontology
  Workflows." *BMC Bioinformatics* 20, 2019.
  https://github.com/ontodev/robot · BSD 3-Clause.
- 차용: `robot.py` 어댑터와 `robot` 단계가 `robot diff`(plain
  형식), `robot validate-profile`, `robot verify`를 외부 오라클로
  호출한다. ROBOT 코드는 가져오지 않으며, ROBOT을 번들로 제공하지도
  않는다. plain 보고서 형식은
  https://robot.obolibrary.org/examples/release-diff.txt 의 예시로
  확인했다. v0.51.0부터 `tests/test_robot_cli.py`가 ROBOT 1.9.11로
  실제 비교, OWL 2 DL 적합성, SPARQL 규칙을 검사한다.

## Astrea

- Casanova, A., et al. "Astrea: Automatic Generation of SHACL Shapes
  from Ontologies." ESWC 2020.
  https://github.com/oeg-upm/Astrea · Apache-2.0.
- 차용: `astrea.py`가 온톨로지 제약에서 SHACL shape을 유도하는
  매핑 아이디어만 참고해 자체 코드로 다시 구현했다
  (`no_children` → `sh:maxCount 0`, 정의 클래스 →
  `sh:minCount 1` + `sh:class`/`sh:inversePath`). Astrea 코드는
  가져오지 않았다.
- 주의: Astrea-KG 매핑 데이터셋은 CC BY-NC-SA 4.0이라 SXC는 그
  데이터셋을 가져다 쓰지 않는다. 이 경계는 `docs/astrea.md`에도
  적어 두었다.

## Apache Jena SHACL + TopBraid SHACL API

- Apache Jena, https://jena.apache.org/ · Apache-2.0. TopBraid
  SHACL API, https://github.com/TopQuadrant/shacl · Apache-2.0.
- 차용: `reason --jena`가 Apache Jena의 SHACL 엔진을 제2 엔진으로
  써서, 값 그룹마다 Jena 보고서와 pySHACL 보고서를 (focus, path,
  component, severity) 튜플로 대조한다(`shacl_corpus.validate_jena`,
  `shacl_corpus.violation_tuples`). Jena·TopBraid 코드는 가져오지
  않으며, Jena를 번들로 제공하지도 않는다. CI integration 잡이
  Jena 6.3.0을 SHA-512 검증 후 설치해 실제 도구로 검증한다.

## owlrl

- RDFLib owl-rl, https://github.com/RDFLib/owl-rl · W3C Software
  and Document Notice and License (`LICENSE.txt`를 GitHub에서 직접
  확인, 2026-12-11).
- 차용: `owlrl.py`가 OWL 2 RL 규칙으로 데이터 그래프와 TBox를
  닫고(`owlrl.closure`), 추론된 노드 클래스 타이핑을 단언된
  서브클래스 타이핑과 대조한다(`reason --owlrl`, `owl:owlrl`).
  owlrl은 런타임 의존성이 아니라 외부 오라클로만 쓴다. owlrl
  7.6.2를 `/tmp` venv에 설치해 실제 검증했다.

## RDFUnit

- Kontokostas, D., et al. "Test-driven Evaluation of Linked Data
  Quality." WWW 2014. https://github.com/AKSW/RDFUnit ·
  Apache-2.0.
- 차용: `rdfunit.py`와 `rdfunit` 단계가 스키마에서 유도된 최소
  개수 SPARQL 테스트(Data Quality Test Pattern 아이디어)만 참고해
  자체 테스트 생성기로 다시 구현했다. RDFUnit 코드는 가져오지
  않으며, RDFUnit을 호출하지도 않는다.
- 유지보수 상태: 채택 전 다시 확인했다. 마지막 업데이트는 2025년
  9월로, 완전히 멈춘 프로젝트는 아니지만 활발하지도 않다. 그래서
  SXC는 RDFUnit에 런타임 의존성을 두지 않았다.

## v0.52.0 — 신뢰 게이트·명세 잠금·EET 식 등가 오라클

- **A Proof of the Symmetric q-Stability Conjecture for Boolean Functions on [1/2, 9]** (Adel Javanmard, Vahab Mirrokni, David P. Woodruff, [arXiv:2612.11578](https://arxiv.org/abs/2612.11578)) 및 [`google-research/symmetric-q-stability-lean`](https://github.com/google-research/symmetric-q-stability-lean) (`Apache-2.0`).
  - **SXC가 채택한 원리:** `LOCKS/SPEC_GATE_DIGESTS.tsv` 및 `scripts/contracts.py`의 주석 박리·공백 정규화 명세 잠금·드리프트 감시(`contracts.py`, `stage_contracts.py`, `report --spec-lock`), `scripts/scan_forbidden.py`의 주석/문자열 박리 금지·제한 토큰 스캐너와 SHA-256 고정 allowlist(`sql_anti_cheat.py`), `BUILD/check_assembly.py`·`BUILD/check_gate_log.py`·`final/EXPECTED_GATE_LINES.tsv`의 단계 간 심볼 경계 연속성 및 기대 영수증 라인 검증(`seam_assembly.py`), `crosscheck/q9_audit_bundle/run_fast_adversarial_audit.py`·`cert_yu_gm_arb.py`의 오프라인 음의 대조군 자기 반증·AST `assert` 위생·선택적 `python -O` 거부 가드(`self_audit.py`, `stage_self_audit.py`), 그리고 Appendix L.3의 명시적 TCB 공시(`epistemic_audit.tcb_disclosure`).
  - **배제 경계:** 부울 함수 $q$-안정성 수학 증명, Lean 4/Mathlib 커널, C/GMP·FLINT/Arb 네이티브 확장은 채택하지 않았다. 모든 구현은 Python 표준 라이브러리로 새로 작성했으며 외부 코드나 데이터를 포함하지 않는다.

- **Detecting Logic Bugs in Database Engines via Equivalent Expression Transformation (EET)** (Zu-Ming Jiang, Zhendong Su, USENIX OSDI 2024, [USENIX OSDI '24](https://www.usenix.org/conference/osdi24/presentation/jiang)).
  - **SXC가 채택한 원리:** 쿼리 전체 구조 대신 개별 SQL 식(expression)에 의미 보존 변환을 주입해 3값 논리(`TRUE`/`FALSE`/`UNKNOWN`) 불일치를 검출하는 오라클 원리(`eet.py`, `tlp.py --oracle eet`).
  - **라이선스 경계:** 관련 외부 저장소(`GPL-3.0`)의 코드는 일절 복사·번들·호출하지 않으며, 논문 원리만 참고해 Python 표준 라이브러리로 독자 구현했다.

## v0.53.0 — 실도구 오라클·SHACL 1.2 draft 코퍼스·Oxigraph

- **ELK** (liveontologies/elk-reasoner, Apache-2.0): `elk.py`가 실제
  ELK 0.6.0 CLI로 생성 온톨로지(functional syntax)를 분류한다.
  v0.48.0의 가짜 래퍼 계약을 실제 CLI 계약으로 교체했다. ELK 코드는
  가져오지 않으며 번들로 제공하지도 않는다. CI가 공식 릴리스 zip을
  SHA-256 검증 후 설치한다.
- **Ontop** (ontop/ontop, Apache-2.0): `ontop.py`와 `ontop` 단계가
  실제 Ontop 5.5.0으로 멤버십 SPARQL을 PostgreSQL JDBC 연결 위에서
  실행한다. 실제 파서 동작(주석 거부, 접두사 꺾쇠괄호 리터럴, 실패 시
  종료 코드 0)에 맞춰 매핑 생성과 fail-closed 판정을 고쳤다.
  PostgreSQL JDBC 드라이버 42.7.15(BSD-2-Clause)는 사용자가 Ontop의
  `jdbc/`에 두며, CI가 SHA-256 검증 후 설치한다.
- **shacl-engine** (rdf-ext/shacl-engine, MIT): CLI가 없는 라이브러리라
  SXC 자체 Node 러너(`adapters/shacl-engine/runner.mjs`)를 배포한다.
  shacl-engine 1.1.6과 RDF/JS 패키지를 고정하고 `npm ci
  --ignore-scripts`로 설치한다. Warning만 있는 보고서의 conforms
  계산 차이는 문서화해 비교에서 제외했다.
- **SHACL 1.2 Working Drafts** (W3C Data Shapes WG: Core WD
  2026-10-14, Node Expressions, Inference Rules): `shacl12_corpus.py`가
  draft 기능 케이스(targetWhere, derived values, 추론 규칙, 명시적
  shape 타깃)와 엔진별 지원 현황 기록만 제공한다. draft 의미론을
  구현했다고 주장하지 않는다.
- **Oxigraph / pyoxigraph** (oxigraph/oxigraph, MIT OR Apache-2.0):
  `oxigraph_oracle.py`가 임베디드 SPARQL 평가와 RDFC-1.0 그래프
  canonicalization 다이제스트를 제공한다. `contracts` 단계의
  `contracts:graph_digest` 검사가 명세 잠금 선언 그래프의 다이제스트를
  기록한다. 잠금 v1 형식은 바뀌지 않는다.
