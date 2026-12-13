// 화면은 수집 서비스의 메모리 결과만 읽으며 인증키를 전달받지 않는다.
// 외부 데이터는 모두 textContent로 넣고 HTML로 해석하지 않는다.
const $ = (id) => document.getElementById(id);
const labels = {not_started: '수집 전', complete: '성공', partial: '부분 수집', failed: '실패', busy: '진행 중'};
function field(container, name, value) {
  const term = document.createElement('dt'); term.textContent = name;
  const description = document.createElement('dd'); description.textContent = value || '확인 필요';
  container.append(term, description);
  // 공고 원문이 길면 네 줄까지만 보여주고 펼칠 수 있게 한다.
  if ((value || '').length > 180) {
    description.classList.add('clamped');
    const more = document.createElement('button'); more.type = 'button'; more.className = 'more'; more.textContent = '더 보기';
    more.setAttribute('aria-expanded', 'false');
    more.addEventListener('click', () => { const open = description.classList.toggle('clamped') === false; more.textContent = open ? '접기' : '더 보기'; more.setAttribute('aria-expanded', String(open)); });
    description.after(more);
  }
}
function render(data) {
  const status = $('status'); status.textContent = labels[data.status] || '확인 필요'; status.className = `badge ${data.status || ''}`;
  $('message').textContent = data.message || data.notice || '';
  $('origin').textContent = data.origin === 'n8n_endpoint' ? '요청 경로: n8n용 경로 (호출자 인증 없음)' : data.origin === 'direct' ? '요청 경로: 웹 또는 API 직접 실행 (n8n 미경유)' : '';
  $('time').textContent = data.completed_at ? `수집 완료 시각: ${new Date(data.completed_at).toLocaleString('ko-KR', {timeZone: 'Asia/Seoul'})} (한국 시간)` : '';
  $('details').textContent = data.status === 'partial' ? '일부 수집 또는 저장·임베딩 단계에서 확인이 필요합니다.' : '';
  const db = data.database ? `DB 저장: ${data.database.status} ${data.database.message || ''}` : '';
  const queue = data.queue ? `큐 등록: ${data.queue.status} ${data.queue.message || ''}` : '';
  const idx = data.indexing ? `문서 처리: ${data.indexing.status} ${data.indexing.message || ''}` : '';
  $('saved').textContent = [db, queue, idx].filter(Boolean).join(' · ');
  const items = data.results || []; const total = data.result_count ?? items.length; $('count').textContent = total > items.length ? `${total}건 (앞 ${items.length}건 표시)` : `${total}건`;
  const container = $('results'); container.replaceChildren();
  if (!items.length) { const p = document.createElement('p'); p.className = 'muted'; p.textContent = '표시할 수집 결과가 없습니다.'; container.append(p); return; }
  for (const item of items) {
    const p = item.program, card = document.createElement('article'), title = document.createElement('h3'), dl = document.createElement('dl');
    card.className = 'card'; title.textContent = p.title || '사업명 확인 필요'; card.append(title);
    field(dl, '제공 기관', p.organization); field(dl, '지원 내용', p.benefit_description);
    field(dl, '지원 대상', p.target_description); field(dl, '신청 기간', p.application_period);
    field(dl, '데이터 수집 시각', p.collected_at); card.append(dl);
        const link = p.source_url && safeLink(p.source_url, '출처 링크 열기'); if (link) card.append(link);
    container.append(card);
  }
}
async function request(url, options) {
  try { const response = await fetch(url, options); const data = await response.json(); render(data); }
  catch (_) { render({status:'failed', message:'수집 서비스에 연결할 수 없습니다.', results:[]}); }
}
$('refresh').addEventListener('click', () => request('/ingestion/latest'));
$('collect').addEventListener('click', async () => { $('collect').disabled = true; $('status').textContent = '수집·큐 등록 중'; try { await request('/ingestion/direct', {method:'POST'}); await refreshJobs(); } finally { $('collect').disabled = false; } });
const jobLabels = {pending: '대기', retrying: '재시도 대기', processing: '처리 중',
  completed: '완료', failed: '실패', superseded: '이전 버전 건너뜀'};
async function refreshJobs() {
  try {
    const response = await fetch('/jobs/status'); const data = await response.json();
    if (!response.ok) throw new Error('큐 조회 실패');
    const counts = Object.entries(data.counts).map(([key, value]) => `${jobLabels[key] || key}: ${value}`).join(' · ') || '등록된 작업이 없습니다.';
    const outbox = data.outbox ? ` · 전달 대기: ${data.outbox.due_count}건` : '';
    $('jobs-message').textContent = counts + outbox + (data.delivery ? ' · ' + data.delivery.message : '');
    $('workers-message').textContent = data.workers.length ? `Worker 최근 갱신: ${data.workers.map(item => new Date(item.last_seen).toLocaleString('ko-KR', {timeZone: 'Asia/Seoul'})).join(', ')} (긴 작업 중 갱신이 늦을 수 있음)` : 'Worker의 갱신 기록이 없습니다.';
    if (data.relays) $('workers-message').textContent += data.relays.length ? ` · 전달기 최근 갱신: ${data.relays.map(item => new Date(item.last_seen).toLocaleString('ko-KR', {timeZone:'Asia/Seoul'})).join(', ')}` : ' · 전달기의 갱신 기록이 없습니다.';
    const container = $('jobs-results'); container.replaceChildren();
    for (const job of data.recent_jobs) {
      const card = document.createElement('article'), description = document.createElement('p');
      const status = job.status === 'pending' && job.attempts > 0 ? 'retrying' : job.status;
      description.textContent = `작업 #${job.id} · 사업 ID: ${job.source_id} · ${jobLabels[status] || status} · 시도 ${job.attempts}/${job.max_attempts}${job.outcome ? ' · 결과: ' + job.outcome : ''}${job.last_error ? ' · ' + job.last_error : ''}`;
      card.append(description);
      if (job.status === 'failed') {
        const button = document.createElement('button'); button.textContent = '실패 작업 재시도';
        button.addEventListener('click', async () => {
          button.disabled = true;
          try { const r = await fetch(`/jobs/${job.id}/retry`, {method: 'POST'}); if (!r.ok) throw new Error('재시도 실패'); await refreshJobs(); }
          catch (_) { $('jobs-message').textContent = '재시도할 수 없습니다. 현재 사업 버전과 큐 상태를 확인하세요.'; button.disabled = false; }
        });
        card.append(button);
      }
      container.append(card);
    }
  } catch (_) { $('jobs-message').textContent = '작업 큐 DB 상태를 확인할 수 없습니다.'; }
}
$('refresh-jobs').addEventListener('click', refreshJobs);
let jobsTimer = null;
function startOps() { request('/ingestion/latest'); refreshJobs(); jobsTimer = jobsTimer || setInterval(refreshJobs, 5000); }
function stopOps() { clearInterval(jobsTimer); jobsTimer = null; }

function renderDb(container, rows) {
  container.replaceChildren();
  if (!rows.length) { const p = document.createElement('p'); p.textContent = '표시할 사업이 없습니다.'; container.append(p); }
  for (const row of rows) {
    const program = row.program || row, article = document.createElement('article'), title = document.createElement('h3'), detail = document.createElement('p');
    title.textContent = program.title || '사업명 확인 필요';
    detail.textContent = `${program.organization || '담당 기관 확인 필요'}${row.status ? ' · 자격 추가 확인 필요' : ''}`;
    article.append(title, detail);
    const dl = document.createElement('dl');
    field(dl, '지원 내용', program.benefit_description); field(dl, '지원 대상', program.target_description);
    field(dl, '신청 기간', program.application_period);
    // 수집 시각은 운영 화면에서만 의미가 있다.
    if (container.closest('[data-view="admin"]')) { field(dl, '가져온 시각', program.imported_at); field(dl, '수집 시각', program.collected_at); }
    if (program.source_fields) field(dl, '선정 기준', program.source_fields.selection_criteria);
    if (row.eligibility) field(dl, '자격 비교', row.eligibility.reason);
    if (row.experimental_llm_explanation) {
      field(dl, '외부 LLM 설명 (검증 전)', row.experimental_llm_explanation);
      field(dl, '모델 설명 안내', row.llm_explanation_notice);
    }
    if (!row.experimental_llm_explanation && row.llm_explanation_notice) field(dl, '확인 필요', row.llm_explanation_notice);
    if (row.matched_text) field(dl, '검색된 문서', row.matched_text);
    article.append(dl);
    const link = program.source_url && safeLink(program.source_url, '출처 링크 열기'); if (link) article.append(link);
    container.append(article);
  }
}
$('load-db').addEventListener('click', async () => {
  try { const r = await fetch('/database/programs'); const data = await r.json(); $('db-message').textContent = data.message || `지원사업 DB에서 ${data.results.length}건 조회 (최대 20건)`; renderDb($('db-results'), data.results || []); }
  catch (_) { $('db-message').textContent = '지원사업 DB 조회에 실패했습니다.'; }
});
$('search-form').addEventListener('submit', async (event) => {
  event.preventDefault(); const button = event.currentTarget.querySelector('button'); button.disabled = true; $('search-message').textContent = '검색 중입니다.';
  try { const response = await fetch('/database/search', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({query:$('query').value})}); const data = await response.json(); $('search-message').textContent = data.message || data.notice || '검색 완료'; renderDb($('search-results'), data.results || []); }
  catch (_) { $('search-message').textContent = '검색 서비스에 연결할 수 없습니다.'; }
  finally { button.disabled = false; }
});

// ---- 회원·검색 기본값·화면 전환 ----
const state = {user: null, profile: null, options: null};
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text != null) node.textContent = text; return node; };
// 외부 데이터의 링크는 http/https만 허용한다(javascript: 등 차단). 모든 화면이 이 함수 하나를 쓴다.
function safeLink(href, text) {
  try { const url = new URL(href); if (['http:', 'https:'].includes(url.protocol)) { const a = el('a', '', text); a.href = url.href; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; } } catch (_) {}
  return null;
}
async function api(url, options = {}) {
  const response = await fetch(url, {credentials: 'same-origin', ...options,
    headers: options.body ? {'Content-Type': 'application/json'} : undefined});
  let data = {}; try { data = await response.json(); } catch (_) {}
  if (!response.ok) { const error = new Error(data.detail || data.message || '요청을 처리하지 못했어요.'); error.status = response.status; throw error; }
  return data;
}
const send = (url, method, body) => api(url, {method, body: JSON.stringify(body)});

const SELECT_FIELDS = ['gender', 'job', 'household', 'income', 'special', 'life', 'region'];
const optionLabel = (name, value) => value === '해당없음' ? '해당 없음' : name === 'income' ? `기준 중위소득 ${value}` : value;
// 프로필 입력칸: 하나의 template과 백엔드 선택지로 두 화면(온보딩·마이페이지)을 만든다.
function mountProfileFields() {
  const template = $('profile-template');
  document.querySelectorAll('[data-profile-fields]').forEach((mount) => {
    mount.replaceChildren(template.content.cloneNode(true));
    for (const name of SELECT_FIELDS) {
      const select = mount.querySelector(`select[name="${name}"]`);
      for (const value of state.options[name] || []) select.append(new Option(optionLabel(name, value), value));
    }
    const group = mount.querySelector('[data-interests]');
    for (const value of state.options.interests) {
      const label = el('label', 'chip'), input = el('input'); input.type = 'checkbox'; input.name = 'interests'; input.value = value;
      label.append(input, el('span', '', value)); group.append(label);
    }
  });
}
function readProfile(form) {
  const v = (name) => form.querySelector(`[name="${name}"]`).value || null;
  const age = form.querySelector('[name="age"]').value;
  const profile = {age: age === '' ? null : Number(age)};
  for (const name of SELECT_FIELDS) profile[name] = v(name);
  return {...profile,
    interests: [...form.querySelectorAll('input[name="interests"]:checked')].map((input) => input.value)};
}
function fillProfile(form, profile) {
  const p = profile || {};
  form.querySelector('[name="age"]').value = p.age ?? '';
  for (const name of SELECT_FIELDS) form.querySelector(`[name="${name}"]`).value = p[name] || '';
  form.querySelectorAll('input[name="interests"]').forEach((input) => { input.checked = (p.interests || []).includes(input.value); });
}
const profileTerms = (p) => p ? [p.age != null ? `${p.age}세` : null, ...SELECT_FIELDS.map((name) => p[name] && optionLabel(name, p[name])), ...(p.interests || [])].filter(Boolean) : [];
const hasProfile = (p) => Boolean(p) && (p.age != null || SELECT_FIELDS.some((name) => p[name]) || (p.interests || []).length > 0);

function renderAuth() {
  const member = Boolean(state.user);
  document.querySelectorAll('[data-guest]').forEach((node) => { node.hidden = member; });
  document.querySelectorAll('[data-member]').forEach((node) => { node.hidden = !member; });
  if (!member) return;
  document.querySelectorAll('[data-user-email]').forEach((node) => { node.textContent = state.user.email; });
  document.querySelector('[data-avatar]').textContent = state.user.email[0].toUpperCase();
  document.querySelector('[data-greeting]').textContent = `${state.user.email.split('@')[0]}님의 조건`;
  const list = document.querySelector('[data-profile-summary]'); list.replaceChildren();
  const terms = profileTerms(state.profile);
  if (!terms.length) list.append(el('li', '', '아직 저장된 조건이 없어요'));
  for (const term of terms) list.append(el('li', '', term));
}
// 로그인·로그아웃하면 대화를 지우고 다음에 검색 화면을 열 때 새 프로필로 칩을 채운다.
function setSession(data) { state.user = data.user; state.profile = data.profile; chat.started = false; renderAuth(); }

// ---- 홈 ----
function compactCard(row) {
  const p = row.program || row, card = el('article', 'compact-card');
  card.append(el('h3', '', p.title || '사업명 확인 필요'), el('p', 'org', p.organization || '담당 기관 확인 필요'));
  const meta = el('div', 'meta'), field = p.source_fields && p.source_fields.service_field;
  meta.append(field ? el('span', 'tag accent', field) : el('span'));
  const link = p.source_url && safeLink(p.source_url, '공고 보기 →'); if (link) meta.append(link);
  card.append(meta); return card;
}
async function loadForYou() {
  const terms = profileTerms(state.profile), hint = [state.profile?.region, ...(state.profile?.interests || [])].filter(Boolean);
  const box = $('for-you-results'); box.replaceChildren();
  if (!hasProfile(state.profile)) { $('for-you-message').textContent = '마이페이지에서 나이·직업·소득·지역·관심 분야 등 프로필을 저장하면 맞춤 사업을 보여드려요.'; return; }
  $('for-you-message').textContent = '불러오는 중이에요.';
  try {
    // 홈에서는 외부 AI를 부르지 않는 의미 검색만 쓴다.
    const data = await send('/database/search', 'POST', {query: hint.join(' ') || '지원 사업', profile: state.profile});
    const rows = (data.results || []).slice(0, 6);
    $('for-you-message').textContent = rows.length ? `${terms.join(' · ')} 조건과 관련 있는 사업이에요. 신청 자격은 공고에서 확인하세요.` : '관련 사업을 찾지 못했어요.';
    rows.forEach((row) => box.append(compactCard(row)));
  } catch (error) { $('for-you-message').textContent = '맞춤 사업을 불러오지 못했어요. 검색 서비스 상태를 확인하세요.'; }
}
function renderFieldTiles() {
  const box = $('field-tiles'); box.replaceChildren();
  state.options.interests.forEach((field, index) => {
    const a = el('a', 'field-tile'); a.href = `#/search?field=${encodeURIComponent(field)}`;
    a.append(el('span', 'no', String(index + 1).padStart(2, '0')), el('strong', '', field)); box.append(a);
  });
}
async function loadClosing() {
  const list = $('closing-results'); list.replaceChildren();
  try {
    const data = await api('/programs/closing-soon?limit=6');
    $('closing-message').textContent = data.results.length ? data.notice : '날짜가 적힌 신청기한 중 다가오는 사업이 없어요.';
    const today = new Date(new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Seoul'}));
    for (const p of data.results) {
      const days = Math.round((new Date(p.deadline) - today) / 86400000), li = el('li'), body = el('div');
      body.append(el('p', 'title', p.title), el('p', 'sub', `${p.organization || '담당 기관 확인 필요'} · ${p.deadline} 마감`));
      li.append(el('span', 'dday', days === 0 ? 'D-DAY' : `D-${days}`), body);
      const link = p.source_url && safeLink(p.source_url, '공고 보기'); if (link) { link.className = 'text-link'; li.append(link); }
      list.append(li);
    }
  } catch (_) { $('closing-message').textContent = '마감 정보를 불러오지 못했어요. 지원사업 DB 상태를 확인하세요.'; }
}

// ---- 검색(대화) ----
// 대화 기록과 조건은 브라우저 메모리에만 둔다. 사업 카드는 항상 서버의 results로 그리고, 답장은 설명일 뿐이다.
const CHAT_FIELDS = ['age', 'gender', 'job', 'household', 'income', 'special', 'life', 'region'];
const CHAT_GREETING = '어떤 지원을 찾고 있나요? 나이만 알려주셔도 돼요.';
const chat = {messages: [], conditions: null, started: false, busy: false};
function seedConditions(profile) {
  const p = profile || {}, conditions = {topic: null, interests: [...(p.interests || [])]};
  for (const name of CHAT_FIELDS) conditions[name] = p[name] ?? null;
  return conditions;
}
function resetChat() {
  // 저장된 소득·특수·생애도 칩에 넣는다. 서버는 이 값을 필터에만 쓰고 외부 AI에는 보내지 않는다.
  chat.messages = []; chat.conditions = seedConditions(state.profile); chat.started = true;
  $('chat-log').replaceChildren(); appendBot({reply: CHAT_GREETING}); renderChips();
}
// app/rag/chat_rules.py의 condition_terms와 같은 라벨을 쓴다.
function chatTerms(c) {
  const terms = [];
  if (c.age != null) terms.push({label: `${c.age}세`, clear: () => { c.age = null; }});
  for (const name of ['gender', 'job', 'household', 'income', 'special', 'life', 'region']) {
    if (c[name]) terms.push({label: name === 'gender' ? ({'남': '남성', '여': '여성'}[c[name]] || c[name]) : c[name], clear: () => { c[name] = null; }});
  }
  for (const value of c.interests || []) terms.push({label: value, clear: () => { c.interests = c.interests.filter((v) => v !== value); }});
  if (c.topic) terms.push({label: `“${c.topic}”`, clear: () => { c.topic = null; }});
  return terms;
}
let shownTerms = new Set();
function renderChips(markNew) {
  const box = $('chat-chips'); box.replaceChildren();
  const terms = chatTerms(chat.conditions);
  const before = shownTerms; shownTerms = new Set(terms.map((t) => t.label));
  if (!terms.length) { box.append(el('span', 'muted small', '아직 없어요. 대화하면 여기에 모여요.')); return; }
  for (const term of terms) {
    const chip = el('span', markNew && !before.has(term.label) ? 'chip is-new' : 'chip', term.label), x = el('button', 'chip-x', '✕');
    x.type = 'button'; x.setAttribute('aria-label', `${term.label} 조건 지우기`);
    // 칩을 지워도 요청을 보내지 않는다. 다음 메시지에 지운 상태로 보내므로 되살아나지 않는다.
    // 요청 중에는 지울 수 없다. 응답 조건이 지운 값을 되살리기 때문이다.
    x.disabled = chat.busy;
    x.addEventListener('click', () => { term.clear(); renderChips(); $('chat-input').focus(); });
    chip.append(x); box.append(chip);
  }
  const clear = el('button', 'chat-clear text-link', '모두 지우기'); clear.id = 'chat-clear'; clear.type = 'button'; clear.disabled = chat.busy;
  clear.addEventListener('click', () => { chat.conditions = seedConditions(null); renderChips(); $('chat-input').focus(); });
  box.append(clear);
}
function resultCard(row) {
  const p = row.program || {}, article = el('article'), details = el('details'), summary = el('summary');
  const benefit = (p.benefit_description || '').replace(/\s+/g, ' ').trim();
  const meta = el('span', 'summary-meta');
  meta.append(el('span', 'summary-org', p.organization || '담당 기관 확인 필요'));
  if (benefit) meta.append(el('span', 'summary-benefit', benefit.slice(0, 60) + (benefit.length > 60 ? '…' : '')));
  summary.append(el('strong', 'summary-title', p.title || '사업명 확인 필요'), meta);
  const dl = el('dl');
  field(dl, '지원 대상', p.target_description); field(dl, '지원 내용', p.benefit_description);
  field(dl, '신청 기간', p.application_period); field(dl, '선정 기준', p.source_fields && p.source_fields.selection_criteria);
  field(dl, '자격 확인', row.reason);
  details.append(summary, dl);
  // 펼친 카드가 대화창 아래로 잘리지 않게 보이는 곳까지 스크롤한다.
  details.addEventListener('toggle', () => { if (details.open) details.scrollIntoView({block: 'nearest', behavior: motionOK() ? 'smooth' : 'auto'}); });
  const link = p.source_url && safeLink(p.source_url, '공고 원문 보기'); if (link) details.append(link);
  article.append(details); return article;
}
function appendBot(data, error) {
  const msg = el('div', 'chat-msg bot');
  msg.append(el('p', error ? 'chat-text error' : 'chat-text', data.reply));
  if (data.fallback_notice) msg.append(el('p', 'chat-fallback', data.fallback_notice));
  const results = data.results || [];
  if (results.length) { const box = el('div', 'chat-results program-results'); results.forEach((row) => box.append(resultCard(row))); msg.append(box); }
  // 안내 문구는 가장 최근 결과 아래에만 둔다. 매 답장마다 반복하지 않는다.
  if (results.length && data.notice) { $('chat-log').querySelectorAll('.chat-result-notice').forEach((n) => n.remove()); msg.append(el('p', 'chat-result-notice', data.notice)); }
  $('chat-log').append(msg); scrollLog(); return msg;
}
const motionOK = () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function scrollLog() { const log = $('chat-log'); log.scrollTo({top: log.scrollHeight, behavior: motionOK() ? 'smooth' : 'auto'}); }
function typingRow() {
  // .bot 클래스를 붙이지 않는다. 답장 수를 세는 곳에 섞이지 않게 한다.
  const row = el('div', 'chat-msg pending'), bubble = el('div', 'typing');
  bubble.append(el('span', 'dot'), el('span', 'dot'), el('span', 'dot'), el('span', 'typing-label', '입력 중…'));
  row.append(bubble); return row;
}
function fitInput() {
  const input = $('chat-input'); input.style.height = '';
  if (input.value) { input.style.height = 'auto'; input.style.height = `${Math.min(input.scrollHeight, 160)}px`; }
}
async function sendChat(text) {
  const content = (text || '').trim().slice(0, 500);
  if (!content || chat.busy) return;
  if (!chat.started) resetChat();
  const input = $('chat-input'), button = $('chat-form').querySelector('button[type="submit"]');
  chat.busy = true; input.disabled = true; button.disabled = true; renderChips();
  chat.messages.push({role: 'user', content});
  const mine = el('div', 'chat-msg user'); mine.append(el('p', 'chat-text', content)); $('chat-log').append(mine);
  input.value = ''; fitInput();
  const pending = typingRow(); $('chat-log').append(pending); scrollLog();
  try {
    const data = await send('/chat', 'POST', {messages: chat.messages.slice(-10), conditions: chat.conditions});
    // 답장이 길어도 다음 요청의 메시지 길이 제한(500자)을 넘지 않게 자른다.
    chat.messages.push({role: 'assistant', content: String(data.reply || '').slice(0, 500) || '결과를 확인하세요.'});
    chat.conditions = {...seedConditions(null), ...data.conditions}; renderChips(true);
    pending.remove(); appendBot(data);
  } catch (error) {
    const message = error.status === 422 ? '메시지나 조건을 처리하지 못했어요. 500자 이하로 다시 적어 주세요.'
      : error.status ? error.message : '추천 서비스에 연결할 수 없어요.';
    pending.remove(); appendBot({reply: message}, true);
    // 보내지 못한 글은 입력창에 되돌려 다시 쓰지 않아도 되게 한다.
    if (!input.value) { input.value = content; fitInput(); }
  } finally {
    chat.busy = false; input.disabled = false; button.disabled = false; renderChips(); input.focus();
  }
}
$('chat-form').addEventListener('submit', (event) => { event.preventDefault(); sendChat($('chat-input').value); });
$('chat-input').addEventListener('input', fitInput);
// 대화창 높이를 화면에 맞추려고 상단 메뉴 높이를 CSS 변수로 둔다.
function syncHeaderHeight() { document.documentElement.style.setProperty('--header-h', `${document.querySelector('.site-header').offsetHeight}px`); }
window.addEventListener('resize', syncHeaderHeight); syncHeaderHeight();
$('chat-input').addEventListener('keydown', (event) => {
  // Enter는 보내기, Shift+Enter는 줄바꿈. 한글 조합 중 Enter는 무시한다.
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); $('chat-form').requestSubmit(); }
});
$('hero-search').addEventListener('submit', (event) => {
  event.preventDefault();
  location.hash = `#/search?q=${encodeURIComponent($('hero-query').value.trim())}&run=1`;
});
document.querySelectorAll('.query-chip').forEach((chip) => chip.addEventListener('click', () => {
  location.hash = `#/search?q=${encodeURIComponent(chip.dataset.query)}&run=1`;
}));

// ---- 인증 폼 ----
function bindForm(formId, handler) {
  const f = $(formId), error = f.querySelector('.form-error');
  f.addEventListener('submit', async (event) => {
    event.preventDefault(); error.textContent = '';
    const button = f.querySelector('button[type="submit"]'); button.disabled = true;
    try { await handler(f); } catch (e) { error.textContent = e.message; } finally { button.disabled = false; }
  });
}
function credentials(f) {
  const email = f.elements.email.value.trim(), password = f.elements.password.value;
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw new Error('이메일 형식을 확인하세요.');
  if (password.length < 8) throw new Error('비밀번호는 8자 이상이어야 해요.');
  return {email, password};
}
bindForm('login-form', async (f) => {
  setSession(await send('/auth/login', 'POST', credentials(f))); f.reset();
  const next = new URLSearchParams(location.hash.split('?')[1]).get('next');
  location.hash = next ? `#/${next}` : '#/';
});
bindForm('signup-form', async (f) => {
  const body = credentials(f);
  if (body.password !== f.elements.confirm.value) throw new Error('비밀번호 확인이 일치하지 않아요.');
  setSession(await send('/auth/signup', 'POST', body)); f.reset();
  location.hash = '#/onboarding';
});
bindForm('onboarding-form', async (f) => {
  state.profile = (await send('/me/profile', 'PUT', readProfile(f))).profile; if (!chat.messages.length) chat.started = false; renderAuth();
  location.hash = '#/';
});
bindForm('me-form', async (f) => {
  f.querySelector('.form-ok').textContent = '';
  state.profile = (await send('/me/profile', 'PUT', readProfile(f))).profile; if (!chat.messages.length) chat.started = false; renderAuth();
  f.querySelector('.form-ok').textContent = '저장했어요.';
});
$('logout').addEventListener('click', async () => {
  try { await send('/auth/logout', 'POST', {}); } catch (_) {}
  setSession({user: null, profile: null}); location.hash = '#/';
});

// ---- 화면 전환 ----
const titles = {home: 'Doloop — 내게 맞는 지원사업 찾기', search: '지원사업 찾기 — Doloop', login: '로그인 — Doloop', signup: '회원가입 — Doloop',
  onboarding: '검색 기본값 설정 — Doloop', me: '마이페이지 — Doloop', admin: '수집 현황 — Doloop'};
function route() {
  const [path, query] = location.hash.replace(/^#\/?/, '').split('?');
  let view = titles[path] ? path : 'home';
  const params = new URLSearchParams(query);
  if (['me', 'onboarding'].includes(view) && !state.user) { location.hash = `#/login?next=${view}`; return; }
  if (['login', 'signup'].includes(view) && state.user) { location.hash = '#/'; return; }
  document.querySelectorAll('[data-view]').forEach((section) => { section.hidden = section.dataset.view !== view; });
  document.querySelectorAll('[data-nav]').forEach((a) => { if (a.dataset.nav === view) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  document.title = titles[view];
  view === 'admin' ? startOps() : stopOps();
  if (view === 'home') { if (state.user) loadForYou(); loadClosing(); }
  if (view === 'search') {
    if (!chat.started) resetChat();
    const field = params.get('field'), q = params.get('q');
    // 한 번 보낸 링크 요청은 주소에서 지워, 뒤로 가기로 돌아와도 다시 보내지 않는다.
    if ((field && state.options.interests.includes(field)) || (q && params.get('run'))) history.replaceState(null, '', '#/search');
    if (field && state.options.interests.includes(field)) {
      if (!chat.conditions.interests.includes(field) && chat.conditions.interests.length < 10) { chat.conditions.interests.push(field); renderChips(); }
      sendChat(`${field} 분야 지원사업 보여줘`);
    } else if (q && params.get('run')) sendChat(q);
  }
  if (view === 'login' && params.get('error')) {
    $('login-form').querySelector('.form-error').textContent = params.get('error') === 'email_taken'
      ? '이미 이메일로 가입된 주소예요. 이메일과 비밀번호로 로그인하세요.' : 'Google 로그인에 실패했어요. 다시 시도해 주세요.';
  }
  if (view === 'onboarding') fillProfile($('onboarding-form'), state.profile);
  if (view === 'me') { fillProfile($('me-form'), state.profile); $('me-form').querySelector('.form-ok').textContent = ''; }
  const heading = document.querySelector(`[data-view="${view}"] h1`);
  if (heading && document.activeElement !== document.body) heading.focus({preventScroll: true});
  window.scrollTo(0, 0);
}

(async function init() {
  try { state.options = await api('/profile/options'); }
  catch (_) { state.options = {gender: [], job: [], household: [], income: [], special: [], life: [], region: [], interests: []}; }
  try {
    const me = await api('/auth/me'); state.user = me.user; state.profile = me.profile;
    document.querySelectorAll('[data-google]').forEach((node) => { node.hidden = !me.google_login; });
  } catch (_) {}
  mountProfileFields(); renderFieldTiles(); renderAuth();
  window.addEventListener('hashchange', route); route();
})();
