// 화면은 수집 서비스의 메모리 결과만 읽으며 인증키를 전달받지 않는다.
const $ = (id) => document.getElementById(id);
const labels = {not_started: '수집 전', complete: '성공', partial: '부분 수집', failed: '실패', busy: '진행 중'};
function field(container, name, value) {
  const term = document.createElement('dt'); term.textContent = name;
  const description = document.createElement('dd'); description.textContent = value || '확인 필요';
  container.append(term, description);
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
  const items = data.results || []; $('count').textContent = `${items.length}건`;
  const container = $('results'); container.replaceChildren();
  if (!items.length) { const p = document.createElement('p'); p.className = 'muted'; p.textContent = '표시할 수집 결과가 없습니다.'; container.append(p); return; }
  for (const item of items) {
    const p = item.program, card = document.createElement('article'), title = document.createElement('h3'), dl = document.createElement('dl');
    card.className = 'card'; title.textContent = p.title || '사업명 확인 필요'; card.append(title);
    field(dl, '제공 기관', p.organization); field(dl, '지원 내용', p.benefit_description);
    field(dl, '지원 대상', p.target_description); field(dl, '신청 기간', p.application_period);
    field(dl, '데이터 수집 시각', p.collected_at); card.append(dl);
    // 외부 데이터는 HTML로 해석하지 않고 텍스트로 넣으며 링크 프로토콜도 제한한다.
    if (p.source_url) { try { const url = new URL(p.source_url); if (['http:', 'https:'].includes(url.protocol)) { const a = document.createElement('a'); a.href = url.href; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = '출처 링크 열기'; card.append(a); } } catch (_) {} }
    container.append(card);
  }
}
async function request(url, options) {
  try { const response = await fetch(url, options); const data = await response.json(); render(data); }
  catch (_) { render({status:'failed', message:'수집 서비스에 연결할 수 없습니다.', results:[]}); }
}
$('refresh').addEventListener('click', () => request('/ingestion/latest'));
$('collect').addEventListener('click', async () => { $('collect').disabled = true; $('status').textContent = '수집·큐 등록 중'; try { await request('/ingestion/direct', {method:'POST'}); await refreshJobs(); } finally { $('collect').disabled = false; } });
request('/ingestion/latest');

const jobLabels = {pending: '대기', retrying: '재시도 대기', processing: '처리 중',
  completed: '완료', failed: '실패', superseded: '이전 버전 건너뜀'};
async function refreshJobs() {
  try {
    const response = await fetch('/jobs/status'); const data = await response.json();
    if (!response.ok) throw new Error('큐 조회 실패');
    $('jobs-message').textContent = Object.entries(data.counts).map(([key, value]) => `${jobLabels[key] || key}: ${value}`).join(' · ') || '등록된 작업이 없습니다.';
    $('workers-message').textContent = data.workers.length ? `Worker 최근 갱신: ${data.workers.map(item => new Date(item.last_seen).toLocaleString('ko-KR', {timeZone: 'Asia/Seoul'})).join(', ')} (긴 작업 중 갱신이 늦을 수 있음)` : 'Worker의 갱신 기록이 없습니다.';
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
refreshJobs();
setInterval(refreshJobs, 5000);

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
    field(dl, '신청 기간', program.application_period); field(dl, '가져온 시각', program.imported_at);
    field(dl, '수집 시각', program.collected_at);
    if (program.source_fields) field(dl, '선정 기준', program.source_fields.selection_criteria);
    if (row.eligibility) field(dl, '자격 비교', row.eligibility.reason);
    if (row.experimental_llm_explanation) {
      field(dl, '외부 LLM 설명 (검증 전)', row.experimental_llm_explanation);
      field(dl, '모델 설명 안내', row.llm_explanation_notice);
    }
    if (!row.experimental_llm_explanation && row.llm_explanation_notice) field(dl, '확인 필요', row.llm_explanation_notice);
    if (row.matched_text) field(dl, '검색된 문서', row.matched_text);
    article.append(dl);
    if (program.source_url) { try { const url = new URL(program.source_url); if (['http:', 'https:'].includes(url.protocol)) { const a = document.createElement('a'); a.href = url.href; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = '출처 링크 열기'; article.append(a); } } catch (_) {} }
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

document.querySelectorAll('.query-chip').forEach((chip) => {
  chip.addEventListener('click', () => { $('recommend-query').value = chip.dataset.query; $('recommend-query').focus(); });
});

$('recommend-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('button[type="submit"]');
  const interests = $('profile-interests').value.split(',').map(value => value.trim()).filter(Boolean);
  if (interests.length > 10 || interests.some(value => value.length > 80)) {
    $('recommend-message').textContent = '관심 분야는 항목당 80자 이내로 최대 10개까지 입력하세요.';
    return;
  }
  const age = $('profile-age').value;
  const profile = {age: age === '' ? null : Number(age), region: $('profile-region').value.trim() || null,
    employment: $('profile-employment').value.trim() || null, interests};
  button.disabled = true; $('recommend-results').replaceChildren(); $('recommend-message').textContent = '사업을 검색하고 외부 LLM 설명을 생성하고 있습니다.';
  try {
    const response = await fetch('/database/recommend', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({query: $('recommend-query').value, profile})});
    const data = await response.json();
    $('recommend-message').textContent = data.message || data.notice || '요청 결과를 확인하세요.';
    renderDb($('recommend-results'), data.results || []);
  } catch (_) { $('recommend-message').textContent = '추천 서비스에 연결할 수 없습니다.'; }
  finally { button.disabled = false; }
});
