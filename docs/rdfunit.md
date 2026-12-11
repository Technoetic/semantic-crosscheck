# RDFUnit 방식 최소 개수 테스트 (v0.50.0)

RDFUnit(Kontokostas et al., WWW 2014, https://github.com/AKSW/RDFUnit,
Apache-2.0)은 스키마에서 Data Quality Test Pattern(DQTP)을 SPARQL
테스트로 만들어 엔드포인트에 돌리는 시스템이다. SXC는 RDFUnit을
번들로 제공하지 않으며, RDFUnit을 호출하지도 않고, RDFUnit 코드도
가져오지 않는다. 이 문서는 `sxc.py rdfunit` 진단 단계가 DQTP
아이디어를 SXC 방식으로 어떻게 다시 구현하는지를 적는다.

## 왜 필요한가

두 빈 레이어의 비교는 공허하게 통과한다(한계 (b)). `reason`과
`verify`는 빈 집합끼리 비교하면 pass를 내고, 그 사실은 NOT
PROVEN 줄로만 남는다. `rdfunit` 단계는 엔터티마다 "이 클래스는
최소 N개 인스턴스가 있어야 한다"는 테스트를 스키마에서 유도해,
빈 레이어를 여기서 명시적으로 실패시킨다.

## 테스트 생성

`rdfunit.generate_tests`는 설정의 엔터티마다 테스트 하나를
만든다. 최소 개수는 `--minimum`으로 정하고 기본값은 1이다.

- SPARQL 형태: `ASK { ?s a <클래스 IRI> }`. 엔드포인트에
  그대로 가져갈 수 있게 검사 상세에 기록한다. 여기서 실행하지는
  않는다.
- SQL 형태: `SELECT count(*) FROM <테이블>`. 여기서 실행하는
  형태다. 다른 단계와 같은 읽기 전용 트랜잭션에서 읽는다.

테스트 id는 `rdfunit:<entity>`다.

## 무엇을 비교하는가

`rdfunit:<entity>` 검사는 개수가 최소 개수에 닿으면 pass, 못
미치면 fail이다. 개수가 0이면 `not_proven`에 "빈 레이어 위의
비교는 공허하게 성립하니, 행이 생길 때까지 그 pass를 미증명으로
다루라"는 줄이 남는다. SQL이 실패하면(없는 테이블, 읽을 수 없는
뷰) 해당 엔터티만 `error`이며 SQLSTATE만 남는다. 증거 부재가
증거가 되지는 않는다.

## RDFUnit 유지보수 상태

채택 전에 상류 저장소의 유지보수 상태를 다시 확인했다. 마지막
업데이트는 2025년 9월로, 2022년경에 멈췄다는 인상과 달리 완전히
죽은 프로젝트는 아니다. 그래도 SXC는 RDFUnit에 런타임 의존성을
두지 않기로 했다. DQTP 패턴 아이디어만 차용해 자체 SPARQL
테스트 생성기로 구현했다. 상류가 다시 활발해지면, 실제 RDFUnit을
두 번째 오라클로 붙이는 것을 다시 검토할 수 있다.
