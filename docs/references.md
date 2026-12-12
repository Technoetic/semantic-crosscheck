# 참고 문헌 (v0.50.0)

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
  않으며, Jena를 번들로 제공하지도 않는다. Jena CLI가 이 VM에
  없어 실제 도구 검증은 남아 있다.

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
