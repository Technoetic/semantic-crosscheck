# Ontop 진단 (v0.48.0)

Ontop(https://github.com/ontop/ontop, Apache-2.0)은 SPARQL 질의를 관계형
데이터베이스 위의 SQL로 번역하는 Virtual Knowledge Graph(OBDA) 시스템이다.
SXC는 Ontop을 번들로 제공하지 않는다. 이 문서는 `sxc.py ontop` 진단 단계가
Ontop을 어떻게 쓰는지, 무엇을 보장하고 무엇을 보장하지 않는지를 적는다.

## 무엇을 비교하는가

각 엔터티마다 멤버십 질의를 던진다.

```sparql
SELECT ?x WHERE { ?x a <https://example.org/sxc#part> . }
```

Ontop은 매핑(`ontop.build_obda_mapping`이 설정에서 생성하는 `.obda`)을 따라
이 질의를 SQL로 번역하고 데이터베이스에서 실행해 행 IRI를 돌려준다. SXC는
같은 엔터티의 테이블을 직접 SQL로 읽어 키를 IRI로 바꾼 뒤 두 집합을
비교한다. `ontop:<entity>` 검사는 두 집합이 같으면 pass, 다르면 fail이다.
다르면 어느 쪽이 어느 행을 더 가졌는지(`ontop_only`, `sxc_only`)를 건수로
보고한다. 행 값은 보고서에 남지 않는다.

## 필요한 것

- Ontop 실행 파일: `SXC_ONTOP` 환경 변수나 PATH의 `ontop` 명령. 없으면
  모든 엔터티가 `not_run`(`ontop_unavailable`)이다.
- JDBC properties 파일(`--properties FILE`): Ontop은 데이터베이스에 직접
  연결하므로, 같은 데이터베이스에 대한 Ontop용 JDBC 설정 파일을 사용자가
  직접 준다. SXC는 DSN 비밀번호를 Ontop에 넘기지 않는다. 파일이 없으면
  모든 엔터티가 `not_run`(`ontop_properties_missing`)이다.
- Java 11 이상(Ontop 요구 사항).

## 매핑

`ontop.build_obda_mapping`은 엔터티마다 하나의 매핑을 만든다. 행의 키가
주제 IRI가 되고(`naming.rdf_node`와 같은 IRI), 행은 엔터티의 RDF 클래스
인스턴스가 된다. 계층마다 하나의 매핑이 부모·자식 행을 OWL edge
프로퍼티의 트리플로 만든다. 다중 컬럼 키인 엔터티는 하나의 IRI 템플릿
변수로 주소를 정할 수 없어 매핑에서 빠지고, 검사는 `not_run`
(`multi_column_key`)이 된다. R2RML 표준 매핑이 필요하면
`ontop mapping to-r2rml`로 `.obda`를 변환한다.

온톨로지 파일은 최소 Turtle이다(`ontop.ontology_text`): 엔터티 클래스와
계층 edge 프로퍼티의 선언만 들어 있다. SXC가 추론하는 공리(서로소,
정의 클래스)는 OBDA 온톨로지의 일부가 아니라서 들어 있지 않다.

## 보장하지 않는 것

- Ontop의 답변과 직접 SQL 읽기는 서로 다른 스냅샷이다. 바뀌는 테이블에서
  생긴 불일치는 보고되고, 조용히 넘어가지 않는다.
- 멤버십 질의만 비교한다. 임의의 SPARQL 질의나 gold SQL 전체를 Ontop으로
  번역해 비교하는 기능은 아직 없다. gold SQL의 번역 비교는
  `ontop.compare_sql`이 텍스트 수준에서만 돕는다.
- 이 단계는 진단이다. `ontop:<entity>` 검사는 기본 `report` 판정에
  포함되지 않는다.
