# ELK 라우팅 (v0.48.0)

ELK(https://github.com/liveontologies/elk-reasoner, Apache-2.0)는 OWL 2 EL
프로파일 전용 추론기다. 큰 EL 계층을 HermiT의 tableau 탐색보다 훨씬 빨리
분류한다. SXC는 HermiT를 교체하지 않는다. ELK는 두 번째 추론기(oracle)로,
HermiT의 답과 대조하는 용도다.

## 프로파일 판별

`owl_profile.detect_profile`은 설정만 보고 온톨로지의 프로파일을 정한다
(OWL 2 Profiles, https://www.w3.org/TR/owl2-profiles/).

- EL을 막는 것은 두 가지뿐이다. `ontology.no_children`의 여집합 공리
  (`not (edge some Thing)`)과 `has_parent`·`class_used_as_part` 정의
  클래스의 `Inverse(edge)`이다. 둘 다 OWL 2 EL이 금지한다.
- 그 외의 생성 공리(subclass, 서로소, 존재 제한, 추이적 폐포 프로퍼티와
  그 하위 프로퍼티, domain/range)는 EL 안에 들어간다.
- EL이 아니면 프로파일은 DL이다. QL·RL 라벨은 붙이지 않는다. 생성 공리가
  그 프로파일들을 겨냥해 만들어진 것이 아니기 때문이다.

`owl_profile.route`는 EL이면 주 추론기를 ELK, 대조를 HermiT로 정하고,
DL이면 HermiT만 쓴다.

## ELK 어댑터 (실도구, v0.53.0)

v0.48.0의 어댑터는 존재하지 않는 래퍼 계약(`classify <file>` +
`subclass` 줄)을 가정했고 스텁으로만 검증됐다. v0.53.0부터는 실제
ELK 0.6.0 CLI를 쓴다. CI integration 잡이 공식 릴리스 zip을 받아
SHA-256을 검증한 뒤 `SXC_ELK_JAR`로 가리키고, 실제 분류 테스트가
skip 없이 돈다.

- 실행 파일: `SXC_ELK_JAR`(절대 경로의 `elk.jar`, `java -jar <jar>`,
  Java는 `SXC_JAVA`나 PATH) 또는 ELK CLI 인자를 받는 PATH의 `elk`.
  상대 경로 jar는 거부한다.
- 입력: ELK CLI는 OWL functional syntax만 읽는다(RDF/XML 불가).
  `elk.functional_text`가 HermiT용으로 만드는 것과 같은 공리(subclass,
  서로소, 추이적 폐포 프로퍼티와 edge 하위 프로퍼티, domain/range,
  EL 정의 클래스, 전체 ABox)를 전체 IRI functional syntax로 내보낸다.
  접두사 이름은 `node/` 네임스페이스를 담을 수 없어 쓰지 않는다.
- 호출: `java -jar elk.jar -i ontology.ofn -c -q -o taxonomy.ofn`.
  분류 결과 파일은 직접 부모만 나열하므로, 어댑터가 `SubClassOf`와
  `EquivalentClasses` 그룹의 도달 가능성 폐포를 계산한다.
  `owl:Nothing`과 동등한 클래스는 unsatisfiable로, `owl:Thing`과
  `owl:Nothing`이 동등하면 온톨로지 자체가 inconsistent로 보고한다.
  파싱할 수 없는 줄은 fail-closed로 error다.
- 없거나, 0이 아닌 종료 코드, 타임아웃, 결과 파일 없음은
  `not_run`/`error`다.

## reason 단계 배선

`sxc.py reason --elk`로 켠다. EL 온톨로지일 때만 `owl:elk` 검사가
생긴다. 검사는 ELK가 돌고 온톨로지가 consistent하다고 판정하면
pass이며, 주장한 subclass 공리 밖에 ELK가 추론한 subsumption과
unsatisfiable 클래스 수를 detail에 적는다. ELK가 inconsistent라고
판정하면 검사는 fail이다. DL 온톨로지에서는 검사 없이 not_proven
한 줄만 남는다. ELK가 없어도 `owl:elk`는 `not_run`이다.
HermiT 판정은 ELK 때문에 바뀌지 않는다.
