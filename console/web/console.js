'use strict';

const byId = id => document.getElementById(id);
const labels = {
  issued: 'Выдана', in_progress: 'В работе', submitted: 'На проверке',
  accepted: 'Зачтена', returned: 'Возвращена', revoked: 'Отозвана'
};
const date = value => new Date(value).toLocaleString('ru-RU');
let token;
let studentUrl;

function element(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function request(path, body) {
  const response = await fetch(path, body === undefined ? undefined : {
    method: 'POST',
    headers: {
      'X-Console-Token': token,
      'Content-Type': body instanceof File ? 'application/json' : 'application/json; charset=utf-8'
    },
    body: body instanceof File ? body : JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function notice(message, error = false) {
  const box = byId('message');
  box.textContent = message;
  box.classList.toggle('error', error);
}

function download(assignment) {
  return '/export/' + assignment.assignmentId + '/' + assignment.revision;
}

function reportDetails(round) {
  const details = document.createElement('details');
  const items = round.report.items;
  const due = round.assignment.dueAt;
  const late = due && Date.parse(round.receivedAt) > Date.parse(due);
  details.append(element('summary', 'Решено ' + items.length + ' из ' +
    round.assignment.template.tasks.length + ' · Принят ' + date(round.receivedAt) +
    (late ? ' · После срока' : '')));
  const byTask = new Map(items.map(item => [item.taskId, item]));
  for (const task of round.assignment.template.tasks) {
    const item = byTask.get(task.id);
    details.append(element('h4', task.title), element('p',
      'Попыток: ' + item.attempts + ' · Подсказок: ' + item.hintsOpened + ' · Время: ' + item.activeSeconds + ' с',
      'meta'), element('pre', item.code));
  }
  return details;
}

function bind(form, action) {
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const buttons = Array.from(form.querySelectorAll('button'));
    buttons.forEach(button => { button.disabled = true; });
    notice('');
    try {
      await action(event.submitter);
    } catch (error) {
      notice(error.message, true);
    } finally {
      buttons.forEach(button => { button.disabled = false; });
    }
  });
}

function decisionForm(assignment) {
  const form = document.createElement('form');
  const label = element('label', 'Комментарий к доработке');
  const comment = document.createElement('textarea');
  comment.maxLength = 4000;
  comment.rows = 2;
  label.append(comment);
  const controls = element('div', '', 'controls');
  const accept = element('button', 'Зачесть');
  accept.value = 'accepted';
  const sendBack = element('button', 'Вернуть на доработку', 'secondary');
  sendBack.value = 'returned';
  controls.append(accept, sendBack);
  form.append(label, controls);
  bind(form, async button => {
    const decision = button.value;
    const next = await request('/decision', {
      assignmentId: assignment.assignmentId,
      revision: assignment.revision,
      decision,
      comment: comment.value
    });
    await refresh();
    notice(next ? 'Создан раунд ' + next.revision + '. Скачай новый .vkat и передай его ученику вместе с комментарием.'
      : 'Отработка зачтена.');
  });
  return form;
}

function linkControls(assignment) {
  const box = element('div', '', 'link-control');
  const controls = element('div', '', 'controls');
  const create = element('button', 'Создать ссылку', 'secondary');
  const revoke = element('button', 'Отозвать ссылку', 'secondary');
  const label = element('label', 'Персональная ссылка');
  const field = document.createElement('input');
  field.readOnly = true;
  label.hidden = true;
  label.append(field);
  controls.append(create, revoke);
  box.append(controls, label);
  create.disabled = !studentUrl;
  create.onclick = async () => {
    create.disabled = true;
    try {
      const result = await request('/student', { action: 'link',
        assignmentId: assignment.assignmentId, revision: assignment.revision });
      field.value = result.link;
      label.hidden = false;
      field.focus();
      field.select();
      notice('Ссылка готова. Передай её ученику.');
    } catch (error) {
      notice(error.message, true);
    } finally {
      create.disabled = !studentUrl;
    }
  };
  revoke.onclick = async () => {
    try {
      await request('/student', { action: 'revoke',
        assignmentId: assignment.assignmentId, revision: assignment.revision });
      field.value = '';
      label.hidden = true;
      notice('Ссылка отозвана.');
    } catch (error) {
      notice(error.message, true);
    }
  };
  return box;
}

function card(round) {
  const assignment = round.assignment;
  const article = document.createElement('article');
  article.append(element('h3', assignment.studentLabel + ' · ' + assignment.template.title),
    element('p', 'Раунд ' + assignment.revision + ' · ' + labels[round.status] +
      (assignment.dueAt ? ' · Срок ' + date(assignment.dueAt) : ''), 'meta'));
  if (round.progress) {
    const solved = round.progress.items.filter(item => item.passed).length;
    article.append(element('p', 'Решено ' + solved + ' из ' + assignment.template.tasks.length +
      ' · Последняя синхронизация ' + date(round.syncedAt), 'meta'));
  }
  if (round.comment) article.append(element('p', 'Комментарий: ' + round.comment));
  if (round.report) article.append(reportDetails(round));
  if (round.status === 'submitted') article.append(decisionForm(assignment));
  if (round.status === 'issued' || round.status === 'in_progress') {
    const link = element('a', 'Скачать .vkat', 'button secondary');
    link.href = download(assignment);
    article.append(link, linkControls(assignment));
  }
  return article;
}

async function refresh() {
  const state = await request('/state');
  token = state.token;
  byId('backup').querySelector('button').disabled = false;
  byId('network').textContent = state.interface && !state.interface.startsWith('127.')
    ? 'Локальная сеть · ' + state.interface + ' · HTTP без шифрования'
    : 'Только этот компьютер';
  studentUrl = state.studentUrl;
  byId('student-status').textContent = studentUrl ? 'Приём открыт · ' + studentUrl : 'Приём закрыт';
  const toggle = byId('student-toggle');
  toggle.disabled = false;
  toggle.textContent = studentUrl ? 'Остановить приём' : 'Запустить приём';
  const select = byId('template');
  const selected = select.value;
  select.replaceChildren(...state.templates.map(template => new Option(
    template.title + ' · версия ' + template.version + ' · задач ' + template.count,
    JSON.stringify([template.id, template.version]))));
  if (Array.from(select.options).some(option => option.value === selected)) select.value = selected;
  byId('history').replaceChildren(...(state.rounds.length ? state.rounds.map(card) :
    [element('p', 'Выдачи появятся после создания первой отработки.', 'meta')]));
}

bind(byId('backup'), async () => {
  const result = await request('/backup', {});
  notice('Копия проверена и сохранена в backups/' + result.file);
});

bind(byId('student-control'), async () => {
  await request('/student', { action: studentUrl ? 'stop' : 'start' });
  await refresh();
  notice(studentUrl ? 'Приём по ссылке открыт.' : 'Приём по ссылке остановлен.');
});

bind(byId('issue'), async () => {
  const [templateId, templateVersion] = JSON.parse(byId('template').value);
  const due = byId('due').value;
  const assignment = await request('/issue', {
    templateId, templateVersion, studentLabel: byId('student').value,
    allowHints: byId('hints').checked,
    dueAt: due ? new Date(due).toISOString() : null
  });
  const link = document.createElement('a');
  link.href = download(assignment);
  link.download = '';
  document.body.append(link);
  link.click();
  link.remove();
  await refresh();
  notice('Отработка выдана.');
});

bind(byId('import'), async () => {
  const input = byId('report');
  const file = input.files[0];
  if (!file || !file.name.toLowerCase().endsWith('.vkat-report')) throw new Error('Выберите файл .vkat-report.');
  const result = await request('/reports', file);
  input.value = '';
  await refresh();
  notice(result.duplicate ? 'Этот отчёт уже принят ' + date(result.receivedAt) + '.' : 'Отчёт принят. Его можно проверить в истории.');
});

byId('refresh-history').addEventListener('click', () => {
  refresh().catch(error => notice(error.message, true));
});
refresh().catch(error => notice(error.message, true));
