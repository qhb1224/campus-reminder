// 校园课表提醒 · 前端逻辑
const $ = (id) => document.getElementById(id);

const DAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
let CUR_VIEW = { mode: 'manual', week: null };
let CUR_COURSES = [];
let CUR_EXAMS = [];
let EDIT_COURSE = null;
let EDIT_EXAM = null;
let INLINE_EDIT_ID = null;

function showAlert(msg, ok) {
  const el = $('alert');
  el.textContent = msg;
  el.className = 'alert ' + (ok ? 'ok' : 'err');
  el.classList.remove('hidden');
}

async function api(url, method = 'GET', body = null) {
  const opt = { method, headers: { 'Content-Type': 'application/json' } };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(url, opt);
  let data;
  try { data = await r.json(); } catch { data = {}; }
  return data;
}

// ---------- 加载配置 ----------
async function loadConfig() {
  const cfg = await api('/api/config');
  $('smtp-user').value = cfg.smtp_user || '';
  $('smtp-pass').value = cfg.smtp_password || '';
  $('mail-to').value = cfg.mail_to || '';
  $('min-class').value = cfg.remind_minutes_before_class;
  $('min-exam').value = cfg.remind_minutes_before_exam;
  $('sem-start').value = cfg.semester_start_date || '';
}

async function saveConfig() {
  const cfg = await api('/api/config');
  cfg.smtp_user = $('smtp-user').value.trim();
  cfg.smtp_password = $('smtp-pass').value;
  cfg.mail_to = $('mail-to').value.trim();
  cfg.remind_minutes_before_class = parseInt($('min-class').value) || 15;
  cfg.remind_minutes_before_exam = parseInt($('min-exam').value) || 60;
  cfg.semester_start_date = $('sem-start').value;
  await api('/api/config', 'POST', cfg);
  const s = $('save-status');
  s.textContent = '已保存 ✓';
  s.className = 'status ok';
  setTimeout(() => { s.textContent = ''; }, 2000);
}

async function testPush() {
  await saveConfig();
  const r = await api('/api/test_push', 'POST', {});
  showAlert(r.ok ? '测试消息已发送，请查看邮箱' : '推送失败：' + r.msg, r.ok);
}

// ---------- 截图上传 ----------
async function uploadShots() {
  const files = $('shot-files').files;
  if (!files.length) { showAlert('请先选择要上传的截图', false); return; }
  const btn = $('btn-upload');
  btn.disabled = true;
  const st = $('upload-status');
  st.textContent = '正在上传并识别…（首次约需几秒）';
  st.className = 'status';
  try {
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    const r = await fetch('/api/upload', { method: 'POST', body: fd });
    const data = await r.json();
    if (data.ok) {
      let msg = `识别完成：共 ${data.total} 门课`;
      if (data.weeks && data.weeks.length) msg += `（第${data.weeks.join('、')}周）`;
      if (data.skipped && data.skipped.length) msg += `；${data.skipped.length} 张非课表截图已跳过`;
      if (data.errors && data.errors.length) msg += '；部分图片识别失败';
      st.textContent = msg;
      st.className = 'status ok';
      showAlert(msg, true);
      $('shot-files').value = '';
      loadUploadList();
      await loadData();
    } else {
      st.textContent = '';
      showAlert('上传失败：' + (data.error || '未知错误'), false);
    }
  } catch (e) {
    showAlert('上传异常：' + e, false);
  } finally {
    btn.disabled = false;
  }
}

async function loadUploadList() {
  const d = await api('/api/uploads');
  const el = $('upload-list');
  const list = d.files || [];
  if (!list.length) { el.innerHTML = ''; return; }
  el.innerHTML = list.map(f =>
    `<div class="up-item">🖼️ ${esc(f)}<span class="up-time"></span></div>`
  ).join('');
}

// ---------- 渲染 ----------
function renderWeekstrip(weeks, selected, weekNo) {
  const el = $('weekstrip');
  if (!weeks || !weeks.length) {
    el.innerHTML = '<span class="tip">还没有课表：上传课表截图后，可按周点击查看每一周</span>';
    return;
  }
  let html = '';
  for (const w of weeks) {
    const cur = w === weekNo ? ' cur' : '';
    html += `<span class="wtab ${w === selected ? 'active' : ''}${cur}" data-week="${w}">第${w}周</span>`;
  }
  el.innerHTML = html;
  el.querySelectorAll('.wtab').forEach(tab => {
    tab.onclick = () => { INLINE_EDIT_ID = null; loadData(parseInt(tab.dataset.week)); };
  });
}

function renderCourses(courses, mode) {
  CUR_COURSES = courses;
  const thead = document.querySelector('#course-table thead');
  const tbody = document.querySelector('#course-table tbody');
  const today = new Date().getDay(); // 0=周日
  const todayDay = today === 0 ? 7 : today;

  let head = '<tr><th>节次</th>';
  for (let d = 1; d <= 7; d++) head += `<th>${DAYS[d - 1]}</th>`;
  head += '</tr>';
  thead.innerHTML = head;

  let maxSec = 11;
  courses.forEach(c => { maxSec = Math.max(maxSec, c.end_sec); });

  const grid = Array.from({ length: maxSec }, () => Array(7).fill(null));
  courses.forEach(c => {
    for (let s = c.start_sec; s <= c.end_sec; s++) {
      grid[s - 1][c.day - 1] = c;
    }
  });

  let rows = '';
  for (let s = 0; s < maxSec; s++) {
    rows += `<tr><td class="day-hd">第${s + 1}节</td>`;
    for (let d = 0; d < 7; d++) {
      const c = grid[s][d];
      const isToday = (d + 1 === todayDay);
      if (c && c.start_sec === s + 1) {
        const rs = c.end_sec - c.start_sec + 1;
        if (INLINE_EDIT_ID != null && String(INLINE_EDIT_ID) === String(c.id)) {
          rows += `<td class="course-cell editing ${isToday ? 'today' : ''}" rowspan="${rs}">
            <span class="del" data-type="course" data-id="${c.id}" title="删除">✕</span>
            <div class="ie-title">修改课程</div>
            <input id="ie-name" class="ie" type="text" value="${esc(c.name)}" placeholder="课程名">
            <input id="ie-teacher" class="ie" type="text" value="${esc(c.teacher || '')}" placeholder="教师">
            <select id="ie-day" class="ie">${[1,2,3,4,5,6,7].map(d => `<option value="${d}"${d === c.day ? ' selected' : ''}>${DAYS[d - 1]}</option>`).join('')}</select>
            <div class="ie-secs">
              <input id="ie-start" class="ie" type="number" min="1" max="12" value="${c.start_sec}">
              <span>-</span>
              <input id="ie-end" class="ie" type="number" min="1" max="12" value="${c.end_sec}">
            </div>
            <input id="ie-loc" class="ie" type="text" value="${esc(c.location || '')}" placeholder="地点">
            ${mode === 'manual' ? `<input id="ie-weeks" class="ie" type="text" value="${esc(c.weeks || '')}" placeholder="周次(空=每周)">` : ''}
            <div class="ie-btns">
              <button id="ie-save" class="primary" type="button">保存</button>
              <button id="ie-cancel" type="button">取消</button>
            </div>
          </td>`;
        } else {
          const meta = [c.location || '', c.teacher || '', (c.weeks ? c.weeks + '周' : '每周')].filter(Boolean).join(' · ');
          rows += `<td class="course-cell ${isToday ? 'today' : ''}" rowspan="${rs}" data-cid="${c.id}">
            <span class="del" data-type="course" data-id="${c.id}" title="删除">✕</span>
            <span class="edit" data-id="${c.id}" title="编辑并保存">✎</span>
            <div class="cname">${esc(c.name)}</div>
            <div class="cmeta">${esc(meta)}</div>
          </td>`;
        }
      } else if (!c) {
        rows += '<td></td>';
      }
    }
    rows += '</tr>';
  }
  tbody.innerHTML = rows;
  document.querySelectorAll('.course-cell .del').forEach(el => {
    el.onclick = () => delCourse(el.dataset.id);
  });
  document.querySelectorAll('.course-cell .edit').forEach(el => {
    el.onclick = (ev) => { ev.stopPropagation(); openInlineEdit(el.dataset.id); };
  });
  document.querySelectorAll('.course-cell[data-cid]').forEach(td => {
    td.onclick = (ev) => {
      if (ev.target.closest('.del') || ev.target.closest('.edit')) return;
      openInlineEdit(td.dataset.cid);
    };
  });
  const ieSave = document.getElementById('ie-save');
  if (ieSave) {
    ieSave.onclick = () => saveInlineCourse(INLINE_EDIT_ID);
    const ieCancel = document.getElementById('ie-cancel');
    if (ieCancel) ieCancel.onclick = () => { INLINE_EDIT_ID = null; renderCourses(CUR_COURSES, CUR_VIEW.mode); };
    const ieName = document.getElementById('ie-name');
    if (ieName) setTimeout(() => ieName.focus(), 0);
  }
  const empty = !courses.length;
  if (empty) {
    const tip = mode === 'week'
      ? `第${CUR_VIEW.week}周暂无课程`
      : '暂无课程，上传课表截图或手动添加';
    tbody.innerHTML = `<tr><td colspan="8" class="empty">${tip}</td></tr>`;
  }
}

function renderExams(exams) {
  CUR_EXAMS = exams;
  const tbody = document.querySelector('#exam-table tbody');
  if (!exams.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="empty">暂无考试安排</td></tr>';
    return;
  }
  tbody.innerHTML = exams.map(e => `
    <tr>
      <td>${esc(e.name)}</td>
      <td>${esc(e.exam_time)}</td>
      <td>${esc(e.location || '-')}</td>
      <td>${esc(e.seat || '-')}</td>
      <td><span class="edit" data-id="${e.id}" title="编辑并保存">✎</span><span class="del" data-type="exam" data-id="${e.id}">✕</span></td>
    </tr>`).join('');
  document.querySelectorAll('#exam-table .del').forEach(el => {
    el.onclick = () => delExam(el.dataset.id);
  });
  document.querySelectorAll('#exam-table .edit').forEach(el => {
    el.onclick = () => startEditExam(el.dataset.id);
  });
}

async function delCourse(id) {
  const q = CUR_VIEW.mode === 'week' ? '?week=1' : '';
  await api('/api/course/' + id + q, 'DELETE');
  showAlert('课程已删除 ✓', true);
  await loadData(CUR_VIEW.week);
}
async function delExam(id) {
  await api('/api/exam/' + id, 'DELETE');
  showAlert('考试已删除 ✓', true);
  await loadData(CUR_VIEW.week);
}

// ---------- 课表内直接修改 ----------
function openInlineEdit(id) {
  INLINE_EDIT_ID = id;
  renderCourses(CUR_COURSES, CUR_VIEW.mode);
}

async function saveInlineCourse(id) {
  const name = $('ie-name').value.trim();
  const day = parseInt($('ie-day').value);
  const start = parseInt($('ie-start').value);
  const end = parseInt($('ie-end').value);
  if (!name || !day) { showAlert('请填写课程名和星期', false); return; }
  if (!(start >= 1 && end >= start && end <= 12)) { showAlert('节次范围不正确（1-12）', false); return; }
  const body = {
    name, teacher: $('ie-teacher').value.trim(), day,
    start_sec: start, end_sec: end, location: $('ie-loc').value.trim(),
  };
  const wk = $('ie-weeks');
  if (wk) body.weeks = wk.value.trim();
  const q = CUR_VIEW.mode === 'week' ? '?week=1' : '';
  const r = await api('/api/course/' + id + q, 'PUT', body);
  if (r.ok) {
    INLINE_EDIT_ID = null;
    showAlert('已保存 ✓', true);
    await loadData(CUR_VIEW.week);
  } else {
    showAlert('保存失败：' + (r.error || '未知错误'), false);
  }
}

async function loadData(week) {
  const q = week != null ? ('?week=' + week) : '';
  const d = await api('/api/data' + q);
  CUR_VIEW = { mode: d.mode, week: d.selected_week };
  renderWeekstrip(d.weeks || [], d.selected_week, d.week_no);
  renderCourses(d.courses || [], d.mode);
  renderExams(d.exams || []);
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

// ---------- 手动添加 ----------
async function addCourse() {
  const name = $('c-name').value.trim();
  const day = parseInt($('c-day').value);
  const start = parseInt($('c-start').value);
  const end = parseInt($('c-end').value);
  if (!name || !day) { showAlert('请填写课程名和星期', false); return; }
  if (!(start >= 1 && end >= start && end <= 12)) { showAlert('节次范围不正确（1-12）', false); return; }
  const body = {
    name, day, start_sec: start, end_sec: end,
    teacher: $('c-teacher').value.trim(),
    weeks: $('c-weeks').value.trim(),
    location: $('c-loc').value.trim(),
  };
  const editing = EDIT_COURSE;
  let r;
  if (editing != null) {
    const q = CUR_VIEW.mode === 'week' ? '?week=1' : '';
    r = await api('/api/course/' + editing + q, 'PUT', body);
  } else {
    r = await api('/api/course', 'POST', body);
  }
  if (r.ok) {
    showAlert(editing != null ? '修改已保存 ✓' : '课程已添加 ✓', true);
    cancelEditCourse();
    await loadData(CUR_VIEW.week);
  } else {
    showAlert('保存失败：' + (r.error || '未知错误'), false);
  }
}

async function addExam() {
  const name = $('e-name').value.trim();
  const time = $('e-time').value.trim();
  if (!name || !time) { showAlert('请填写科目和时间', false); return; }
  const body = {
    name, exam_time: time,
    location: $('e-loc').value.trim(),
    seat: $('e-seat').value.trim(),
  };
  const editing = EDIT_EXAM;
  const r = editing != null
    ? await api('/api/exam/' + editing, 'PUT', body)
    : await api('/api/exam', 'POST', body);
  if (r.ok) {
    showAlert(editing != null ? '修改已保存 ✓' : '考试已添加 ✓', true);
    cancelEditExam();
    await loadData(CUR_VIEW.week);
  } else {
    showAlert('保存失败：' + (r.error || '未知错误'), false);
  }
}

// ---------- 考试截图上传 ----------
async function uploadExam() {
  const files = $('exam-files').files;
  if (!files.length) { showAlert('请先选择考试截图', false); return; }
  const btn = $('btn-upload-exam');
  btn.disabled = true;
  const st = $('exam-upload-status');
  st.textContent = '正在上传并识别考试安排…';
  st.className = 'status';
  try {
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    const r = await fetch('/api/upload_exam', { method: 'POST', body: fd });
    const data = await r.json();
    if (data.ok) {
      let msg = `识别完成：新增 ${data.added} 场考试`;
      if (data.errors && data.errors.length) msg += '；部分图片识别失败';
      if (!data.added) msg += '（没识别到考试信息，请点「手动设置考试」填写）';
      st.textContent = msg;
      st.className = 'status ok';
      showAlert(msg, true);
      $('exam-files').value = '';
      loadUploadList();
      await loadData(CUR_VIEW.week);
    } else {
      st.textContent = '';
      showAlert('上传失败：' + (data.error || '未知错误'), false);
    }
  } catch (e) {
    showAlert('上传异常：' + e, false);
  } finally {
    btn.disabled = false;
  }
}

// ---------- 手动编辑 ----------
function startEditCourse(id) {
  const c = CUR_COURSES.find(x => String(x.id) === String(id));
  if (!c) return;
  EDIT_COURSE = c.id;
  $('c-name').value = c.name || '';
  $('c-teacher').value = c.teacher || '';
  $('c-day').value = String(c.day);
  $('c-start').value = c.start_sec;
  $('c-end').value = c.end_sec;
  $('c-weeks').value = c.weeks || '';
  $('c-loc').value = c.location || '';
  $('btn-add-course').textContent = '保存修改';
  $('btn-cancel-course').classList.remove('hidden');
  document.querySelector('#course-table').closest('.card').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function cancelEditCourse() {
  EDIT_COURSE = null;
  $('c-name').value = $('c-teacher').value = $('c-weeks').value = $('c-loc').value = '';
  $('c-day').value = '1';
  $('c-start').value = 1;
  $('c-end').value = 2;
  $('btn-add-course').textContent = '添加课程';
  $('btn-cancel-course').classList.add('hidden');
}

function startEditExam(id) {
  const e = CUR_EXAMS.find(x => String(x.id) === String(id));
  if (!e) return;
  EDIT_EXAM = e.id;
  $('e-name').value = e.name || '';
  $('e-time').value = e.exam_time || '';
  $('e-loc').value = e.location || '';
  $('e-seat').value = e.seat || '';
  $('btn-add-exam').textContent = '保存修改';
  $('btn-cancel-exam').classList.remove('hidden');
  $('exam-form').classList.remove('hidden');
  $('btn-exam-toggle').textContent = '收起手动设置';
  $('exam-form').scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function cancelEditExam() {
  EDIT_EXAM = null;
  $('e-name').value = $('e-time').value = $('e-loc').value = $('e-seat').value = '';
  $('btn-add-exam').textContent = '添加考试';
  $('btn-cancel-exam').classList.add('hidden');
  $('exam-form').classList.add('hidden');
  $('btn-exam-toggle').textContent = '手动设置考试';
}

function toggleExamForm() {
  const form = $('exam-form');
  if (form.classList.contains('hidden')) {
    form.classList.remove('hidden');
    $('btn-exam-toggle').textContent = '收起手动设置';
  } else {
    cancelEditExam();
  }
}

// ---------- 初始化 ----------
$('btn-upload').onclick = uploadShots;
$('btn-upload-exam').onclick = uploadExam;
$('btn-exam-toggle').onclick = toggleExamForm;
$('btn-cancel-exam').onclick = cancelEditExam;
$('btn-cancel-course').onclick = cancelEditCourse;
$('btn-testpush').onclick = testPush;
$('btn-save').onclick = saveConfig;
$('btn-add-course').onclick = addCourse;
$('btn-add-exam').onclick = addExam;

loadConfig();
loadData();
loadUploadList();
