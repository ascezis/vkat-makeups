'use strict';

const byId = id => document.getElementById(id);
const labels = {
  issued: 'Выдана', in_progress: 'В работе', submitted: 'На проверке',
  accepted: 'Зачтена', returned: 'Возвращена', revoked: 'Отменена'
};
const icons = {
  list: 'M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  settings: 'M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zM13 14h4v6h-4z',
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2l-2 2v1m0 3v.2',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  download: 'M12 3v13m-5-5 5 5 5-5M4 15v5h16v-5',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  plus: 'M12 4v16M4 12h16', close: 'M5 5l14 14M19 5 5 19',
  refresh: 'M20 5v5h-5M4 19v-5h5M4 9a8.5 8.5 0 0 1 16 1M20 15a8.5 8.5 0 0 1-16-1',
  down: 'M5 9l7 7 7-7',
  database: 'M3 6a9 3 0 1 1 18 0 9 3 0 1 1-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0',
  link: 'M9 15l6-6m-5-2 3-3a5 5 0 1 1 7 7l-3 3m-3 3-3 3a5 5 0 1 1-7-7l3-3'
};

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', icons[name]);
  for (const [k,v] of Object.entries({ viewBox:'0 0 24 24', width:18, height:18, fill:'none',
    stroke:'currentColor', 'stroke-width':1.7, 'stroke-linecap':'round', 'aria-hidden':true })) svg.setAttribute(k,v);
  svg.append(path);
  return svg;
}
document.querySelectorAll('[data-icon]').forEach(node => node.prepend(icon(node.dataset.icon)));
const date = value => new Date(value).toLocaleString('ru-RU', {day:'2-digit', month:'short',hour:'2-digit',minute:'2-digit'});
const key = a => a.assignmentId + ':' + a.revision;
const identity = a => ({assignmentId:a.assignmentId, revision:a.revision});
const str = value => value.trim().toLocaleLowerCase('ru').replaceAll('ё', 'е');
const matches = (text, query) => str(query).split(/\s+/).every(word => str(text).includes(word));
const selection = t => JSON.stringify([t.id, t.version]);
const links = new Map();
const drafts = new Map();
let token, studentUrl, current, filter = 'all', templates = [], groups = [], refreshId = 0;
const views = {journal:'Отработки', catalog:'Комплекты', service:'Сервис'};

function element(tag, value = '', className = '') {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = className;
  return node;
}

async function request(path, body) {
  const response = await fetch(path, body === undefined ? undefined : {
    method:'POST', headers:{'X-Console-Token':token, 'Content-Type':'application/json; charset=utf-8'},
    body:body instanceof File ? body : JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function notice(message = '', error = false) {
  const box = byId('message');
  box.textContent = message;
  box.classList.toggle('error', error);
  if (error && box.getBoundingClientRect().top < 0) box.scrollIntoView({block:'center'});
}

async function perform(node, action) {
  if (node.dataset.busy) return;
  node.dataset.busy = '1';
  const buttons = node.matches('button') ? [node] : [...node.querySelectorAll('button')];
  const error = node.querySelector('.error');
  buttons.forEach(b => b.disabled = true);
  if (error) error.textContent = '';
  notice();
  try {
    await action();
  } catch (e) {
    const message = e instanceof TypeError ? 'Нет связи с пультом. Проверь окно запуска и обнови журнал.' : e.message;
    if (error && node.closest('dialog[open]')) error.textContent = message;
    else notice(message, true);
  } finally {
    buttons.forEach(b => b.disabled = false);
    delete node.dataset.busy;
  }
}

function button(text, action, cls = 'secondary') {
  const btn = element('button', text, cls);
  btn.type = 'button';
  btn.onclick = () => perform(btn, action);
  return btn;
}
function bind(form, action) {
  form.onsubmit = event => {
    event.preventDefault();
    perform(form, () => action(event.submitter));
  };
}
function confirmAction(title, reason) {
  const dialog = byId('confirm-dialog');
  byId('confirm-title').textContent = title;
  byId('reason').textContent = reason;
  dialog.returnValue = '';
  return new Promise(resolve => {
    dialog.onclose = () => resolve(dialog.returnValue === 'yes');
    dialog.showModal();
  });
}

function navigate() {
  const view = Object.hasOwn(views, location.hash.slice(1)) ? location.hash.slice(1) : 'journal';
  for (const id of Object.keys(views)) {
    byId(id).hidden = view !== id;
    const link = document.querySelector('nav a[href="#' + id + '"]');
    if (view === id) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  byId('title').textContent = views[view];
  document.title = views[view] + ' · Пульт ВКАТ';
  byId('actions').hidden = view === 'service';
  byId('open-import').hidden = view !== 'journal';
  if (view === 'catalog') renderCatalog();
  window.scrollTo(0,0);
}
window.addEventListener('hashchange', navigate);
document.querySelectorAll('a[href^="#"]').forEach(a => a.addEventListener('click', () => notice()));
document.querySelectorAll('.close').forEach(b => b.onclick = () => b.closest('dialog').close());
byId('help').onclick = () => byId('help-dialog').showModal();
byId('open-import').onclick = () => {
  byId('import').reset();
  byId('import').querySelector('.error').textContent = '';
  byId('import-dialog').showModal();
};

function preview(template) {
  const details = element('details');
  const list = element('ol');
  for (const task of template.tasks) {
    const li = element('li');
    li.append(element('strong',task.title),element('p',task.assignment));
    list.append(li);
  }
  details.append(element('summary','Задания · ' + template.count),list);
  return details;
}
function renderCatalog() {
  const variant = byId('variant').value;
  const list = templates.filter(t => matches(t.title, byId('catalog-search').value)
    && (!variant || t.title.includes('Вариант ' + variant)));
  byId('catalog-count').textContent = list.length + ' из ' + templates.length;
  byId('templates').replaceChildren(...list.map(t => {
    const card = element('div','','tile panel');
    card.append(element('h3',t.title), preview(t), button('Выдать →', () => openIssue(t)));
    return card;
  }));
  if (!list.length) byId('templates').append(element('p','Ничего не найдено. Измени запрос или вариант.', 'meta'));
}
byId('catalog-search').oninput = byId('variant').onchange = renderCatalog;
function showPreview() {
  const t = templates.find(t => selection(t) === byId('template').value);
  byId('preview').replaceChildren(t ? preview(t) : element('p','Комплект не найден', 'meta'));
}
function fillTemplates(value) {
  const select = byId('template');
  const options = templates.filter(t => matches(t.title, byId('find-template').value));
  select.replaceChildren(...options.map(t => new Option(t.title + (t.version > 1 ? ' · v' + t.version : ''), selection(t))));
  if (options.some(t => selection(t) === value)) select.value = value;
  showPreview();
}
byId('find-template').oninput = () => fillTemplates(byId('template').value);
byId('template').onchange = showPreview;
function openIssue(template, student = '') {
  byId('issue').reset();
  byId('student').value = student;
  byId('issue').querySelector('.error').textContent = '';
  fillTemplates(template && selection(template));
  byId('issue-dialog').showModal();
}
byId('open-issue').onclick = () => openIssue();

function reportDetails(round, expanded) {
  const details = element('details','','report');
  details.open = expanded;
  const items = round.report.items;
  const due = round.assignment.dueAt;
  const late = due && Date.parse(round.receivedAt) > Date.parse(due);
  details.append(element('summary', 'Решено ' + items.length + ' из ' +
    round.assignment.template.tasks.length + ' · Принят ' + date(round.receivedAt) + (late ? ' · После срока' : '')));
  const byTask = new Map(items.map(item => [item.taskId, item]));
  for (const task of round.assignment.template.tasks) {
    const item = byTask.get(task.id);
    details.append(element('h4',task.title),element('p',task.assignment),element('p',
      'Попыток: ' + item.attempts + ' · Подсказок: ' + item.hintsOpened + ' · Время: ' + item.activeSeconds + ' с',
      'meta'), element('pre', item.code));
  }
  return details;
}

function decisionForm(a) {
  const form = element('form');
  const label = element('label', 'Комментарий к доработке');
  const comment = element('textarea');
  comment.maxLength = 4000;
  comment.rows = 2;
  comment.value = drafts.get(key(a)) || '';
  comment.oninput = () => {
    drafts.set(key(a), comment.value);
    comment.setCustomValidity('');
  };
  label.append(comment);
  const controls = element('div', '', 'row');
  const accept = element('button', 'Зачесть');
  accept.value = 'accepted';
  accept.formNoValidate = true;
  const sendBack = element('button', 'Вернуть на доработку', 'secondary');
  sendBack.value = 'returned';
  controls.append(accept, sendBack);
  form.append(label, controls);
  bind(form, async submitter => {
    const decision = submitter.value;
    if (decision === 'returned' && !comment.value.trim()) {
      comment.setCustomValidity('Напиши, что нужно исправить.');
      comment.reportValidity();
      return;
    }
    const accepting = decision === 'accepted';
    if (!await confirmAction(accepting ? 'Зачесть работу?' : 'Вернуть работу?',
      a.studentLabel + ' · ' + a.template.title + '. ' + (accepting
        ? 'Раунд будет закрыт.' : 'Будет создан новый раунд. Передай файл и комментарий ученику.'))) return;
    const next = await request('/decision', {...identity(a), decision, comment:comment.value});
    drafts.delete(key(a));
    await reveal(a.assignmentId);
    notice(next ? 'Создан раунд ' + next.revision + '. Передай ученику новую выдачу и комментарий.' : 'Отработка зачтена.');
  });
  return form;
}

function download(a) {
  const link = element('a','Скачать .vkat','button secondary');
  link.href = '/export/' + a.assignmentId + '/' + a.revision;
  link.prepend(icon('download'));
  return link;
}

const active = r => ['issued','in_progress'].includes(r.status);
const late = r => active(r) && Date.parse(r.assignment.dueAt) < Date.now();
function delivery(round) {
  const a = round.assignment;
  const actions = element('div','','row');
  actions.append(download(a));
  if (studentUrl) {
    actions.append(button(round.hasLink ? 'Заменить ссылку' : 'Создать ссылку', async () => {
      if (round.hasLink && !await confirmAction('Заменить ссылку?', 'Прежняя ссылка перестанет работать. Передай ученику новую.')) return;
      const result = await request('/student', {action:'link', ...identity(a)});
      links.set(key(a), result.link);
      round.hasLink = true;
      renderHistory();
      const input = document.querySelector('.link-field input');
      if (input) { input.focus(); input.select(); }
    }));
  } else {
    const service = element('a','Включить приём по ссылке →','more');
    service.href = '#service';
    actions.append(service);
  }
  if (round.hasLink) {
    actions.append(button('Отозвать ссылку', async () => {
      if (!await confirmAction('Отозвать ссылку?', 'Ученик сможет сдать эту работу файлом.')) return;
      await request('/student', {action:'revoke', ...identity(a)});
      links.delete(key(a));
      await refresh();
      notice('Ссылка отозвана.');
    }));
  }
  actions.append(button('Отменить выдачу', async () => {
    if (!await confirmAction('Отменить выдачу?', a.studentLabel + ' · ' + a.template.title +
      '. Ссылка и приём отчёта файлом будут закрыты. История сохранится.')) return;
    await request('/cancel', identity(a));
    links.delete(key(a));
    await reveal(a.assignmentId);
    notice('Выдача отменена.');
  }));
  return actions;
}

function details(rounds) {
  const [r, ...older] = rounds;
  const a = r.assignment;
  const box = element('div','','details');
  box.append(element('p','Выдана ' + date(a.issuedAt) + ' · Подсказки ' +
    (a.allowHints ? 'разрешены' : 'отключены') + ' · ' + (a.dueAt ? 'Срок ' + date(a.dueAt) : 'Без срока'), 'meta'));
  if (older.length && older[0].comment) box.append(element('p','К доработке · ' + older[0].comment,'comment'));
  if (r.progress) box.append(element('p','Последняя синхронизация · ' + date(r.syncedAt),'meta'));
  if (active(r)) {
    box.append(delivery(r));
    if (r.hasLink && studentUrl && links.has(key(a))) {
      const field = element('input');
      field.value = links.get(key(a));
      field.readOnly = true;
      field.setAttribute('aria-label','Персональная ссылка');
      const line = element('div','','link-field');
      line.append(field, button('Копировать', async () => {
        field.select();
        try {
          await navigator.clipboard.writeText(field.value);
          notice('Ссылка скопирована.');
        } catch { notice('Адрес выделен. Скопируй его вручную.'); }
      }));
      box.append(line,element('p',studentUrl.startsWith('http://127.') ?
        'Ссылка работает только на этом компьютере. Для другого устройства передай файл.' :
        'Передай эту ссылку лично ученику в сети класса.', 'meta'));
    }
    const list = preview({tasks:a.template.tasks,count:a.template.tasks.length});
    box.append(list);
  }
  if (r.report) box.append(reportDetails(r,r.status === 'submitted'));
  if (older.length) {
    const archive = element('details');
    archive.append(element('summary','Прошлые раунды · ' + older.length));
    for (const old of older) {
      archive.append(element('h3','Раунд ' + old.assignment.revision + ' · ' + labels[old.status]),
        element('p',old.comment,'comment'),reportDetails(old,false));
    }
    box.append(archive);
  }
  if (r.status === 'submitted') box.append(decisionForm(a));
  if (!active(r)) box.append(button('Ещё одна выдача ученику', () => openIssue(
    templates.find(t => t.id === a.template.templateId && t.version === a.template.templateVersion), a.studentLabel)));
  return box;
}

function card(rounds) {
  const r = rounds[0], a = r.assignment;
  const article = element('article');
  const summary = element('button','','summary');
  const student = element('strong',a.studentLabel);
  student.append(element('small','Раунд ' + a.revision + ' · ' + date(a.issuedAt)));
  const subject = element('span',a.template.title,'subject');
  const solved = r.report ? r.report.items.length : r.progress?.items.filter(t => t.passed).length;
  subject.append(element('small',solved == null ? 'Задач: ' + a.template.tasks.length : 'Решено ' + solved + ' из ' + a.template.tasks.length));
  const status = element('span',labels[r.status],'status ' + r.status);
  status.prepend(element('i'));
  const time = r.receivedAt || a.dueAt;
  const after = late(r) || Date.parse(r.receivedAt) > Date.parse(a.dueAt);
  const when = element('span', time ? date(time) : 'Без срока','when meta' + (after ? ' late' : ''));
  if (time) when.append(element('small', r.receivedAt ? (after ? 'После срока' : 'Получено') : (after ? 'Просрочено' : 'Срок сдачи')));
  summary.append(student,subject,status,when,icon('down'));
  article.append(summary);
  const expand = () => {
    const open = current === a.assignmentId;
    summary.setAttribute('aria-expanded', String(open));
    if (open) article.append(details(rounds));
    else article.querySelector('.details')?.remove();
  };
  summary.onclick = () => {
    const previous = byId('history').querySelector('[aria-expanded=true]');
    if (previous && previous !== summary) {
      previous.setAttribute('aria-expanded','false');
      previous.nextElementSibling.remove();
    }
    current = current === a.assignmentId ? null : a.assignmentId;
    expand();
  };
  expand();
  return article;
}

const filters = {
  all:['Все', () => true], active:['Активные', active],
  submitted:['На проверке', r => r.status === 'submitted'], overdue:['Просрочены', late],
  accepted:['Зачтены', r => r.status === 'accepted'], revoked:['Отменены', r => r.status === 'revoked']
};
for (const [id,[title]] of Object.entries(filters)) {
  const btn = element('button',title);
  btn.dataset.filter = id;
  btn.append(element('span'));
  btn.onclick = () => { filter = id; renderHistory(); };
  byId('filters').append(btn);
}

function renderHistory() {
  const matched = groups.filter(([{assignment:a}]) => matches(a.studentLabel + ' ' + a.template.title, byId('query').value));
  for (const btn of byId('filters').children) {
    const id = btn.dataset.filter;
    btn.setAttribute('aria-pressed',String(filter === id));
    btn.querySelector('span').textContent = matched.filter(([r]) => filters[id][1](r)).length;
  }
  const visible = matched.filter(([r]) => filters[filter][1](r));
  const sort = byId('sort').value;
  if (sort === 'student') visible.sort(([a],[b]) => a.assignment.studentLabel.localeCompare(b.assignment.studentLabel,'ru'));
  if (sort === 'due') visible.sort(([a],[b]) => (Date.parse(a.assignment.dueAt) || Infinity) - (Date.parse(b.assignment.dueAt) || Infinity));
  byId('welcome').hidden = !!groups.length;
  byId('missing').hidden = !groups.length || !!visible.length;
  byId('shown').textContent = 'Выдачи · ' + visible.length + ' из ' + groups.length;
  byId('history').replaceChildren(...visible.map(card));
}
byId('sort').onchange = byId('query').oninput = renderHistory;
function resetFilters() {
  byId('query').value = '';
  byId('sort').value = 'recent';
  filter = 'all';
}
byId('reset').onclick = () => { resetFilters(); renderHistory(); };

async function refresh(reportId) {
  const id = ++refreshId;
  const state = await request('/state');
  if (id !== refreshId) return;
  token = state.token;
  studentUrl = state.studentUrl;
  templates = state.templates.sort((a,b) => a.title.localeCompare(b.title,'ru'));
  const history = new Map();
  for (const r of state.rounds) {
    const uid = r.assignment.assignmentId;
    if (!history.has(uid)) history.set(uid,[]);
    history.get(uid).push(r);
    if (reportId && r.report?.reportId === reportId) current = uid;
    if (!r.hasLink) links.delete(key(r.assignment));
  }
  groups = [...history.values()];
  byId('network').textContent = state.interface && !state.interface.startsWith('127.')
    ? 'Локальная сеть · ' + state.interface + ' · HTTP без шифрования'
    : 'Только этот компьютер';
  byId('address').textContent = studentUrl || 'Приём закрыт';
  byId('student-status').textContent = studentUrl ? 'Приём открыт' : 'Приём закрыт';
  byId('indicator').classList.toggle('open',!!studentUrl);
  const toggle = byId('student-toggle');
  toggle.disabled = false;
  toggle.textContent = studentUrl ? 'Остановить приём' : 'Запустить приём';
  byId('backup').querySelector('button').disabled = false;
  byId('open-issue').disabled = !templates.length;
  byId('open-import').disabled = false;
  byId('updated').textContent = 'Обновлено в ' + new Date().toLocaleTimeString('ru-RU');
  fillTemplates(byId('template').value);
  if (!byId('catalog').hidden) renderCatalog();
  renderHistory();
}

async function reveal(uid, reportId) {
  resetFilters();
  current = uid;
  if (location.hash !== '#journal') location.hash = 'journal';
  await refresh(reportId);
  byId('history').querySelector('[aria-expanded=true]')?.scrollIntoView({block:'nearest'});
}
bind(byId('backup'), async () => {
  const result = await request('/backup', {});
  notice('Копия проверена и сохранена в backups/' + result.file);
});
bind(byId('student-control'), async () => {
  await request('/student', {action:studentUrl ? 'stop' : 'start'});
  await refresh();
  notice(studentUrl ? 'Приём по ссылке открыт.' : 'Приём по ссылке остановлен.');
});
bind(byId('issue'), async () => {
  const [templateId,templateVersion] = JSON.parse(byId('template').value);
  const due = byId('due').value;
  const studentLabel = byId('student').value.trim();
  if (!studentLabel) throw new Error('Введи имя или псевдоним.');
  const a = await request('/issue', {templateId, templateVersion, studentLabel,
    allowHints:byId('hints').checked, dueAt:due ? new Date(due).toISOString() : null});
  byId('issue-dialog').close();
  const link = download(a);
  link.download = '';
  document.body.append(link);
  link.click();
  link.remove();
  await reveal(a.assignmentId);
  notice('Отработка выдана. Передай файл ученику или создай ссылку в карточке.');
});
bind(byId('import'), async () => {
  const file = byId('report').files[0];
  if (!file || !file.name.toLowerCase().endsWith('.vkat-report')) throw new Error('Выбери файл .vkat-report.');
  const result = await request('/reports', file);
  byId('import-dialog').close();
  await reveal(null,result.reportId);
  notice(result.duplicate ? 'Этот отчёт уже принят ' + date(result.receivedAt) + '.' : 'Отчёт принят. Проверь решения.');
});
byId('refresh-history').onclick = () => perform(byId('refresh-history'), async () => refresh());
byId('open-import').disabled = byId('open-issue').disabled = true;
navigate();
refresh().catch(error => notice(error.message,true));
