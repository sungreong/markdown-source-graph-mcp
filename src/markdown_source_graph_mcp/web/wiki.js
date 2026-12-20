'use strict';

const wikiTypes = {Expression:'표현', Domain:'분야', Issue:'문제 유형'};
const wikiState = {graphs:[], id:'', previous:[]};

function loadWiki() {
  $('wiki-body').hidden = true;
  message('wiki-status','위키 항목을 불러오는 중입니다…');
  return request('wiki','./api/wiki',{},data => {
    wikiState.graphs = data.graphs;
    const warning = data.errors.length ? data.errors.join(', ') + '의 위키 메타데이터를 확인하세요.' : '';
    if (!data.graphs.length) {
      message('wiki-status', warning || '연결된 위키가 없습니다. wiki 폴더에 관계 정보가 있는 문서를 추가하세요.');
      return;
    }
    const selected = $('wiki-root').value;
    $('wiki-root').replaceChildren(...data.graphs.map(g => new Option(g.root_id,g.root_id)));
    if (data.graphs.some(g => g.root_id === selected)) $('wiki-root').value = selected;
    wikiState.warning = warning;
    $('wiki-body').hidden = false;
    renderWiki();
  }, () => message('wiki-status','위키를 불러오지 못했습니다. 서버 연결을 확인한 뒤 새로고침하세요.'));
}

function renderWiki() {
  const graph = wikiState.graphs.find(g => g.root_id === $('wiki-root').value);
  if (!graph) return;
  const nodes = new Map(graph.nodes.map(n => [n.id,n]));
  const query = $('wiki-query').value.trim().toLowerCase();
  const kind = $('wiki-type').value;
  const items = graph.nodes.filter(n => (!kind || n.type === kind) &&
    [n.label,n.id,...n.aliases].some(s => s.toLowerCase().includes(query)))
    .sort((a,b) => Object.keys(wikiTypes).indexOf(a.type) - Object.keys(wikiTypes).indexOf(b.type));
  message('wiki-status', '항목 ' + num(nodes.size) + '개 · 관계 ' + num(graph.edges.length) +
    '개　' + (wikiState.warning || '연결된 항목을 선택해 다음 관계를 살펴보세요.'));
  const active = items.find(n => n.id === wikiState.id) || items[0];
  wikiState.id = active?.id || '';
  const tag = n => '<span class="node-type ' + n.type + '">' + wikiTypes[n.type] + '</span>';
  const button = (n, link=false) => '<button data-node="' + escapeHtml(n.id) +
    '" aria-pressed="' + (n === active) + '">' + tag(n) + '<span>' + escapeHtml(n.label) +
    '</span>' + (link ? icon('arrow') : '') + '</button>';
  $('wiki-count').textContent = '항목 ' + num(items.length) + '개';
  $('wiki-items').innerHTML = items.map(n => button(n)).join('') ||
    '<button data-clear="true">검색 조건 지우기</button>';
  const panel = $('wiki-detail');
  if (!active) {
    panel.innerHTML = empty('일치하는 항목이 없습니다. 유형을 바꾸거나 더 짧은 단어를 입력하세요.');
    return;
  }
  const groups = new Map();
  for (const edge of graph.edges) {
    if (edge.from !== active.id && edge.to !== active.id) continue;
    const other = nodes.get(edge.from === active.id ? edge.to : edge.from);
    const title = edge.relation === 'related_to' ? '관련 표현' :
      edge.relation === 'has_issue' ? (active.type === 'Issue' ? '이 유형의 표현' : '문제 유형') :
      (active.type === 'Domain' ? '이 분야의 표현' : '사용 분야');
    if (!groups.has(title)) groups.set(title,[]);
    groups.get(title).push(other);
  }
  panel.innerHTML = '<div class="line">' + tag(active) +
    (wikiState.previous.length ? '<button data-previous="true">← 이전 항목</button>' : '') +
    '</div><h2 tabindex="-1">' + escapeHtml(active.label) + '</h2><p>' +
    active.aliases.map(escapeHtml).join(' · ') + '</p><div class="node-path"><code>' +
    escapeHtml(active.page) + '</code><button class="copy" title="경로 복사" aria-label="경로 복사" data-text="' +
    escapeHtml(active.page) + '">' + icon('copy') + '</button></div>' +
    ([...groups].map(([title,list]) => '<h3>' + title + ' · ' + list.length + '</h3>' +
      list.map(n => button(n,true)).join('')).join('') || empty('연결된 항목이 없습니다.'));
}

function initWiki() {
  $('wiki-query').oninput = $('wiki-root').onchange = $('wiki-type').onchange = () => {
    wikiState.previous = [];
    renderWiki();
  };
  $('wiki-body').addEventListener('click',event => {
    const target = event.target.closest('button');
    if (!target || target.dataset.text) return;
    const fromDetail = $('wiki-detail').contains(target);
    if (target.dataset.previous) {
      const prev = wikiState.previous.pop();
      $('wiki-query').value = prev.query;
      $('wiki-type').value = prev.type;
      wikiState.id = prev.id;
    } else {
      if (fromDetail) wikiState.previous.push({
        id:wikiState.id, query:$('wiki-query').value, type:$('wiki-type').value
      });
      else wikiState.previous = [];
      if (fromDetail || target.dataset.clear) $('wiki-query').value = $('wiki-type').value = '';
      wikiState.id = target.dataset.node || '';
    }
    renderWiki();
    const item = document.querySelector('#wiki-items [aria-pressed="true"]');
    if (item) item.scrollIntoView({block:'nearest'});
    const heading = document.querySelector('#wiki-detail h2');
    if (target.dataset.clear) $('wiki-query').focus();
    else if (fromDetail || matchMedia('(max-width:760px)').matches) heading?.focus();
    else item?.focus();
  });
}
