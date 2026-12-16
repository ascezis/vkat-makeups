'use strict';

const maxBytes = 2 * 1024 * 1024;
const byId = id => document.getElementById(id);
const uuid = value => typeof value === 'string' &&
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
const identifier = value => typeof value === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(value);
const integer = (value, min = 0) => Number.isSafeInteger(value) && value >= min;
const bounded = (value, max, empty = false) => typeof value === 'string' &&
  (empty || Boolean(value.trim())) && [...value].length <= max;
const array = (value, max) => Array.isArray(value) && value.length > 0 && value.length <= max;

function requireValid(condition, message) {
  if (!condition) throw new Error(message);
}

function fields(value, names, message) {
  requireValid(value && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).length === names.length && names.every(key => Object.hasOwn(value, key)), message);
}

function timestamp(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$/.test(value)) return false;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 19) === value.slice(0, 19);
}

async function readFile(file, suffix) {
  requireValid(file && file.name.toLowerCase().endsWith(suffix), 'Выберите файл ' + suffix + '.');
  requireValid(file.size <= maxBytes, 'Файл превышает 2 МиБ.');
  const source = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer());
  const document = JSON.parse(source);
  const stack = [];
  const tokens = /"(?:\\.|[^"\\])*"\s*:?|[{}\[\]]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
  for (const [token] of source.matchAll(tokens)) {
    if (token === '{' || token === '[') {
      stack.push(token === '{' ? new Set() : null);
      requireValid(stack.length <= 20, 'Слишком глубокое вложение JSON.');
    } else if (token === '}' || token === ']') {
      stack.pop();
    } else if (token.endsWith(':')) {
      const keys = stack.at(-1);
      const key = JSON.parse(token.slice(0, -1));
      requireValid(!keys.has(key), 'В JSON повторяется ключ.');
      keys.add(key);
    } else if (!token.startsWith('"')) {
      requireValid(/^-?\d+$/.test(token) && Number.isSafeInteger(Number(token)), 'Ожидалось безопасное целое число.');
    }
  }
  return document;
}

function readAssignment(assignment) {
  const invalid = 'Некорректная исходная выдача v1.';
  fields(assignment, ['schemaVersion', 'kind', 'assignmentId', 'revision', 'studentLabel',
    'issuedAt', 'dueAt', 'allowHints', 'template'], invalid);
  requireValid(assignment.schemaVersion === 1 && assignment.kind === 'assignment' &&
    uuid(assignment.assignmentId) && integer(assignment.revision, 1) &&
    bounded(assignment.studentLabel, 160) && timestamp(assignment.issuedAt) &&
    (assignment.dueAt === null || (timestamp(assignment.dueAt) && Date.parse(assignment.dueAt) > Date.parse(assignment.issuedAt))) &&
    typeof assignment.allowHints === 'boolean', invalid);

  const template = assignment.template;
  fields(template, ['schemaVersion', 'kind', 'templateId', 'templateVersion', 'topicId', 'title', 'tasks'], invalid);
  requireValid(template.schemaVersion === 1 && template.kind === 'template' &&
    identifier(template.templateId) && integer(template.templateVersion, 1) && identifier(template.topicId) &&
    bounded(template.title, 160) && array(template.tasks, 40), invalid);
  const ids = new Set();
  for (const task of template.tasks) {
    fields(task, ['id', 'type', 'title', 'assignment', 'starterCode', 'hint', 'functionName', 'tests'], invalid);
    requireValid(identifier(task.id) && !ids.has(task.id) && task.type === 'code' &&
      bounded(task.title, 160) && bounded(task.assignment, 4096) && bounded(task.starterCode, 32768, true) &&
      bounded(task.hint, 2048, true) && identifier(task.functionName) && array(task.tests, 50), invalid);
    ids.add(task.id);
    for (const test of task.tests) {
      fields(test, ['args', 'returns'], invalid);
      requireValid(Array.isArray(test.args) && test.args.length <= 10, invalid);
    }
  }
}

function readReport(report, assignment) {
  const invalid = 'Некорректный отчёт v1.';
  fields(report, ['schemaVersion', 'kind', 'assignmentId', 'revision', 'reportId', 'submittedAt', 'items'], invalid);
  requireValid(report.schemaVersion === 1 && report.kind === 'report' && uuid(report.assignmentId) &&
    integer(report.revision, 1) && uuid(report.reportId) && timestamp(report.submittedAt) && array(report.items, 40), invalid);
  requireValid(report.assignmentId === assignment.assignmentId && report.revision === assignment.revision,
    'Отчёт относится к другой выдаче или раунду.');
  const remaining = new Set(assignment.template.tasks.map(task => task.id));
  for (const entry of report.items) {
    fields(entry, ['taskId', 'code', 'attempts', 'hintsOpened', 'activeSeconds', 'passed'], invalid);
    requireValid(remaining.delete(entry.taskId), 'В отчёте есть неизвестное или повторяющееся задание.');
    requireValid(entry.passed === true && bounded(entry.code, 32768) && integer(entry.attempts, 1) &&
      integer(entry.hintsOpened) && integer(entry.activeSeconds), invalid);
    requireValid(assignment.allowHints || entry.hintsOpened === 0, 'Счётчик подсказок не соответствует условиям выдачи.');
  }
  requireValid(remaining.size === 0, 'В отчёте отсутствуют решения некоторых заданий.');
}

function metrics(entry) {
  return 'Попыток: ' + entry.attempts + ' · Подсказок: ' + entry.hintsOpened + ' · Время: ' + entry.activeSeconds + ' с';
}

function render(assignment, report) {
  byId('title').textContent = assignment.template.title;
  byId('student').textContent = assignment.studentLabel + ' · раунд ' + assignment.revision +
    ' · Отчёт сформирован ' + new Date(report.submittedAt).toLocaleString('ru-RU');
  const sums = { attempts: 0n, hintsOpened: 0n, activeSeconds: 0n };
  const solutions = new Map(report.items.map(entry => [entry.taskId, entry]));
  const sections = assignment.template.tasks.map(task => {
    const entry = solutions.get(task.id);
    const section = byId('solution').content.cloneNode(true);
    section.querySelector('h3').textContent = task.title;
    section.querySelector('.metrics').textContent = metrics(entry);
    section.querySelector('code').textContent = entry.code;
    for (const key of Object.keys(sums)) sums[key] += BigInt(entry[key]);
    return section;
  });
  byId('totals').textContent = 'Решено ' + report.items.length + ' из ' + assignment.template.tasks.length + ' · ' + metrics(sums);
  byId('solutions').replaceChildren(...sections);
  byId('result').hidden = false;
  byId('title').focus();
}

let selection = 0;
const form = byId('files');
form.addEventListener('change', () => {
  selection++;
  byId('result').hidden = true;
  byId('error').textContent = '';
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  const current = ++selection;
  byId('error').textContent = '';
  byId('result').hidden = true;
  try {
    const [assignment, report] = await Promise.all([
      readFile(byId('assignment').files[0], '.vkat'),
      readFile(byId('report').files[0], '.vkat-report')
    ]);
    if (current !== selection) return;
    readAssignment(assignment);
    readReport(report, assignment);
    render(assignment, report);
  } catch (error) {
    if (current !== selection) return;
    byId('error').textContent = error instanceof SyntaxError || error instanceof TypeError
      ? 'Не удалось прочитать файл. Проверьте формат JSON UTF-8.'
      : error.message;
  }
});
