# owlrl RL 오라클 (v0.50.0)

owlrl(https://github.com/RDFLib/owl-rl, W3C Software and Document
Notice and License)은 OWL 2 RL 규칙을 전방향 체이닝으로 닫는
Python 라이브러리다. pySHACL이 RDFLib 기반이라 같은 스택에서
동작한다. SXC는 owlrl을 번들로 제공하지 않으며, 런타임 의존성으로
추가하지도 않는다. 이 문서는 `reason --owlrl`이 owlrl을 어떻게
쓰는지를 적는다.

## 라이선스

owlrl의 `LICENSE.txt`를 GitHub에서 직접 확인했다. W3C Software
and Document Notice and License다. 확인한 날짜와 내용은
`docs/references.md`의 owlrl 항목에 적어 두었다.

## 왜 필요한가

온톨로지가 어떤 OWL 2 프로파일에 속하는지를 SXC는 지금까지
구문만으로 판정했고(`owl_profile`), 그 판정을 독립 구현으로
확인하지 않았다(한계 (e)). `--owlrl`은 RL 온톨로지에 대해
owlrl을 두 번째 오라클로 쓴다. EL 온톨로지는 ELK가, DL
온톨로지는 HermiT가 맡고, RL 온톨로지는 HermiT가 1차 추론기,
owlrl이 대조 오라클이다.

## 프로파일 판정

v0.50.0에서 `owl_profile.detect_profile`은 RL을 판정한다.

- EL: 역방향 프로퍼티도, 여집합도 쓰지 않을 때.
- RL: EL이 아니면서 정의 클래스(`defined`)가 없을 때. 정의
  클래스마다 `EquivalentClasses` 정의가 존재 제한을 상위 클래스
  위치에 두는데, RL은 그것을 허용하지 않는다. 반면 `no_children`
  의 여집합 공리(`C SubClassOf not (edge some Thing)`)는 RL에서
  허용된다. 역방향 프로퍼티, 전이 프로퍼티, 도메인·레인지는 모두
  RL에서 허용된다.
- DL: 그 외.

`owl_profile.route`는 RL 온톨로지에 `primary: hermit`,
`owlrl_applicable: true`를 돌려준다.

## 무엇을 비교하는가

`owl:owlrl` 검사는 RL 온톨로지에 대해서만 실행된다.

1. 온톨로지 데이터 그래프(`rdf_ontology.data_graph`)에 TBox
   트리플(`rdf_ontology.tbox_triples`: 클래스 ⊑ 노드 클래스,
   edge ⊑ closure, closure 전이성, edge 도메인·레인지)을 더한다.
2. owlrl로 닫고(`owlrl.closure`), 새로 추론된 노드 클래스
   타이핑(`owlrl.inferred_types`)을 모은다.
3. 단언된 서브클래스 공리가 함의하는 타이핑 — 온톨로지
   클래스를 단언한 노드 — 과 비교한다(`owlrl.compare_types`).

두 집합이 같으면 pass, 다르면 fail이다. owlrl은 정의 클래스
멤버십을 검사하지 않는다. 정의 클래스는 RL 바깥이라서, 그
멤버십은 HermiT와 SQL 정의가 맡는다. owlrl 불일치는 HermiT
판정을 바꾸지 않는다.

## owlrl 체이닝의 주의점

owlrl의 원시 체이닝은 공리 트리플(모든 데이터타입 선언, 모든
항의 `owl:sameAs` 자기 자신)을 함께 물질화한다.
`owlrl.closure`는 그래프에 이미 있는 주어를 가진 트리플만
남겨, 그 공리 트리플이 비교에 새지 않게 한다.

## 검증 상태

owlrl 7.6.2를 `/tmp` venv에 설치해 실제 검증했다
(`pip install owlrl==7.6.2 rdflib==7.6.0`, `tests/test_v0500_upgrades.py`의
`OwlrlTest`). 서브클래스 추론이 실제로 동작하고, 공리 트리플이
걸러지는 것을 확인했다. 데모 설정에 대한 전체 `reason --owlrl`
실행은 데이터베이스가 없어 아직 돌리지 못했다.
