# OOPS! 설계 검사 (v0.48.0)

OOPS!(OntOlogy Pitfall Scanner!, https://oops.linkeddata.es)는 OWL
온톨로지의 모델링 함정 41종을 자동으로 찾는 도구다. 논문은
Poveda-Villalón et al., International Journal on Semantic Web and
Information Systems 10(2), 2014 (DOI 10.4018/ijswis.2014040102)이다.
카탈로그는 https://oops.linkeddata.es/catalogue.jsp에 있다.

HermiT는 일관성을 증명하고 pySHACL은 데이터가 규칙을 따르는지
증명하지만, 어느 쪽도 모델링 실수를 잡지 못한다. 같은 개념을 두
클래스로 나눈 것, 서로소 선언의 누락, 역방향으로 선언한 inverse가
대표적이다. OOPS! 검사는 릴리스 전에 이런 실수를 잡는 용도다.

## REST API

공개 서비스는 `https://oops.linkeddata.es/rest`에 HTTP POST로 받는다.
본문은 XML이다.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<OOPSRequest>
  <OntologyContent><![CDATA[ ... RDF/OWL ... ]]></OntologyContent>
  <Pitfalls>2,3,4,5,6,7,8,10,11,12,13,19,20,21,22,24,25,26,27,28,29</Pitfalls>
  <OutputFormat>XML</OutputFormat>
</OOPSRequest>
```

자세한 형식은 https://oops.linkeddata.es/webservice.html에 있다.
응답은 XML/RDF이며 릴리스마다 원소 모양이 달라질 수 있어, 어댑터
(`oops.py`)는 `Pitfall`로 끝나는 원소를 찾아 코드·이름·심각도·영향
받은 원소를 읽는 best-effort 파싱을 한다.

## SXC 배선

`sxc.py reason --oops`로 켠다. 생성한 온톨로지를 서비스에 업로드하므로,
이 플래그는 업로드가 허용될 때만 쓴다. 자체 호스팅한 OOPS!는
`SXC_OOPS_ENDPOINT`로 가리킨다.

- 찾은 함정마다 `oops:<code>` 검사가 생긴다. Critical이면 fail,
  Important/Minor이면 pass이지만 목록에는 남는다.
- 함정이 없으면 `oops:scan`이 pass다.
- 서비스에 닿지 않거나 응답을 읽을 수 없으면 `oops:scan`만 `not_run`이고
  다른 검사는 바뀌지 않는다.

## SXC 관심사 매핑 (일부)

| OOPS! 코드 | SXC 관심사 | 뜻 |
|---|---|---|
| P02 | ontology.classes | 동의어를 별개 클래스로 만듦 |
| P04 | ontology.hierarchy | 연결되지 않은 온톨로지 원소 |
| P05 | ontology.defined | 잘못된 inverse 관계 |
| P06 | ontology.hierarchy | 계층의 순환 |
| P08 | ontology | 어노테이션 누락 |
| P10 | ontology.classes | 서로소 선언 누락 |
| P11 | ontology.hierarchy | edge 프로퍼티의 domain/range 누락 |
| P13 | ontology.defined | inverse 관계 누락 |
| P19 | ontology.hierarchy | edge 프로퍼티의 다중 domain/range |

매핑에 없는 코드는 OOPS! 이름 그대로 보고되고 숨겨지지 않는다.

## 라이선스

OOPS!는 무료 공개 웹 서비스다. 소스는
https://github.com/oeg-upm/OOPS에 있으나, v0.48.0 시점에 라이선스를
저장소에서 직접 확인하지 못했으므로 이 문서는 라이선스를 적지 않는다.
자체 호스팅 전에 해당 저장소의 LICENSE를 확인한다.
