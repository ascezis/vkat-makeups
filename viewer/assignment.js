// Выдачи v1/v2. Копия для автономного просмотра: vkat-makeups/viewer/assignment.js.
(function (window) {
  'use strict';

  const maxBytes = 2 * 1024 * 1024;
  const keywords = new Set(('False None True and as assert async await break class continue def del elif else ' +
    'except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield').split(' '));

  function requireField(condition, field) {
    if (!condition) throw new Error('Некорректный файл отработки. Проверьте поле «' + field + '».');
  }

  // JSON.parse оставляет последнее значение повторённого ключа. До разбора
  // проверяем ключи каждого объекта, включая эквивалентные escape-записи.
  function parse(text) {
    const packet = JSON.parse(text);
    const stack = [];
    const tokens = /"(?:\\.|[^"\\])*"\s*:?|[{}\[\]]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
    for (const [token] of text.matchAll(tokens)) {
      if (token === '{' || token === '[') {
        stack.push(token === '{' ? new Set() : null);
        requireField(stack.length <= 20, 'глубина JSON');
      } else if (token === '}' || token === ']') {
        stack.pop();
      } else if (token.endsWith(':')) {
        const keys = stack.at(-1);
        const key = JSON.parse(token.slice(0, -1));
        requireField(keys && !keys.has(key), 'повтор ключа');
        keys.add(key);
      } else if (!token.startsWith('"')) {
        requireField(/^-?\d+$/.test(token) && Number.isSafeInteger(Number(token)), 'целое число');
      }
    }
    validate(packet);
    return packet;
  }

  function fields(value, names, label) {
    requireField(value && typeof value === 'object' && !Array.isArray(value) &&
      Object.keys(value).length === names.length && names.every(key => Object.hasOwn(value, key)), label);
  }

  function string(value, name, limit = 160, allowEmpty = false) {
    requireField(typeof value === 'string' && (allowEmpty || value.trim()) && [...value].length <= limit, name);
  }

  function identifier(value) {
    requireField(typeof value === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(value), 'идентификатор');
  }

  function timestamp(value) {
    const date = new Date(value);
    requireField(typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$/.test(value) &&
      Number.isFinite(date.getTime()) && date.toISOString().slice(0, 19) === value.slice(0, 19), 'дата UTC');
    return date.getTime();
  }

  function pyName(name) {
    requireField(typeof name === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(name) &&
      !keywords.has(name), 'имя Python');
  }

  function valueOfTest(value, aliases = new Set()) {
    if (!value || typeof value !== 'object') return;
    if (Object.hasOwn(value, '$ref')) {
      fields(value, ['$ref'], 'ссылка на объект');
      requireField(aliases.has(value.$ref), 'неизвестный объект');
    } else if (Object.hasOwn(value, '$tuple')) {
      fields(value, ['$tuple'], 'кортеж');
      requireField(Array.isArray(value.$tuple), 'элементы кортежа');
      value.$tuple.forEach(item => valueOfTest(item, aliases));
    } else {
      Object.values(value).forEach(item => valueOfTest(item, aliases));
    }
  }

  function checkArgs(args, aliases) {
    requireField(Array.isArray(args) && args.length <= 10, 'аргументы');
    valueOfTest(args, aliases);
  }

  function expectation(step, base, aliases) {
    if (Object.hasOwn(step, 'raises')) {
      fields(step, [...base, 'raises'], 'исключение');
      pyName(step.raises);
    } else if (aliases && Object.hasOwn(step, 'as')) {
      fields(step, [...base, 'as', 'instanceOf'], 'результат фабрики');
      pyName(step.instanceOf);
      remember(step.as, aliases);
    } else {
      fields(step, [...base, 'returns'], 'ожидаемый результат');
      valueOfTest(step.returns);
    }
  }

  function remember(name, aliases) {
    pyName(name);
    requireField(!aliases.has(name), 'повтор ссылки');
    aliases.add(name);
  }

  function scenario(test) {
    fields(test, ['steps'], 'сценарий');
    requireField(Array.isArray(test.steps) && test.steps.length > 0 && test.steps.length <= 40, 'шаги');
    const aliases = new Set();
    let checked = false;
    for (const step of test.steps) {
      requireField(step && typeof step === 'object', 'шаг');
      if (Object.hasOwn(step, 'create')) {
        fields(step, ['create', 'args', 'as'], 'конструктор');
        pyName(step.create);
        checkArgs(step.args, aliases);
        remember(step.as, aliases);
        continue;
      }
      if (Object.hasOwn(step, 'subclass')) {
        fields(step, ['subclass', 'base'], 'наследование');
        pyName(step.subclass);
        pyName(step.base);
        requireField(step.subclass !== step.base, 'разные классы');
      } else if (Object.hasOwn(step, 'invoke')) {
        pyName(step.invoke);
        checkArgs(step.args, aliases);
        expectation(step, ['invoke', 'args'], aliases);
      } else {
        requireField(aliases.has(step.on), 'объект шага');
        if (Object.hasOwn(step, 'set')) {
          fields(step, ['on', 'set', 'value'], 'присваивание');
          pyName(step.set);
          valueOfTest(step.value, aliases);
          continue;
        } else if (Object.hasOwn(step, 'field')) {
          fields(step, ['on', 'field', 'returns'], 'поле');
          pyName(step.field);
          valueOfTest(step.returns);
        } else {
          pyName(step.method);
          checkArgs(step.args, aliases);
          expectation(step, ['on', 'method', 'args'], aliases);
        }
      }
      checked = true;
    }
    requireField(checked, 'сценарий без проверки');
  }

  function validateV2(task) {
    const names = ['id', 'type', 'title', 'assignment', 'starterCode', 'hint', 'tests'];
    if (task.type === 'function') names.push('functionName');
    if (Object.hasOwn(task, 'astRequirements')) {
      names.push('astRequirements');
      const rules = task.astRequirements;
      requireField(rules && typeof rules === 'object' && !Array.isArray(rules), 'требования');
      for (const [key, value] of Object.entries(rules)) {
        if (['require_calls', 'forbid_calls', 'forbid_methods', 'require_imports'].includes(key)) {
          requireField(Array.isArray(value) && value.length && value.length <= 10, key);
          value.forEach(pyName);
        } else {
          requireField(/^require_(for|while|loop|if|try|raise|def|return)$/.test(key) && value === true, key);
        }
      }
    }
    fields(task, names, 'задание v2');
    for (const test of task.tests) {
      if (task.type === 'script') {
        fields(test, ['stdin', 'stdout'], 'ввод и вывод');
        string(test.stdin, 'stdin', 32768, true);
        string(test.stdout, 'stdout', 32768, true);
      } else if (task.type === 'function') {
        identifier(task.functionName);
        pyName(task.functionName);
        checkArgs(test.args, new Set());
        expectation(test, ['args'], null);
      } else {
        requireField(task.type === 'scenario', 'тип задания');
        scenario(test);
      }
    }
  }

  function validate(packet) {
    fields(packet, ['schemaVersion', 'kind', 'assignmentId', 'revision', 'studentLabel', 'issuedAt',
      'dueAt', 'allowHints', 'template'], 'выдача');
    requireField([1, 2].includes(packet.schemaVersion) && packet.kind === 'assignment', 'версия или тип выдачи');
    requireField(typeof packet.assignmentId === 'string' &&
      /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/i.test(packet.assignmentId), 'assignmentId');
    requireField(Number.isSafeInteger(packet.revision) && packet.revision > 0, 'revision');
    string(packet.studentLabel, 'ученик');
    const issued = timestamp(packet.issuedAt);
    requireField(packet.dueAt === null || timestamp(packet.dueAt) > issued, 'срок');
    requireField(typeof packet.allowHints === 'boolean', 'allowHints');

    const template = packet.template;
    fields(template, ['schemaVersion', 'kind', 'templateId', 'templateVersion', 'topicId', 'title', 'tasks'], 'шаблон');
    requireField(template.schemaVersion === packet.schemaVersion && template.kind === 'template' &&
      Number.isSafeInteger(template.templateVersion) && template.templateVersion > 0, 'версия шаблона');
    identifier(template.templateId);
    if (packet.schemaVersion === 1) identifier(template.topicId);
    else requireField(typeof template.topicId === 'string' && /^[a-z][a-z0-9_-]{0,63}$/.test(template.topicId), 'topicId');
    string(template.title, 'название');
    requireField(Array.isArray(template.tasks) && template.tasks.length && template.tasks.length <= 40, 'задания');
    const ids = new Set();
    for (const task of template.tasks) {
      requireField(task && typeof task === 'object', 'задание');
      identifier(task.id);
      requireField(!ids.has(task.id), 'тип или повтор задания');
      ids.add(task.id);
      string(task.title, 'заголовок');
      string(task.assignment, 'условие', 4096);
      string(task.starterCode, 'начальный код', 32768, true);
      string(task.hint, 'подсказка', 2048, true);
      requireField(Array.isArray(task.tests) && task.tests.length && task.tests.length <= 50, 'тесты');
      requireField(task.tests.every(t => t && typeof t === 'object'), 'тест');
      if (packet.schemaVersion === 2) {
        validateV2(task);
        continue;
      }
      fields(task, ['id', 'type', 'title', 'assignment', 'starterCode', 'hint', 'functionName', 'tests'], 'задание');
      requireField(task.type === 'code', 'тип задания');
      identifier(task.functionName);
      pyName(task.functionName);
      for (const test of task.tests) {
        fields(test, ['args', 'returns'], 'тест');
        requireField(Array.isArray(test.args) && test.args.length <= 10, 'аргументы');
      }
    }
  }

  function literal(value) {
    if (value === null) return 'None';
    if (typeof value === 'boolean') return value ? 'True' : 'False';
    if (Array.isArray(value)) return '[' + value.map(literal).join(', ') + ']';
    if (typeof value === 'object') {
      return '{' + Object.entries(value).map(([key, item]) => JSON.stringify(key) + ': ' + literal(item)).join(', ') + '}';
    }
    return JSON.stringify(value);
  }

  function adaptTest(task, test) {
    switch (task.type) {
      case 'script':
        return { stdin: test.stdin, stdout: test.stdout };
      case 'scenario':
        return { steps: test.steps };
      case 'function': {
        const expected = Object.hasOwn(test, 'raises') ? { raises: test.raises } : { returns: test.returns };
        return { steps: [{ invoke: task.functionName, args: test.args, ...expected }] };
      }
      case 'code':
        // Только для старых пакетов v1, после проверки имени и сериализации литералов.
        return { call: task.functionName + '(' + test.args.map(literal).join(', ') + ')', returns: test.returns };
      default:
        throw new Error('Неизвестный тип задания.');
    }
  }

  function toTask(task, allowHints) {
    return {
      id: 'makeup:' + task.id,
      type: 'code',
      title: task.title,
      assignment: task.assignment,
      starterCode: task.starterCode,
      hints: allowHints && task.hint ? [{ text: task.hint }] : [],
      successMessage: 'Все проверки пройдены.',
      ...(task.type !== 'code' && task.astRequirements ? { astRequirements: task.astRequirements } : {}),
      ...(task.type === 'script' ? { stdin: task.tests[0].stdin, strictOutput: true } : {}),
      tests: task.tests.map(test => adaptTest(task, test))
    };
  }

  function samePacket(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    return Object.keys(a).length === Object.keys(b).length &&
      Object.keys(a).every(key => Object.hasOwn(b, key) && samePacket(a[key], b[key]));
  }

  if (window.Vkat) window.Vkat.define('makeupContract', { maxBytes, parse, toTask, samePacket });
  else window['validateMakeupAssignment'] = validate;
})(window);
