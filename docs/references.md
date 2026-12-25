# 참고 문헌 (v0.50.0–v0.55.0)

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

## v0.54.0 — SemOps SHACL 1.2 양성 대조·공식 suite·ROBOT 확장

- **SemOps Rust SHACL (`shacl` 0.34.2)** (PyPI `shacl`, MIT OR Apache-2.0):
  `semops_shacl.py`가 Rust 휠을 지연 임포트해 SHACL 1.2 Working Draft
  케이스의 양성 대조 및 공식 Core suite(`shacl-corpus --shacl12-suite`)
  추적 오라클로 사용한다.
- **W3C SHACL 1.2 Working Drafts & Test Suite**
  ([SHACL 1.2 Core](https://www.w3.org/TR/shacl12-core/),
  [Node Expressions](https://www.w3.org/TR/shacl12-node-expr/),
  [Inference Rules](https://www.w3.org/TR/shacl12-inference-rules/),
  [SPARQL Extensions](https://www.w3.org/TR/shacl12-sparql/)): 공식
  `w3c/data-shapes` 체크아웃을 다이제스트 고정해 현장 읽기만 수행하며
  저장소에 복사하지 않는다.

## v0.55.0 — SQL 값·캐시·메타데이터·동률 오라클, SHACL/OWL 보강, BioQ·AstroQ 계약

- **ValScope** (Lin Li et al., USENIX OSDI 2026 Best Paper,
  [OSDI '26](https://www.usenix.org/conference/osdi26/presentation/lin-li),
  [ValScope](https://github.com/linli1724647576/ValScope), Apache-2.0):
  값 의미론 보존 메타모픽 오라클 원리를 참고해 `valscope.py`와
  `tlp --oracle valscope`를 Python 표준 라이브러리로 독자 구현했다.
  외부 코드는 복사·번들하지 않았다.
- **EPSC** (ACM SIGMOD 2026,
  [doi:10.1145/3802053](https://doi.org/10.1145/3802053)): 준비 구문
  계획 캐시 차분 검증 원리를 참고해 `plan-compare --prepared-cache`
  (`force_generic_plan` 대 `force_custom_plan`)를 구현했다.
- **Radar** (PVLDB 2024,
  [doi:10.14778/3659437.3659445](https://doi.org/10.14778/3659437.3659445)):
  인덱스·통계 메타데이터를 제거한 원시 테이블 참조 오라클 원리를 참고해
  `plan-compare --raw-metadata`를 구현했다. 논문 원리만 사용하며 외부
  코드는 복사하지 않았다.
- **Logos** ([arXiv:2608.15709](https://arxiv.org/abs/2608.15709)): 동률
  민감 `ORDER BY`/`LIMIT` 비결정성 검출 원리를 참고해
  `population_scope.tie_sensitive_order_scope`를 구현했다.
- **SHACL2FOL & SHACL Validation under Graph Updates**
  ([arXiv:2406.08018](https://arxiv.org/abs/2406.08018),
  [SHACL2FOL](https://github.com/paolo7/SHACL2FOL) Apache-2.0;
  [arXiv:2508.00137](https://arxiv.org/abs/2508.00137)): 정적 만족가능성·포함
  관계·그래프 갱신 영향 분석 원리를 참고해 외부 정리 증명기 없이
  `shacl_preflight.py`와 `self-audit --shacl-preflight`를 표준
  라이브러리로 독자 구현했다.
- **Evee** ([de-tu-dresden-inf-lat/evee](https://github.com/de-tu-dresden-inf-lat/evee),
  MIT) 및 SLME 보존성 원리: `robot.extract_and_verify`·`robot --verify-extract`
  (`robot:extract_entailments`)가 추출 모듈의 시드 시그니처 함의 보존을
  원본 온톨로지와 대조한다.
- **rudof** ([rudof-project/rudof](https://github.com/rudof-project/rudof),
  Apache-2.0 OR MIT): `rudof_shacl.py`와 `shacl-corpus --shacl12 --include-rudof`가
  외부 Rust CLI(`SXC_RUDOF` 또는 PATH의 `rudof`, 미설치 시 `not_run`)를
  제5 SHACL 오라클로 연결한다. 번들하지 않는다.
- **PostgreSQL 18 공식 문서**
  ([`pg_export_snapshot` / 행정 함수](https://www.postgresql.org/docs/18/functions-admin.html),
  [`SET TRANSACTION SNAPSHOT`](https://www.postgresql.org/docs/18/sql-set-transaction.html),
  [`CREATE TABLE` / `WITHOUT OVERLAPS`](https://www.postgresql.org/docs/18/sql-createtable.html)):
  `doctor.py`의 버전 분기 `pg_constraint.conperiod` 점검과
  `runtime_provenance.py`의 읽기 전용 스냅샷 워터마크 비교에 반영했다.
- **BioQ & AstroQ 오프라인 계약** ([BioQ Docs](https://bioq.bio/docs),
  [AstroQ Docs](https://astroq.ai3discovery.com/docs)): v0.45–v0.49의 기존
  계약과 중복되지 않는 5개 오프라인 계약 — 비대칭 판정 전이성
  (`epistemic_audit.verdict_transferability`), 직접 근거 대 간접 근거
  분해(`epistemic_audit.evidence_basis_breakdown`), 미등록 층 라벨 거부
  (`disagreement.validate_stratum_labels`), 군집·자기상관 귀무가설 가드
  (`disagreement.clustered_null_guard`), 세대별 재방문 diff
  (`disagreement.revisit_diff`, `self-audit --revisit-before/--revisit-after`) —
  을 네트워크 호출 없이 표준 라이브러리로 구현했다.

## v0.56.0 — Morph-KGC 물질화 오라클, ODCS export, Cube 핀 상향

- **Morph-KGC** ([morph-kgc/morph-kgc](https://github.com/morph-kgc/morph-kgc),
  Apache-2.0, 2.10.0 고정): `morph_kgc.py`와 `morph-kgc` 진단이 고정 합성
  RML 케이스 3종을 외부 Morph-KGC(`SXC_MORPH_KGC_PYTHON`, 미설치 시
  `not_run`)로 물질화해 정규화 N-Triples 집합을 독립 기대값과 대조한다.
  상류 RML 테스트 코퍼스(`kg-construct/rml-core`)는 CC-BY-SA-4.0이라
  벤더링하지 않았다. Morph-KGC는 reason 요구사항과 충돌해 선언 의존성이
  아니다.
- **ODCS / datacontract-cli** ([Open Data Contract Standard](https://bitol.io/odcs/)
  v3.2.0, Apache-2.0; [datacontract-cli](https://github.com/datacontract/datacontract-cli)
  1.2.12, MIT): `odcs.py`와 `odcs` 진단이 `crosscheck.toml`을 ODCS v3.2.0
  YAML로 내보내고(메타데이터만, 신뢰 SQL 미복사), 외부 datacontract-cli가
  있으면 lint 오라클로 검증한다(미설치 시 `not_run`).
- **Cube 1.8.41 고정**: 서명·SBOM attestation 구간(1.8.36+)이면서 5개
  플랫폼 native fallback 자산이 모두 있는 마지막 버전이다(darwin-x64
  자산은 1.8.42부터 사라진다). 유지보수 중단된 `decompress`
  (CVE-2026-53486) 의존성이 제거됐음을 `@cubejs-backend/shared` 1.8.41
  의존성으로 확인했다.

## v0.57.0 — 계약과 검증 근거를 대조하는 방법

다음 자료에서 검증 원칙과 시험 설계를 참고했다. 아래 프로젝트의 코드를
가져오거나 새 실행 의존성을 추가하지 않았다. 각 항목의 적용 범위는
`tests/test_v0570_evidence.py`에서 확인할 수 있다.

- [Using Felis to Represent the Semantics and Metadata of Astronomical Data Catalogs](https://arxiv.org/abs/2412.09721) — 선언한 객체의 식별자를 출력에서도 확인한다.
- [Felis](https://github.com/lsst/felis/blob/007cf9beb74e1801c34d52136087851a71f4c0ce/python/felis/diff.py#L46) — 두 스키마를 대조하는 방식을 참고해 물리 열과 지표 선언을 구분한다.
- [Learning from FITS](https://arxiv.org/abs/1502.00996) — 교환 형식이 표현하지 못하는 메타데이터의 범위를 별도로 표시한다.
- [Gaia Data Release 4 Catalogue validation](https://arxiv.org/abs/2612.02792) — 처리 경로 사이의 완전성을 대조하는 방법에서 착안해 원본 선언을 독립적으로 순회한다.
- [DANTE의 재현 가능한 분석 절차](https://arxiv.org/abs/2609.08695) — 기록한 결과와 현재 사용할 수 있는 검증 근거를 분리한다.
- [Argo Rollouts](https://github.com/argoproj/argo-rollouts/blob/4087e5cf7861c002e65dbb9052658a0f9fde46a7/pkg/apis/rollouts/v1alpha1/analysis_types.go#L203) — 측정 결과와 집계 단계에서 실패, 오류, 판단을 보류한 상태를 구별하는 설계를 참고했다.
- [Probabilistic Cross-Identification in Crowded Fields as an Assignment Problem](https://arxiv.org/abs/1609.03065) — 여러 후보의 관계를 보존한다. 업무 키의 일치 여부는 기존의 결정적 규칙으로 검사한다.
- [pandas merge](https://github.com/pandas-dev/pandas/blob/c00460c6f8607524c07f0b506fb232256e1dded2/pandas/core/reshape/merge.py#L2000) — 양쪽 키의 유일성을 먼저 판단한다. 중복은 진단에 남기고 일대일 대응만 값 비교에 사용한다.
- [Faro의 과학 데이터 품질 측정](https://arxiv.org/abs/2206.15447) — 전체 합계가 같아도 개별 단위에서 불일치하는 반례를 검사한다.
- [Faro](https://github.com/lsst/faro/blob/fb624419d0d111c41870e859829fc0c987b6d33c/pipelines/measurement/measurement_visit.yaml#L1) — 측정 단위를 명시하고 개별 대조 및 여러 대조를 합친 집계에서 각각 건수를 확인한다.
- [BioQ](https://bioq.bio/docs) — 명세가 허용한 결과와 실제로 확보한 근거를 구분한다. 필터 값을 생략한 계약에는 부분 보존을 명시한다.
- [AstroQ](https://astroq.ai3discovery.com/docs#cli) — `xmatch`의 입력 수, 대응 행 수, 고유 대상 수를 구별하고 `revisit`처럼 비교 가능한 범위의 변화를 따로 기록한다.

두 조사 API는 실행 환경에 필요하지 않다. 기존 참고 자료 네 건은 다음 범위로 활용을 확장했다.

- [ODCS 스키마](https://github.com/bitol-io/open-data-contract-standard) — 같은 열에 연결된 지표 선언의 구조를 v3.2.0 확장 속성으로 보존한다.
- [datacontract-cli](https://github.com/datacontract/datacontract-cli) — 문서 형식 검증과 원본 선언의 보존 여부를 별도 결과로 남긴다.
- [Morph-KGC](https://github.com/morph-kgc/morph-kgc) — 빈 노드가 들어간 매핑을 선택적 비교 사례에 추가했다.
- [Oxigraph](https://github.com/oxigraph/oxigraph) — N-Triples를 엄격히 읽은 뒤 RDFC-1.0으로 정규화해 빈 노드 이름만 달라진 경우를 확인한다.

## v0.58.0 — SHACL 1.2 시험 모음 전 레인

- [W3C SHACL 1.2 test suite](https://github.com/w3c/data-shapes/tree/41980211ea54266a7d882ecd82844e99ba3d8bc4/shacl12-test-suite) — commit `4198021` (2026-12-19) 고정. core/sparql/node-expr/inference-rules/ui 전 레인을 열거하고 `sht:Validate`만 SemOps 엔진으로 실행한다. EvalNodeExpr/Infer/EvalOrder 항목은 실행기가 없어 `not_run`으로 기록한다. W3C Software and Document License, 시험 시점에만 읽고 저장소에 복사하지 않는다.

## v0.59.0 — PurRDF 실행기, RML 1.2, pgvector 기본값 감지

- [PurRDF](https://github.com/Blackcat-Informatics/purrdf) 5.1.1 (MIT OR Apache-2.0 OR MulanPSL-2.0, Python 3.13+) — SHACL 1.2 시험 모음의 `sht:EvalNodeExpr` 276건·`sht:Infer` 42건을 실행하는 선택 오라클. 고정 스위트 실측(2026-12-19): EvalNodeExpr 264 supported / 9 unsupported / 3 error, Infer 41 supported / 1 unsupported. EvalOrder는 실행기가 없어 `not_run` 유지.
- [Morph-KGC](https://github.com/morph-kgc/morph-kgc) 2.11.0 (Apache-2.0) — RML 1.2 어휘(`http://w3id.org/rml/`) 합성 케이스 2종 추가: 비단언 base에 대한 `rml:reifyingMap`(트리플 항)과 방향성 언어태그 리터럴. RML-Core/IO/FNML은 Final Community Group Report이며 W3C Recommendation이 아니다.
- [datacontract-cli](https://github.com/datacontract/datacontract-cli) 1.3.0 (MIT) — breaking 변경은 `api`/`test` 중심이라 `lint` 경로는 그대로다.
- [pgvector](https://github.com/pgvector/pgvector) 1.0.0 (PostgreSQL License) — `hnsw.iterative_scan` off→strict_order, `ivfflat.probes` 1→-1 기본값 변화와 거리 필터 경고를 캡처 fixture + SQL 어휘 스캔으로 감지한다. 데이터베이스에 접속하지 않는다.
- Cube는 1.8.41 유지: 1.8.45는 native fallback 자산이 4종뿐이라(darwin-x64는 1.8.42부터 소멸) 범프하면 macOS Intel 지원을 버리게 된다.

## v0.60.0 — pgvector 심화 진단, 절단·빌드 프로비넌스 및 오프라인 검증 계약

다음 문헌·오픈소스·API 계약에서 검증 설계를 참고했다. 외부 코드는 복사하지 않았고 새 실행 의존성도 추가하지 않았다. 각 항목의 검증 범위는 `tests/test_v0600_pgvector_contracts.py`에서 확인할 수 있다.

- **RCheck** ([arXiv:2608.25185](https://arxiv.org/abs/2608.25185)) — pgvector 실측에서 전체 평균 recall이 개별 HNSW 쿼리의 꼬리 recall 급락을 가리는 현상을 근거로 `pgvector_defaults.evaluate_tail_recall` (`pgvector:tail_recall`: `mean`/`min`/`p10`/`recall_std`/`tail_gap`/`tail_masked_by_mean`)를 구현했다.
- **VDBMS 결함 연구·테스팅 로드맵 및 MeTMaP** ([arXiv:2506.02617](https://arxiv.org/abs/2506.02617), [arXiv:2502.20812](https://arxiv.org/abs/2502.20812), [arXiv:2402.14480](https://arxiv.org/abs/2402.14480)) — 필터·ANN 결합 질의 결함 분류와 메타모픽 관계를 참고해 `pgvector-defaults --sql`을 함수형 거리(`l2_distance` 등)와 비물질화 CTE 별칭으로 확장하고 저선택도(`filter_selectivity <= 0.1`) recall 저하를 분리 집계했다.
- **VDBFuzz** ([security-pride/VDBFuzz](https://github.com/security-pride/VDBFuzz), Apache-2.0) 및 **pgvector-bench** ([Rivestack/pgvector-bench](https://github.com/Rivestack/pgvector-bench), MIT) — 영벡터 코사인·`halfvec` 유한 범위 초과(`|x| > 65504`)·차원 불일치 경계 조건(`pgvector:boundary_invariants`)과 exact-vs-ANN recall@k fixture 규격을 참고했다.
- **표현 출처 감사** ([arXiv:2601.11415](https://arxiv.org/abs/2601.11415), AstroQ 문헌 검색) — 체크포인트 키 불일치로 미초기화(`<= 1e-12` 노름)된 표현이 수치 재현을 통과한 사례를 근거로 `disagreement.representation_provenance_audit`(`self-audit --representation-audit`)와 `epistemic_audit` 퇴화 입력 경고를 구현했다.
- **강제 프로비넌스 2단 바인딩** ([arXiv:2611.05251](https://arxiv.org/abs/2611.05251), AstroQ 문헌 검색) — 보고 수치와 실행 산출물 건수의 2단 일치 검증을 `disagreement.query_provenance_audit`에 반영했다.
- **AstroQ 미흡수 계약 확장** ([AstroQ Docs](https://astroq.ai3discovery.com/docs)) — 기존 반영분(`v0.47.0`·`v0.49.0`·`v0.55.0`·`v0.57.0`) 외에 `POST /api/v1/controls/sample`(`seed`·`shortfall`·후보 풀·공변량 SMD 균형 → `disagreement.control_balance_audit`, `self-audit --control-balance`)와 `POST /api/v1/query`(`truncated`·테이블별 `build_id` 프로비넌스 → `compare.compare_rows`·`compare.GoldRowLimitError`·`epistemic_audit`·`disagreement.query_provenance_audit`, `self-audit --query-provenance`) 계약을 순수 표준 라이브러리로 흡수했다.
- **BioQ 근거 계층 확장** ([BioQ Docs](https://bioq.bio/docs)) — `/ot_stage_basis`·`/ot_evidence`의 실행 근거 대 정적 선언 구분을 `query_provenance_audit`의 `basis_tier`(`execution_oracle`/`recomputed` 대 `static_declaration`/`heuristic`)로 확장했다.

## v0.61.0 — ASTRA 계약, FlashProve 오차·가드레일, SpannerCG 스캔 경계, PFE 변조·귀인

다음 자료에서 검증 계약과 증적 패턴을 참고했다. 외부 코드는 복사·번들하지 않았고 새 실행 의존성도 추가하지 않았다(표준 라이브러리만, 네트워크 호출 없음). 각 항목의 범위는 `tests/test_v0610_astra_contracts.py`, `tests/test_v0610_flashprove_error.py`, `tests/test_v0610_census_impact.py`, `tests/test_v0610_pfe_constants.py`에서 확인할 수 있다.

- **ASTRA (`astra-project/astra-spec`, `spec_version "0.1.0"`, BSD-3-Clause)** — [astra-project/astra-spec](https://github.com/astra-project/astra-spec), [스펙 문서](https://astra-spec.org/latest/llms.txt). `decisions` + `excluded: <reason>` 기각 대안 로그(`config.py`, `astra_spec.py`, `decisions`), `claims`/`prior_insights`/`findings`의 DOI/URL + `quote.exact` 원문 + `artifact` 해시 결속(`claims`), `universes`의 `derived_from` 델타 정의와 stale 다운스트림 판정(`universes`, `--universe`)을 흡수했다. 제외: `astra-tools` CLI/SDK, `git-annex`/LFS, MySTRA, Lightcone/Valency Hub, LinkML/JSON Schema 동봉.
- **Anthropic FlashProve — Progress on FlashProve (2026-12-17)** — [https://www.anthropic.com/research/progress-on-flashprove](https://www.anthropic.com/research/progress-on-flashprove). `L∞` worst-case 오차와 비결정성 자기 기준선(self-drift) 이중 보고(`error-report`, `error_report:*`), 근사·허용오차 통과의 `close_variant` 구조화 플래그(`tolerance_basis`, `close_variant_possible`, `close_variant_pass`, `approximation`), Proof of Safeguards 사전 커밋→사후 해시 영수증(`guardrail commit|receipt`, `report --guardrail-check`)과 빠른 엔진 수락 집합 ⊆ 참조 오라클 수락 집합(`reason --subset-acceptance`, `reason:subset:jena:<group>`)을 흡수했다. 제외: zkSNARK/BLAKE2b 증명, FlashCard DSL, GPU prefill/decode·recomputation server, Lean/Rust 검증기, architecture hiding.
- **Google Cloud SpannerCG (`cloudspannerecosystem/spannercg`, MIT) 및 Google Cloud 블로그 (2026-12-18)** — [cloudspannerecosystem/spannercg](https://github.com/cloudspannerecosystem/spannercg), [Cut AI coding agent token costs with code graphs on Spanner](https://cloud.google.com/blog/products/databases/cut-ai-coding-agent-token-costs-with-code-graphs-on-spanner?hl=en). 입력 쪽 `census` 스캔 경계(테스트 픽스처·생성물 기본 분리, `census:scan|name_collision|reference_scope`)와 설정 엔트리 변경 시 blast-radius 역추적 리포트(`impact --config-new`, `report --blast-radius`, `impact:config`)를 흡수했다. 제외: Spanner/Spanner Omni, MCP 서버·에이전트 플러그인, SCIP 컴파일러 바인딩, Terraform/CI 동기화, 크로스 저장소 클라우드 인덱스.
- **Physics First Exam (Cai et al., arXiv:2612.17605, 2026-12-10)** — [https://arxiv.org/abs/2612.17605](https://arxiv.org/abs/2612.17605). altered-constant 변조 픽스처(`mutation_fixtures.ALTERED_CONSTANT_KINDS`, `generate_altered`, `constant-sensitivity`, `alter:<kind>:<target>`)와 실패 귀인 축 분리(`report --failure-attribution`: `parse_or_execution_error` vs `procedure_omission` vs `substantive_disagreement` vs `undetermined`)를 흡수했다. 제외: 3D 물리 실험실 시뮬레이터, 시각/embodied 제어 벤치마크, 110개 실험 데이터셋, 모델 평가.
- **Cube 1.8.41 고정**: 변동 없음.

## v0.62.0 — openai-bsd Meta-Audit·challenge, openai/math history.md, muse-inference 짝 바인딩

다음 자료에서 검증 계약과 증적 패턴만 참고했다. 외부 코드는 복사·번들하지 않았고 새 실행 의존성도 추가하지 않았다(표준 라이브러리만, 네트워크 호출 없음). 각 항목의 범위는 `tests/test_v0620_meta_audit.py`, `tests/test_v0620_challenge_contract.py`, `tests/test_v0620_history_provenance.py`, `tests/test_v0620_pair_binding.py`에서 확인할 수 있다.

- **openai-bsd 검증 페이지 (Andrew Sutherland, MIT, 2026-12-20 22:42 UTC 갱신)** — [https://math.mit.edu/~drew/openai-bsd/](https://math.mit.edu/~drew/openai-bsd/), [explorer tests](https://math.mit.edu/~drew/openai-bsd/explorer/tests/index.html), [mutation_results.txt](https://math.mit.edu/~drew/openai-bsd/explorer/tests/mutation_results.txt), [tools/README.md](https://math.mit.edu/~drew/openai-bsd/explorer/record/tools/README.md). 확인된 export와 커밋 시점 소스만 신뢰해 뷰를 T1~T4로 독립 재유도하고 변조 19계열을 탐지하는 Meta-Audit(`report-audit`, `meta_audit:T1_names`·`T2_dependencies`·`T3_source`·`T4_numbers`, `tools/report_mutation_check.py` 19/19), untrusted export challenge 계약(`[challenge]`, `challenge` 명령, `challenge:sources|statement|assumptions|dependencies|manifest`, `guardrail commit --challenge`, `verify --challenge`, `report --challenge-check`), 완전 전개 명세 서명(`signature`, `signature:elaborated|mismatch`, `diff_kind` 7종)을 흡수했다. 제외: 수학 증명 본체(BSD·Sha 유한성·ShaAV·함수체 BSD·Tate 추측·Elliptic RH), Lean v4.34.1/Mathlib/lean4export/comparator/con-leche/con-ron/nanoda 커널, explorer 정적 사이트(Graphviz/atlas/검색 UI)·9.3GB급 export, AWS 격리 검사 VM.
- **openai/math `history.md` (커밋 `25d68c07`) 및 BSD 2026-12-19 논문 PDF** — [https://github.com/openai/math/blob/main/history.md](https://github.com/openai/math/blob/main/history.md), [BSD 2026-12-19 preprint PDF](https://github.com/openai/math/blob/82134501e62799757b9ca899d24403885c3dd1bf/preprints/The-rank-conjecture-of-Birch-and-Swinnerton-Dyer-for-elliptic-curves-over-Q-December-19-2026/paper.pdf). 철회 원고의 gap 설명·retraction 링크, 수정 논문의 이전 판본 보존, namespace 불일치 수정 이력 관례를 `[[prior_insights]]`/`[[findings]]`의 `status`·`status_reason`·`retraction_url`·`superseded_by`·`edition`, `[[claims.editions]]`, `claims:status|revisions|withdrawn_ref`, `knowledge-evolution --history`의 `withdraw_spec`/`supersede_spec` 연산으로 흡수했다. v0.36.0에서 이미 쓴 `openai/math` 커밋 `3344da59`의 `check_records.py`·`portability_check.py`·`MUBSix.json` `permitted_axioms` 패턴(`report --permitted-assumptions`)과는 다른 자료이며 중복 구현하지 않는다. 제외: 논문 내용·증명·PDF, Lean 형식화, 19,775 모듈 빌드.
- **meta-models/muse-inference (Apache-2.0)** — [https://github.com/meta-models/muse-inference](https://github.com/meta-models/muse-inference). "launcher refuses a vision package whose recorded source differs from the model's"라는 짝 아티팩트 기동 거부 규칙을 `[pairs] bind = true`의 `<stage>/source.json`(`sxc-source-id/v1`) `source_id` 교차 바인딩·다운스트림 exit 2 기동 거부·`sxc.py pairs`(`pair:source_binding|artifact_digest|legacy`)·`report --pair-check`로 차용했다. 제외: CUDA 13.2/ROCm 10.0/Metal 런타임, ExecuTorch `.pte`/`.ptn`, Helion/DFlash, 로컬 서버·HTTP API·에이전트 연동, variant 관리.
- **Muse Glimmer 문서 (비고만)** — [https://dev.meta.ai/docs/muse-glimmer](https://dev.meta.ai/docs/muse-glimmer). `Muse Glimmer 1.5` 모델 자체는 이 저장소의 범위가 아니며 구현하지 않았다(decision-router 모델 카탈로그 후보로만 비고). 제외 범위 확인용으로만 참고했다.
- **Cube 1.8.41 고정**: 변동 없음.

## v0.65.0 — SHACL 1.2 선언 감사·ODCS v3.2 델타·SSSOM·Cube 1.8.47

- **W3C SHACL 1.2 Profiling / Inference Rules Working Drafts** ([Profiling WD](https://www.w3.org/TR/2026/WD-shacl12-profiling-20261123/), [Inference Rules WD](https://www.w3.org/TR/2026/WD-shacl12-inference-rules-20261215/), W3C Document License 2023): 스펙 본문은 벤더링하지 않고 링크·인용과 자체 코드로만 흡수했다. `shacl12_profile.py`(`shacl12-profile --declaration FILE`, 실험)가 profile import·정의/사용 shape·`sh:sourceRule` 추론 provenance·node expression 커버리지를 strict v1 JSON 선언으로 감사한다. Working Draft 규율이며 SHACL 1.2 적합성 주장이 아니다.
- **ODCS v3.2.0 델타** ([Open Data Contract Standard](https://github.com/bitol-io/open-data-contract-standard), Apache-2.0): `odcs.py` 내보내기가 계약 수준 `context` 블록(instructions/constraints, verifiedStatements는 만들지 않음)을 싣고, `odcs:v320_delta`가 semanticType 열거·synonyms 형태·vector dimensions/distanceMetric을 감사한다. verifiedStatements는 검증 증거가 아니라 주장으로만 센다.
- **SSSOM** ([mapping-commons/sssom](https://github.com/mapping-commons/sssom), 저장소 LICENSE 본문 BSD-3-Clause·패키지 메타데이터 MIT 병기, sssom-schema 1.1.0a6 pre-release 핀): `sssom.py`(`sssom --mappings FILE [--export FILE]`, 실험)가 매핑 provenance를 감사한다. 어휘 일치 justification만으로 강한 술어를 주장하면 과잉 주장 finding이다. 코드·스키마는 복사·번들하지 않았다.
- **Cube 1.8.47 핀 상향**: 1.8.46 dev-token scope 수정과 1.8.47 JWK use/alg 수정을 받는다. macOS Intel(`darwin-x64`) native 모듈은 더 이상 고정되지 않는다(Cube가 1.8.42에서 x86_64-apple-darwin native 빌드를 제거, cubestored Intel은 1.8.40에서 이미 소멸). 순수 Python 단계는 macOS Intel에서도 동작한다.

## v0.64.0 — axionMultiPhysics 검증 규율 패턴

- `bsafdi/axionMultiPhysics` (BSD-3-Clause, v0.3.0 alpha, https://github.com/bsafdi/axionMultiPhysics): 액시온 검출기 설계용 유한요소 패키지. 솔버·물리 모델은 도메인 불일치로 제외하고, 주변 검증 규율만 패턴으로 재구현했다(코드 복사 없음): 모든 솔브의 기록과 호출자 정확도 게이트·기록되는 재시도 체인·비수렴 전용 종료 상태 → 오라클 실행 기록(`oracle_ledger.py`, `engine_failure`를 findings·거부와 분리), 기능별 beta 성숙도 라벨링과 그 정의 명시 → 단계 성숙도 레지스트리(`stage_maturity.py`, `doctor --maturity`).

## v0.63.0 — SQL 반증·식별가능성, Apache Ossie·SHACL 1.2 2026-12 WD·OWL×SHACL·Why-Not·DDLCheck, BioQ/AstroQ 미흡수 계약

다음 논문·표준 초안·오픈소스·API 계약에서 검증 원칙과 오프라인 계약만 참고했다. 외부 코드나 무라이선스 데이터셋은 복사·번들하지 않았고 새 실행 의존성도 추가하지 않았다(Python 3.11+ 표준 라이브러리만, 네트워크 호출 없음). 각 항목의 범위는 `tests/test_v0630_sql_refutation_and_audit.py`, `tests/test_v0630_ossie_shacl12_owl.py`, `tests/test_v0630_bioq_astroq_contracts.py`에서 확인할 수 있다.

- **SQLWitness (Junwen An & Manuel Rigger, arXiv:2610.22442, Apache-2.0)** — [https://arxiv.org/abs/2610.22442](https://arxiv.org/abs/2610.22442), [wanteatfruit/SQLWitness](https://github.com/wanteatfruit/SQLWitness). 질의 인식 리터럴 경계 후보 풀 추출(`sql_refutation.extract_candidate_pool`)과 분기 커버리지 포화 통계 추정기(`evaluate_saturation`, Good-Turing / Rule-of-Three + 정체 윈도우)의 알고리즘 원리만 순수 표준 라이브러리로 구현했다. 제외: 외부 Rust/Java 솔버 바이너리 및 외부 SQL 벤치마크 복사.
- **ParSEval (Chen et al., PVLDB 18(11) 2025, doi:10.14778/3749646.3749727)** — [https://doi.org/10.14778/3749646.3749727](https://doi.org/10.14778/3749646.3749727). 논문 원리(논리 분기 커버리지와 비공백 구별 픽스처 대 공허 0행 픽스처 분리 → `sql_refutation.evaluate_branch_coverage`)만 참고했다. 제외: 라이선스 미확인 외부 저장소 코드 복사.
- **SQLution (Haoran Ding et al., PVLDB 20(4) 2026-12, arXiv:2611.28516, Apache-2.0)** — [https://arxiv.org/abs/2611.28516](https://arxiv.org/abs/2611.28516), [haoran-ding/SQLution](https://github.com/haoran-ding/SQLution). 최상위 `ORDER BY` 3분류(`both_unordered`/`one_ordered`/`both_ordered`)와 집합 연산자(`UNION`/`INTERSECT`/`EXCEPT`)·외부 조인 레짐 분류(`sql_refutation.classify_sql_equivalence_case`) 원리만 흡수했다. 제외: 외부 SMT 인코더/코드 복사.
- **LensAudit (arXiv:2612.04426, 2026-12-02, AstroQ 문헌 검색)** — [https://arxiv.org/abs/2612.04426](https://arxiv.org/abs/2612.04426). 잔차 0 통과라도 파라미터가 미결정(underdetermined)인 퇴화 사례를 별도 공시하는 `epistemic_audit.identifiability_audit` (`fit_pass_but_underdetermined`)을 `report --epistemic-audit`에 추가했다.
- **Auditing AI Peer Reviewers (arXiv:2611.17052, 2026-11-12, AstroQ 문헌 검색)** — [https://arxiv.org/abs/2611.17052](https://arxiv.org/abs/2611.17052). 4개 오류 유형(`general`, `logic`, `numeric`, `provenance`) × 3개 심각도(`critical`, `major`, `minor`) 계층화 변조 검출 행렬과 청정 입력 오탐률(`clean_fpr`) 동시 측정(`self_audit.run_stratified_falsification_suite`, `self-audit --stratified-falsify`)을 구현했다.
- **검출 하한·오픈셋 거부·컨포멀 기권 (arXiv:2609.00095, arXiv:2607.08044, arXiv:2607.07272, AstroQ 문헌 검색)** — `epistemic_audit.detectability_floor_check` (`below_detectability_floor`)와 `epistemic_audit.open_set_failure_classify` (`out_of_taxonomy` 오픈셋 버킷 + 컨포멀 신뢰도 기권; 기존 4축 `FAILURE_AXES` 유지)를 구현했다.
- **Apache Ossie (incubating) / Open Semantic Interchange (OSI v0.1.1, Apache-2.0)** — [apache/ossie](https://github.com/apache/ossie), [apache/ossie-converters](https://github.com/apache/ossie-converters). `ossie.py` (`sxc.py ossie --config FILE --export FILE [--require-full-coverage]`, `ossie:export`, `ossie:coverage`)로 `crosscheck.toml`을 결정적 OSI 0.1.1 YAML로 내보내고 독립 재독 및 명시적 `loss_disclosure`를 기록한다. 제외: 외부 변환기 바이너리 번들, BI 벤더 어댑터.
- **W3C SHACL 1.2 2026-12 Working Drafts 및 eyeleng (MIT)** — [SHACL 1.2 Profiling WD 2026-12-15](https://www.w3.org/TR/shacl12-profiling/), [SPARQL 1.2 RL WD 2026-12-14](https://www.w3.org/TR/sparql12-rl/), [eyereasoner/eyeleng](https://github.com/eyereasoner/eyeleng). `shacl12_corpus.py`에 2026-12 초안 메타데이터·사례(`WD_2026_12_SPECS`, `DRAFT_2026_12_CASES`), 오프라인 층화 부정 검사(`check_srl_stratification`), 선택 외부 실행기 훅(`shacl-corpus --shacl12 --include-eyeleng`, `SXC_EYELENG`, 미설치 시 `not_run`)을 추가했다(기존 4개 초안 사례와 고정 스위트 해시는 불변).
- **SHACL Validation in the Presence of Ontologies (Oudshoorn, Ortiz & Šimkus, *Artificial Intelligence* Vol. 352, 2026-01, arXiv:2507.12286)** — [https://arxiv.org/abs/2507.12286](https://arxiv.org/abs/2507.12286). `shacl_preflight.analyze_ontology_shacl_hazards`로 OWL 개방세계(OWA) 공리와 SHACL 폐쇄세계(CWA) 검증 결합 시 발생하는 부정/정의클래스 타깃 드리프트/폐포 의존 위험을 오프라인 진단한다.
- **Why(-Not)-Provenance for Datalog with Negation (KR 2026, doi:10.24963/kr.2026/19) 및 Linear Datalog to SQL (arXiv:2609.06301)** — `provenance_fixtures.why_not_missing_row`로 층화 부정·SQL 3VL(`null_predicate_unknown`)·필터·조인에 따른 누락 행 원인 증인을 값 유출 없이 산출한다.
- **DDLCheck (Song et al., PVLDB 18(8):2281, 2025)** — `ddl_equivalence.py` (`self-audit --ddl-equivalence FILE`, `self_audit:ddl_equivalence`)로 `CREATE` + `ALTER TABLE` 진화 시퀀스와 신규 `CREATE TABLE`의 논리/물리(`dropped_column_attnum_drift`) 스키마 등가성을 오프라인 비교한다.
- **BioQ 미흡수 오프라인 인식론 계약** ([BioQ OpenAPI](https://bioq.bio/docs)) — 기존 반영분 외에 `POST /semantic_search`(비혼합 2단계 엔진 병합·`primary_no_hit` 레짐 전환·부분 실패 거부 → `two_stage_engine_merge_audit`), `GET /biome`(계층 롤업 vs 정확 노드 분리·DAG 뺄셈 금지 → `hierarchy_rollup_audit`), `GET /immune_cell`(분리 반분 내부 재현 + 비독립 공시 → `split_half_replication_audit`), `/topology`·`/gwas_ancestry`·`/tox/predict`·`/domain`·`/hmmscan`(3VL `true|false|unknown`, `'NR'` 센티널, `in_domain`, `lower_bound`, `ga` vs `evalue` → `applicability_3vl_audit`)을 `disagreement.py`에 흡수했다.
- **AstroQ 미흡수 오프라인 인식론 계약** ([AstroQ Docs](https://astroq.ai3discovery.com/docs)) — 기존 반영분 외에 `GET /api/v1/isochrone` `solar_check`(기준 객체 순방향-역방향 계통 오차 공시 → `reference_calibration_audit`), `GET /api/v1/catalog` + `/smallbodies/viz` + `/new`(원자적 빌드 플립 증명 `flip_basis`·매니페스트·`redistribution_status`·`behind_upstream`·`upcoming_deprecations` → `build_flip_manifest_audit`), `GET /api/v1/microlensing/lightcurve` 403 잠금(7번째 계층 상태 `policy_locked` → `EXTENDED_LAYER_STATUSES`·`layer_employment_extended`, 기존 6상태 `LAYER_STATUSES` 불변)을 흡수했다.
- **Cube 1.8.41 고정**: 변동 없음.


## v0.66.0 — SSSOM 무손실 지원 범위·매핑 동일성 근거·선택 커버리지

- **SSSOM 1.1.0a6 명세·예제** ([고정 명세](https://github.com/mapping-commons/sssom/blob/v1.1.0a6/src/docs/spec-model.md), [공식 CURIE 예제](https://github.com/mapping-commons/sssom/blob/v1.1.0a6/examples/schema/curie_map.sssom.tsv), [predicate_modifier](https://github.com/mapping-commons/sssom/blob/v1.1.0a6/src/sssom_schema/schema/sssom_schema.yaml#L397-L411)): 지원하는 메타데이터와 부정 관계 보존, 선언된 접두사, 관계와 근거 레코드 중복을 분리하는 진단. 임의 YAML 상속이나 완전한 SSSOM 적합성은 지원하지 않는다. [SSSOM-Py](https://github.com/mapping-commons/sssom-py)는 선택 독립 읽기 비교 도구로만 검토했다.
- **OntoPortal-Astro** ([논문](https://arxiv.org/abs/2504.12897), [오픈소스](https://github.com/ontoportal-astro)): 어휘·온톨로지·출처의 식별과 버전 범위를 기록하는 개념을 참고했다.
- **Gaia DR3 Cross-match** ([논문](https://arxiv.org/abs/2207.01946)) 및 **Probabilistic multi-catalogue positional cross-match** ([논문](https://arxiv.org/abs/1609.00818)): 후보 비교, 모호성·유보 및 출처별 관측 구분, 입력 순서에 독립적인 합성 대조 설계에 참고했다. 천체 위치·확률 모델을 구현하거나 가져오지 않는다.
- **Completeness of the Gaia-verse V** ([논문](https://arxiv.org/abs/2111.04127)): 출처/유형별 관측 대상의 분모와 평가된 결과의 일치율을 분리하는 원리만 참고했다. 모집단 정확도나 통계적 보장은 주장하지 않는다.
- **SKOS Reference** ([S46 및 관계 정의](https://www.w3.org/TR/skos-reference/#mapping)): 특정 SKOS 술어의 정합성 진단에 참고했다. [LogMap](https://github.com/ernestojimenezruiz/logmap-matcher) 및 [매핑 복구 연구](https://arxiv.org/abs/1307.5322)는 외부 도구/문헌 후보이며 연결하거나 자동으로 매핑을 수정하지 않는다.
- AstroQ 문헌 API와 이름 확인은 연구 시점의 탐색에 한정했다. 동일한 원본 데이터의 별칭 응답은 독립 출처가 아니며 타임아웃은 부재가 아니다. BioQ 조회는 월 한도에 걸려 실데이터를 받지 못했다. 실행 키·외부 자료·서비스 접속 코드는 패키지에 넣지 않았다.
