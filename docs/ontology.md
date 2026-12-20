# 위키 관계 검색

각 워크스페이스의 `wiki/*.md` 첫 줄부터 YAML 머리말을 작성합니다.
서버가 요청마다 이 메타데이터를 읽으므로 관계 검색에는 별도 색인 갱신이 필요 없습니다.
일반 전문 검색과 링크 조회에는 기존 Source Graph가 필요합니다.

```yaml
---
ontology:
  id: expr-enable
  type: Expression
  label: 가능하게 합니다
  aliases: [가능하게 하다, enable]
  used_in: [domain-development]
  has_issue: [issue-nominalization]
  related_to: [expr-install-perform]
---
```

각 대상도 별도 페이지에 등록합니다. ID는 영문 소문자·숫자와 하이픈을 사용합니다.
`Domain`은 `domain-`, `Issue`는 `issue-`, `Expression`은 `expr-`로 시작합니다.
ID, type, label은 필수입니다. 머리말은 32 KiB 이내로 유지합니다.
표현에서 분야로는 `used_in`, 문제 유형으로는 `has_issue`, 다른 표현으로는 `related_to`를 씁니다.
`related_to`는 한쪽에만 기록하며 양방향에서 검색됩니다. 결과의 from과 to는 기록한 방향을 유지합니다.

## 조회

`search_markdown_relations(root_id="korean-expression-guide", query="enable", relation="has_issue")`

정확한 ID가 우선이며 그 외에는 ID·이름·별칭을 대소문자 구분 없이 부분 검색합니다.
`direction`은 `incoming`, `outgoing`, `both`(기본) 중 하나입니다. 관계를 생략하면 모든 유형을 조회합니다.
`matches`는 일치한 노드, `results`는 한 단계 연결된 관계입니다. 각 목록은 기본 50개, 최대 200개입니다.
`truncated`가 참이면 ID나 관계로 범위를 좁히세요. 반환된 `page`를 `read_markdown`의 `relative_path`에 넣어 조건과 예외를 확인하세요.

## JSON 내보내기

서버는 파일을 쓰지 않습니다. 로컬 편집 환경에서 패키지를 설치하고 다음 명령을 실행합니다.

```powershell
markdown-ontology ../korean-expression-guide
markdown-ontology ../korean-expression-guide --check
markdown-ontology ../korean-expression-guide --watch
```

기본 명령은 유효성을 확인한 뒤 `ontology/graph.json`을 교체합니다. `--check`는 파일이 다르면 실패합니다.
`--watch`는 실행 중 2초마다 문서 변경을 감지합니다. 잘못된 관계가 있으면 기존 파일을 유지합니다.
Ctrl+C로 종료합니다. 문서 본문의 일반 링크는 별도로 관리합니다.
