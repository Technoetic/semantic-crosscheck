# ROBOT 대조 (v0.51.0)

ROBOT(ROBOT is an OBO Tool, https://github.com/ontodev/robot, BSD
3-Clause)은 OWL 온톨로지 개발의 기준 CLI다. SXC는 ROBOT을 번들로
제공하지 않는다. 이 문서는 `sxc.py robot` 진단 단계가 ROBOT을 어떻게
쓰는지, 무엇을 보장하고 무엇을 보장하지 않는지를 적는다.

## 왜 필요한가

`reason` 단계는 하나의 설정 파일에서 만든 계층끼리 비교한다. `robot`
단계에서는 독립적으로 작성한 두 번째 설정으로 온톨로지를 만들어
첫 번째 결과와 대조할 수 있다. 두 설정에 같은 오류가 있으면 이 비교로
찾을 수 없다. 첫 번째 온톨로지에는 OWL 2 프로파일 검사와 선택한
SPARQL 규칙 검사도 수행한다.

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
- `robot:extract` — `--extract-method BOT|TOP|STAR`를 주면 만든
  온톨로지의 클래스와 정의 클래스를 seed로 `robot extract` SLME
  모듈을 추출한다(0.54.0부터). 모듈이 비어 있지 않게 써지면 pass다.
  모듈의 entailment가 전체 온톨로지와 같은지는 해석하지 않는다.
  MIREOT는 lower/upper term 쌍이 필요해 감싸지 않는다.
- `robot:report` — `--report-fail-on ERROR|WARN|INFO|none`을 주면
  `robot report` OBO QC 쿼리를 실행한다(0.54.0부터). TSV를 파싱해
  레벨·규칙별 건수를 보고하고, 기준 레벨 이상의 위반이 있으면
  fail이다. 주어진 온톨로지에는 라벨·제목·라이선스가 없을 수 있어
  `missing_label` 같은 ERROR가 흔하다. 그 자체가 SXC 판정은 아니다.

## 필요한 것

- ROBOT 실행 파일: `SXC_ROBOT` 환경 변수나 PATH의 `robot` 명령.
  없으면 모든 검사가 `not_run`(`robot_unavailable`)이다.
- `--other-config FILE`: 두 번째 설정 파일. 반드시 존재하는
  파일이어야 하며, 없으면 단계가 설정 오류로 끝난다. 두 설정 중
  어느 하나에 `[ontology]` 절이 없어도 `robot:diff`는
  `not_run`이다.
- Java 11 이상(ROBOT 요구 사항).

## 스냅샷과 오류

두 그래프는 첫 번째 설정의 데이터베이스에서 한 번의 읽기 전용
`REPEATABLE READ` 트랜잭션으로 읽는다. 중간에 다른 연결이 커밋한
변경은 이번 비교에 섞이지 않는다. 두 설정 중 짧은 쪽의 문장 제한 시간을
적용하고, 트랜잭션을 끝낸 뒤 온톨로지를 저장하고 ROBOT을 실행한다.

`robot diff`가 정상 종료해도 보고서에 `Ontologies are identical`이
있거나 좌우 공리 수가 모두 0건으로 확인되어야 일치로 판정한다.
차이가 있으면 양쪽 헤더의 건수와 실제 행 수, 삭제·추가 기호를 확인한다.
보고서가 비었거나 잘렸거나 형식을 알 수 없으면 `error`
(`invalid_diff_report`)로 기록한다. 이 진단 단계는 기본 `report` 판정에
들어가지 않는다.

## 검증 상태

ROBOT 1.9.11의 실제 `diff` 명령으로 동일한 입력, 한쪽에만 차이가
있는 입력, 양쪽에 차이가 있는 입력을 확인했다. 불완전한 출력과
동시 변경은 `tests/test_robot_regression.py`에서 모의 실행으로 확인한다.
`tests/test_robot_cli.py`는 생성된 BOM 온톨로지를 실제 `validate-profile`과
`verify`로 확인한다. OWL 파일에 Owlready2 속성 별칭인 `python_name`의
주석 속성을 선언하고, OWL 2 DL 적합성과 간선이 있는 경우와 없는 경우의
SPARQL 결과를 대조한다.
