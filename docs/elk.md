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

## ELK 어댑터

ELK 프로젝트는 안정된 분류 CLI를 제공하지 않으므로, 어댑터(`elk.py`)는
얇은 래퍼와 주고받는 계약을 정한다.

- 실행 파일: `SXC_ELK_JAR`(절대 경로의 jar, `java -jar <jar>`) 또는 PATH의
  `elk` 명령.
- 호출: `<exe> classify <ontology.owl>`. 래퍼는 추론한 subsumption마다
  `subclass <sub> <super>` 한 줄을 stdout에 찍고 종료 코드 0으로
  끝나야 한다. 다른 출력(진행 로그 등)은 무시한다.
- 없거나, 0이 아닌 종료 코드, 타임아웃, 파싱 실패는 `not_run`/`error`다.
  판정을 바꾸지 않는다.

래퍼를 직접 만들 때는 ELK의 OWL API를 써서 온톨로지를 읽고 분류한 뒤
위 형식으로 찍으면 된다. ELK jar 자체는 사용자가 공식 릴리스에서 받아
체크섬을 확인한 뒤 둔다.

## reason 단계 배선

`sxc.py reason --elk`로 켠다. EL 온톨로지일 때만 `owl:elk` 검사가
생긴다. 검사는 ELK가 돌았을 때 pass이며, 주장한 subclass 공리 밖에
ELK가 추론한 subsumption을 detail에 적는다. DL 온톨로지에서는 검사
없이 not_proven 한 줄만 남는다. ELK가 없어도 `owl:elk`는 `not_run`이다.
HermiT 판정은 ELK 때문에 바뀌지 않는다.
