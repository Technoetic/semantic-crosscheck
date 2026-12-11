# ROBOT 대조 (v0.50.0)

ROBOT(ROBOT is an OBO Tool, https://github.com/ontodev/robot, BSD
3-Clause)은 OWL 온톨로지 개발의 기준 CLI다. SXC는 ROBOT을 번들로
제공하지 않는다. 이 문서는 `sxc.py robot` 진단 단계가 ROBOT을 어떻게
쓰는지, 무엇을 보장하고 무엇을 보장하지 않는지를 적는다.

## 왜 필요한가

`reason` 단계는 하나의 설정 파일에서 만든 계층끼리 비교한다. 두
설정이 같은 오류를 공유하면 그 오류는 어느 비교에도 걸리지 않는다
(한계 (a)). `robot` 단계는 두 번째 설정 파일이 만드는 온톨로지를
ROBOT으로 대조해, 공유 오류를 두 파일 사이의 차이로 드러낸다. 같은
방식으로, `owl_profile`이 구문만으로 판정한 OWL 2 프로파일을 ROBOT의
독립 구현으로 확인하고(한계 (e)), 파이프라인 자체의 SPARQL 규칙을
ROBOT의 `verify`로 두 번째로 실행한다.

## 무엇을 비교하는가

- `robot:diff` — `--config`와 `--other-config`가 같은 데이터베이스
  위에서 만드는 온톨로지를 `robot diff --format plain`으로 대조한다.
  두 온톨로지가 공리 단위로 같으면 pass, 다르면 fail이다. 다르면 한쪽
  에만 있는 공리를 건수와 함께 보고한다(상세에는 처음 10개까지).
  두 파일이 같다고 해서 설정이 옳다는 뜻은 아니다. 둘이 동의한다는
  뜻일 뿐이다.
- `robot:profile` — 만든 온톨로지를 `robot validate-profile`로
  검사한다. 기본값 `auto`는 `owl_profile.detect_profile`이 판정한
  프로파일(EL, RL 또는 DL)을 쓰고, `--profile EL|QL|RL|DL`로 바꿀 수
  있다. 프로파일에 맞으면 pass, 아니면 fail이며, 위반 공리의 건수와
  처음 10개를 보고한다.
- `robot:verify` — `--verify-queries`로 준 SPARQL 규칙 파일 또는
  디렉터리를 `robot verify`로 실행한다. 모든 규칙이 통과하면 pass,
  하나라도 실패하면 fail이다. 규칙별 결과 파일은 이름만 기록한다.
  그 파일의 내용은 해석하지 않으므로, 실패한 실행은 어떤 공리가
  규칙을 어겼는지가 아니라 종료 상태만 보고한다.

## 필요한 것

- ROBOT 실행 파일: `SXC_ROBOT` 환경 변수나 PATH의 `robot` 명령.
  없으면 모든 검사가 `not_run`(`robot_unavailable`)이다.
- `--other-config FILE`: 두 번째 설정 파일. 반드시 존재하는
  파일이어야 하며, 없으면 단계가 설정 오류로 끝난다. 두 설정 중
  어느 하나에 `[ontology]` 절이 없어도 `robot:diff`는
  `not_run`이다.
- Java 11 이상(ROBOT 요구 사항).

## 스냅샷과 오류

두 온톨로지는 같은 읽기 전용 데이터베이스 스냅샷에서 저장한다.
그 사이 테이블이 바뀌면 그 차이도 보고되며, 조용히 버려지지 않는다.
ROBOT이 0이 아닌 코드로 끝나면 해당 검사는 `error`이며, 상세에는
종료 상태만 남는다. `robot verify`만 예외다. 결과 파일이 쓰인
비(非)0 종료는 규칙 실패(`passed` False)이지 도구 오류가 아니다.
이 단계는 진단 단계다. 검사는 기본 `report` 판정에 들어가지 않는다.

## 검증 상태

ROBOT CLI가 이 VM에 없어, 어댑터와 단계는 스텁 러너로만
검증했다(`tests/test_v0500_upgrades.py`). 실제 ROBOT으로 돌리는
검증은 아직 남아 있다. `robot diff`의 plain 보고서 형식은
https://robot.obolibrary.org/examples/release-diff.txt 의 예시로
확인했다.
