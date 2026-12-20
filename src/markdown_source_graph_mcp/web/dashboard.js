'use strict';

const $ = id => document.getElementById(id);
const nav = [...document.querySelectorAll('nav a')];
const names = {
  list_markdown_roots:'워크스페이스 목록', search_markdown:'워크스페이스 검색',
  search_all_markdown:'전체 검색', dashboard_search:'대시보드 검색',
  read_markdown:'문서 읽기', get_markdown_links:'연결 문서 확인',
  search_markdown_relations:'위키 관계 검색',
  find_relevant_markdown_roots:'관련 공간 찾기', get_source_graph_status:'인덱스 확인',
  refresh_markdown_root:'캐시 갱신',
};
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g,
  char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
const icon = name => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const num = n => Number(n || 0).toLocaleString('ko-KR');
const date = value => value ? new Date(value).toLocaleString('ko-KR',{
  month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'
}) : '기록 없음';
const empty = text => `<div class="empty">${escapeHtml(text)}</div>`;
const badge = (text, kind='') => `<span class="badge ${kind}">${escapeHtml(text)}</span>`;
const state = {tab:'', roots:[], prompts:null, tools:null, paused:false, search:null, activity:1, patterns:1};
const pending = new Map();

function message(id, text='') {
  $(id).hidden = !text;
  $(id).textContent = text;
}

function cancel(key) {
  pending.get(key)?.abort();
  pending.delete(key);
}

async function request(key, path, params, render, onError) {
  cancel(key);
  const controller = new AbortController();
  pending.set(key, controller);
  try {
    const response = await fetch(path + '?' + new URLSearchParams(params), {
      signal:controller.signal, cache:'no-store'
    });
    const data = await response.json();
    if (!response.ok && !(key === 'health' && response.status === 503)) {
      throw new Error(data.error || 'HTTP ' + response.status);
    }
    if (!controller.signal.aborted) render(data);
  } catch (error) {
    if (!controller.signal.aborted) onError(error);
  } finally {
    if (pending.get(key) === controller) pending.delete(key);
  }
}

function options(id, items, selected=$(id).value) {
  const el = $(id);
  const key = JSON.stringify([items, selected]);
  if (el.dataset.key === key && el.value === selected) return;
  el.dataset.key = key;
  el.length = 1;
  for (const [value, label] of items) el.add(new Option(label, value));
  // Preserve explicit scope even if a mount disappears.
  if (selected && !items.some(([value]) => value === selected)) {
    el.add(new Option(selected + ' (사용 불가)', selected));
  }
  el.value = selected;
}

function rootStatus(root) {
  if (!root.mounted || !root.supported || !root.mps_index_present || root.source_error) return ['확인 필요','bad'];
  if (!root.cached) return ['첫 검색 대기','warn'];
  return root.stale ? ['갱신 대기','warn'] : ['정상',''];
}

function updateHealth(data) {
  const roots = data.roots ?? data.discovered_roots ?? (data.root ? [data.root] : []);
  state.roots = roots;
  const valid = roots.filter(r => rootStatus(r)[1] !== 'bad');
  const cached = valid.filter(r => r.cached && !r.stale);
  const sum = (list,key) => list.reduce((n,r) => n + Number(r[key] || 0), 0);
  $('health').className = data.status === 'ok' ? 'ok' : 'bad';
  $('health').textContent = {ok:'정상 연결',degraded:'일부 연결 실패',error:'연결 실패'}[data.status] || '상태 확인 필요';
  $('mode').textContent = (data.mode || 'local').toUpperCase() + ' · 읽기 전용';
  $('updated').textContent = new Date().toLocaleTimeString('ko-KR');
  message('alert', [data.error, data.action].filter(Boolean).join(' · '));
  $('docs').textContent = num(sum(valid,'source_documents'));
  $('roots').innerHTML = num(valid.length) + ' <span>/ ' + num(roots.length) + '</span>';
  $('roots-sub').textContent = roots.length === 0 ? '연결된 공간 없음' :
    (valid.length === roots.length ? '모든 공간 연결됨' : (roots.length - valid.length) + '개 공간 확인 필요');
  $('cached').textContent = num(sum(cached,'cached_documents'));
  $('cached-sub').textContent = cached.length === valid.length && valid.length ?
    '모든 캐시 최신 상태' : '다음 검색 시 자동 갱신';
  options('root', valid.map(r => [r.root_id,r.root_id]));
  renderSpaces();
  renderScopes();
}

function renderScopes() {
  const list = document.querySelector('.scope-list');
  if (!list) return;
  const roots = state.roots.filter(r => r.supported);
  const key = JSON.stringify([roots.map(r => r.root_id), $('root').value]);
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.innerHTML = roots.map(r => '<button data-root="' + escapeHtml(r.root_id) +
    '" aria-pressed="' + (r.root_id === $('root').value) + '">' + icon('workspaces') +
    escapeHtml(r.root_id) + '</button>').join('');
}

function renderSpaces() {
  const query = $('space-query').value.trim().toLowerCase();
  const roots = state.roots;
  const none = empty('표시할 워크스페이스가 없습니다.');
  const title = r => `<div class="row-title"><i class="tile">${icon('workspaces')}</i>
    <div><b title="${escapeHtml(r.root_id)}">${escapeHtml(r.root_id)}</b>
    <small>문서 ${num(r.source_documents)}개</small></div></div>`;
  const link = r => 'href="?tab=search&amp;root_id=' + encodeURIComponent(r.root_id) +
    '" data-root="' + escapeHtml(r.root_id) + '"';
  $('spaces').innerHTML = roots.slice(0,4).map(r => {
    const status = rootStatus(r);
    const tag = status[1] === 'bad' ? 'div' : 'a';
    return `<${tag} class="row" ${tag === 'a' ? link(r) : ''}>${title(r)}${badge(...status)}</${tag}>`;
  }).join('') || none;
  if (state.tab !== 'workspaces') return;
  $('space-list').innerHTML = roots.filter(r =>
    [r.root_id,r.public_path,r.description].join(' ').toLowerCase().includes(query)
  ).map(r => `<article>
    <div class="line">${title(r)}${badge(...rootStatus(r))}</div>
    <p>${escapeHtml(r.description)}</p><code>${escapeHtml(r.public_path)}</code>
    <small>캐시 ${num(r.cached_documents)}개 · 인덱스 ${date(r.source_updated_at)}</small>
    ${rootStatus(r)[1] === 'bad' ?
      `<p class="error">${escapeHtml(r.source_error || r.error || '마운트와 인덱스 형식을 확인하세요.')}</p>` :
      `<a ${link(r)}>이 공간에서 검색 →</a>`}
    </article>`).join('') || none;
}

function pager(kind, pagination) {
  const el = $(kind+'-pager');
  if (!pagination || !(pagination.pages > 1)) {
    el.replaceChildren();
    return;
  }
  const {page,pages} = pagination;
  const button = (n,label,extra='') => `<button data-page="${n}" data-kind="${kind}"
    ${n < 1 || n > pages ? 'disabled' : ''} ${extra}>${label}</button>`;
  const start = Math.max(1, Math.min(page-2, pages-4));
  let html = button(page-1,'‹','aria-label="이전 페이지"');
  for (let i=start; i<=Math.min(pages,start+4); i++) {
    html += button(i,i,i === page ? 'aria-current="page"' : '');
  }
  el.innerHTML = html + button(page+1,'›','aria-label="다음 페이지"');
}

function resultLabel(call) {
  const result = call.result || {};
  if (call.error) return call.error;
  for (const [key,label] of Object.entries({
    result_count:'개 결과', item_count:'개 항목', total_lines:'줄 문서', candidate_count:'개 후보'
  })) {
    if (result[key] != null) return num(result[key]) + label;
  }
  return '완료';
}

function renderActivity(data) {
  const {calls,summary:s} = data;
  const count = s.total_calls;
  $('calls').textContent = data.enabled ? num(count) : '—';
  $('calls-sub').textContent = !data.enabled ? '기록 비활성화' : count ? '최근 ' + date(s.last_called_at) : '아직 호출 없음';
  $('latency').innerHTML = s.average_duration_ms == null ? '—' :
    s.average_duration_ms >= 1000 ? num(Math.round(s.average_duration_ms / 100) / 10)+' <span>초</span>' :
    num(Math.round(s.average_duration_ms))+' <span>ms</span>';
  $('latency-sub').textContent = data.enabled ? '실패 ' + num(s.error_calls) + '건' : '기록 비활성화';
  const status = c => c.status === 'success' ? badge('성공') : badge('실패','bad');
  const label = c => escapeHtml(names[c.tool] || c.tool);
  const detail = c => escapeHtml(c.params.query || c.params.relative_path || resultLabel(c));
  const none = empty(data.enabled ? '표시할 사용 이력이 없습니다.' : '사용 이력 기록이 꺼져 있습니다.');
  if (state.tab === 'overview') {
    $('recent').innerHTML = calls.slice(0,4).map(c => `<div class="row">
      <div class="row-title"><div><b>${label(c)}</b><small>${detail(c)}</small></div></div>
      <time>${date(c.called_at)}</time>${status(c)}</div>`).join('') || none;
    return;
  }
  options('tool', (data.tools || []).map(t => [t,names[t] || t]));
  const open = new Set([...$('logs').querySelectorAll('details[open]')].map(d => d.id));
  $('logs').innerHTML = calls.map(c => `<details class="log" id="log-${c.id}" ${open.has('log-'+c.id)?'open':''}>
    <summary><b>${label(c)}</b><span class="truncate">${detail(c)}</span>
    <time>${date(c.called_at)}</time><span class="duration">${num(c.duration_ms)} ms</span>${status(c)}</summary>
    <code>${escapeHtml(c.tool)}</code> · ${escapeHtml(resultLabel(c))}
    <pre>${escapeHtml(JSON.stringify(c.params,null,2))}</pre></details>`).join('') || none;
  state.activity = data.pagination.page || 1;
  pager('activity',data.pagination);
}

function renderPatterns(data) {
  $('pattern-list').innerHTML = data.patterns.map(p => `<article>
    <div class="line"><h3>${escapeHtml(names[p.tool] || p.tool)}</h3><b>${num(p.uses)}회</b></div>
    <code>${escapeHtml(p.tool)}</code>
    <div class="params">${escapeHtml(JSON.stringify(p.params,null,2))}</div>
    <small>평균 ${num(p.average_duration_ms)} ms · 최근 ${date(p.last_used_at)}</small>
    </article>`).join('') || empty(data.enabled ? '일치하는 패턴이 없습니다.' : '사용 이력 기록이 꺼져 있습니다.');
  state.patterns = data.pagination.page || 1;
  pager('patterns',data.pagination);
}

function renderPrompts() {
  const prompts = state.prompts || [];
  const q = $('prompt-query').value.toLowerCase();
  const cat = $('category').value;
  $('prompt-list').innerHTML = prompts.filter(p => (!cat || p.category === cat) &&
    (p.title+' '+p.content).toLowerCase().includes(q)).map(p => `<article>
    <small>${escapeHtml(p.category)}</small><h3>${escapeHtml(p.title)}</h3>
    <p class="prompt-preview">${escapeHtml(p.content.replace(/^# .*|^```\w*/gm, '').trim().slice(0,180))}</p>
    <details><summary>전체 보기</summary><pre>${escapeHtml(p.content)}</pre></details>
    <div class="buttons"><button class="primary" data-prompt="${escapeHtml(p.id)}">${icon('copy')} 프롬프트 복사</button></div>
    </article>`).join('') || empty('표시할 프롬프트가 없습니다.');
}

function renderTools(data) {
  state.tools = data.tools;
  $('tool-list').innerHTML = data.tools.map(t => `<article>
    <div class="line"><h3>${escapeHtml(t.label)}</h3>
    <button class="copy" aria-label="도구 이름 복사" data-text="${escapeHtml(t.name)}">${icon('copy')}</button></div>
    <code>${escapeHtml(t.name)}</code><p>${escapeHtml(t.purpose)} ${escapeHtml(t.when)}</p>
    <div class="params">${escapeHtml(t.parameters.join(' · ') || '파라미터 없음')}</div>
    <small>반환값 · ${escapeHtml(t.returns)}</small></article>`).join('');
}
function highlight(text, query) {
  const terms = [...new Set(query.match(/[\p{L}\p{N}_]{2,}/gu) || [])].slice(0,24);
  if (!terms.length) return escapeHtml(text);
  const regex = new RegExp('('+terms.join('|')+')','giu');
  return String(text).split(regex).map((word,i) => i%2 ?
    '<mark>'+escapeHtml(word)+'</mark>' : escapeHtml(word)).join('');
}

function renderResults(data) {
  const p = data.pagination;
  if (state.search.page !== p.page) {
    state.search.page = p.page;
    setURL(true);
  }
  const errors = data.errors.map(e => e.root_id + ' · ' + e.error);
  message('search-error', errors.join(' / '));
  $('results').innerHTML = data.results.length ?
    `<div class="line"><b>${num(p.total)}개 결과 · ${p.page} / ${p.pages} 페이지 · 인덱스 미리보기</b>
      <button data-copy="link">${icon('copy')}검색 링크 복사</button></div>` +
    data.results.map(r => `<article class="result">
      <div class="line"><h3>${highlight(r.title || r.relative_path,data.query)}</h3>
        ${r.readable === false ? badge('원문 읽기 불가','warn') : ''}</div>
      <small>${escapeHtml(r.root_id)} · ${date(r.modified_at)}</small>
      <p>${highlight(r.excerpt || '미리보기가 없습니다.',data.query)}</p>
      <div class="line"><code>${escapeHtml(r.path)}</code>
        <button class="copy" aria-label="경로 복사" title="경로 복사" data-text="${escapeHtml(r.path)}">${icon('copy')}</button>
      </div></article>`).join('') :
    empty(errors.length ? '검색을 완료하지 못했습니다. 연결 상태를 확인하세요.' :
      '일치하는 문서가 없습니다. 두 글자 이상의 다른 키워드로 검색해 보세요.');
  pager('search',p);
}

function search() {
  cancel('search');
  pager('search');
  message('search-error');
  if (!state.search?.q) {
    $('results').innerHTML = '<div class="empty"><h2>어디에서 찾을까요?</h2>검색어를 입력하거나 검색할 공간을 먼저 선택하세요.<div class="scope-list"></div></div>';
    renderScopes();
    return;
  }
  $('results').innerHTML = empty('문서를 찾고 있습니다…');
  return request('search','./api/search',{...state.search,preview:'index'},renderResults,error => {
    $('results').innerHTML = empty('검색에 실패했습니다. ' + error.message);
  });
}

function loadView() {
  const tab = state.tab;
  const fail = error => message('failure','데이터를 불러오지 못했습니다. ' + error.message);
  const render = fn => data => {
    message('failure');
    fn(data);
  };
  if (tab === 'overview' || tab === 'activity') {
    const params = tab === 'overview' ? {page_size:5} : {
      page:state.activity, page_size:10, tool:$('tool').value,
      q:$('activity-query').value, status:$('status').value
    };
    return request('view','./api/activity',params,render(renderActivity),fail);
  }
  if (tab === 'patterns') {
    return request('view','./api/patterns',{
      page:state.patterns, page_size:8, q:$('patterns-query').value
    },render(renderPatterns),fail);
  }
  if (tab === 'prompts' && !state.prompts) {
    return request('view','./api/prompts',{},render(data => {
      state.prompts = data.prompts;
      const categories = [...new Set(data.prompts.map(p => p.category))];
      options('category',categories.map(c => [c,c]),new URLSearchParams(location.search).get('prompt_category') || '');
      renderPrompts();
    }),fail);
  }
  if (tab === 'tools' && !state.tools) return request('view','./api/tools',{},render(renderTools),fail);
}

async function refresh(manual=false) {
  if ($('refresh').disabled) return;
  $('refresh').disabled = true;
  try {
    const health = request('health','./healthz',{},updateHealth,error => {
      $('health').className = 'bad';
      $('health').textContent = '연결 실패';
      message('alert','마지막 상태를 표시합니다. 서버 연결을 확인하세요. ' + error.message);
    });
    if (manual && state.tab === 'wiki') await loadWiki();
    if (manual && ['tools','prompts'].includes(state.tab)) state[state.tab] = null;
    await Promise.all([health, manual && state.tab === 'search' ? search() : loadView()]);
  } finally {
    $('refresh').disabled = false;
  }
}

function setURL(replace=false) {
  const url = new URL(location.href);
  url.search = '';
  url.searchParams.set('tab',state.tab);
  if (state.tab === 'search') {
    for (const [key,value] of Object.entries(state.search || {})) {
      if (value && value !== 1 && !(key === 'sort_by' && value === 'relevance')) url.searchParams.set(key,value);
    }
  }
  if (state.tab === 'prompts' && $('category').value) url.searchParams.set('prompt_category',$('category').value);
  if (url.href !== location.href) history[replace ? 'replaceState' : 'pushState']({},'',url);
}

function menu(open) {
  $('nav').classList.toggle('open',open);
  $('menu').setAttribute('aria-expanded',String(open));
  $('menu').setAttribute('aria-label',open ? '메뉴 닫기' : '메뉴 열기');
}

let debounce;
function activate(tab, historyChange=false) {
  clearTimeout(debounce);
  cancel('view');
  cancel('wiki');
  cancel('search');
  menu(false);
  message('failure');
  const target = nav.find(a => a.dataset.tab === tab) || nav[0];
  state.tab = target.dataset.tab;
  $('current').textContent = target.textContent;
  document.title = target.textContent + ' · Markdown Knowledge Hub';
  for (const link of nav) {
    $(link.dataset.tab).hidden = link !== target;
    if (link === target) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  if (state.tab === 'search') {
    $('full-search').append($('search-form'));
    $('query').value = state.search?.q || '';
    $('sort').value = state.search?.sort_by || 'relevance';
    options('root',state.roots.filter(r => r.supported).map(r => [r.root_id,r.root_id]),state.search?.root_id || '');
  } else if (state.tab === 'overview') {
    $('quick-search').append($('search-form'));
    $('query').value = '';
    $('root').value = '';
    $('sort').value = 'relevance';
  }
  if (state.tab === 'workspaces') renderSpaces();
  if (state.tab === 'wiki') loadWiki();
  if (!historyChange) setURL();
  if (state.tab === 'search') search();
  window.scrollTo(0,0);
}

function restore() {
  const params = new URLSearchParams(location.search);
  const tab = params.get('tab') || (params.has('q') ? 'search' : 'overview');
  const page = Number(params.get('page'));
  if (tab === 'search') state.search = {
    q:(params.get('q') || '').trim(), root_id:params.get('root_id') || '',
    sort_by:params.get('sort_by') === 'recent' ? 'recent' : 'relevance',
    page:Number.isSafeInteger(page) && page > 0 ? page : 1
  };
  if (tab === 'prompts' && state.prompts) {
    $('category').value = params.get('prompt_category') || '';
    renderPrompts();
  }
  activate(tab,true);
}

let timer;
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    message('toast','클립보드에 복사했습니다.');
  } catch {
    message('toast','복사하지 못했습니다. 브라우저의 클립보드 권한을 확인하세요.');
  }
  clearTimeout(timer);
  timer = setTimeout(() => message('toast'),2400);
}

document.addEventListener('click',event => {
  const el = event.target.closest('a, button');
  if (!event.target.closest('aside')) menu(false);
  if (!el || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const action = el.dataset;
  if (action.tab || action.root) {
    event.preventDefault();
    if (action.root) state.search = {q:'',root_id:action.root,page:1,sort_by:'relevance'};
    activate(action.tab || 'search');
    loadView();
    if (state.tab === 'search') $('query').focus();
  } else if (action.page) {
    const page = Number(action.page);
    if (action.kind === 'search') {
      state.search.page = page;
      activate('search');
    } else {
      state[action.kind] = page;
      loadView();
      window.scrollTo(0,0);
    }
  } else if (action.prompt) copy(state.prompts.find(p => p.id === action.prompt).content);
  else if (action.text) copy(action.text);
  else if (action.copy) copy(action.copy === 'link' ? location.href : new URL('./mcp',location.href).href);
});

$('search-form').onsubmit = event => {
  event.preventDefault();
  const q = $('query').value.trim();
  if (!q) return $('query').focus();
  state.search = {q, root_id:$('root').value, sort_by:$('sort').value, page:1};
  activate('search');
};
for (const id of ['root','sort']) {
  $(id).onchange = () => {
    if ($('query').value.trim()) $('search-form').requestSubmit();
    else {
      state.search = {q:'',root_id:$('root').value,sort_by:$('sort').value,page:1};
      setURL(true);
      search();
    }
  };
}
for (const kind of ['activity','patterns']) {
  $(kind+'-query').oninput = () => {
    clearTimeout(debounce);
    cancel('view');
    state[kind] = 1;
    debounce = setTimeout(loadView,250);
  };
}
$('tool').onchange = $('status').onchange = () => {
  clearTimeout(debounce);
  state.activity = 1;
  loadView();
};
$('space-query').oninput = renderSpaces;
$('prompt-query').oninput = renderPrompts;
$('category').onchange = () => { renderPrompts(); setURL(true); };
$('menu').onclick = () => menu(!$('nav').classList.contains('open'));
$('refresh').onclick = () => refresh(true);
$('auto').onclick = () => {
  state.paused = !state.paused;
  $('auto').innerHTML = icon(state.paused ? 'play' : 'pause');
  $('auto').title = state.paused ? '자동 갱신 재개' : '자동 갱신 일시정지';
  $('auto').setAttribute('aria-label',$('auto').title);
  $('interval').textContent = state.paused ? '자동 갱신 일시정지됨' : '10초마다 자동 갱신';
  if (!state.paused) refresh();
};
document.addEventListener('keydown',event => {
  if (event.key === 'Escape' && $('nav').classList.contains('open')) {
    menu(false);
    $('menu').focus();
  }
  if (event.key !== '/' || event.target.matches('input,select,textarea') || event.metaKey || event.ctrlKey || event.altKey) return;
  event.preventDefault();
  if (state.tab === 'wiki') return $('wiki-query').focus();
  if (!['overview','search'].includes(state.tab)) activate('search');
  $('query').focus();
});
window.addEventListener('popstate',() => { restore(); loadView(); });
function poll() {
  const readingLog = state.tab === 'activity' && $('logs').contains(document.activeElement);
  if (!state.paused && !document.hidden && !pending.has('view') && !readingLog) refresh();
}
document.addEventListener('visibilitychange',poll);
initWiki();
restore();
refresh();
setInterval(poll,10000);
