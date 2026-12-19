# SHACL gold 실행과 두 번째 엔진 (v0.48.0, v0.50.0 Jena, v0.53.0 shacl-engine 실도구)

reason 단계는 pySHACL로 생성한 shape을 검증한다. 이 문서는 그 검증을
두 갈래로 강화하는 v0.48.0의 추가 기능과, v0.50.0에서 Jena를 두 번째
엔진으로 더한 내용을 적는다.

## pySHACL gold 실행 (`--shacl-gold`)

평소 실행은 추론 없이(`inference="none"`) 검증한다. `--shacl-gold`를
켜면 각 값 그룹을 두 번 검증한다. 한 번은 평소대로, 한 번은 OWL-RL
추론을 켠 gold 실행(`pyshacl_gold.gold_validate`, `inference="owlrl"`)이다.
두 실행이 shape마다 같은 키를 가리키면 `shacl:gold:<id>`가 pass, 다르면
fail이다. 다름은 답이 추론에 의존한다는 뜻이며, 파이프라인이 실제로
하지 않는 추론에 답이 기대고 있다는 신호다. gold 실패는 `shacl:<id>`
판정을 바꾸지 않는다. gold 실행은 두 번째 스냅샷에서 다시 읽으므로,
그 사이 데이터가 바뀌면 그 차이도 보고된다.

## shacl-engine 대조 (`shacl_engine.py`)

shacl-engine(https://github.com/rdf-ext/shacl-engine, MIT)은 pySHACL과
독립된 JavaScript SHACL 구현이다. 저자 벤치마크에서 pySHACL보다
15–26배 빠르다고 보고돼, 두 가지 용도로 쓴다. 같은 shape·데이터에 대한
두 번째 의견과, SHACL 부분의 속도 비교다.

shacl-engine은 CLI가 없는 JavaScript 라이브러리다. v0.48.0의 어댑터가
가정한 `shacl-engine validate` 명령은 존재하지 않았다. v0.53.0부터
SXC는 자체 Node 러너를 배포한다
(`skills/semantic-crosscheck/adapters/shacl-engine/runner.mjs`,
shacl-engine 1.1.6과 RDF/JS 패키지 고정, `npm ci --ignore-scripts`로
설치). CI integration 잡이 어댑터를 설치하고 실제 검증 테스트를
skip 없이 돌린다.

- 러너 탐색: `SXC_SHACL_ENGINE`(러너 경로), `SXC_SHACL_ENGINE_HOME`
  아래의 `runner.mjs`, 또는 배포된 어댑터의 `node_modules`가 설치돼
  있을 때 그 러너. `.mjs`/`.js` 러너는 Node(`SXC_NODE`나 PATH)로
  실행한다.
- 호출: `node runner.mjs validate --shapes <shapes.ttl> --data
  <data.ttl>`. 러너는 `{"conforms": bool, "results": [{"focusNode",
  "sourceShape", "severity", "component", "path", "value",
  "valueDatatype"}]}` JSON 한 줄을 stdout에 찍는다.
- shacl-engine 1.1.6은 `conforms`를 "결과가 하나도 없음"으로
  계산한다. Warning만 있는 보고서도 non-conforming이 되는데, SHACL과
  pySHACL·Jena는 `conforms=true`를 유지한다. 그래서 비교는
  conforms 플래그가 아니라 결과 튜플과 severity로 한다.
- 없거나, 0이 아닌 종료 코드, 타임아웃, 파싱 실패는 `not_run`/`error`다.

`shacl_engine.compare_with_pyshacl`은 두 엔진의 shape별 focus 키를
비교한다. 엔진이 없어도 비교 함수 자체는 테스트할 수 있다.

## Apache Jena 대조 (`--jena`, v0.50.0)

Apache Jena(https://jena.apache.org/, Apache-2.0)는 SHACL 검증을
내장한 RDF 프레임워크다. TopBraid SHACL API(Apache-2.0)가 그
엔진의 바탕이다. `reason --jena`를 켜면 각 값 그룹을 두 번
검증한다. 한 번은 평소대로 pySHACL로, 한 번은 Jena로
(`shacl_corpus.validate_jena`: Jena 배포판의 `lib/jena-shacl-*.jar`
을 Java로 실행). 두 보고서를 (focus, path, component, severity)
튜플 집합으로 비교해(`shacl_corpus.violation_tuples`), 같으면
`shacl:jena:<group>`이 pass, 다르면 fail이다.

- 값 노드(`sh:value`)는 비교하지 않는다. 두 엔진이 값을 적는
  방식이 달라서, 값 수준의 일치는 `shacl-corpus` 단계의 일이다.
- Jena가 없으면(`--jena-home`이나 `SXC_JENA_HOME`으로 준 배포판이
  없거나, `lib/jena-shacl-*.jar`이 없거나, Java가 없으면) 해당
  그룹은 `not_run`이다. Jena 실행이 실패하면 그 그룹만
  `not_run`이며, 다른 그룹의 답은 그대로 남는다.
- Jena 검증은 두 번째 스냅샷에서 다시 읽으므로, 그 사이 데이터가
  바뀌면 그 차이도 보고된다. Jena 불일치는 `shacl:<id>` 판정을
  바꾸지 않는다.
- CI integration 잡이 Jena 6.3.0 배포판을 SHA-512 검증 후 설치해
  실제 Jena로 검증한다.
- shapes 그래프가 SPARQL `SERVICE`를 언급하면 Jena에 넘기지 않고
  거부한다(`sparql_service_blocked`, 0.54.0부터). Jena는 SPARQL
  타깃·제약을 실행하므로 `SERVICE` 절이 검증기를 외부 엔드포인트
  호출자로 만든다(Fuseki SHACL SSRF, CVE-2026-86155). 6.3.0에서
  Fuseki 쪽은 막혔지만 CLI는 여전히 호출함을 실측했고(2026-12-15),
  `--set`이나 시스템 속성으로도 CLI에서 끌 수 없었다. 검사는
  문서 전체의 토큰 단위라 주석·메시지 리터럴의 `SERVICE`도 거부하는
  보수적 선택이다.

## Trav-SHACL 순서 (`shacl_order.py`)

Trav-SHACL(https://github.com/SDM-TIB/Trav-SHACL, WWW 2021)은 shape
스키마의 탐색 순서를 계획하고 질의를 재작성해, 보고 기준 최대 28.93배
빠른 SHACL 검증을 보였다. Trav-SHACL은 GPL-3.0이라 코드를 복사하거나
통합하지 않는다. 아이디어만 차용해 SXC 방식으로 다시 구현했다.

pySHACL은 데이터 그래프 전체를 한 번에 검증하므로, shape 순서는 답을
바꾸지 않는다. 다만 값 그룹의 검증 순서는 바뀔 수 있다. `shacl_order`
는 행 수가 적은 값 그룹부터 검증한다. 어느 그룹이 실패해도 싼 그룹의
답은 이미 손에 들어 있고, 행 상한에 걸려도 싼 답은 남는다. 그룹
나눔(`shacl_check.groups`)은 그대로이며, 결과는 shape id로 key를
잡으므로 순서는 답을 바꾸지 않는다.

## SemOps 대조 (`semops_shacl.py`, v0.54.0)

SemOps Rust SHACL 엔진(PyPI `shacl` 0.34.2, MIT OR Apache-2.0)은
선택 의존성(`requirements/reason.txt`)으로 격리된 세 번째 독립
엔진이다. pySHACL·Jena·shacl-engine 중 어느 것도 SHACL 1.2 초안
기능을 구현하지 않아 초안 코퍼스가 전부 `unsupported`였는데,
SemOps는 `sh:targetWhere`, `sh:values` 파생값, 명시적 `sh:shape`
타깃을 이미 지원해 양성 대조가 된다. 공식 SHACL 1.2 시험 모음
approved 전 레인(core/sparql/node-expr/inference-rules/ui, v0.58.0부터)도 이 엔진으로 기록한다
(`shacl-corpus --shacl12-suite`, [코퍼스 계약](shacl-corpus.md)).

측정된 차이(0.34.2)를 게이트로 오인하지 않게 기록한다.
Warning만 있는 보고서도 `conforms=false`다(shacl-engine과 같은
특성). 노드 수준 제약에도 `sh:resultPath`를 채우고, 고정 코퍼스의
십진 구간에서는 양쪽 경계를 모두 보고해 기대 보고서와 다르다.
그래서 비교는 (focus, path, component, severity) 튜플로 하고
conforms 플래그는 기록만 한다. 엔진이 없으면 `not_run`이다.
