# Astrea 방식 shape 생성 (v0.50.0)

Astrea(Casanova et al., ESWC 2020, Apache-2.0)는 온톨로지 제약을
SHACL shape으로 자동 생성하는 시스템이다. SXC는 Astrea를 번들로
제공하지 않으며, Astrea 코드도 가져오지 않는다. 이 문서는
`reason --astrea`가 Astrea의 매핑 아이디어를 SXC 방식으로 어떻게
다시 구현하는지를 적는다.

## 왜 필요한가

`shacl-gen` 모듈이 만드는 shape은 `sh:class`·bounds·쌍 비교에만
머물러, 온톨로지가 말하는 제약을 shape으로 옮기지 못한다(한계
(d)). `--astrea`는 `[ontology]` 절이 이미 말하고 있는 제약을
shape으로 옮긴다. 온톨로지가 `no_children`으로 "이 클래스
인스턴스는 자식을 가질 수 없다"고 하면 shape은 `sh:maxCount 0`이
되고, 정의 클래스(`defined`)가 "이 클래스는 자식을 가져야 한다"고
하면 shape은 `sh:minCount 1`이 된다.

## 매핑

`astrea.generate_shapes`가 온톨로지에서 유도하는 shape이다.

| 온톨로지 | shape |
|---|---|
| `no_children` 값 `v` | 대상 `v`의 클래스, `edge` 경로에 `sh:maxCount 0` |
| `has_child` 정의 클래스 | 대상 정의 클래스, `edge` 경로에 `sh:minCount 1` |
| `has_parent` 정의 클래스 | 대상 정의 클래스, `Inverse(edge)` 경로에 `sh:minCount 1` |
| `contains_class` 정의 클래스 | 대상 정의 클래스, `closure` 경로에 `sh:minCount 1` + `sh:class <cls>` |
| `class_with_child` 정의 클래스 | 대상 `cls` 클래스, `edge` 경로에 `sh:minCount 1` |
| `class_used_as_part` 정의 클래스 | 대상 `cls` 클래스, `Inverse(edge)` 경로에 `sh:minCount 1` |

shape id는 `astrea-<kind>-<name>` 형태이며, shape IRI는
`naming.rdf_node_shape`과 같은 규칙으로 만든다. 만든 shape은
`build/shapes.ttl`에 쓰지 않는다. `reason` 실행 때만 생성해
pySHACL로 검증한다.

## 무엇을 비교하는가

`shacl:astrea:<id>` 검사는 shape마다 두 집합이 같은지를 본다.

- pySHACL이 유도 shape으로 가리킨 focus 노드(`astrea.focus_keys`,
  `sh:sourceShape` 기준).
- shape이 가리켜야 할 노드(`astrea.expected_violations`). shape
  자체가 아니라 그래프와 SQL 정의 클래스 멤버십에서 계산한다.

두 집합이 같으면 pass, 다르면 fail이다. 다르면 어느 쪽에만
있는지를 건수로 보고한다. Astrea 불일치는 `shacl:<id>` 판정을
바꾸지 않는다.

## Astrea-KG 데이터셋 주의

Astrea의 매핑 데이터셋(Astrea-KG)은 CC BY-NC-SA 4.0이다. SXC는
그 데이터셋을 가져다 쓰지 않는다. 매핑 아이디어만 참고해 자체
SPARQL CONSTRUCT 상당의 Python 코드로 다시 구현했다. 이 문서와
`astrea.py` 모듈 문서에 그 경계를 적어 두었다.

## 한계

- 유도 shape은 온톨로지가 말하는 제약만 옮긴다. `[[shapes]]`에
  손으로 쓴 규칙은 옮기지 않는다.
- `contains_class` 정의 클래스는 closure 테이블이 있을 때만 SQL
  멤버십을 읽는다. closure 테이블이 없으면 해당 shape의 기대
  위반 집합이 비어, pySHACL도 같은 빈 집합을 가리킬 때만 pass한다.
- pySHACL이 이 VM에 없으면 모든 shape이 `not_run`이다.
  유도 shape이 shacl-shacl 구문 사전 검사를 통과하지 못하면
  모든 shape이 `not_run`이다.
