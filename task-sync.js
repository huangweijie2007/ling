/* 只发送修改过的任务，串行提交每个板块并保留失败的操作。 */
(function () {
  "use strict";
  var base = {}, pending = {}, versions = {}, running = {}, conflict = {};
  function snapshot(list) {
    return new Map(list.map(function (t) { return [t.id, JSON.stringify(t)]; }));
  }
  function init(section, rows, normalized) {
    base[section] = snapshot(normalized);
    versions[section] = new Map(rows.map(function (r) { return [r.id, r.version]; }));
  }
  function operation() {
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
  }
  function prepare(section, list) {
    if (!base[section]) throw Error("任务还未加载，请稍后重试");
    var current = snapshot(list), changes = [], removed = [], expected = Object.create(null);
    current.forEach(function (s, id) {
      if (s === base[section].get(id)) return;
      changes.push(JSON.parse(s));
      if (versions[section].has(id)) expected[id] = versions[section].get(id);
    });
    base[section].forEach(function (_, id) {
      if (!current.has(id)) { removed.push(id); expected[id] = versions[section].get(id); }
    });
    if (!changes.length && !removed.length) return null;
    return {tasks: changes, removed: removed, versions: expected, operation: operation()};
  }
  function reconcile(section, list, op, result) {
    op.removed.forEach(function (id) { base[section].delete(id); versions[section].delete(id); });
    op.tasks.forEach(function (t) {
      versions[section].set(t.id, result.versions[t.id]);
      if (t.elapsedSeconds) {
        var actual = list.find(function (x) { return t.id === x.id; });
        if (actual) {
          actual.elapsedSeconds = Math.max(0, (actual.elapsedSeconds || 0) - t.elapsedSeconds);
          if (!actual.elapsedSeconds) delete actual.elapsedSeconds;
        }
        delete t.elapsedSeconds;
      }
      base[section].set(t.id, JSON.stringify(t));
    });
    delete pending[section];
  }
  function save(section, getList, send, onResult) {
    if (running[section]) return running[section];
    running[section] = (async function () {
      if (conflict[section]) throw Error("请处理任务冲突");
      while (true) {
        var op = pending[section] || prepare(section,getList());
        if (!op) break;
        pending[section] = op;
        try {
          var result = await send(op);
          reconcile(section, getList(), op, result);
          onResult(result);
        } catch (err) {
          if (err.status === 409) conflict[section] = op;
          throw err;
        }
      }
    })().finally(function () { delete running[section]; });
    return running[section];
  }
  function resolve(section) {
    delete conflict[section]; delete pending[section]; delete base[section]; delete versions[section];
  }
  window.LingSync = { init:init, operation:operation, save:save, resolve:resolve,
    dirty:function (section, list) { return !!(pending[section] || base[section] && prepare(section,list)); } };
})();
