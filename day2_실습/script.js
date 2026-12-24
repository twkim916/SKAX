'use strict';

/* ===================== 저장소 ===================== */
const KEY_SETTINGS = 'studylog:settings';
const KEY_TIMER = 'studylog:timer';
const dayKey = (date) => `studylog:day:${date}`;

const DEFAULT_SETTINGS = { focus: 25, shortBreak: 5, longBreak: 15, longEvery: 4, sound: true, notify: true };

function readJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}
const writeJSON = (key, value) => localStorage.setItem(key, JSON.stringify(value));

function emptyDay() {
  return { todos: [], review: { rating: 0, good: '', bad: '', next: '' }, studySeconds: 0, pomodoros: 0 };
}
function loadDay(date) {
  const d = readJSON(dayKey(date), null);
  if (!d) return emptyDay();
  const base = emptyDay();
  return { ...base, ...d, review: { ...base.review, ...(d.review || {}) } };
}
const saveDay = (date, data) => writeJSON(dayKey(date), data);
const loadSettings = () => ({ ...DEFAULT_SETTINGS, ...readJSON(KEY_SETTINGS, {}) });
const saveSettings = () => writeJSON(KEY_SETTINGS, settings);

/* ===================== 날짜 유틸 ===================== */
const pad = (n) => String(n).padStart(2, '0');
const fmtDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseDate = (s) => {
  const [y, m, d] = s.split('-').map(Number);
  return new Date(y, m - 1, d);
};
const todayStr = () => fmtDate(new Date());
const addDays = (s, n) => {
  const d = parseDate(s);
  d.setDate(d.getDate() + n);
  return fmtDate(d);
};
const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

function fmtDuration(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h > 0) return m > 0 ? `${h}시간 ${m}분` : `${h}시간`;
  return `${m}분`;
}
function fmtShort(sec) {
  if (sec <= 0) return '';
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return h > 0 ? `${h}h${m ? ' ' + m + 'm' : ''}` : `${m}m`;
}

/* ===================== 상태 ===================== */
const $ = (id) => document.getElementById(id);
let settings = loadSettings();
let viewDate = todayStr();

/* ===================== 날짜 이동 ===================== */
function setViewDate(date) {
  viewDate = date;
  $('datePicker').value = date;
  renderAll();
}
$('datePicker').addEventListener('change', (e) => e.target.value && setViewDate(e.target.value));
$('prevDay').addEventListener('click', () => setViewDate(addDays(viewDate, -1)));
$('nextDay').addEventListener('click', () => setViewDate(addDays(viewDate, 1)));
$('todayBtn').addEventListener('click', () => setViewDate(todayStr()));

/* ===================== 할 일 ===================== */
function renderTodos() {
  const { todos } = loadDay(viewDate);
  const list = $('todoList');
  list.innerHTML = '';
  todos.forEach((t) => {
    const li = document.createElement('li');
    if (t.done) li.classList.add('done');

    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = t.done;
    cb.addEventListener('change', () => updateTodos((arr) => {
      const item = arr.find((x) => x.id === t.id);
      if (item) item.done = cb.checked;
    }));

    const span = document.createElement('span');
    span.textContent = t.text;

    const del = document.createElement('button');
    del.className = 'del';
    del.title = '삭제';
    del.textContent = '✕';
    del.addEventListener('click', () => updateTodos((arr) => {
      const i = arr.findIndex((x) => x.id === t.id);
      if (i >= 0) arr.splice(i, 1);
    }));

    li.append(cb, span, del);
    list.appendChild(li);
  });

  const done = todos.filter((t) => t.done).length;
  $('todoProgress').textContent = `${done} / ${todos.length}`;
  $('todoBar').style.width = todos.length ? `${(done / todos.length) * 100}%` : '0';
  $('todoEmpty').style.display = todos.length ? 'none' : 'block';
}

function updateTodos(mutator) {
  const data = loadDay(viewDate);
  mutator(data.todos);
  saveDay(viewDate, data);
  renderTodos();
}

$('todoForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const text = $('todoInput').value.trim();
  if (!text) return;
  updateTodos((arr) => arr.push({ id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), text, done: false }));
  $('todoInput').value = '';
});

/* ===================== 하루 리뷰 ===================== */
const reviewFields = { good: $('reviewGood'), bad: $('reviewBad'), next: $('reviewNext') };
let reviewTimer = null;

function renderReview() {
  const { review } = loadDay(viewDate);
  Object.entries(reviewFields).forEach(([k, el]) => { el.value = review[k] || ''; });
  renderStars(review.rating);
  $('saveState').textContent = '';
}

function renderStars(rating) {
  document.querySelectorAll('#stars button').forEach((b) => {
    b.classList.toggle('on', Number(b.dataset.v) <= rating);
  });
}

function saveReview(patch) {
  const data = loadDay(viewDate);
  data.review = { ...data.review, ...patch };
  saveDay(viewDate, data);
  $('saveState').textContent = '저장됨 ✓';
}

document.querySelectorAll('#stars button').forEach((b) => {
  b.addEventListener('click', () => {
    const current = loadDay(viewDate).review.rating;
    const v = Number(b.dataset.v);
    const rating = current === v ? 0 : v; // 같은 별 다시 누르면 해제
    saveReview({ rating });
    renderStars(rating);
  });
});

Object.entries(reviewFields).forEach(([k, el]) => {
  el.addEventListener('input', () => {
    $('saveState').textContent = '입력 중…';
    clearTimeout(reviewTimer);
    const date = viewDate;
    reviewTimer = setTimeout(() => {
      if (date !== viewDate) return;
      saveReview({ good: reviewFields.good.value, bad: reviewFields.bad.value, next: reviewFields.next.value });
    }, 400);
  });
});

/* ===================== 주간 차트 ===================== */
function renderChart() {
  const chart = $('chart');
  chart.innerHTML = '';
  const days = [];
  for (let i = 6; i >= 0; i--) {
    const date = addDays(viewDate, -i);
    days.push({ date, sec: loadDay(date).studySeconds });
  }
  const max = Math.max(...days.map((d) => d.sec), 1);
  const total = days.reduce((s, d) => s + d.sec, 0);
  $('weekTotal').textContent = fmtDuration(total);
  $('weekAvg').textContent = fmtDuration(Math.round(total / 7));

  const today = todayStr();
  days.forEach(({ date, sec }) => {
    const d = parseDate(date);
    const col = document.createElement('div');
    col.className = 'bar-col';
    if (date === viewDate) col.classList.add('selected');
    if (date === today) col.classList.add('today');
    col.title = `${date} · ${fmtDuration(sec)}`;
    col.innerHTML = `
      <div class="bar-area">
        <div class="bar-value">${fmtShort(sec)}</div>
        <div class="bar" style="height:${(sec / max) * 100}%"></div>
      </div>
      <div class="bar-day">${WEEKDAYS[d.getDay()]}<br>${d.getMonth() + 1}/${d.getDate()}</div>`;
    col.addEventListener('click', () => setViewDate(date));
    chart.appendChild(col);
  });
}

/* ===================== 공부시간 표시 ===================== */
function renderStudyStats() {
  const data = loadDay(viewDate);
  $('studyTime').textContent = fmtDuration(data.studySeconds);
  $('pomoCount').textContent = data.pomodoros > 0 ? `🍅 × ${data.pomodoros}` : '0';
  $('studyDateNote').textContent = viewDate === todayStr()
    ? ''
    : `${viewDate} 기록을 보고 있어요. 타이머 시간은 오늘 날짜에 기록됩니다.`;
}

/* ===================== 뽀모도로 타이머 ===================== */
const MODE_LABEL = { focus: '집중', short: '짧은 휴식', long: '긴 휴식' };
const RING_LEN = 2 * Math.PI * 90;
$('ringFg').style.strokeDasharray = RING_LEN;

function durationMs(mode) {
  const min = mode === 'focus' ? settings.focus : mode === 'short' ? settings.shortBreak : settings.longBreak;
  return min * 60 * 1000;
}

// 타이머 상태도 저장해 새로고침해도 이어지도록 함
let timer = readJSON(KEY_TIMER, null) || {
  mode: 'focus',
  running: false,
  endAt: 0,
  remainingMs: durationMs('focus'),
  lastTick: 0,
  cycle: 0, // 긴 휴식 판단용 연속 집중 횟수
};
let studyCarryMs = 0; // 1초 미만 누적분
let tickHandle = null;

const saveTimer = () => writeJSON(KEY_TIMER, timer);

function addStudyMs(ms) {
  if (ms <= 0) return;
  studyCarryMs += ms;
  const whole = Math.floor(studyCarryMs / 1000);
  if (whole <= 0) return;
  studyCarryMs -= whole * 1000;
  const today = todayStr();
  const data = loadDay(today);
  data.studySeconds += whole;
  saveDay(today, data);
  if (viewDate === today) renderStudyStats();
  renderChart();
}

function tick() {
  if (!timer.running) return;
  const now = Date.now();
  if (timer.mode === 'focus') {
    addStudyMs(Math.min(now, timer.endAt) - timer.lastTick);
  }
  timer.lastTick = now;
  timer.remainingMs = Math.max(0, timer.endAt - now);
  saveTimer();
  if (timer.remainingMs <= 0) completeSession(true);
  else renderTimer();
}

function startTimer() {
  unlockAudio();
  requestNotifyPermission();
  const now = Date.now();
  timer.running = true;
  timer.endAt = now + timer.remainingMs;
  timer.lastTick = now;
  saveTimer();
  ensureTicking();
  renderTimer();
}

function pauseTimer() {
  tick();
  timer.running = false;
  saveTimer();
  renderTimer();
}

function resetTimer() {
  if (timer.running) tick();
  timer.running = false;
  timer.remainingMs = durationMs(timer.mode);
  saveTimer();
  renderTimer();
}

function switchMode(mode) {
  if (timer.running) tick();
  timer.mode = mode;
  timer.running = false;
  timer.remainingMs = durationMs(mode);
  saveTimer();
  renderTimer();
}

function completeSession(natural) {
  timer.running = false; // switchMode 안에서 tick이 다시 호출되지 않도록
  const finished = timer.mode;
  let next;
  if (finished === 'focus') {
    if (natural) {
      const today = todayStr();
      const data = loadDay(today);
      data.pomodoros += 1;
      saveDay(today, data);
      timer.cycle += 1;
      renderStudyStats();
    }
    next = timer.cycle > 0 && timer.cycle % settings.longEvery === 0 ? 'long' : 'short';
  } else {
    next = 'focus';
  }
  if (natural) {
    alertUser(finished === 'focus' ? '집중 시간 끝! 🍅' : '휴식 끝!',
      finished === 'focus' ? `${MODE_LABEL[next]}을 시작하세요.` : '다시 집중해 볼까요?');
  }
  switchMode(next);
}

function ensureTicking() {
  if (!tickHandle) tickHandle = setInterval(tick, 250);
}

function renderTimer() {
  const sec = Math.ceil(timer.remainingMs / 1000);
  const text = `${pad(Math.floor(sec / 60))}:${pad(sec % 60)}`;
  $('timeDisplay').textContent = text;
  $('modeLabel').textContent = MODE_LABEL[timer.mode];
  $('startBtn').textContent = timer.running ? '일시정지' : (timer.remainingMs < durationMs(timer.mode) ? '계속' : '시작');
  document.body.classList.toggle('mode-break', timer.mode !== 'focus');
  document.querySelectorAll('.mode-tab').forEach((b) => b.classList.toggle('active', b.dataset.mode === timer.mode));

  const total = durationMs(timer.mode);
  const progress = total ? 1 - timer.remainingMs / total : 0;
  $('ringFg').style.strokeDashoffset = RING_LEN * (1 - Math.min(1, Math.max(0, progress)));

  document.title = timer.running ? `${text} · ${MODE_LABEL[timer.mode]} | 공부일지` : '공부일지';
}

$('startBtn').addEventListener('click', () => (timer.running ? pauseTimer() : startTimer()));
$('resetBtn').addEventListener('click', resetTimer);
$('skipBtn').addEventListener('click', () => {
  const mode = timer.mode;
  if (timer.running) tick();
  if (timer.mode !== mode) return; // tick 중에 이미 자연 종료된 경우
  completeSession(false);
});
document.querySelectorAll('.mode-tab').forEach((b) => {
  b.addEventListener('click', () => {
    if (b.dataset.mode === timer.mode) return;
    if (timer.running && !confirm('진행 중인 타이머를 멈추고 모드를 바꿀까요?')) return;
    switchMode(b.dataset.mode);
  });
});

/* ===================== 알림 ===================== */
let audioCtx = null;
function unlockAudio() {
  if (!audioCtx) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx) audioCtx = new Ctx();
  }
  if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
}

function beep() {
  if (!audioCtx) return;
  const t0 = audioCtx.currentTime;
  [0, 0.35, 0.7].forEach((offset, i) => {
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = 'sine';
    osc.frequency.value = i === 2 ? 1046 : 880;
    gain.gain.setValueAtTime(0.0001, t0 + offset);
    gain.gain.exponentialRampToValueAtTime(0.3, t0 + offset + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + offset + 0.3);
    osc.connect(gain).connect(audioCtx.destination);
    osc.start(t0 + offset);
    osc.stop(t0 + offset + 0.32);
  });
}

function requestNotifyPermission() {
  if (settings.notify && 'Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission();
  }
}

function alertUser(title, body) {
  if (settings.sound) beep();
  if (settings.notify && 'Notification' in window && Notification.permission === 'granted') {
    try { new Notification(title, { body }); } catch { /* 일부 환경에서 미지원 */ }
  }
}

/* ===================== 설정 ===================== */
const settingInputs = {
  focus: $('setFocus'),
  shortBreak: $('setShort'),
  longBreak: $('setLong'),
  longEvery: $('setLongEvery'),
};

function renderSettings() {
  Object.entries(settingInputs).forEach(([k, el]) => { el.value = settings[k]; });
  $('setSound').checked = settings.sound;
  $('setNotify').checked = settings.notify;
}

Object.entries(settingInputs).forEach(([k, el]) => {
  el.addEventListener('change', () => {
    const v = Math.round(Number(el.value));
    const min = Number(el.min), max = Number(el.max);
    settings[k] = Number.isFinite(v) ? Math.min(max, Math.max(min, v)) : DEFAULT_SETTINGS[k];
    el.value = settings[k];
    saveSettings();
    if (!timer.running) {
      timer.remainingMs = durationMs(timer.mode);
      saveTimer();
    }
    renderTimer();
  });
});
$('setSound').addEventListener('change', (e) => { settings.sound = e.target.checked; saveSettings(); });
$('setNotify').addEventListener('change', (e) => {
  settings.notify = e.target.checked;
  saveSettings();
  requestNotifyPermission();
});
$('settingsToggle').addEventListener('click', () => $('settingsPanel').classList.toggle('hidden'));

/* ===================== Markdown 내보내기 ===================== */
function flushReview() {
  // 아직 debounce 대기 중인 리뷰 입력이 있으면 즉시 저장
  if (reviewTimer) {
    clearTimeout(reviewTimer);
    reviewTimer = null;
    saveReview({ good: reviewFields.good.value, bad: reviewFields.bad.value, next: reviewFields.next.value });
  }
}

// 빈 리뷰 항목은 안내 문구로 대체
const mdBlock = (text) => (text && text.trim() ? text.trim() : '_(작성하지 않음)_');

function buildMarkdown(date) {
  const data = loadDay(date);
  const d = parseDate(date);
  const { todos, review } = data;
  const done = todos.filter((t) => t.done).length;
  const rate = todos.length ? Math.round((done / todos.length) * 100) : 0;
  const stars = review.rating ? '★'.repeat(review.rating) + '☆'.repeat(5 - review.rating) + ` (${review.rating}/5)` : '_(평가하지 않음)_';

  const lines = [
    `# 📘 공부일지 — ${date} (${WEEKDAYS[d.getDay()]})`,
    '',
    '## ⏱ 공부 시간',
    '',
    '| 항목 | 기록 |',
    '| --- | --- |',
    `| 순 공부시간 | **${fmtDuration(data.studySeconds)}** |`,
    `| 완료한 뽀모도로 | ${data.pomodoros}회 🍅 |`,
    `| 할 일 달성률 | ${done} / ${todos.length} (${rate}%) |`,
    '',
    '## ✅ 할 일',
    '',
  ];
  if (todos.length) {
    todos.forEach((t) => lines.push(`- [${t.done ? 'x' : ' '}] ${t.text.replace(/\r?\n/g, ' ')}`));
  } else {
    lines.push('_(등록된 할 일 없음)_');
  }
  lines.push(
    '',
    '## 📝 하루 리뷰',
    '',
    `**오늘 만족도:** ${stars}`,
    '',
    '### 잘한 점 / 배운 것',
    '',
    mdBlock(review.good),
    '',
    '### 아쉬운 점',
    '',
    mdBlock(review.bad),
    '',
    '### 내일 계획',
    '',
    mdBlock(review.next),
    '',
    '---',
    `_내보낸 시각: ${new Date().toLocaleString('ko-KR')}_`,
    '',
  );
  return lines.join('\n');
}

function exportMarkdown() {
  flushReview();
  const md = buildMarkdown(viewDate);
  const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `공부일지_${viewDate}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$('exportBtn').addEventListener('click', exportMarkdown);

/* ===================== 초기화 ===================== */
function renderAll() {
  renderTodos();
  renderReview();
  renderStudyStats();
  renderChart();
}

$('datePicker').value = viewDate;
renderSettings();
renderAll();
renderTimer();
if (timer.running) {
  ensureTicking();
  tick(); // 페이지가 닫혀 있던 동안 흐른 시간 반영
}
