# 검사 ID 목록

이 문서는 README의 '검사 ID 목록' 절을 옮긴 참조 문서입니다(v0.27.0). 정식 목록과 판정 규칙은 [설계 문서 6절](../design.md#6-check-catalogue)입니다.


<details>
<summary><b>단계별 검사 조건 전체 펼치기</b></summary>

| 단계 | 검사 ID | 통과 조건 |
|---|---|---|
| doctor | `python`, `pg8000`, `dsn`, `connect`, `pg_version`, `privileges:temporary` | 필수 환경·PostgreSQL 버전·임시 테이블 권한 충족 |
| doctor | `privileges:select:<entity>`, `privileges:no_write:<entity>`, `output_schema` | 원본 조회 가능, 원본 쓰기·소유·스키마 생성 불가, 출력 스키마 사용 가능 |
| doctor | `reason:*`, `cube:*` | 필요한 구성 요소 준비; 선택 요소 누락은 not_proven으로 보고 |
| doctor | `maturity:*` | 0.64.0부터 `--maturity` 옵션: 단계 성숙도 레지스트리(stable/beta/experimental) 단계 목록 보고 |
| demo | `demo:rows:<table>`, `demo:copy_on_error` | 적재 건수가 생성 기준과 일치, 잘못된 행만 COPY에서 제외 |
| build | `shape:<id>` | 위반 없음; warning 규칙은 건수를 보고하고 통과 |
| build | `closure:<h>`, `closure_apply:<h>` | 순환 정책·최대 깊이 충족, 적용한 폐포가 재계산과 일치 |
| build | `rule_view:<id>`, `rule_subjects:view` | 0.22.0부터, `[data_rules]`의 `views = true`일 때만: 현재 규칙 파일로 규칙별 조회 뷰 `v_rule_<id>`와 문제 키 뷰 `v_rules_subjects`를 생성. 뷰의 행이 맞는지는 data-rules가 확인 |
| reason | `shacl:<id>` | pySHACL의 위반 대상과 SQL 위반 키 일치 |
| reason | `shacl:meta:generated` | 0.10.0부터: 생성한 규칙을 shacl-shacl 구문 규칙의 부분집합으로 사전 검사 |
| reason | `shacl:pair:<id>` | 0.11.0부터, `verify.shacl_pairs = true`일 때만: `t.<a> <op> t.<b>` 꼴 `sql_violation`을 SHACL 속성 쌍으로 바꾼 pySHACL 위반 대상과 SQL 위반 키 일치 |
| reason | `shacl:gold:<id>` | 0.48.0부터, `reason --shacl-gold`일 때만: 추론 없는 pySHACL 실행과 OWL-RL 추론을 켠 gold 실행의 위반 대상 일치. 불일치는 추론 의존성을 뜻하며 `shacl:<id>` 판정은 바꾸지 않음 |
| reason | `owl:elk` | 0.48.0부터, `reason --elk`일 때만: OWL 2 EL 온톨로지를 ELK로 분류하고 주장한 subclass 공리 밖에 추론한 subsumption을 보고. DL 온톨로지는 검사 없이 not_proven만 남김. HermiT 판정은 바꾸지 않음 |
| reason | `oops:<code>`, `oops:scan` | 0.48.0부터, `reason --oops`일 때만: 생성한 온톨로지를 OOPS! 서비스에 올려 설계 함정(P02·P04·P05 등)을 검사. Critical 함정이 있으면 fail, 없으면 pass. 스캔이 안 되면 `oops:scan`만 not_run |
| reason | `shacl:astrea:<id>` | 0.50.0부터, `reason --astrea`일 때만: Astrea 유도 shape에 대한 pySHACL 위반 대상과 SQL 정의에서 계산한 기대 위반 집합 일치. 불일치는 `shacl:<id>` 판정을 바꾸지 않음 |
| reason | `shacl:jena:<group>` | 0.50.0부터, `reason --jena`일 때만: 값 그룹마다 Apache Jena와 pySHACL의 (focus, path, component, severity) 위반 튜플 집합 일치. Jena가 없으면 not_run |
| reason | `owl:owlrl` | 0.50.0부터, `reason --owlrl`일 때만: OWL 2 RL 온톨로지를 owlrl로 닫아 추론한 노드 클래스 타이핑과 단언한 서브클래스 타이핑 일치. DL·EL 온톨로지는 검사 없이 not_proven만 남김. HermiT 판정은 바꾸지 않음 |
| ontop | `ontop:<entity>` | 0.48.0부터: Ontop SPARQL 멤버십 답변과 직접 SQL 키 일치. Ontop이 없거나 JDBC properties 파일이 없으면 not_run |
| robot | `robot:diff` | 0.50.0부터: 두 설정 파일이 만드는 온톨로지를 `robot diff`로 대조해 공리가 같으면 pass, 다르면 fail. ROBOT이 없으면 not_run |
| robot | `robot:profile` | 0.50.0부터: 만든 온톨로지가 판정된 OWL 2 프로파일(기본값 `auto`, `--profile`으로 변경)에 맞으면 pass, 아니면 fail. ROBOT이 없으면 not_run |
| robot | `robot:verify` | 0.50.0부터, `--verify-queries`를 줄 때만: SPARQL 규칙이 모두 통과하면 pass, 하나라도 실패하면 fail. ROBOT이 없으면 not_run |
| robot | `robot:extract` | 0.54.0부터, `--extract-method BOT\|TOP\|STAR`를 줄 때만: 온톨로지 클래스를 seed로 SLME 모듈 추출이 비어 있지 않게 써지면 pass. ROBOT이 없으면 not_run |
| robot | `robot:report` | 0.54.0부터, `--report-fail-on ERROR\|WARN\|INFO\|none`을 줄 때만: OBO QC 보고서에 기준 레벨 이상 위반이 없으면 pass. ROBOT이 없으면 not_run |
| rdfunit | `rdfunit:<entity>` | 0.50.0부터: 엔터티 테이블 행 수가 최소 개수(`--minimum`, 기본 1)에 닿으면 pass, 못 미치면 fail. 빈 레이어는 fail이며 not_proven에 공허 통과 경고를 남김 |
| contracts | `contracts:snapshot`, `contracts:integrity`, `contracts:drift`, `contracts:move`, `contracts:graph_digest` | 0.52.0부터: `crosscheck.toml`과 gold SQL 선언의 SHA-256 명세 잠금 생성·무결성·드리프트 0건·동일 다이제스트 경로 이동 |
| shacl_corpus | `shacl12:<engine>:<case>` | 0.53.0부터: SHACL 1.2 Working Draft 기능(targetWhere, derived values, 추론 규칙, 명시적 shape 타깃)에 대한 엔진별(pySHACL/Jena/shacl-engine, 0.54.0부터 SemOps 양성 대조 포함) 지원 현황 기록. unsupported는 적합성 실패가 아님 |
| shacl_corpus | `shacl12_suite:semops:<case>` | 0.54.0부터, `--shacl12-suite`일 때만: 공식 SHACL 1.2 시험 모음 전 레인(core/sparql/node-expr/inference-rules/ui, 0.58.0부터) approved 사례마다 SemOps 엔진의 지원 현황 기록. EvalNodeExpr/Infer/EvalOrder 항목은 SemOps 줄에서 not_run. unsupported는 적합성 실패가 아님 |
| shacl_corpus | `shacl12_suite:purrdf:<case>` | 0.59.0부터, `--shacl12-suite`일 때만: approved EvalNodeExpr/Infer 항목마다 PurRDF 오라클의 지원 현황 기록. purrdf(Python 3.13+) 없으면 not_run |
| pgvector_defaults | `pgvector:hnsw_iterative_scan`, `pgvector:ivfflat_probes`, `pgvector:distance_filter`, `pgvector:tail_recall`, `pgvector:boundary_invariants` | 0.59.0부터(0.60.0 확장): 캡처 fixture로 pgvector 1.0.0 기본값 변화 감지 + SQL 거리 필터(연산자·함수형·비물질화 CTE) 스캔 + 선택 `--recall` 꼬리 recall@k·벡터 경계 불변식 감사. 경고는 `--fail-on-warning`일 때 fail, 절단·중복 ID·차원 불일치·비유한 벡터는 무조건 fail |
| self-audit | `self_audit:falsify`, `self_audit:ast_no_assert`, `self_audit:optimize_guard`, `self_audit:sql_anti_cheat`, `self_audit:seam_assembly`, `self_audit:shacl_preflight`, `self_audit:revisit_diff`, `self_audit:control_balance`, `self_audit:representation_provenance`, `self_audit:query_provenance` | 0.52.0부터(0.55.0·0.57.0·0.60.0 확장): 오프라인 음의 대조군 변조 거부, 런타임 패키지 bare `assert` 0건, 선택적 `python -O` 거부, 어휘 SQL 금지·제한 토큰 검사, 단계 간 심볼 경계 연속성, SHACL 정적 사전 점검, 세대별 재방문 diff, 공변량 대조군 균형·표현 출처·질의 프로비넌스 계약 감사 |
| tlp | `eet:consistency`, `eet:engine`, `eet:execution` | 0.52.0부터, `--oracle eet`: 3값 논리(TRUE/FALSE/UNKNOWN) 보존 식 등가 변환의 행 다중집합·정확 집계 일치 |
| reason | `owl:consistency`, `v5:closure:<h>`, `v5:defined:<name>` | OWL 일관성, OWL의 폐포·정의 클래스가 SQL과 일치 |
| reason | `v5:witness:<name>` | 선택한 합성 예제에서 HermiT·SQL이 독립 기대 결과와 일치; 실제 데이터의 공허성은 별도 유지 |
| cube | `cube:model`, `cube:meta`, `cube:gold_members:<gold>` | 모델 생성, 공개 멤버 목록 정확(Cube 버전·SQL 플래너 기록), gold 질의 멤버 존재·공개 |
| verify | `v1:<gold>`, `v2:<gold>:<stratum>` | Cube 타입에 맞춘 기준 SQL·Cube 행 일치. 양쪽 모두 0행인 비교도 통과하며 `evidence`의 0행 목록에 남음. 0.23.0부터 `verify.gold_observation = "require"`에서는 모든 비교가 0행인 gold 질의의 통과한 `v1:<gold>`가 `not_run`(`no_rows_compared`) |
| verify | `v3:total:<member>`, `v3:additive:<member>:<member>`, `v3:pair:<member>+<member>` | 합계·그룹 합(NULL 그룹과 독립 SQL 비교 포함)·지표 조합 일치 |
| verify | `v3:closure_oracle:<h>` | 원본 연결의 독립 계산과 저장 폐포의 정확한 수량·논리 경로 수·최단/최장 깊이 일치 |
| verify | `gold_lineage:deployed_relations` | `verify.gold_lineage.check_deployed = true`일 때 PG17 카탈로그의 직접 원천 관계를 선언과 대조한다. 서로 다르면 `fail`, 불일치가 발견되지 않았지만 확인할 수 없는 객체가 남으면 `not_run`이다. [설정과 판정 범위](../gold-lineage.md) |
| verify | `v3w:pair_witness:<member>+<member>` | 0.11.0부터, `verify.existence_witness = true`일 때만: 표본·조각 지표 쌍에서 단독 응답에 빠진 키가 설정의 필터로도 사실 행이 없고 결합 값이 비어 있음(NULL). 단독 응답에 있는 키는 확인하지 않음. 쌍 검사 자체의 판정은 증인이 실패해도 바뀌지 않음 |
| verify | `v4:<operator>:<target>` | 다시 실행한 suite 항목(gold 항목 또는 V3 항목) 하나가 변형 모델에서 실패(`killed_by`). gold 질의가 검출했다는 뜻은 `detection = authored`일 때뿐이며, `generated_only`는 생성 계층끼리의 검사만 실패했다는 뜻. 0.23.0부터 `verify.gold_observation = "require"`에서는 `generated_only`·`unattributed`가 실패(`verify.accepted_gaps`에 없을 때) |
| verify | `gold_evidence:<element>` | 0.23.0부터, `verify.gold_observation = "require"`이고 전체 범위 실행일 때만: 지표·계층·`ontology.class_column`마다 모든 facet이 사람이 쓴 gold 질의와 값이 있는 행으로 비교되었거나, 사람이 쓴 항목의 변이 검출이 있거나, `verify.accepted_gaps`에 있음 |
| measure-oracle | `measure_oracle` | 명시한 한 테이블의 원시 행으로 독립 계산한 SUM/COUNT와 Cube 지표 일치. 빈 범위와 서로 다른 스냅샷의 한계는 별도 공개하며, 기본 report 판정에는 포함하지 않음 |
| plan-compare | `plan_compare.consistency`, `plan_compare.cleanup` | 서로 다른 실제 스캔 계획에서 같은 합성 질의의 전체 타입 행 다중집합 비교; 정리 실패는 오류. 전역 동등성·정답 보장이 아닌 선택 진단 |
| report | `stage:<name>`, `assumptions:permitted`, `epistemic:wiring`, `contracts:lock`, `guardrail:receipt`, `impact:config` | 단계가 실행되었고 최신이며 통과; `--permitted-assumptions` 선택 시 활성 가정 코드가 모두 허용목록 안에 있음; `--epistemic-audit` 선택 시 미연결 미지 단계와 미등록 검사 ID 없음; `--spec-lock` 선택 시 고정 명세 잠금과 드리프트 없음 |
| build·reason·cube·verify / report | `data_revision:stable`, `data_revision:current` | 구성된 데이터 버전이 안정적이며 현재 근거와 일치; 조회 오류는 실패로 닫음 |
| build·reason·cube·verify / report | `runtime_evidence:stable`, `runtime_evidence:current` | 선택한 실제 실행 환경 근거가 안정적이며 현재와 일치; 누락·변경·조회 실패 시 기존 PASS 재사용 차단 |
| counterexample | `counterexample:search`, `counterexample:query`, `counterexample:recheck`, `counterexample:inputs`, `counterexample:artifact` | 합성 SQL 차이와 축소·재현 범위; 오류·미발견은 동등성 증명 불가, 재생 파일 크기 상한 초과 시 저장 거부 |
| expect | `expect:<gold>[<i>]`, `expect:build`, `expect:cube`, `expect:fixture`, `expect:cases` | fixture에서 gold SQL과 Cube가 모두 기대 행과 일치; 서로 같은데 기대 행과 다르면 `common_mode`(authored)·`regression`(captured) 실패, build 전과 사례 전후에 잰 fixture 테이블 해시가 다르면 통과 불가(그 시점들의 비교일 뿐 한 시점의 같은 데이터를 보장하지는 않음) |
| data-rules | `data_rules:snapshot`, `data_rules:key:<entity>` | 0.22.0부터: 하나의 READ ONLY REPEATABLE READ 스냅샷에서 행 예산·게이트·내보내기를 마침, 노드 키(와 `key`로 보고하는 엔터티의 키)에 NULL·중복 없음 |
| data-rules | `rule:<id>`, `rule_xcheck:<id>`, `rule_example:<id>` | 컴파일한 PostgreSQL과 독립 Python 평가의 결과가 같고 직접 쓴 예제 행과도 같음. `violation` 규칙이 행을 찾으면 실패, `warning` 규칙은 건수를 보고하고 통과. 두 평가가 다르면 `paths_disagree`, 서로 같은데 예제와 다르면 `common_mode`로 규칙은 `not_run` |
| data-rules | `rule_lookup:<id>`, `rule_subjects:lookup` | `v_rule_<id>`·`v_rules_subjects`가 합의된 행을 정해진 순서(`ord`)로 정확히 반환. build가 지금의 규칙 파일로 만들지 않은 뷰는 `view_stale` |
| decisions | `decisions:options`, `decisions:selected`, `decisions:covered`, `decisions:digest`, `decisions:log` | 0.61.0부터: ASTRA `[decisions.<id>]`의 선택 가능 옵션·비배제 선택·미참조 결정 공시·이유 해시(`reason_sha256`). 결과에 이유 원문은 없고 `--decisions-md` 별도 파일에만 기록 |
| claims | `claims:shape`, `claims:quote`, `claims:artifact`, `claims:lock` | 0.61.0부터: ASTRA `[[prior_insights]]`/`[[findings]]`의 DOI/URL/artifact 중 정확히 하나, 고정 로컬 소스의 원문 구절 바이트 일치(`ambiguous_quote`는 needs_confirmation), claims lock의 artifact SHA-256 일치. 네트워크 호출 없음 |
| universes | `universes:derivation`, `universes:stale` | 0.61.0부터: ASTRA `[universes]` `derived_from` 상속·순환·배제 옵션·누락 결정 검증, `--out-root` 결과의 `selection_sha256`/`delta_sha256` 불일치 시 `universe_base_changed` stale |
| census | `census:scan`, `census:name_collision`, `census:reference_scope`, `census:output` | 0.61.0부터: SpannerCG 스캔 경계 — 픽스처·생성물 기본 제외 버킷, 작성 이름과 픽스처 이름 충돌(fail), 픽스처 전용 관계 참조 공시. 경로 문자열은 기록하지 않음 |
| impact | `impact:config`, `impact:output` | 0.61.0부터: `--config` 대 `--config-new` 변경 엔트리 → 영향 단계·검사 ID 접두·gold ID (`report --blast-radius`도 동일) |
| error-report | `error_report:worst_case`, `error_report:self_drift`, `error_report:verdict` | 0.61.0부터: FlashProve `L∞` 최악 오차·분위수와 자기 기준선(self-drift) 이중 보고; 기준선 초과 시 fail, 기준선 없으면 `undetermined_no_baseline` |
| oracle-ledger | `oracle_ledger:schema`, `oracle_ledger:verdict`, `oracle_ledger:engine_failures` | 0.64.0부터: 오라클 실행 기록(strict v1 JSON) 감사. 최종 상태는 선언이 아니라 마지막 시도에서 유도되며 품질 게이트 실패는 `accepted`를 `findings`로 강등, `engine_failure`는 findings·거부와 분리해 별도 검사로 실패. `doctor --maturity`는 `maturity:stable`/`maturity:beta`/`maturity:experimental` 단계 성숙도 레지스트리를 보고 |
| shacl12-profile | `shacl12_profile:schema`, `shacl12_profile:imports`, `shacl12_profile:shapes`, `shacl12_profile:inference_provenance`, `shacl12_profile:node_expression_coverage` | 0.65.0부터(실험): SHACL 1.2 Profiling/Inference Rules 선언(strict v1 JSON) 감사. 미선언 profile import·import 순환·정의 없는 사용 shape·이중 정의 shape·`sh:sourceRule` 없이 triple을 만든 규칙은 finding, node expression 커버리지는 오라클 원장 상태 어휘로 기록. Working Draft 규율이며 SHACL 1.2 적합성 주장이 아님 |
| sssom | `sssom:schema`, `sssom:justification`, `sssom:duplicates`, `sssom:assertions`, `sssom:export` | 0.65.0부터(실험), 0.66.0에서 지원하는 메타데이터·버전·부정 관계를 보존. 선언된 네임스페이스의 긍정 강한 술어 및 근거 레코드 중복 감사, 상충 관계는 보존하여 공시. 감사 실패 시 새 내보내기 없음. 정확성·전체 표준 적합성 증명 아님 |
| mapping-evidence | `mapping_evidence:schema`, `mapping_evidence:coverage:NNNN`, `mapping_evidence:agreement:NNNN`, `mapping_evidence:skos_direction` | 0.66.0부터(실험): 선언된 평가 대상과 출처별 일치를 분리하고 공유 근거·모호·미실행을 공시. 명시된 기준 불일치 또는 관측 불일치·SKOS 동일 방향 충돌은 fail; 미완료 또는 독립적으로 선언된 출처 대조 부족은 not_run |
| guardrail | `guardrail:commit`, `guardrail:receipt` | 0.61.0부터: FlashProve Proof of Safeguards — 사전 커밋 해시와 실행 검사 ID·결과 건수·입력 지문 결속. 영수증은 실행을 증명할 뿐 효과를 증명하지 않음 |
| constant-sensitivity | `constant_sensitivity:plan`, `constant_sensitivity:output` | 0.61.0부터: PFE altered-constant 변조 사례 계획(닫힌 5종)과 상수 다이제스트만 기록 |
| constant-sensitivity | `alter:<kind>:<target>` | 0.61.0부터: `hardcoded_constant`(gold SQL이 대상 열 비교에 원래 상수를 하드코딩 → fail), `sensitive`(pass), `inert_expectation`(하드코딩 질의의 `[[gold.expect]]` 공시) |
| reason | `reason:subset:jena:<group>` | 0.61.0부터, `reason --jena --subset-acceptance`: 빠른 엔진(pySHACL) 수락 집합 ⊆ 참조 오라클(Jena) 수락 집합. 참조만 수락하는 차이는 공시하며 실패가 아님 |
| claims | `claims:status`, `claims:revisions`, `claims:withdrawn_ref` | 0.62.0부터(확장 필드가 있을 때만): `active|withdrawn|superseded` 상태·gap 사유·retraction 링크, 연속 판본과 이전 source 보존(`previous_edition_missing`), namespace 불일치(`namespace_mismatch`, `needs_confirmation`), 철회·대체 claim 참조 실패. 산문·URL은 해시만 기록 |
| pairs | `pair:source_binding`, `pair:artifact_digest`, `pair:legacy` | 0.62.0부터, `[pairs] bind = true`: 짝 아티팩트 `source.json`의 `source_id` 일치, 산출물 바이트 해시 일치, `source.json` 없는 산출물은 `not_run`·`not_proven`(`source_id_absent`)으로 공시 |
| challenge | `challenge:sources`, `challenge:statement`, `challenge:assumptions`, `challenge:dependencies`, `challenge:manifest`, `challenge:output`, `challenge:summary` | 0.62.0부터: 고정 challenge 해시·입력 지문, 설정에서 독립 계산한 검사 문장과 서명, 허용 가정·의존성 화이트리스트, 의존성 매니페스트 diff. `report --challenge-check`가 다섯 검사 요약을 붙임 |
| signature | `signature:elaborated`, `signature:mismatch`, `signature:lock` | 0.62.0부터: 완전 전개 명세 서명 비교. `diff_kind` 닫힌 7종(`implicit_cast`, `alias`, `default`, `type`, `nullability`, `key`, `column_order`). 스냅샷 누락은 `not_run`·`not_proven`(`catalog_snapshot_missing`) |
| report-audit | `meta_audit:T1_names`, `meta_audit:T2_dependencies`, `meta_audit:T3_source`, `meta_audit:T4_numbers` | 0.62.0부터: 신뢰한 단계 결과에서 report 뷰를 독립 재유도해 대조. 닫힌 finding 19계열(예: `ext_project`, `drop_edge`, `rename`, `source_text`, `range`, `cone`, `dominator`)의 건수·논리 id만 기록 |
| ossie | `ossie:export`, `ossie:coverage` | 0.63.0부터: `crosscheck.toml`을 Apache Ossie(OSI 0.1.1) YAML로 결정적 내보내기 후 독립 재독·`loss_disclosure` 대조(`--require-full-coverage`는 부분 지표·미표현 선언 시 실패). 필터 값·신뢰 SQL은 내보내지 않음 |
| self-audit | `self_audit:stratified_falsify`, `self_audit:sql_refutation`, `self_audit:ddl_equivalence`, `self_audit:epistemic_contracts` | 0.63.0부터: 4×3 계층화 변조 행렬·청정 입력 FPR(`--stratified-falsify`), SQLWitness 포화·ParSEval 비공백 분기 커버리지·SQLution 정렬/집합 분류(`--refutation-audit`), DDLCheck 진화 vs 신규 CREATE 등가·`attnum` 드리프트(`--ddl-equivalence`), BioQ/AstroQ 오프라인 인식론 계약 묶음(`--epistemic-contracts`) |

조기 중단의 `stage`, doctor의 `database`, demo의 `demo:load`, verify의 `v4:suite`, 범위를 나타내는 `scope:*`, 설치의 `cube_install:*`까지 포함한 전체 목록은 [설계 문서의 카탈로그](../../docs/design.md#6-check-catalogue)를 참고합니다.

</details>
