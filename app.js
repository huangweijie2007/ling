/* ============================================================
   凌时 · 任务与氛围
   ============================================================ */
(function () {
  "use strict";

  var SECTIONS = {
    today:    { label: "今天", hue: 193, unit: "项", tasks: false },
    study:    { label: "学习", hue: 205, unit: "天", tasks: true },
    exercise: { label: "锻炼", hue: 24,  unit: "天", tasks: true },
    reading:  { label: "阅读", hue: 155, unit: "页", tasks: true },
    todo:     { label: "待办", hue: 8, unit: "项", tasks: false },
    quit:     { label: "坚持", hue: 268, unit: "个", tasks: false },
    assistant:{ label: "AI 助手", hue: 190, unit: "条", tasks: false },
    hub:      { label: "成长中心", hue: 270, unit: "项", tasks: false }
  };
  var ORDER = ["study", "exercise", "reading"];
  var NAV_SECTIONS = ["study", "exercise", "reading", "todo", "quit", "hub", "assistant", "today"];
  var navOrder = NAV_SECTIONS.slice();
  var navHidden = [];
  var settingsLoaded = false;
  var settingsSyncTimer = 0;
  var current = "study";
  var accountReturnView = "study";
  var listFilter = { study: "active", exercise: "active", reading: "active" };
  // 眼睛筛选：true 只看日期区间覆盖今天的任务，false 显示全部（学习 / 锻炼）
  var onlyToday = { study: false, exercise: false };
  var taskStats = {
    studyDays: 0,
    exerciseDays: 0,
    studyStreak: 0,
    exerciseStreak: 0,
    studyMinutes: 0,
    readingToday: 0,
    journeyDay: 1
  };
  // 各数据区的加载状态：区分「加载中 / 加载失败 / 确实为空」，避免失败时伪装成空数据
  var tasksLoadState = { status: "idle", error: null };
  var todosLoadState = { status: "idle", error: null };
  var quitLoadState = { status: "idle", error: null };
  var accountStatsState = { status: "idle", error: null };
  var settingsLoadState = { status: "idle", error: null };

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $all = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var uid = function () { return Date.now().toString(36) + Math.random().toString(36).slice(2, 7); };

  function clamp(n, a, b) { return Math.max(a, Math.min(b, n)); }

  /* ---------- 数字滚动动画 ---------- */
  function countUp(el, to) {
    if (!el) return;
    to = Number(to);
    if (!isFinite(to)) { el.textContent = "0"; return; }
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      el.textContent = String(to); return;
    }
    var cu = el.__cu || (el.__cu = {});
    if (cu.raf) cancelAnimationFrame(cu.raf);
    var prevFrom = cu.to !== undefined ? cu.to : (Number(el.textContent.replace(/[^\d.-]/g, "")) || 0);
    cu.from = prevFrom; cu.to = to; cu.start = null; cu.duration = 650; cu.pausedAt = 0;
    if (prevFrom === to) { el.textContent = String(to); cu.to = undefined; return; }
    function step(ts) {
      if (document.hidden) { el.textContent = String(to); cu.to = undefined; return; }
      if (!cu.start) cu.start = ts;
      var t = Math.min(1, (ts - cu.start) / cu.duration);
      var eased = 1 - Math.pow(1 - t, 3); // ease-out cubic
      var cur = cu.from + (cu.to - cu.from) * eased;
      el.textContent = String(Math.round(cur));
      if (t < 1) cu.raf = requestAnimationFrame(step);
      else { el.textContent = String(to); cu.to = undefined; }
    }
    cu.raf = requestAnimationFrame(step);
  }

  /* 任务网址：缺少协议时补 https://，非法则返回空 */
  function normalizeTaskUrl(value) {
    var url = String(value || "").trim();
    if (!url) return "";
    if (!/^https?:\/\//i.test(url)) url = "https://" + url;
    return /^https?:\/\/[^\s]+$/i.test(url) ? url : "";
  }
  function pct(t) {
    var tt = norm(t);
    return tt.days > 0 ? clamp(Math.round(tt.done / tt.days * 100), 0, 100) : 0;
  }
  /* 归一化任务字段（兼容旧数据） */
  function norm(t) {
    return {
      id: t.id,
      title: t.title,
      firstStep: String(t.firstStep || "").trim().slice(0, 160),
      url: t.url || "",
      days: t.days || t.target || 21,
      minutes: t.minutes || 0,
      durationFeedback: t.durationFeedback && typeof t.durationFeedback === "object" ? t.durationFeedback : null,
      unit: t.unit === "times" ? "times" : "day",
      perDay: Math.max(1, Number(t.perDay) || 1),
      dayCount: t.dayCount || 0,
      dayCountDate: t.dayCountDate || "",
      startDate: t.startDate || "",
      endDate: t.endDate || "",
      mode: t.mode === "countdown" ? "countdown" : (t.mode === "none" ? "none" : "countup"),
      done: t.done || 0,
      lastDoneAt: t.lastDoneAt || 0,
      createdAt: t.createdAt || Date.now(),
      sort: t.sort != null && !isNaN(t.sort) ? Number(t.sort) : 0,
      doneDates: Array.isArray(t.doneDates)
        ? t.doneDates.filter(function (d) { return typeof d === "string" && /^\d{4}-\d{2}-\d{2}$/.test(d); })
        : [],
      steps: Array.isArray(t.steps) ? t.steps : [],
      repeatRule: typeof t.repeatRule === "string" ? t.repeatRule : "",
      adjustments: Array.isArray(t.adjustments) ? t.adjustments : []
    };
  }
  /* 给任务的按天完成记录增加 / 移除某一天（YYYY-MM-DD），自动去重 */
  function markTaskDate(t, k, add) {
    if (!Array.isArray(t.doneDates)) t.doneDates = [];
    var i = t.doneDates.indexOf(k);
    if (add) {
      if (i < 0) t.doneDates.push(k);
    } else if (i >= 0) {
      t.doneDates.splice(i, 1);
    }
  }
  function sortVal(t) {
    return t != null && t.sort != null && !isNaN(t.sort) ? Number(t.sort) : 0;
  }
  function modeLabel(t) {
    var m = norm(t).mode;
    return m === "countdown" ? "倒计时" : (m === "none" ? "不计时" : "正向计时");
  }
  /* 学习 / 锻炼每天只能打卡一次，按本地日期判断 */
  function dayKey(ts) {
    var d = new Date(ts);
    return d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate();
  }
  function isDoneToday(t) {
    var tt = norm(t);
    // 按次任务没有每日配额，只有达到总次数才算完成，单次点击不视为今日完成
    if (tt.unit === "times" && tt.done < tt.days) return false;
    // 每天多次：必须完成当天全部次数，避免旧的打卡时间被误判为今日完成
    var quota = dayQuota(tt);
    if (quota > 0) return todayQuotaCount(tt) >= quota;
    return tt.doneDates.indexOf(isoDay(new Date())) >= 0 ||
      (!!tt.lastDoneAt && dayKey(tt.lastDoneAt) === dayKey(Date.now()));
  }

  /* 任务计量单位：阅读固定「页」，学习/锻炼可选「天」或「次」 */
  function taskUnit(tt, section) {
    if (section === "reading") return "页";
    return norm(tt).unit === "times" ? "次" : "天";
  }

  function isoDay(d) {
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }

  function isoDayParse(value) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || ""));
    if (!m) return null;
    var d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    var ok = d.getFullYear() === Number(m[1]) && d.getMonth() === Number(m[2]) - 1 && d.getDate() === Number(m[3]);
    return ok ? d : null;
  }

  function isoDayAdd(value, delta) {
    var d = isoDayParse(value);
    if (!d) return "";
    d.setDate(d.getDate() + delta);
    return isoDay(d);
  }

  /* 按天多次任务：每天需完成 perDay 次，当天配额完成才算坚持一天 */
  function dayQuota(tt) {
    var pd = Math.max(1, tt.perDay || 1);
    return tt.unit === "day" && pd > 1 ? pd : 0;
  }

  function todayQuotaCount(tt) {
    if (Array.isArray(tt.doneDates) && tt.doneDates.indexOf(isoDay(new Date())) >= 0) return Math.max(1, tt.perDay || 1);
    return tt.dayCountDate === isoDay(new Date()) ? Math.max(0, tt.dayCount || 0) : 0;
  }

  /* ---------- 数据（任务保存在后端，按账号归属） ---------- */
  var tasksCache = { study: [], exercise: [], reading: [] };
  var syncTimers = {};

  function apiJson(url, options) {
    var opts = options || {};
    opts.credentials = "same-origin";
    return fetch(url, opts).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) {
          var detail = errorDetailText(data && (data.detail || data.error));
          var err = new Error(detail || (res.status === 401 ? "请先登录" : "操作失败（" + res.status + "）"));
          err.status = res.status;
          if (detail) err.detail = detail;
          throw err;
        }
        return data;
      });
    });
  }

  /* ---------- 失败文案与用户可见提示 ---------- */
  var NETWORK_ERROR_TEXT = "网络异常，请检查网络后重试";
  var APP_NOTICE_MS = 4500;

  function errorDetailText(value) {
    if (!value) return "";
    if (typeof value === "string") return value;
    if (Array.isArray(value) && value.length) {
      var first = value[0];
      if (typeof first === "string") return first;
      if (first && (first.msg || first.message)) return String(first.msg || first.message);
    }
    if (value && (value.msg || value.message)) return String(value.msg || value.message);
    return "";
  }

  function isNetworkFailure(err) {
    if (!err || err.status) return false;
    var name = String(err.name || "");
    var msg = String(err.message || "");
    if (name === "TypeError" || name === "NetworkError") return true;
    if (/failed to fetch|networkerror|load failed|fetch failed|network request failed|network connection was lost|internet disconnected|offline/i.test(msg)) return true;
    return typeof navigator !== "undefined" && navigator.onLine === false;
  }

  function describeFailure(err, fallback) {
    if (!err) return fallback || "操作失败，请稍后重试";
    if (isNetworkFailure(err)) return NETWORK_ERROR_TEXT;
    var detail = errorDetailText(err.detail || err.error || (err.message !== "请求失败" ? err.message : ""));
    if (err.status === 401) return detail || "请先登录";
    if (detail) return detail;
    if (err.status) return "操作失败（" + err.status + "）";
    return fallback || "操作失败，请稍后重试";
  }

  /* 失败的加载项统一登记，网络恢复时自动重试 */
  var failedReloaders = {};
  function markLoadFailed(key, retry) {
    if (key && typeof retry === "function") failedReloaders[key] = retry;
  }
  function markLoadOk(key) {
    delete failedReloaders[key];
  }
  function retryFailedLoads() {
    var keys = Object.keys(failedReloaders);
    if (!keys.length) return;
    var jobs = [];
    keys.forEach(function (key) {
      var fn = failedReloaders[key];
      if (typeof fn === "function") jobs.push(fn);
    });
    failedReloaders = {};
    jobs.forEach(function (fn) {
      try { fn(); } catch (e) { /* 单个重试失败不影响其它加载项 */ }
    });
  }

  var noticeState = { key: "", text: "", kind: "", lastAt: 0, timer: 0, sticky: false, retry: null };
  var wasOffline = typeof navigator !== "undefined" && navigator.onLine === false;
  var connectivityBound = false;

  function clearNoticeTimer() {
    if (noticeState.timer) {
      clearTimeout(noticeState.timer);
      noticeState.timer = 0;
    }
  }

  function hideAppNotice() {
    clearNoticeTimer();
    var node = document.getElementById("appNotice");
    if (node) node.hidden = true;
    noticeState.key = "";
    noticeState.text = "";
    noticeState.kind = "";
    noticeState.retry = null;
    noticeState.sticky = false;
  }

  function showAppNotice(text, opts) {
    if (!text) return;
    opts = opts || {};
    var node = document.getElementById("appNotice");
    if (!node) return;
    var textEl = document.getElementById("appNoticeText");
    var retryBtn = document.getElementById("appNoticeRetry");
    var closeBtn = document.getElementById("appNoticeClose");
    if (closeBtn && !closeBtn.__bound) {
      closeBtn.__bound = true;
      closeBtn.addEventListener("click", hideAppNotice);
    }
    var kind = opts.kind || "error";
    var key = opts.key || text;
    var sticky = !!opts.sticky || (kind === "network" && (wasOffline || (typeof navigator !== "undefined" && navigator.onLine === false)));
    var duration = opts.duration != null ? opts.duration : APP_NOTICE_MS;
    var now = Date.now();
    var sameText = noticeState.key === key && noticeState.text === text;
    var sameNetwork = kind === "network" && noticeState.kind === "network" && now - noticeState.lastAt < 5000;

    // 同一个失败不重复弹出；短时间连续同类网络失败合并为一条
    if (!node.hidden && (sameText || sameNetwork)) {
      if (!sameText && textEl) textEl.textContent = text;
      noticeState.key = key;
      noticeState.text = text;
      noticeState.lastAt = now;
      noticeState.sticky = sticky;
      if (retryBtn) {
        noticeState.retry = typeof opts.retry === "function" ? opts.retry : null;
        retryBtn.hidden = !noticeState.retry;
        retryBtn.textContent = opts.retryLabel || "重试";
      }
      clearNoticeTimer();
      if (!sticky) {
        noticeState.timer = setTimeout(hideAppNotice, duration);
      }
      return;
    }

    node.hidden = false;
    node.classList.remove("is-error", "is-network", "is-info", "is-success");
    node.classList.add("is-" + kind);
    node.setAttribute("role", kind === "error" || kind === "network" ? "alert" : "status");
    if (textEl) textEl.textContent = text;
    noticeState.key = key;
    noticeState.text = text;
    noticeState.kind = kind;
    noticeState.lastAt = now;
    noticeState.sticky = sticky;
    noticeState.retry = typeof opts.retry === "function" ? opts.retry : null;
    if (retryBtn) {
      retryBtn.hidden = !noticeState.retry;
      retryBtn.textContent = opts.retryLabel || "重试";
      retryBtn.onclick = function (e) {
        e.preventDefault();
        e.stopPropagation();
        var fn = noticeState.retry;
        hideAppNotice();
        if (fn) fn();
      };
    }
    clearNoticeTimer();
    if (!sticky) {
      noticeState.timer = setTimeout(hideAppNotice, duration);
    }
  }

  function notifyFailure(err, opts) {
    opts = opts || {};
    var detail = describeFailure(err, opts.fallback);
    var text = opts.context ? opts.context + "：" + detail : detail;
    var kind = isNetworkFailure(err) ? "network" : "error";
    showAppNotice(text, {
      kind: kind,
      key: opts.key || (opts.context || "failure") + "|" + detail,
      retry: opts.retry,
      retryLabel: opts.retryLabel
    });
  }

  function buildLoadState(kind, title, detail, retry, retryLabel) {
    var box = el("div", "empty load-state" + (kind === "error" ? " is-error" : " is-loading"));
    if (kind === "error") {
      box.setAttribute("role", "alert");
    } else {
      box.setAttribute("role", "status");
      var spin = el("span", "load-state-spinner");
      spin.setAttribute("aria-hidden", "true");
      box.appendChild(spin);
    }
    box.appendChild(el("p", "empty-title", title || (kind === "error" ? "加载失败" : "加载中…")));
    if (detail) box.appendChild(el("p", "empty-sub", detail));
    if (typeof retry === "function") {
      var btn = el("button", "load-state-retry", retryLabel || "重试");
      btn.type = "button";
      btn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        retry();
      });
      box.appendChild(btn);
    }
    return box;
  }

  function setupConnectivity() {
    if (connectivityBound) return;
    connectivityBound = true;
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      wasOffline = true;
      showAppNotice(NETWORK_ERROR_TEXT, { kind: "network", sticky: true, key: "network-offline" });
    }
    window.addEventListener("offline", function () {
      if (wasOffline) return;
      wasOffline = true;
      showAppNotice(NETWORK_ERROR_TEXT, { kind: "network", sticky: true, key: "network-offline" });
    });
    window.addEventListener("online", function () {
      if (!wasOffline) return;
      wasOffline = false;
      showAppNotice("网络已恢复", { kind: "success", key: "network-online", duration: 3200 });
      retryFailedLoads();
    });
  }

  function getTasks(section) {
    // 按用户自定义顺序（sort 升序）排列；未排过的任务 sort 相同，稳定排序保留服务端的 createdAt 倒序（最新在前）
    return tasksCache[section].slice().sort(function (a, b) { return sortVal(a) - sortVal(b); });
  }

  function setTasks(section, arr) {
    tasksCache[section] = arr.slice();
    scheduleSync(section);
  }

  /* 拖动重排：按新顺序重写各任务的 sort 值 */
  function reorderTasks(section, newIds) {
    var all = tasksCache[section].slice();
    var byId = {};
    all.forEach(function (t) { byId[t.id] = t; });
    var cur = all.slice().sort(function (a, b) { return sortVal(a) - sortVal(b); });
    var idSet = {};
    newIds.forEach(function (id) { idSet[id] = true; });
    var dragged = [];
    var others = [];
    cur.forEach(function (t) {
      if (idSet[t.id]) return; // 稍后按 newIds 顺序放入
      others.push(t);
    });
    newIds.forEach(function (id) { if (byId[id]) dragged.push(byId[id]); });
    var desired = dragged.concat(others);
    desired.forEach(function (t, i) { t.sort = i; });
    setTasks(section, desired);
  }

  /* 「坚持」拖动重排：更新本地缓存 → POST /api/quit/order → 重渲染；失败回滚 */
  function reorderQuit(ids) {
    var prev = quitCache.habits.slice();
    var byId = {};
    prev.forEach(function (h) { byId[h.id] = h; });
    var next = [];
    ids.forEach(function (id) {
      if (byId[id]) { next.push(byId[id]); delete byId[id]; }
    });
    prev.forEach(function (h) { if (byId[h.id]) next.push(h); });
    quitCache.habits = next;
    renderQuit();
    apiJson("/api/quit/order", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: ids })
    })
      .catch(function (err) {
        quitCache.habits = prev;
        renderQuit();
        notifyFailure(err, {
          context: "习惯排序保存失败",
          key: "quit-order",
          retry: function () { reorderQuit(ids); }
        });
      });
  }

  /* 合并短时间内的多次改动，300ms 后整体提交 */
  function scheduleSync(section) {
    clearTimeout(syncTimers[section]);
    syncTimers[section] = setTimeout(function () { saveTaskSection(section).catch(function () {}); }, 300);
  }
  function saveTaskSection(section) {
    clearTimeout(syncTimers[section]);
    return LingSync.save(section, function () { return tasksCache[section]; }, function (op) {
      return apiJson("/api/tasks/" + section, {method:"PUT", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(op)});
    }, function (data) {
      if (data.stats) { applyStats(data.stats); renderStats(section); }
      if (current === "account") renderAccountStats();
      document.dispatchEvent(new CustomEvent("ling:saved", { detail:section }));
    }).catch(function (err) {
      if (err.status === 409) {
        var copy = JSON.stringify(tasksCache[section]);
        sessionStorage.setItem("ling-conflict-" + currentUid + "-" + section, copy);
        if (confirm("其他页面已修改同一任务。已保留本页草稿。确定下载草稿并读取最新任务？取消则保留当前页面。")) {
          var a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([copy], {type:"application/json"}));
          a.download = "凌时-" + section + "-冲突草稿.json"; a.click();
          setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
          LingSync.resolve(section);
          retryTasksLoad();
        }
      } else notifyFailure(err, {context:"任务保存失败", key:"tasks-save",
        retry:function () { scheduleSync(section); }});
      throw err;
    });
  }
  function flushTasks() {
    return Promise.all(ORDER.map(function (section) {
      return LingSync.dirty(section,tasksCache[section]) ? saveTaskSection(section) : Promise.resolve();
    }));
  }
  window.LingTasks = {
    get uid() { return currentUid; }, get section() { return current; },
    get stats() { return taskStats; }, get todos() { return todosCache.slice(); },
    get ready() { return tasksLoadState.status === "ready" && todosLoadState.status === "ready"; },
    list:getTasks, scheduled:taskScheduledOn, done:isDoneToday, count:todayQuotaCount,
    timed:isTimedTask, timer:startTimer, running:function (id) { return !!timers[id]; },
    go:switchSection, visible:function (name) { return navHidden.indexOf(name) < 0; },
    add:function (name) {
      switchSection(name);
      setTimeout(function () { if (current === name) name === "todo" ? openTodoModal() : openTaskModal(); }, 180);
    },
    mark:async function (section,id,delta) { advance(section,id,delta); await flushTasks(); updateNavCounts(); },
    finishTodo:async function (id) {
      await apiJson("/api/todos/" + encodeURIComponent(id), {method:"PUT", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({done:true})});
      await loadTodos(); updateNavCounts();
    },
    flush:flushTasks, refresh:async function (all) {
    await flushTasks();
    await refreshAssistantViews();
    if (all) { await loadTodos(); loadQuit(); }
    document.dispatchEvent(new Event("ling:refresh"));
  }};
  window.addEventListener("beforeunload", function (ev) {
    if (!ORDER.some(function (s) { return LingSync.dirty(s,tasksCache[s]); })) return;
    ev.preventDefault(); ev.returnValue = "";
  });

  function renderLevels(levels) {
    var template = document.getElementById("levelRow");
    ORDER.forEach(function (section) {
      var panel = document.querySelector('[data-level-panel="' + section + '"]');
      if (!levels || !levels.total || !levels[section]) {
        panel.hidden = true;
        panel.replaceChildren();
        return;
      }
      panel.hidden = false;
      ["total", section].forEach(function (key, index) {
        var data = levels[key];
        var row = panel.children[index];
        if (!row) {
          row = template.content.firstElementChild.cloneNode(true);
          panel.appendChild(row);
        }
        row.dataset.xp = data.xp;
        var label = key === "total" ? "总等级" : SECTIONS[section].label + "等级";
        row.querySelector(".level-name").textContent = label;
        row.querySelector(".level-badge").textContent = "Lv. " + data.level;
        var bar = row.querySelector("progress");
        bar.max = data.required;
        bar.value = data.current;
        bar.setAttribute("aria-label", label + "升级进度");
        var fraction = data.current + " / " + data.required;
        bar.setAttribute("aria-valuetext", fraction + " 经验");
        row.querySelector(".level-fraction").textContent = fraction;
      });
    });
  }

  function applyStats(raw) {
    if (raw.levels) { taskStats.levels = raw.levels; renderLevels(raw.levels); }
    taskStats.studyDays = Number(raw.studyDays) || 0;
    taskStats.exerciseDays = Number(raw.exerciseDays) || 0;
    taskStats.studyStreak = Number(raw.studyStreak) || 0;
    taskStats.exerciseStreak = Number(raw.exerciseStreak) || 0;
    taskStats.studyMinutes = Number(raw.studyMinutes) || 0;
    taskStats.readingToday = Number(raw.readingToday) || 0;
    taskStats.journeyDay = Number(raw.journeyDay) || 1;
    renderStudyCheckinHint();
  }

  function loadTasks() {
    tasksLoadState.status = "loading";
    tasksLoadState.error = null;
    if (inited && ORDER.indexOf(current) >= 0) renderList(current);
    return apiJson("/api/tasks")
      .then(function (data) {
        var all = (data && data.tasks) || {};
        ORDER.forEach(function (s) {
          var list = Array.isArray(all[s]) ? all[s] : [];
          if (LingSync.dirty(s,tasksCache[s])) return;
          tasksCache[s] = list.map(function (raw) {
            return backfillTaskDoneDates(norm(raw), s);
          });
          LingSync.init(s,list,tasksCache[s]);
        });
        tasksLoadState.status = "ready";
        tasksLoadState.error = null;
        markLoadOk("tasks");
        if (data && data.stats) {
          applyStats(data.stats);
          ORDER.forEach(function (s) {
            if (current === s) renderStats(s);
          });
        }
      })
      .catch(function (err) {
        // 保留上次成功缓存，失败时展示失败态与重试，绝不能清空缓存后伪装成「还没有任务」
        tasksLoadState.status = "error";
        tasksLoadState.error = err;
        markLoadFailed("tasks", retryTasksLoad);
        notifyFailure(err, { context: "任务加载失败", key: "tasks-load", retry: retryTasksLoad });
        if (inited) {
          if (ORDER.indexOf(current) >= 0) renderSection(current);
          else if (current === "account") renderAccountStats();
        }
      });
  }

  function retryTasksLoad() {
    if (tasksLoadState.status === "loading") return;
    loadTasks().then(function () {
      if (tasksLoadState.status !== "ready") return;
      updateNavCounts();
      if (!inited) return;
      ORDER.forEach(function (s) { renderStats(s); });
      if (ORDER.indexOf(current) >= 0) renderSection(current);
      else if (current === "account") renderAccountStats();
    });
  }

  function showBootLoading() {
    ORDER.forEach(function (section) {
      var statsWrap = $('[data-stats="' + section + '"]');
      if (statsWrap) {
        var statMsg = el("div", "stats-load-state", "加载中…");
        statMsg.setAttribute("role", "status");
        statsWrap.innerHTML = "";
        statsWrap.appendChild(statMsg);
      }
      var wrap = $('[data-list="' + section + '"]');
      if (wrap) {
        wrap.innerHTML = "";
        wrap.appendChild(buildLoadState("loading", "加载中…", "正在读取任务"));
      }
    });
    var todoStats = $('[data-stats="todo"]');
    if (todoStats) {
      var todoStatMsg = el("div", "stats-load-state", "加载中…");
      todoStatMsg.setAttribute("role", "status");
      todoStats.innerHTML = "";
      todoStats.appendChild(todoStatMsg);
    }
    var todoList = $("#todoList");
    if (todoList) {
      todoList.innerHTML = "";
      todoList.appendChild(buildLoadState("loading", "加载中…", "正在读取待办"));
    }
    var todoEmpty = $("#todoEmpty");
    if (todoEmpty) todoEmpty.hidden = true;
  }

  function clearBootLoading() {
    ORDER.forEach(function (section) {
      var wrap = $('[data-list="' + section + '"]');
      if (!wrap) return;
      $all(".load-state.is-loading", wrap).forEach(function (node) { node.remove(); });
    });
    var todoList = $("#todoList");
    if (todoList) {
      $all(".load-state.is-loading", todoList).forEach(function (node) { node.remove(); });
    }
  }

  /* ---------- 图标 ---------- */
  var SVG = {
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>',
    book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2Z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7Z"/></svg>',
    edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>',
    eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>',
    eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c6.5 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3.5 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><line x1="2" y1="2" x2="22" y2="22"/></svg>'
  };
  var NS = "http://www.w3.org/2000/svg";
  var CIRC = 100.53; // 2πr, r = 16

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function makeRing(progress) {
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 40 40");
    svg.setAttribute("class", "ring");
    var track = document.createElementNS(NS, "circle");
    track.setAttribute("cx", "20"); track.setAttribute("cy", "20"); track.setAttribute("r", "16");
    track.setAttribute("class", "ring-track");
    var fill = document.createElementNS(NS, "circle");
    fill.setAttribute("cx", "20"); fill.setAttribute("cy", "20"); fill.setAttribute("r", "16");
    fill.setAttribute("class", "ring-fill");
    fill.style.strokeDasharray = CIRC;
    fill.style.strokeDashoffset = CIRC;
    svg.appendChild(track);
    svg.appendChild(fill);
    requestAnimationFrame(function () {
      fill.style.strokeDashoffset = CIRC * (1 - progress / 100);
    });
    return svg;
  }

  /* ---------- 剩余进度 ---------- */
  function deadlineInfo(t, unit) {
    var tt = norm(t);
    if (tt.done >= tt.days) return { text: "已完成", cls: "is-done" };
    var left = tt.days - tt.done;
    return { text: "剩 " + left + " " + unit, cls: left <= 3 ? "is-urgent" : "" };
  }

  /* ---------- 统计 ---------- */
  var statAvgs = {}; // 各板块上次的平均完成度，用于进度条递增动画

  function studyTimeText(minutes) {
    var m = Math.max(0, Math.round(Number(minutes) || 0));
    if (m < 60) return { value: String(m), unit: "分钟" };
    var h = Math.round(m / 60 * 10) / 10;
    return { value: String(h), unit: "小时" };
  }

  function statFilterAttrs(section, filter) {
    var on = (listFilter[section] || "active") === filter;
    return ' data-stat-filter="' + filter + '" role="button" tabindex="0"' + (on ? ' class="stat is-filter"' : ' class="stat"');
  }

  /* 今日完成度：今天剩余/今天已打卡的任务里，已经完成打卡的比例；
     仅统计日期覆盖今天的任务，日期不在今天的不计入今日学习 / 今日锻炼进度 */
  function todayEligibleTasks(section) {
    return getTasks(section).filter(function (t) {
      var n = norm(t);
      return taskCoversToday(t) && (n.done < n.days || isDoneToday(t));
    });
  }

  function todayDoneCount(section) {
    return todayEligibleTasks(section).filter(function (t) { return isDoneToday(t); }).length;
  }

  /* 每日配额按今天已完成的次数计算，满额后才累计一天。 */
  function todayTaskRatio(t) {
    var tt = norm(t);
    var quota = dayQuota(tt);
    if (quota) return clamp(todayQuotaCount(tt) / quota, 0, 1);
    if (tt.unit === "times") return tt.days > 0 ? clamp(tt.done / tt.days, 0, 1) : 0;
    return isDoneToday(t) ? 1 : 0;
  }

  function todayDonePct(section) {
    var eligible = todayEligibleTasks(section);
    if (!eligible.length) return 0;
    var ratio = eligible.reduce(function (a, t) { return a + todayTaskRatio(t); }, 0);
    return Math.round(ratio / eligible.length * 100);
  }

  function renderStats(section) {
    var tasks = getTasks(section);
    var wrap = $('[data-stats="' + section + '"]');
    if (!wrap) return;
    if (tasksLoadState.status === "loading" || tasksLoadState.status === "error") {
      wrap.innerHTML = "";
      var stateMsg = el("div", "stats-load-state" + (tasksLoadState.status === "error" ? " is-error" : ""),
        tasksLoadState.status === "loading" ? "加载中…" : "任务统计加载失败");
      stateMsg.setAttribute("role", tasksLoadState.status === "error" ? "alert" : "status");
      wrap.appendChild(stateMsg);
      return;
    }

    var active = tasks.filter(function (t) { var n = norm(t); return n.done < n.days; }).length;
    var doneCount = tasks.length - active;
    var donePct = tasks.length ? Math.round(doneCount / tasks.length * 100) : 0;
    var totalRead = tasks.reduce(function (a, t) { return a + norm(t).done; }, 0);
    var totalTarget = tasks.reduce(function (a, t) { return a + norm(t).days; }, 0);
    var remaining = tasks.reduce(function (a, t) {
      var n = norm(t);
      return a + Math.max(n.days - n.done, 0);
    }, 0);
    var readPct = totalTarget ? Math.round(totalRead / totalTarget * 100) : 0;
    var prev = typeof statAvgs[section] === "number" ? statAvgs[section] : 0;
    var todayPct = todayDonePct(section);
    var barPct = section === "reading" ? readPct : todayPct;

    var html = "";
    if (section === "study") {
      var tm = studyTimeText(taskStats.studyMinutes);
      html =
        '<div' + statFilterAttrs(section, "active") + '>' +
          '<div class="stat-label">进行中</div>' +
          '<div class="stat-value">' + active + '<span class="unit">项</span></div>' +
          '<div class="stat-delta">共 ' + tasks.length + ' 个学习任务</div>' +
          '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
        '<div' + statFilterAttrs(section, "done") + '>' +
          '<div class="stat-label">已完成</div>' +
          '<div class="stat-value">' + doneCount + '<span class="unit">项</span></div>' +
          '<div class="stat-delta">' + donePct + '% 的学习任务结束</div>' +
          '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
        '<div class="stat">' +
          '<div class="stat-label">累计学习多长时间</div>' +
          '<div class="stat-value">' + tm.value + '<span class="unit">' + tm.unit + '</span></div>' +
          '<div class="stat-delta">今日学习完成 ' + todayPct + '%</div>' +
          '<div class="stat-bar"><i style="width:0"></i></div></div>';
    } else if (section === "exercise") {
      html =
        '<div' + statFilterAttrs(section, "active") + '>' +
          '<div class="stat-label">进行中</div>' +
          '<div class="stat-value">' + active + '<span class="unit">项</span></div>' +
          '<div class="stat-delta">共 ' + tasks.length + ' 个训练</div>' +
          '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
        '<div' + statFilterAttrs(section, "done") + '>' +
          '<div class="stat-label">已完成</div>' +
          '<div class="stat-value">' + doneCount + '<span class="unit">项</span></div>' +
          '<div class="stat-delta">' + donePct + '% 的训练完成</div>' +
          '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
        '<div class="stat">' +
          '<div class="stat-label">今日锻炼</div>' +
          '<div class="stat-value">' + todayDoneCount(section) + '<span class="unit">项</span></div>' +
          '<div class="stat-delta">今日锻炼完成 ' + todayPct + '%</div>' +
          '<div class="stat-bar"><i style="width:0"></i></div></div>';
    } else {
      html =
        '<div' + statFilterAttrs(section, "active") + '>' +
          '<div class="stat-label">进行中</div>' +
          '<div class="stat-value">' + active + '<span class="unit">本</span></div>' +
          '<div class="stat-delta">共 ' + tasks.length + ' 本书</div>' +
          '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
        '<div' + statFilterAttrs(section, "done") + '>' +
          '<div class="stat-label">已完成</div>' +
          '<div class="stat-value">' + doneCount + '<span class="unit">本</span></div>' +
          '<div class="stat-delta">总阅读 ' + totalRead + ' 页</div>' +
          '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
        '<div class="stat">' +
          '<div class="stat-label">今日阅读</div>' +
          '<div class="stat-value">' + taskStats.readingToday + '<span class="unit">页</span></div>' +
          '<div class="stat-delta">还剩 ' + remaining + ' 页未读</div>' +
          '<div class="stat-bar"><i style="width:0"></i></div></div>';
    }

    wrap.innerHTML = html;

    // 进度条从上次的值平滑涨到新值，而不是从 0 重播
    var bar = wrap.querySelector(".stat-bar i[style]");
    if (bar) {
      bar.style.transition = "none";
      bar.style.width = prev + "%";
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          bar.style.transition = "";
          bar.style.width = barPct + "%";
        });
      });
    }
    statAvgs[section] = barPct;
  }

  /* ---------- 导航计数（初始化时同步全部板块） ---------- */
  function updateNavCounts() {
    ORDER.forEach(function (s) {
      var n = getTasks(s).length;
      var cnt = $('[data-count="' + s + '"]');
      countUp(cnt, n);
      var lbl = $('[data-count-label="' + s + '"]');
      if (lbl) lbl.textContent = n + " 项";
    });
    var todoCount = $('[data-count="todo"]');
    if (todoCount && typeof todosCache !== "undefined") {
      countUp(todoCount, todosCache.filter(function (t) { return !t.done; }).length);
    }
  }

  /* 是否走计时打卡：学习、按天、且不是「不计时」模式 */
  function isTimedTask(tt, section) {
    if (section !== "study" || tt.mode === "none" || tt.unit === "times") return false;
    var quota = dayQuota(tt);
    return !quota || tt.minutes > 0;
  }

  /* 任务卡主按钮文案：已有计时（运行中或暂停）时显示「继续」 */
  function startButtonLabel(tt, section, hasTimer) {
    if (tt.done >= tt.days) return "已完成";
    if (hasTimer) return "继续";
    if (section !== "reading" && isDoneToday(tt)) return "今日已完成";
    if (!isTimedTask(tt, section)) return "完成";
    return "开始";
  }

  /* ---------- 任务卡片 ---------- */
  function buildCard(section, t) {
    var tt = norm(t);
    var unit = taskUnit(tt, section);
    var progress = pct(t);
    var done = tt.done >= tt.days;
    var perTime = section !== "reading" && tt.unit === "times";
    var quota = dayQuota(tt);
    var todayQuota = quota ? todayQuotaCount(tt) : 0;
    var quotaTimed = quota > 0 && section === "study" && tt.mode !== "none" && tt.minutes > 0;
    var timed = isTimedTask(tt, section);
    var scheduledToday = section === "reading" || tt.unit === "times" || taskScheduledOn(t, isoDay(new Date()));

    var card = el("article", "task" + (done ? " is-done" : ""));
    card.dataset.id = t.id;

    var head = el("div", "task-head");
    head.appendChild(el("h3", "task-title", tt.title));
    var dl = deadlineInfo(t, unit);
    head.appendChild(el("span", "task-deadline " + dl.cls, dl.text));
    if (!scheduledToday) head.appendChild(el("span", "task-schedule-badge", "今日休息"));

    var urlNode = null;
    if (tt.url) {
      // 学习网址可直接点击在新标签页打开
      urlNode = el("a", "task-url", tt.url);
      urlNode.href = tt.url;
      urlNode.target = "_blank";
      urlNode.rel = "noopener noreferrer";
      urlNode.title = tt.url;
    }

    var foot = el("div", "task-foot");
    // 进度与操作按钮固定同组，避免数字变长时把删除按钮挤到下一行
    var quotaWord = section === "reading" ? "页" : "次";
    var actions = el("div", "task-actions");
    // 学习任务：显示时长；阅读：显示每天页数配额；通用：每天次数配额
    if (quota) {
      // 主数字显示累计进度，今日配额放在小字里，避免跨天或被误读成进度清零
      foot.appendChild(el("span", "task-note",
        "每天 " + quota + " " + quotaWord + (quotaTimed ? " · 每次 " + tt.minutes + " 分钟" : "")));
    } else if (timed) {
      var minText = tt.minutes > 0 ? "每天 " + tt.minutes + " 分钟 · " : "";
      foot.appendChild(el("span", "task-note", minText + modeLabel(t)));
    } else if (perTime) {
      foot.appendChild(el("span", "task-note", "按次累计 · 每天可完成多次"));
    }

    var meter = el("div", "task-meter" + (quota ? " task-meter--double" : ""));
    if (quota) {
      // 每天多次：第一个圆圈记录已坚持天数，第二个圆圈记录今天完成的次数
      var dayItem = el("span", "task-meter-item");
      dayItem.dataset.meter = "days";
      dayItem.appendChild(makeRing(progress));
      var dayCount = el("span", "task-count");
      dayCount.appendChild(el("b", null, String(tt.done)));
      dayCount.appendChild(document.createTextNode("/" + tt.days + " "));
      dayCount.appendChild(el("em", null, "天"));
      dayItem.appendChild(dayCount);

      var todayItem = el("span", "task-meter-item");
      todayItem.dataset.meter = "today";
      todayItem.appendChild(makeRing(Math.round(Math.min(1, todayQuota / quota) * 100)));
      var todayCount = el("span", "task-count");
      todayCount.appendChild(el("b", null, String(todayQuota)));
      todayCount.appendChild(document.createTextNode("/" + quota + " "));
      todayCount.appendChild(el("em", null, quotaWord));
      todayItem.appendChild(todayCount);
      var todayState = el("span", "task-today-state", "今日已完成");
      todayState.hidden = todayQuota < quota;
      todayItem.appendChild(todayState);

      meter.appendChild(dayItem);
      meter.appendChild(todayItem);
    } else {
      meter.appendChild(makeRing(progress));
      var count = el("span", "task-count");
      var b = el("b", null, String(tt.done));
      count.appendChild(b);
      count.appendChild(document.createTextNode(" / " + tt.days + " "));
      count.appendChild(el("em", null, unit));
      meter.appendChild(count);
    }

    var del = el("button", "btn-del");
    del.type = "button";
    del.dataset.del = t.id;
    del.setAttribute("aria-label", "删除任务");
    del.innerHTML = SVG.trash;

    actions.appendChild(meter);

    if (section === "reading" || perTime || (quota && !quotaTimed)) {
      // 阅读按页、按次与每天多次：减号 / 加号，单击 ±1，长按连续加减
      var stepWord = perTime || quota ? "次" : "页";
      var pages = el("div", "btn-pages");
      var minus = el("button", "page-btn", "−");
      minus.type = "button";
      minus.setAttribute("aria-label", "减一" + stepWord);
      minus.dataset.sub = t.id;
      bindPageHold(section, t.id, minus, -1);
      var plus = el("button", "page-btn page-add", "+");
      plus.type = "button";
      plus.setAttribute("aria-label", "加一" + stepWord);
      plus.dataset.add = t.id;
      if (!perTime && !quota) plus.dataset.start = t.id;
      // 已完成任务锁定进度，不能再加减
      if (done) {
        minus.disabled = true;
        plus.disabled = true;
      } else if (quota && todayQuota >= quota) {
        plus.disabled = true;
      }
      if (!scheduledToday) { minus.disabled = true; plus.disabled = true; }
      bindPageHold(section, t.id, plus);
      pages.appendChild(minus);
      pages.appendChild(plus);
      actions.appendChild(pages);
    } else {
      var doneToday = section !== "reading" && isDoneToday(t);
      // 只要计时还在（运行中或已暂停），按钮都显示「继续」，点开即可回到计时界面
      var hasTimer = !!timers[t.id];
      var label = startButtonLabel(tt, section, hasTimer);
      var start = el("button", "btn-start", label);
      start.type = "button";
      start.dataset.start = t.id;
      if (done || (doneToday && !hasTimer)) start.disabled = true;
      if (doneToday && !done && !hasTimer) start.classList.add("is-waiting");
      if (!scheduledToday && !done) {
        start.textContent = "今日休息";
        start.disabled = true;
        start.title = "该任务今天不在重复安排中";
      }
      actions.appendChild(start);
    }

    actions.appendChild(del);
    // 编辑按钮与操作按钮同栏，三种任务卡片结构一致
    var editBtn = el("button", "btn-edit");
    editBtn.type = "button";
    editBtn.dataset.edit = t.id;
    editBtn.setAttribute("aria-label", "编辑任务");
    editBtn.innerHTML = SVG.edit + "<span>编辑</span>";
    // 已完成任务不可再编辑
    if (done) {
      editBtn.disabled = true;
      editBtn.title = "已完成的任务不可编辑";
    }

    foot.insertBefore(editBtn, foot.firstChild);
    var recordBtn = el("button", "btn-edit task-link-btn", {study:"记错题", exercise:"记训练", reading:"阅读书架"}[section]);
    recordBtn.type="button";
    recordBtn.addEventListener("click", function () { window.LingRecords.quick(section,tt); });
    foot.insertBefore(recordBtn,editBtn.nextSibling);
    if (section !== "reading" && tt.unit === "day") {
      var adjust = el("button", "btn-edit btn-adjust");
      adjust.type = "button";
      adjust.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2v4m8-4v4M3 10h18"/><rect x="3" y="4" width="18" height="17" rx="3"/><path d="m9 15 2 2 4-4"/></svg><span>补签 / 请假</span>';
      adjust.title = "补签历史记录或登记请假";
      adjust.setAttribute("aria-label", "补签或请假");
      adjust.addEventListener("click", function () { openAdjustment(section, t.id); });
      foot.insertBefore(adjust, foot.firstChild);
    }
    foot.appendChild(actions);
    card.appendChild(head);
    if (tt.startDate && tt.endDate) {
      // 单日任务只显示一个日期，跨天再显示区间
      card.appendChild(el("div", "task-dates", tt.startDate === tt.endDate
        ? tt.startDate.replace(/-/g, ".")
        : tt.startDate.replace(/-/g, ".") + " – " + tt.endDate.replace(/-/g, ".")));
    }
    if (urlNode) card.appendChild(urlNode);
    card.appendChild(foot);

    return card;
  }

  /* 长按连续加减（阅读）：按下即加减一页，300ms 后连续触发，越按越快 */
  function bindPageHold(section, id, btn, delta) {
    var dir = delta || 1;
    var startAt = 0;
    var holdTimer = null;
    var repeatTimer = null;

    function stop() {
      if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
      if (repeatTimer) { clearTimeout(repeatTimer); repeatTimer = null; }
    }

    function tick() {
      advance(section, id, dir);
      var elapsed = Date.now() - startAt;
      repeatTimer = setTimeout(tick, elapsed > 1500 ? 45 : (elapsed > 700 ? 65 : 90));
    }

    btn.addEventListener("pointerdown", function (e) {
      if (btn.disabled) return;
      e.preventDefault();
      stop();
      startAt = Date.now();
      if (btn.setPointerCapture && e.pointerId !== undefined) {
        try { btn.setPointerCapture(e.pointerId); } catch (err) {}
      }
      advance(section, id, dir);
      holdTimer = setTimeout(tick, 280);
    });
    btn.addEventListener("pointerup", stop);
    btn.addEventListener("pointercancel", stop);
    btn.addEventListener("pointerleave", stop);
    btn.addEventListener("blur", stop);
    btn.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  }

  function renderList(section) {
    var wrap = $('[data-list="' + section + '"]');
    if (!wrap) return;
    var tasks = getTasks(section);
    var filter = listFilter[section] || "active";
    var todayOnly = !!onlyToday[section];
    var shown = tasks;

    if (filter === "done") {
      shown = tasks.filter(function (t) { var n = norm(t); return n.done >= n.days; });
    } else {
      shown = tasks.filter(function (t) { var n = norm(t); return n.done < n.days; });
    }
    if (todayOnly) {
      shown = shown.filter(taskCoversToday);
    }

    var cnt = $('[data-count="' + section + '"]');
    var lbl = $('[data-count-label="' + section + '"]');
    var view = $('.view[data-view="' + section + '"]');
    var title = view ? view.querySelector(".group-title") : null;
    if (title) {
      title.textContent = filter === "done" ? "已完成" : "我的任务";
    }
    syncEyeToggle(section, todayOnly);

    wrap.innerHTML = "";
    if (tasksLoadState.status === "loading") {
      wrap.appendChild(buildLoadState("loading", "加载中…", "正在读取任务"));
      if (lbl) lbl.textContent = "加载中…";
      return;
    }
    if (tasksLoadState.status === "error") {
      wrap.appendChild(buildLoadState("error", "任务加载失败",
        describeFailure(tasksLoadState.error, "请稍后重试"), retryTasksLoad));
      if (lbl) lbl.textContent = "加载失败";
      return;
    }

    countUp(cnt, tasks.length);
    if (lbl) lbl.textContent = shown.length + " 项";
    if (!shown.length) {
      var empty = el("div", "empty");
      var icon = el("div");
      icon.innerHTML = SVG.book;
      var emptyTitle = "还没有任务";
      var emptySub = "点右上角「添加任务」，定个目标开始坚持";
      if (filter === "done") {
        emptyTitle = "还没有已完成的任务";
        emptySub = "完成一项后会出现在这里";
      } else if (todayOnly && tasks.length) {
        emptyTitle = "今天没有进行中的任务";
        emptySub = "点右上角眼睛图标，显示全部任务";
      } else if (tasks.length) {
        emptyTitle = "没有进行中的任务";
        emptySub = "点「已完成」看看已经收尾的任务";
      }
      var titleNode = el("p", "empty-title", emptyTitle);
      var subNode = el("p", "empty-sub", emptySub);
      empty.appendChild(icon.firstChild);
      empty.appendChild(titleNode);
      empty.appendChild(subNode);
      wrap.appendChild(empty);
      return;
    }
    shown.forEach(function (t) { wrap.appendChild(buildCard(section, t)); });
  }

  function renderSection(section) {
    renderStats(section);
    renderList(section);
    if (section === "study") {
      if (!studyCheckinState.year) initStudyCheckinPanel();
      else renderStudyCheckinGrid();
    } else if (SECT_CAL[section]) {
      if (!SECT_CAL[section].state.year) initSectCal(section);
      else renderSectCalGrid(section);
    }
  }

  /* 同步「我的任务」右侧眼睛按钮的图标与激活态 */
  function syncEyeToggle(section, on) {
    var btn = $('[data-eye-toggle="' + section + '"]');
    if (!btn) return;
    btn.innerHTML = on ? SVG.eyeOff : SVG.eye;
    btn.classList.toggle("is-on", !!on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.setAttribute("aria-label", on ? "显示全部任务" : "只看今天的任务");
    btn.setAttribute("title", on ? "显示全部任务" : "只看今天的任务");
  }

  /* ---------- 打卡日期与任务归集 ---------- */
  var CAL_ORDER = ["study", "exercise", "reading"];

  function calPad(n) { return n < 10 ? "0" + n : String(n); }
  function calKey(d) {
    return d.getFullYear() + "-" + calPad(d.getMonth() + 1) + "-" + calPad(d.getDate());
  }
  function calDayStart(ts) {
    var d = new Date(ts);
    return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  }
  /* 任务的有效区间：优先用开始/结束日期；旧任务回退到创建当天起持续 days 天 */
  function calSpan(t) {
    var tt = norm(t);
    var startDay = isoDayParse(tt.startDate);
    var start = startDay ? startDay.getTime() : calDayStart(tt.createdAt);
    var endDay = isoDayParse(tt.endDate);
    var end;
    if (endDay) {
      end = endDay.getTime();
    } else {
      end = start + (Math.max(1, tt.days) - 1) * 86400000;
    }
    if (end < start) end = start;
    return { start: start, end: end };
  }
  /* 任务的日期区间是否覆盖今天：日期是今天，或开始/结束区间包含今天 */
  function taskCoversToday(t) {
    return taskScheduledOn(t, isoDay(new Date()));
  }
  function taskScheduledOn(t, key) {
    var tt = norm(t), sp = calSpan(t), d = isoDayParse(key);
    if (!d || d.getTime() < sp.start || d.getTime() > sp.end) return false;
    if (tt.adjustments.some(function (a) { return a.day === key && a.kind === "leave"; })) return false;
    var weekday = d.getDay() || 7;
    if (tt.repeatRule === "weekdays") return weekday <= 5;
    if (tt.repeatRule.indexOf("weekly:") === 0) return tt.repeatRule.slice(7).split(",").indexOf(String(weekday)) >= 0;
    if (tt.repeatRule.indexOf("weekquota:") === 0) {
      if (tt.doneDates.indexOf(key) >= 0) return true;
      var monday = isoDayAdd(key, 1 - weekday);
      var count = tt.doneDates.filter(function (k) { return k >= monday && k <= isoDayAdd(monday, 6); }).length;
      return count < Number(tt.repeatRule.slice(10));
    }
    if (tt.repeatRule.indexOf("every:") === 0) {
      var start = new Date(sp.start);
      var diff = (Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) -
        Date.UTC(start.getFullYear(), start.getMonth(), start.getDate())) / 86400000;
      return diff % Number(tt.repeatRule.slice(6)) === 0;
    }
    return true;
  }
  /* 旧数据没有按天完成记录时，用 lastDoneAt + done 累计次数回推连续打卡日期，让历史日历显示正确 */
  function backfillTaskDoneDates(t, section) {
    if (!t || t.done <= 0) return t;
    if (Array.isArray(t.doneDates) && t.doneDates.length) return t;
    if (section !== "reading" && t.unit === "times") return t;
    if (!Array.isArray(t.doneDates)) t.doneDates = [];
    var tt = norm(t);
    var sp = calSpan(t);
    if (section === "reading") {
      if (tt.lastDoneAt) {
        var lk = isoDay(new Date(tt.lastDoneAt));
        var ld = isoDayParse(lk);
        if (ld && ld.getTime() >= sp.start && ld.getTime() <= sp.end) t.doneDates.push(lk);
      }
      return t;
    }
    if (!tt.lastDoneAt) return t;
    var lastDate = isoDayParse(isoDay(new Date(tt.lastDoneAt)));
    if (!lastDate) return t;
    var blockEnd = Math.min(lastDate.getTime(), sp.end);
    if (blockEnd < sp.start) return t;
    var spanDays = Math.floor((blockEnd - sp.start) / 86400000) + 1;
    var cnt = Math.min(tt.done, spanDays);
    var blockStart = blockEnd - (cnt - 1) * 86400000;
    if (blockStart < sp.start) blockStart = sp.start;
    var c = new Date(blockStart);
    while (c.getTime() <= blockEnd) {
      t.doneDates.push(isoDay(c));
      c.setDate(c.getDate() + 1);
    }
    return t;
  }
  /* 逐日展开：days 存放当天全部任务（done 标记是否已完成），allDone 记录整天是否全部完成
     sectionOnly 传入时只统计该板块（学习面板复用同一套算法，不另写统计口径） */
  function calCollect(sectionOnly) {
    var days = {};
    var stat = {};
    var todayKey = calKey(new Date());
    var sections = sectionOnly ? [sectionOnly] : CAL_ORDER;
    sections.forEach(function (section) {
      if (!tasksCache[section]) return;
      getTasks(section).forEach(function (t) {
        var tt = norm(t);
        var finished = tt.done >= tt.days;
        // 按次任务按总次数结算，单次点击不算某一天完成；其它任务按 doneDates 精确判定每天是否完成
        var perTime = section !== "reading" && tt.unit === "times";
        var doneDates = Array.isArray(tt.doneDates) ? tt.doneDates : [];
        var lastKey = tt.lastDoneAt ? calKey(new Date(tt.lastDoneAt)) : "";
        var sp = calSpan(t);
        var cursor = new Date(sp.start);
        var guard = 0;
        while (cursor.getTime() <= sp.end && guard < 3700) {
          var k = calKey(cursor);
          if (!taskScheduledOn(t, k)) { cursor.setDate(cursor.getDate() + 1); guard++; continue; }
          var dayDone = false;
          if (section === "reading" || perTime) dayDone = !!lastKey && lastKey === k && tt.done > 0;
          if (!dayDone && !perTime) {
            if (doneDates.indexOf(k) >= 0) dayDone = true;
            else if (!doneDates.length && lastKey === k) dayDone = true; // 旧数据兜底
          }
          var s = stat[k] || (stat[k] = { total: 0, done: 0 });
          s.total++;
          if (dayDone) s.done++;
          (days[k] || (days[k] = [])).push({ t: tt, section: section, done: dayDone });
          cursor.setDate(cursor.getDate() + 1);
          guard++;
        }
      });
    });
    // 只标记今天及以前：未来的区间还没到，不提前显示完成
    var allDone = {};
    Object.keys(stat).forEach(function (k) {
      if (k <= todayKey && stat[k].total > 0 && stat[k].done === stat[k].total) allDone[k] = true;
    });
    return { days: days, allDone: allDone };
  }
  function calMonthCells(y, m) {
    var cells = [];
    var lead = new Date(y, m, 1).getDay();
    var days = new Date(y, m + 1, 0).getDate();
    for (var i = 0; i < lead; i++) cells.push(null);
    for (var d = 1; d <= days; d++) cells.push(new Date(y, m, d));
    while (cells.length % 7 !== 0) cells.push(null);
    return cells;
  }

  /* ---------- 计时器（学习任务，弹窗） ---------- */
  var timers = {};        // id -> { section, mode, total, elapsed, state, iv }
  var currentTimerId = null;
  var timerModalEl = null;

  /* ---------- 计时持久化（纯前端 localStorage，刷新/关标签后可恢复） ---------- */
  var TAB_ID = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  var currentUid = "";
  var lastTickPersist = 0;

  function timerKey() {
    return "ridebook.timers.v1" + (currentUid ? ":" + currentUid : "");
  }

  /* 把内存中的计时写成快照；运行中存「已累计秒数 + 起始锚点」，切走/关页依旧按真实时间走表 */
  function persistTimers() {
    try {
      var items = {};
      var any = false;
      Object.keys(timers).forEach(function (id) {
        var tm = timers[id];
        if (!tm) return;
        var base = Math.max(0, tm.elapsed || 0);
        if (base >= tm.total) base = tm.total;
        items[id] = {
          section: tm.section,
          title: tm.title,
          mode: tm.mode,
          workMinutes: tm.workMinutes,
          total: tm.total,
          elapsed: base,
          startedAt: tm.state === "running" ? tm.startedAt : 0,
          state: tm.state === "running" ? "running" : "paused",
          owner: TAB_ID
        };
        any = true;
      });
      if (!any) {
        localStorage.removeItem(timerKey());
        return;
      }
      localStorage.setItem(timerKey(), JSON.stringify({ v: 1, savedAt: Date.now(), items: items }));
    } catch (err) { /* 隐私模式/配额不足：静默降级 */ }
  }

  /* 删除单条快照（任务结束/被删除时用） */
  function dropTimerSnapshot(id) {
    try {
      var raw = localStorage.getItem(timerKey());
      if (!raw) return;
      var data = JSON.parse(raw) || {};
      if (!data.items || !data.items[id]) return;
      delete data.items[id];
      if (Object.keys(data.items).length) localStorage.setItem(timerKey(), JSON.stringify(data));
      else localStorage.removeItem(timerKey());
    } catch (err) {}
  }

  /* 启动恢复：运行中的计时按真实时间补算离开期间走过的秒数，接着走表 */
  function restoreTimers() {
    var data = null;
    try {
      var raw = localStorage.getItem(timerKey());
      if (!raw) return;
      data = JSON.parse(raw) || {};
    } catch (err) {
      try { localStorage.removeItem(timerKey()); } catch (e2) {}
      return;
    }
    if (!data || data.v !== 1 || !data.items) return;
    var restored = 0;
    Object.keys(data.items).forEach(function (id) {
      var s = data.items[id];
      if (!s || !SECTIONS[s.section]) return;
      var arr = getTasks(s.section);
      var t = null;
      for (var i = 0; i < arr.length; i++) if (arr[i].id === id) { t = arr[i]; break; }
      if (!t) return;                       // 任务已被删除
      var tt = norm(t);
      if (tt.done >= tt.days) return;       // 任务已完成
      if (s.section !== "reading" && isDoneToday(tt)) return; // 今日已打卡
      var total = Math.max(1, parseInt(s.total, 10) || 1);
      var base = Math.max(0, Number(s.elapsed) || 0);
      var anchor = Number(s.startedAt) || 0;
      var running = s.state === "running" && anchor > 0;
      var elapsed = base + (running ? Math.max(0, (Date.now() - anchor) / 1000) : 0);
      timers[id] = {
        section: s.section,
        title: s.title || tt.title,
        mode: s.mode === "countup" ? "countup" : "countdown",
        workMinutes: Math.max(1, parseInt(s.workMinutes, 10) || DEFAULT_TIMER_MINUTES),
        total: total,
        elapsed: elapsed,
        startedAt: running ? Date.now() : 0,
        state: running ? "running" : "paused",
        iv: null
      };
      if (running) {
        timers[id].iv = setInterval(function () { tickTimer(id); }, 250);
      }
      restored++;
    });
    if (restored) persistTimers();          // 接管 owner，其他标签不再续跑
  }

  /* 计时器默认时长（任务未填时长时使用），不提供额外设置项 */
  var DEFAULT_TIMER_MINUTES = 25;

  function fmtClock(sec) {
    sec = Math.max(0, Math.ceil(sec));
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    var s = sec % 60;
    var mm = h > 0 ? String(m).padStart(2, "0") : String(m);
    return (h > 0 ? h + ":" + mm : mm) + ":" + String(s).padStart(2, "0");
  }

  function timerElapsed(tm) {
    if (!tm) return 0;
    // 用真实时间差计算，切到其他标签页时浏览器会节流定时器，但学习时长不能丢
    if (tm.state === "running" && tm.startedAt) {
      return tm.elapsed + Math.max(0, (Date.now() - tm.startedAt) / 1000);
    }
    return tm.elapsed;
  }

  function timerDisplay(tm) {
    var elapsed = timerElapsed(tm);
    return tm.mode === "countdown" ? tm.total - elapsed : elapsed;
  }

  function syncModalOpen() {
    var taskModal = document.getElementById("taskModal");
    var checkinModal = document.getElementById("checkinModal");
    var quitModal = document.getElementById("quitModal");
    var quitFailModal = document.getElementById("quitFailModal");
    var quitDoneModal = document.getElementById("quitDoneModal");
    var datePickerModal = document.getElementById("datePickerModal");
    var todoModal = document.getElementById("todoModal");
    var anyOpen = (timerModalEl && !timerModalEl.hidden)
      || (taskModal && !taskModal.hidden)
      || (checkinModal && !checkinModal.hidden)
      || (quitModal && !quitModal.hidden)
      || (quitFailModal && !quitFailModal.hidden)
      || (quitDoneModal && !quitDoneModal.hidden)
      || (datePickerModal && !datePickerModal.hidden)
      || (todoModal && !todoModal.hidden)
      || !document.getElementById("passwordModal").hidden;
    document.body.classList.toggle("modal-open", anyOpen);
  }

  function openTimerModal() {
    if (!timerModalEl) return;
    timerModalEl.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () { timerModalEl.classList.add("is-open"); });
  }

  function closeTimerModal() {
    if (!timerModalEl) return;
    timerModalEl.classList.remove("is-open");
    setTimeout(function () {
      if (!timerModalEl.classList.contains("is-open")) {
        timerModalEl.hidden = true;
        syncModalOpen();
      }
    }, 260);
    syncModalOpen();
  }

  function renderTimerModal() {
    if (!timerModalEl) return;
    var tm = timers[currentTimerId];
    var kicker = document.getElementById("timerKicker");
    var title = document.getElementById("timerTitle");
    var clock = document.getElementById("timerClock");
    var toggleBtn = document.getElementById("timerToggleBtn");
    var timerCard = timerModalEl.querySelector(".timer-card");
    if (!tm) return;
    if (kicker) kicker.textContent = tm.mode === "countdown" ? "倒计时" : "正向计时";
    if (title) title.textContent = tm.title;
    var firstStep = document.getElementById("timerFirstStep");
    var task = null;
    if (currentTimerId) {
      var taskList = getTasks(tm.section);
      task = taskList.filter(function (item) { return item.id === currentTimerId; })[0];
    }
    var stepText = task ? norm(task).firstStep : "";
    if (firstStep) {
      firstStep.textContent = stepText ? "第一步：" + stepText : "";
      firstStep.hidden = !stepText;
    }
    var feedback = document.getElementById("timerFeedback");
    var feedbackElapsed = document.getElementById("timerFeedbackElapsed");
    if (feedback) feedback.hidden = true;
    if (timerCard) timerCard.classList.remove("is-feedback");
    if (clock) clock.textContent = fmtClock(timerDisplay(tm));
    if (timerCard) timerCard.classList.toggle("is-paused", tm.state === "paused");
    if (toggleBtn) toggleBtn.textContent = tm.state === "running" ? "暂停" : "继续";
  }

  function tickTimer(id) {
    var tm = timers[id];
    if (!tm || tm.state !== "running") return;
    if (id === currentTimerId && timerModalEl && !timerModalEl.hidden) {
      var clock = document.getElementById("timerClock");
      if (clock) clock.textContent = fmtClock(timerDisplay(tm));
    }
    // 运行中每 1s 落一次盘，崩溃/强杀最多丢 1 秒
    var now = Date.now();
    if (now - lastTickPersist >= 1000) {
      lastTickPersist = now;
      persistTimers();
    }
    if (timerElapsed(tm) >= tm.total) completeTimer(id);
  }

  /* 计时暂停/恢复/结束后，同步任务卡主按钮文案（暂停时显示「继续」） */
  function syncStartButton(id) {
    var card = $('.task[data-id="' + id + '"]');
    if (!card) return;
    var btn = card.querySelector("button.btn-start[data-start]");
    if (!btn) return;
    var list = btn.closest("[data-list]");
    var section = list ? list.getAttribute("data-list") : "study";
    if (!SECTIONS[section]) return;
    var arr = getTasks(section);
    var t = null;
    for (var i = 0; i < arr.length; i++) if (arr[i].id === id) { t = arr[i]; break; }
    if (!t) return;
    var tt = norm(t);
    var tm = timers[id];
    btn.textContent = startButtonLabel(tt, section, !!tm);
    btn.classList.toggle("is-waiting", !tm && section !== "reading" && isDoneToday(tt) && tt.done < tt.days);
  }

  function startTimer(section, id) {
    var arr = getTasks(section);
    var t = null;
    for (var i = 0; i < arr.length; i++) if (arr[i].id === id) { t = arr[i]; break; }
    if (!t) return;
    var tt = norm(t);
    // 只有真正的计时任务才开计时器；「不计时」任务直接记一次完成
    if (!isTimedTask(tt, section)) return;
    if (tt.done >= tt.days) return;
    // 暂停中的计时（含刷新后恢复的）允许直接继续；只有新建计时才拦「今日已打卡」
    var existed = !!timers[id];
    if (!existed && isDoneToday(tt)) return;
    if (!existed) {
      var workMin = tt.minutes > 0 ? tt.minutes : DEFAULT_TIMER_MINUTES;
      timers[id] = {
        section: section,
        title: tt.title,
        mode: tt.mode === "countdown" ? "countdown" : "countup",
        workMinutes: workMin,
        total: Math.max(workMin, 1) * 60,
        elapsed: 0,
        startedAt: Date.now(),
        state: "running",
        iv: setInterval(function () { tickTimer(id); }, 250)
      };
    } else if (timers[id].state === "paused") {
      // 从任务卡点「继续」：恢复暂停中的计时（恢复出来的 timer 没有 iv，需要重建）
      timers[id].startedAt = Date.now();
      timers[id].state = "running";
      if (!timers[id].iv) timers[id].iv = setInterval(function () { tickTimer(id); }, 250);
      syncStartButton(id);
    }
    currentTimerId = id;
    openTimerModal();
    renderTimerModal();
    persistTimers();
  }

  function toggleTimer(id) {
    var tm = timers[id];
    if (!tm) return;
    if (tm.state === "running") {
      // 暂停：把已运行时长落到 elapsed，清空计时锚点
      tm.elapsed = timerElapsed(tm);
      tm.startedAt = 0;
      tm.state = "paused";
    } else {
      tm.startedAt = Date.now();
      tm.state = "running";
      if (!tm.iv) tm.iv = setInterval(function () { tickTimer(id); }, 250);
    }
    if (id === currentTimerId) renderTimerModal();
    syncStartButton(id);
    persistTimers();
  }

  function stopTimer(id) {
    var tm = timers[id];
    if (!tm) return;
    if (tm.iv) clearInterval(tm.iv);
    delete timers[id];
    dropTimerSnapshot(id);
    if (id === currentTimerId) {
      currentTimerId = null;
      closeTimerModal();
    }
    syncStartButton(id);
  }

  /* 计时结束：记一次完成，并结束本次计时 */
  function completeTimer(id) {
    var tm = timers[id];
    if (!tm) return;
    var card = $('.task[data-id="' + id + '"]');
    if (card) {
      card.animate(
        [{ transform: "translateY(0) scale(1)" }, { transform: "translateY(-3px) scale(1.005)" }, { transform: "translateY(0) scale(1)" }],
        { duration: 380, easing: "cubic-bezier(0.22,1,0.36,1)" }
      );
    }
    var elapsedMinutes = Math.max(1, Math.round(timerElapsed(tm) / 60));
    var timedTask = tasksCache[tm.section].find(function (item) { return item.id === id; });
    if (timedTask) timedTask.elapsedSeconds = (timedTask.elapsedSeconds || 0) + Math.max(1, Math.round(timerElapsed(tm)));
    advance(tm.section, id);
    stopTimer(id);
    showTimerFeedback(tm, elapsedMinutes);
  }

  function showTimerFeedback(tm, elapsedMinutes) {
    if (!timerModalEl) return;
    currentTimerId = null;
    var feedback = document.getElementById("timerFeedback");
    var elapsed = document.getElementById("timerFeedbackElapsed");
    var actions = timerModalEl.querySelector(".timer-actions");
    if (elapsed) elapsed.textContent = "实际专注约 " + elapsedMinutes + " 分钟";
    if (feedback) feedback.hidden = false;
    if (actions) actions.hidden = true;
    var card = timerModalEl.querySelector(".timer-card");
    if (card) card.classList.add("is-feedback");
    openTimerModal();
    var first = feedback && feedback.querySelector("[data-timer-feedback]");
    if (first) first.focus();
    timerModalEl.__feedbackTaskId = tm.id;
    timerModalEl.__feedbackSection = tm.section;
    timerModalEl.__feedbackMinutes = elapsedMinutes;
  }

  function closeTimerFeedback() {
    if (!timerModalEl) return;
    var feedback = document.getElementById("timerFeedback");
    var actions = timerModalEl.querySelector(".timer-actions");
    if (feedback) feedback.hidden = true;
    if (actions) actions.hidden = false;
    var card = timerModalEl.querySelector(".timer-card");
    if (card) card.classList.remove("is-feedback");
    timerModalEl.__feedbackTaskId = "";
    closeTimerModal();
  }

  function saveTimerFeedback(rating) {
    if (!timerModalEl) return;
    var section = timerModalEl.__feedbackSection;
    var id = timerModalEl.__feedbackTaskId;
    var arr = tasksCache[section] || [];
    var task = arr.filter(function (item) { return item.id === id; })[0];
    if (task && ["easy", "right", "hard"].indexOf(rating) >= 0) {
      task.durationFeedback = { minutes: timerModalEl.__feedbackMinutes, rating: rating, at: Date.now() };
      if (rating === "easy") task.minutes = clamp(Math.round(timerModalEl.__feedbackMinutes * 0.85), 1, 1440);
      else if (rating === "hard") task.minutes = clamp(Math.round(timerModalEl.__feedbackMinutes * 1.15), 1, 1440);
      setTasks(section, arr);
      renderSection(section);
    }
    closeTimerFeedback();
  }

  function bindTimerModal() {
    timerModalEl = document.getElementById("timerModal");
    if (!timerModalEl) return;

    timerModalEl.addEventListener("click", function (e) {
      var feedbackChoice = e.target.closest("[data-timer-feedback]");
      if (feedbackChoice) { saveTimerFeedback(feedbackChoice.getAttribute("data-timer-feedback")); return; }
      if (e.target.closest("[data-timer-feedback-skip]")) { closeTimerFeedback(); return; }
      var closeHit = e.target.closest("[data-timer-close]");
      if (closeHit) {
        e.preventDefault();
        if (!currentTimerId) { closeTimerModal(); return; }
        var pausedTm = timers[currentTimerId];
        // 暂停状态下点 X 或背景只是收起计时器，任务卡保留「继续」；「结束」按钮仍然结束本次学习
        var isEndBtn = closeHit.classList.contains("btn-timer-cancel");
        if (pausedTm && pausedTm.state === "paused" && !isEndBtn) {
          currentTimerId = null;
          closeTimerModal();
          return;
        }
        var id = currentTimerId;
        openConfirm({
          title: "结束此次学习？",
          text: "计时会停止，本次学习不会计入任务进度。",
          confirmText: "结束学习",
          danger: false,
          icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2"/><path d="M9 2h6"/><path d="M12 2v3"/></svg>'
        }, function () { stopTimer(id); });
        return;
      }
      if (e.target.closest("#timerToggleBtn")) {
        if (currentTimerId) toggleTimer(currentTimerId);
      }
    });

    // 从别的标签页/网站切回来时立即按真实时间刷新，必要时补上完成状态
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState !== "visible") return;
      Object.keys(timers).forEach(function (id) { tickTimer(id); });
      if (currentTimerId) renderTimerModal();
    });

    /* 多标签：别的标签接管（owner 变了）时，本标签运行中的计时就地暂停 */
    window.addEventListener("storage", function (e) {
      if (e.key !== timerKey() || !e.newValue) return;
      var data = null;
      try { data = JSON.parse(e.newValue) || {}; } catch (err) { return; }
      var items = data.items || {};
      Object.keys(timers).forEach(function (id) {
        var tm = timers[id];
        var snap = items[id];
        if (!tm || !snap) return;
        if (!snap.owner || snap.owner === TAB_ID) return;
        if (tm.state !== "running") return;
        tm.elapsed = timerElapsed(tm);
        tm.startedAt = 0;
        tm.state = "paused";
        if (tm.iv) { clearInterval(tm.iv); tm.iv = null; }
        syncStartButton(id);
        if (id === currentTimerId) renderTimerModal();
      });
    });
  }

  /* ---------- 打卡 / 删除 ---------- */
  function advance(section, id, delta) {
    var step = delta || 1;
    var arr = getTasks(section);
    var t = null;
    for (var i = 0; i < arr.length; i++) if (arr[i].id === id) { t = arr[i]; break; }
    var tt = t ? norm(t) : null;
    if (!t) return;
    if (section !== "reading" && tt.unit === "day" && !taskScheduledOn(t, isoDay(new Date()))) return;
    // 已完成任务只读：不能打卡、加减或撤销
    if (tt.done >= tt.days) return;

    // 按天多次：先累计当天次数/页数，完成当天配额才记作坚持一天
    var quota = dayQuota(tt);
    var quotaTimed = quota > 0 && section === "study" && tt.mode !== "none" && tt.minutes > 0;
    if (quota) {
      if (tt.done >= tt.days && step > 0) return;
      var today = isoDay(new Date());
      var count = tt.dayCountDate === today ? Math.max(0, tt.dayCount || 0) : 0;
      var next = clamp(count + step, 0, quota);
      if (next === count) return;
      t.perDay = quota;
      t.dayCount = next;
      t.dayCountDate = today;
      var countedToday = isDoneToday(tt);
      if (next >= quota && !countedToday && tt.done < tt.days) {
        t.done = tt.done + 1;
        t.lastDoneAt = Date.now();
        markTaskDate(t, today, true);
      } else if (next < quota && countedToday) {
        t.done = Math.max(0, tt.done - 1);
        t.lastDoneAt = 0;
        markTaskDate(t, today, false);
      }
      setTasks(section, arr);
      var qcard = $('.task[data-id="' + id + '"]');
      if (qcard) {
        var allDone = t.done >= tt.days;
        qcard.classList.toggle("is-done", allDone);
        var qb = qcard.querySelector('[data-meter="days"] .task-count b');
        if (qb) qb.textContent = String(t.done);
        var qt = qcard.querySelector('[data-meter="today"] .task-count b');
        if (qt) qt.textContent = String(next);
        var state = qcard.querySelector(".task-today-state");
        if (state) state.hidden = next < quota;
        var qfills = qcard.querySelectorAll(".task-meter .ring-fill");
        if (qfills[0]) qfills[0].style.strokeDashoffset = CIRC * (1 - pct(t) / 100);
        if (qfills[1]) qfills[1].style.strokeDashoffset = CIRC * (1 - Math.min(1, next / quota));
        var qdl = qcard.querySelector(".task-deadline");
        if (qdl) {
          var qinfo = deadlineInfo(t, "天");
          qdl.textContent = qinfo.text;
          qdl.className = "task-deadline " + qinfo.cls;
        }
        var qnote = qcard.querySelector(".task-note");
        if (qnote) {
          qnote.textContent = "每天 " + quota + " 次" +
            (quotaTimed ? " · 每次 " + tt.minutes + " 分钟" : "");
        }
        var qplus = qcard.querySelector(".page-add");
        if (qplus) qplus.disabled = allDone || next >= quota;
        var qstart = qcard.querySelector(".btn-start");
        if (qstart) {
          qstart.textContent = startButtonLabel(t, section, false);
          qstart.disabled = allDone || next >= quota;
          qstart.classList.toggle("is-waiting", next >= quota && !allDone);
        }
        if (next >= quota && !countedToday) {
          qcard.animate(
            [{ transform: "translateY(0) scale(1)" }, { transform: "translateY(-3px) scale(1.005)" }, { transform: "translateY(0) scale(1)" }],
            { duration: 380, easing: "cubic-bezier(0.22,1,0.36,1)" }
          );
          if (allDone && (listFilter[section] || "active") === "active") {
            setTimeout(function () { renderList(section); }, 420);
          }
        }
      } else {
        renderSection(section);
      }
      renderStats(section);
      return;
    }

    // 学习 / 锻炼按「天」计数时每天只能打卡一次；按「次」和阅读一样不限次数
    var dailyOnce = section !== "reading" && tt.unit !== "times";
    if (dailyOnce && step > 0 && isDoneToday(tt)) {
      var locked = $('.task[data-id="' + id + '"]');
      if (locked) {
        locked.animate(
          [{ transform: "translateX(0)" }, { transform: "translateX(-3px)" }, { transform: "translateX(3px)" }, { transform: "translateX(0)" }],
          { duration: 240, easing: "ease-in-out" }
        );
      }
      return;
    }

    var nd = clamp(tt.done + step, 0, tt.days);
    if (nd === tt.done) return;
    t.done = nd;
    var todayKey2 = isoDay(new Date());
    if (section === "reading") {
      if (step > 0) markTaskDate(t, todayKey2, true);
    } else if (tt.unit !== "times") {
      if (step > 0) markTaskDate(t, todayKey2, true);
      else markTaskDate(t, tt.lastDoneAt ? isoDay(new Date(tt.lastDoneAt)) : todayKey2, false);
    }
    // 阅读也记录最后阅读时间：日历中当天只要读过页数即视为当天完成
    if (section !== "reading" || step > 0) t.lastDoneAt = Date.now();
    setTasks(section, arr);

    var unit = taskUnit(tt, section);
    var card = $('.task[data-id="' + id + '"]');
    if (card) {
      var isDone = t.done >= tt.days;
      card.classList.toggle("is-done", isDone);
      var b = card.querySelector(".task-count b");
      if (b) b.textContent = t.done;
      var fill = card.querySelector(".ring-fill");
      if (fill) fill.style.strokeDashoffset = CIRC * (1 - pct(t) / 100);
      var dl = card.querySelector(".task-deadline");
      if (dl) { var info = deadlineInfo(t, unit); dl.textContent = info.text; dl.className = "task-deadline " + info.cls; }
      var btn = card.querySelector(".btn-start");
      if (btn) {
        if (isDone) {
          btn.textContent = "已完成";
          btn.disabled = true;
          btn.classList.remove("is-waiting");
        } else if (dailyOnce && isDoneToday(t)) {
          btn.textContent = "今日已完成";
          btn.disabled = true;
          btn.classList.add("is-waiting");
        }
      }
      var plus = card.querySelector(".page-add");
      if (plus) plus.disabled = isDone;
      if (isDone) {
        card.animate(
          [{ transform: "translateY(0) scale(1)" }, { transform: "translateY(-3px) scale(1.005)" }, { transform: "translateY(0) scale(1)" }],
          { duration: 380, easing: "cubic-bezier(0.22,1,0.36,1)" }
        );
        if ((listFilter[section] || "active") === "active") {
          setTimeout(function () { renderList(section); }, 420);
        }
      }
    } else {
      renderSection(section);
      return;
    }
    renderStats(section);
  }

  function removeTask(section, id) {
    stopTimer(id);
    var arr = getTasks(section).filter(function (t) { return t.id !== id; });
    setTasks(section, arr);
    var card = $('.task[data-id="' + id + '"]');
    if (card) {
      card.style.transition = "opacity 180ms ease, transform 180ms ease";
      card.style.opacity = "0";
      card.style.transform = "translateX(10px)";
      setTimeout(function () { renderSection(section); }, 170);
    } else {
      renderSection(section);
    }
  }

  /* ---------- 添加任务弹窗 ---------- */
  var modal = null;
  var modalCard = null;
  var modalMode = "countup";
  var modalUnit = "day";
  var editingId = null;
  var editingSection = null;
  var addTargetSection = "study";

  function syncUnitPick() {
    $all("#daysUnitPick .sheet-unit-opt").forEach(function (b) {
      var on = b.getAttribute("data-unit") === (modalUnit === "times" ? "times" : "day");
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  function readRepeatRule() {
    var type = modal.querySelector('[name="repeatType"]').value;
    if (type === "weekly") {
      return "weekly:" + $all("#repeatWeekdays input:checked", modal).map(function (x) { return x.value; }).join(",");
    }
    if (type === "weekquota") return "weekquota:" + clamp(parseInt(modal.querySelector('[name="repeatWeekQuota"]').value, 10) || 3, 1, 7);
    if (type === "every") return "every:" + clamp(parseInt(modal.querySelector('[name="repeatInterval"]').value, 10) || 2, 2, 30);
    return type;
  }
  function showRepeatRule(rule) {
    var select = modal.querySelector('[name="repeatType"]');
    var type = rule && rule.indexOf("weekquota:") === 0 ? "weekquota" : rule && rule.indexOf("weekly:") === 0 ? "weekly" :
      (rule && rule.indexOf("every:") === 0 ? "every" : (rule === "weekdays" ? rule : "daily"));
    select.value = type;
    syncStyledSelect(select);
    $all("#repeatWeekdays input", modal).forEach(function (x) {
      x.checked = type === "weekly" ? rule.slice(7).split(",").indexOf(x.value) >= 0 : x.value === "1";
    });
    modal.querySelector('[name="repeatInterval"]').value = type === "every" ? rule.slice(6) : "2";
    modal.querySelector('[name="repeatWeekQuota"]').value = type === "weekquota" ? rule.slice(10) : "3";
    document.getElementById("repeatWeekQuotaField").hidden = type !== "weekquota";
    document.getElementById("repeatWeekdays").hidden = type !== "weekly";
    document.getElementById("repeatIntervalField").hidden = type !== "every";
  }

  /* 写入日期：同步隐藏字段与可见按钮文案 */
  function setDateValue(field, iso) {
    if (!modal) return;
    var input = modal.querySelector('input[name="' + field + '"]');
    if (input) input.value = iso || "";
    var label = modal.querySelector('[data-date-label="' + field + '"]');
    if (label) {
      label.textContent = iso ? iso.replace(/-/g, ".") : "选择日期";
      label.classList.toggle("is-empty", !iso);
      label.classList.toggle("is-today", !!iso && iso === isoDay(new Date()));
    }
  }

  function setDateFields(startValue, endValue) {
    if (!modal) return;
    setDateValue("startDate", startValue || "");
    setDateValue("endDate", endValue || "");
  }

  /* 目标天数变化时，结束时间 = 开始时间 + 天数 - 1；阅读（页）与按次计量不联动 */
  function syncEndFromDays() {
    if (!modal) return;
    var section = editingSection || addTargetSection;
    if (section === "reading" || modalUnit === "times") return;
    var daysInput = modal.querySelector('input[name="days"]');
    var startInput = modal.querySelector('input[name="startDate"]');
    if (!daysInput || !startInput) return;
    var days = parseInt(daysInput.value, 10);
    if (!days || days < 1 || !isoDayParse(startInput.value)) return;
    var rule = readRepeatRule(), count = 0, offset = 0, end = startInput.value;
    var start = isoDayParse(startInput.value);
    if (rule.indexOf("weekquota:") === 0) {
      var quota = Number(rule.slice(10)), needed = days;
      var first = start, available = 8 - (start.getDay() || 7);
      needed -= Math.min(needed, quota, available);
      var weeks = Math.ceil(Math.max(0, needed) / quota);
      end = isoDayAdd(startInput.value, available - 1 + weeks * 7);
      setDateValue("endDate", end);
      syncDateSummary();
      return;
    }
    while (count < days && offset < 300000) {
      var d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + offset);
      var wd = d.getDay() || 7;
      var match = rule === "weekdays" ? wd <= 5 :
        rule.indexOf("weekly:") === 0 ? rule.slice(7).split(",").indexOf(String(wd)) >= 0 :
        rule.indexOf("every:") === 0 ? offset % Number(rule.slice(6)) === 0 : true;
      if (match) count++;
      end = isoDay(d);
      offset++;
    }
    setDateValue("endDate", end);
    syncDateSummary();
  }

  /* 开始时间变化时，同样按「开始 + 天数 - 1」重算结束时间；天数未填则视为当天完成 */
  function syncEndFromStart() {
    if (!modal) return;
    var section = editingSection || addTargetSection;
    if (section === "reading" || modalUnit === "times") return;
    var daysInput = modal.querySelector('input[name="days"]');
    var startInput = modal.querySelector('input[name="startDate"]');
    if (!daysInput || !startInput) return;
    if (!isoDayParse(startInput.value)) return;
    syncEndFromDays();
    syncDateSummary();
  }

  /* 折叠状态下展示日程摘要：同一天只显示一个日期 */  function syncDateSummary() {
    if (!modal) return;
    var sumEl = document.getElementById("dateSummary");
    if (!sumEl) return;
    var startInput = modal.querySelector('input[name="startDate"]');
    var endInput = modal.querySelector('input[name="endDate"]');
    var today = isoDay(new Date());
    var start = startInput ? startInput.value : "";
    var end = endInput ? endInput.value : "";
    var fmt = function (v) { return v.replace(/-/g, "."); };
    var label = function (v) {
      return v === today ? "今天" : fmt(v);
    };
    if (!start && !end) {
      sumEl.textContent = "今天";
    } else if (!end || start === end) {
      sumEl.textContent = label(start || end);
    } else {
      sumEl.textContent = label(start) + " – " + fmt(end);
    }
  }

  function setDatePanel(open) {
    var body = document.getElementById("dateBody");
    var toggle = document.getElementById("dateToggle");
    if (!body || !toggle) return;
    body.hidden = !open;
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    document.getElementById("dateGroup").classList.toggle("is-open", open);
    syncDateSummary();
  }

  /* ---------- 日期选择弹窗：三屏月份纵向轮转，一次滑动翻一个月 ---------- */
  var dp = {
    field: "startDate",
    year: 0,
    month: 0,
    selected: "",
    dragging: false,
    moved: false,
    startY: 0,
    startT: 0,
    lastY: 0,
    lastT: 0,
    velocity: 0,
    pointerId: -1,
    animating: false,
    pendingDir: 0,
    suppressClick: false,
    captured: false,
    pageTimer: 0,
    wheelLock: 0
  };

  function dpRoot() { return document.getElementById("datePickerModal"); }

  function dpMonthAdd(year, month, delta) {
    var d = new Date(year, month + delta, 1);
    return { year: d.getFullYear(), month: d.getMonth() };
  }

  function dpFillPane(pane, year, month) {
    pane.textContent = "";
    var first = new Date(year, month, 1);
    var gridStart = new Date(year, month, 1 - first.getDay());
    var todayIso = isoDay(new Date());
    for (var i = 0; i < 42; i++) {
      var d = new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + i);
      var iso = isoDay(d);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dp-day";
      btn.setAttribute("data-iso", iso);
      btn.setAttribute("aria-label", d.getFullYear() + " 年 " + (d.getMonth() + 1) + " 月 " + d.getDate() + " 日");
      btn.textContent = String(d.getDate());
      if (d.getMonth() !== month) btn.classList.add("is-out");
      if (iso === todayIso) btn.classList.add("is-today");
      if (iso === dp.selected) btn.classList.add("is-selected");
      if (dp.field === "adjustmentDate") {
        var dayInput = document.querySelector('#adjustmentForm input[name="day"]');
        if (dayInput && (iso < dayInput.dataset.min || iso > isoDay(new Date()))) btn.disabled = true;
      }
      pane.appendChild(btn);
    }
  }

  function dpPaneHeight() {
    var pane = document.querySelector("#dpTrack .dp-pane");
    return pane ? pane.offsetHeight : 0;
  }

  function dpRender() {
    var track = document.getElementById("dpTrack");
    if (!track) return;
    $all(".dp-pane", track).forEach(function (pane) {
      var off = parseInt(pane.getAttribute("data-offset"), 10) || 0;
      var m = dpMonthAdd(dp.year, dp.month, off);
      dpFillPane(pane, m.year, m.month);
    });
    var yEl = document.getElementById("dpYear");
    var mEl = document.getElementById("dpMonth");
    if (yEl) yEl.textContent = dp.year;
    if (mEl) mEl.textContent = String(dp.month + 1).padStart(2, "0");
    var h = dpPaneHeight();
    if (!h) {
      // 布局尚未就绪（例如切换主题后重排），下一帧再对齐
      var host = dpRoot();
      if (host && !host.hidden) requestAnimationFrame(dpRender);
      return;
    }
    // 瞬时复位到中间屏，避免翻页后闪动
    track.classList.add("is-dragging");
    track.style.transform = "translate3d(0," + (-h) + "px,0)";
    void track.offsetHeight;
    track.classList.remove("is-dragging");
  }

  function dpFinishPage() {
    if (!dp.animating) return;
    clearTimeout(dp.pageTimer);
    dp.animating = false;
    if (dp.pendingDir) {
      var n = dpMonthAdd(dp.year, dp.month, dp.pendingDir);
      dp.year = n.year;
      dp.month = n.month;
      dp.pendingDir = 0;
    }
    dpRender();
  }

  function dpPage(dir) {
    var track = document.getElementById("dpTrack");
    if (!track || !dir) return;
    if (dp.animating) return;
    var h = dpPaneHeight();
    if (!h) return;
    dp.animating = true;
    dp.pendingDir = dir;
    track.classList.remove("is-dragging");
    track.style.transform = "translate3d(0," + (-h - dir * h) + "px,0)";
    clearTimeout(dp.pageTimer);
    dp.pageTimer = setTimeout(function () {
      dp.animating = false;
      var n = dpMonthAdd(dp.year, dp.month, dp.pendingDir);
      dp.pendingDir = 0;
      dp.year = n.year;
      dp.month = n.month;
      dpRender();
    }, 330);
  }

  function dpSnapBack() {
    var track = document.getElementById("dpTrack");
    if (!track) return;
    track.classList.remove("is-dragging");
    track.style.transform = "translate3d(0," + (-dpPaneHeight()) + "px,0)";
  }

  function dpChoose(iso) {
    if (!iso) return;
    var field = dp.field;
    if (field === "adjustmentDate") {
      var dayInput = document.querySelector('#adjustmentForm input[name="day"]');
      if (!dayInput || iso < dayInput.dataset.min || iso > isoDay(new Date())) return;
      dayInput.value = iso;
      document.getElementById("adjustmentDateLabel").textContent = iso.replace(/-/g, ".");
      closeDatePicker();
      return;
    }
    if (field === "todoDate") {
      todoDate = iso;
      syncTodoDateUI();
      closeDatePicker();
      return;
    }
    setDateValue(field, iso);
    if (field === "startDate") syncEndFromStart();
    else syncDateSummary();
    closeDatePicker();
  }

  function openDatePicker(field) {
    var root = dpRoot();
    if (!root || !modal) return;
    dp.field = field;
    var input = field === "adjustmentDate" ? document.querySelector('#adjustmentForm input[name="day"]') : field === "todoDate"
      ? document.querySelector('#todoForm input[name="date"]')
      : modal.querySelector('input[name="' + field + '"]');
    dp.selected = input ? input.value : "";
    var base = isoDayParse(dp.selected) || new Date();
    dp.year = base.getFullYear();
    dp.month = base.getMonth();
    var title = document.getElementById("dpTitle");
    if (title) {
      title.textContent = field === "adjustmentDate" ? "调整日期" : field === "todoDate" ? "待办日期" : (field === "endDate" ? "结束时间" : "开始时间");
    }
    var clear = document.getElementById("dpClear");
    if (clear) clear.hidden = field !== "todoDate";
    // 先显示再渲染，确保能测到月份面板高度（隐藏时高度为 0）
    root.hidden = false;
    dpRender();
    syncModalOpen();
    requestAnimationFrame(function () { root.classList.add("is-open"); });
  }

  function closeDatePicker() {
    var root = dpRoot();
    if (!root || root.hidden) return;
    var restoreAdjustment = dp.field === "adjustmentDate";
    dp.field = "";
    root.classList.remove("is-open");
    clearTimeout(dp.pageTimer);
    dp.animating = false;
    dp.pendingDir = 0;
    dp.dragging = false;
    setTimeout(function () {
      if (!root.classList.contains("is-open")) {
        root.hidden = true;
        syncModalOpen();
        if (restoreAdjustment) document.getElementById("adjustmentDialog").showModal();
      }
    }, 240);
    syncModalOpen();
  }

  function dpBindGesture() {
    var vp = document.getElementById("dpViewport");
    var track = document.getElementById("dpTrack");
    if (!vp || !track || vp.getAttribute("data-dp-bound") === "1") return;
    vp.setAttribute("data-dp-bound", "1");

    vp.addEventListener("pointerdown", function (ev) {
      if (ev.pointerType === "mouse" && ev.button !== 0) return;
      if (dp.animating) dpFinishPage();
      dp.dragging = true;
      dp.moved = false;
      dp.pointerId = ev.pointerId;
      dp.startY = ev.clientY;
      dp.startT = dp.lastT = ev.timeStamp || Date.now();
      dp.lastY = ev.clientY;
      dp.velocity = 0;
      dp.captured = false;
    });

    vp.addEventListener("pointermove", function (ev) {
      if (!dp.dragging || ev.pointerId !== dp.pointerId) return;
      var dy = ev.clientY - dp.startY;
      if (!dp.moved && Math.abs(dy) > 5) {
        dp.moved = true;
        track.classList.add("is-dragging");
        // 确认是拖动后再捕获指针，避免影响点击日期
        try { vp.setPointerCapture(ev.pointerId); dp.captured = true; } catch (err) {}
      }
      if (!dp.moved) return;
      var now = ev.timeStamp || Date.now();
      var dt = now - dp.lastT;
      if (dt > 0) dp.velocity = (ev.clientY - dp.lastY) / dt;
      dp.lastY = ev.clientY;
      dp.lastT = now;
      var h = dpPaneHeight();
      var y = -h + dy;
      // 超出相邻一屏时加阻尼，避免整块拖飞（与常态位移连续衔接）
      if (dy > h) y = (dy - h) * 0.3;
      else if (dy < -h) y = -2 * h + (dy + h) * 0.3;
      track.style.transform = "translate3d(0," + y + "px,0)";
      if (ev.cancelable) ev.preventDefault();
    });

    function endDrag(ev) {
      if (!dp.dragging || ev.pointerId !== dp.pointerId) return;
      dp.dragging = false;
      if (dp.captured) {
        try { vp.releasePointerCapture(ev.pointerId); } catch (err) {}
        dp.captured = false;
      }
      var moved = dp.moved;
      var dy = ev.clientY - dp.startY;
      var v = dp.velocity;
      dp.moved = false;
      if (!moved) {
        dpSnapBack();
        return;
      }
      dp.suppressClick = true;
      setTimeout(function () { dp.suppressClick = false; }, 0);
      track.classList.remove("is-dragging");
      var h = dpPaneHeight();
      var threshold = Math.max(26, Math.min(58, h * 0.16));
      if (dy <= -threshold || (dy < -14 && v < -0.42)) dpPage(1);
      else if (dy >= threshold || (dy > 14 && v > 0.42)) dpPage(-1);
      else dpSnapBack();
    }

    vp.addEventListener("pointerup", endDrag);
    vp.addEventListener("pointercancel", endDrag);

    vp.addEventListener("wheel", function (ev) {
      if (ev.cancelable) ev.preventDefault();
      if (dp.animating) return;
      var now = Date.now();
      if (now < dp.wheelLock) return;
      dp.wheelLock = now + 420;
      if (ev.deltaY > 0) dpPage(1);
      else if (ev.deltaY < 0) dpPage(-1);
    }, { passive: false });
  }

  function bindDatePicker() {
    var root = dpRoot();
    if (!root) return;
    root.addEventListener("click", function (e) {
      if (e.target.closest("[data-dp-close]")) {
        e.preventDefault();
        closeDatePicker();
      }
    });
    var prev = document.getElementById("dpPrev");
    var next = document.getElementById("dpNext");
    var today = document.getElementById("dpToday");
    if (prev) prev.addEventListener("click", function () { dpPage(-1); });
    if (next) next.addEventListener("click", function () { dpPage(1); });
    if (today) today.addEventListener("click", function () { dpChoose(isoDay(new Date())); });
    var clear = document.getElementById("dpClear");
    if (clear) {
      clear.addEventListener("click", function () {
        if (dp.field !== "todoDate") return;
        todoDate = "";
        syncTodoDateUI();
        closeDatePicker();
      });
    }

    var track = document.getElementById("dpTrack");
    if (track) {
      track.addEventListener("click", function (e) {
        if (dp.suppressClick) {
          dp.suppressClick = false;
          return;
        }
        var btn = e.target.closest(".dp-day");
        if (!btn) return;
        dpChoose(btn.getAttribute("data-iso"));
      });
    }
    dpBindGesture();
    window.addEventListener("resize", function () {
      if (!root.hidden) dpRender();
    });
  }


  function setModalFieldsFor(section, opts) {
    var keepValues = !!(opts && opts.keepValues);
    var isReading = section === "reading";
    var dayMode = !isReading && modalUnit !== "times";
    document.getElementById("repeatField").hidden = !dayMode;
    var perDayInput = modal ? modal.querySelector('input[name="perDay"]') : null;
    var perDayVal = parseInt(perDayInput && perDayInput.value, 10) || 1;
    var timerMode = dayMode;
    var noTimer = modalMode === "none";
    var modeField = document.getElementById("modeField");
    if (modeField) modeField.classList.toggle("is-hidden", !(section === "study" && timerMode));
    var hint = document.getElementById("taskModeHint");
    if (hint) {
      hint.textContent = noTimer
        ? "每次点击完成记录 1 次，达到每日目标后累计 1 天。"
        : "完成一次计时后记录 1 次，达到每日目标后累计 1 天。";
    }
    var minutesField = document.getElementById("minutesField");
    if (minutesField) minutesField.classList.toggle("is-hidden", !(section === "study" && timerMode) || noTimer);
    var minutesLabel = document.getElementById("minutesLabel");
    if (minutesLabel) minutesLabel.textContent = perDayVal > 1 ? "每次完成多少时间" : "每天完成多少时间";
    var urlField = document.getElementById("urlField");
    if (urlField) urlField.classList.toggle("is-hidden", section !== "study");
    var perDayField = document.getElementById("perDayField");
    if (perDayField) perDayField.classList.toggle("is-hidden", !dayMode);
    var daysLabel = document.getElementById("daysLabel");
    if (daysLabel) {
      daysLabel.textContent = isReading
        ? "目标读完多少页"
        : (modalUnit === "times" ? "完成多少次" : "目标坚持多少天");
    }
    var daysUnit = document.getElementById("daysUnit");
    if (daysUnit) {
      daysUnit.textContent = isReading ? "页" : "天";
      daysUnit.hidden = !isReading;
    }
    var daysUnitPick = document.getElementById("daysUnitPick");
    if (daysUnitPick) daysUnitPick.hidden = isReading;
    syncUnitPick();
    var daysInput = modal ? modal.querySelector('input[name="days"]') : null;
    if (daysInput && !keepValues) daysInput.value = "";
    var minutesInput = modal ? modal.querySelector('input[name="minutes"]') : null;
    if (minutesInput) {
      // 每天多次的任务时长可不填：留空即按次打卡，不强制计时
      minutesInput.required = section === "study" && timerMode && !noTimer && perDayVal <= 1;
    }
  }

  function setModalMode(mode) {
    $all(".mode-opt").forEach(function (opt) {
      var on = opt.getAttribute("data-mode") === mode;
      opt.classList.toggle("is-active", on);
      opt.setAttribute("aria-checked", on ? "true" : "false");
    });
  }

  function openTaskModal() {
    if (!modal) return;
    editingId = null;
    editingSection = null;
    modalMode = "none";
    modalUnit = "day";
    setModalMode("none");
    // 在非任务板块里新建时，默认归到学习，可手动切换
    addTargetSection = (SECTIONS[current] && SECTIONS[current].tasks) ? current : "study";
    var newPerDayInput = modal.querySelector('input[name="perDay"]');
    if (newPerDayInput) newPerDayInput.value = "1";
    setModalFieldsFor(addTargetSection);
    var startDay = isoDay(new Date());
    setDateFields(startDay, startDay);
    showRepeatRule("daily");
    setDatePanel(false);
    var kicker = document.getElementById("modalKicker");
    if (kicker) kicker.textContent = "新建";
    var titleEl = document.getElementById("modalTitle");
    if (titleEl) titleEl.textContent = "添加任务";
    var footBtn = document.getElementById("sheetSubmitBtn");
    if (footBtn) footBtn.textContent = "创建任务";
    var titleInput = modal.querySelector('input[name="title"]');
    if (titleInput) titleInput.value = "";
    var urlInput = modal.querySelector('input[name="url"]');
    if (urlInput) urlInput.value = "";
    var firstStepInput = modal.querySelector('textarea[name="firstStep"]');
    if (firstStepInput) firstStepInput.value = "";
    var minutesInput = modal.querySelector('input[name="minutes"]');
    if (minutesInput) minutesInput.value = "30";
    modal.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () {
      modal.classList.add("is-open");
      if (titleInput) titleInput.focus();
    });
  }

  function openEditModal(section, id) {
    if (!modal) return;
    var arr = getTasks(section);
    var t = null;
    for (var i = 0; i < arr.length; i++) if (arr[i].id === id) { t = arr[i]; break; }
    if (!t) return;
    var tt = norm(t);
    if (tt.done >= tt.days) return;

    editingId = id;
    showRepeatRule(tt.repeatRule);
    editingSection = section;
    addTargetSection = section;
    modalMode = tt.mode === "countdown" ? "countdown" : (tt.mode === "none" ? "none" : "countup");
    modalUnit = tt.unit === "times" ? "times" : "day";
    var editPerDayInput = modal.querySelector('input[name="perDay"]');
    if (editPerDayInput) editPerDayInput.value = tt.perDay;
    setModalMode(modalMode);
    setModalFieldsFor(section, { keepValues: true });
    var kicker = document.getElementById("modalKicker");
    if (kicker) kicker.textContent = "编辑";
    var titleEl = document.getElementById("modalTitle");
    if (titleEl) titleEl.textContent = "编辑任务";
    var footBtn = document.getElementById("sheetSubmitBtn");
    if (footBtn) footBtn.textContent = "保存修改";

    var titleInput = modal.querySelector('input[name="title"]');
    if (titleInput) titleInput.value = tt.title;
    var urlInput = modal.querySelector('input[name="url"]');
    if (urlInput) urlInput.value = tt.url;
    var firstStepInput = modal.querySelector('textarea[name="firstStep"]');
    if (firstStepInput) firstStepInput.value = tt.firstStep;
    var daysInput = modal.querySelector('input[name="days"]');
    if (daysInput) daysInput.value = tt.days;
    var minutesInput = modal.querySelector('input[name="minutes"]');
    if (minutesInput) minutesInput.value = tt.minutes > 0 ? tt.minutes : "";
    var editStart = tt.startDate || isoDay(new Date(tt.createdAt));
    var editEnd = tt.endDate || isoDayAdd(editStart, Math.max(0, tt.days - 1));
    setDateFields(editStart, editEnd);
    // 跨天任务自动展开日期，方便一次看清；单日任务保持折叠
    setDatePanel(editStart !== editEnd);

    modal.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () {
      modal.classList.add("is-open");
      if (titleInput) titleInput.focus();
    });
  }

  function closeTaskModal() {
    if (!modal) return;
    closeStyledSelect();
    editingId = null;
    editingSection = null;
    modal.classList.remove("is-open");
    setTimeout(function () {
      if (!modal.classList.contains("is-open")) {
        modal.hidden = true;
        syncModalOpen();
      }
    }, 320);
    syncModalOpen();
  }

  function bindTaskModal() {
    modal = document.getElementById("taskModal");
    if (!modal) return;
    modalCard = modal.querySelector(".modal-card");

    var addBtn = document.getElementById("addTaskBtn");
    if (addBtn) addBtn.addEventListener("click", function () {
      if (current === "quit") openQuitModal();
      else if (current === "todo") openTodoModal();
      else openTaskModal();
    });

    var perDayInput = modal.querySelector('input[name="perDay"]');
    modal.querySelector('[name="repeatType"]').addEventListener("change", function () {
      showRepeatRule(readRepeatRule());
      syncEndFromDays();
    });
    modal.querySelectorAll("#repeatWeekdays input, [name=repeatInterval], [name=repeatWeekQuota]").forEach(function (x) {
      x.addEventListener("change", function () { syncEndFromDays(); });
    });
    if (perDayInput) {
      // 每天次数变化时同步时长字段的文案（每次 / 每天）
      perDayInput.addEventListener("input", function () {
        setModalFieldsFor(editingSection || addTargetSection, { keepValues: true });
      });
    }

    var daysInput = modal.querySelector('input[name="days"]');
    if (daysInput) daysInput.addEventListener("input", syncEndFromDays);

    var dateToggle = document.getElementById("dateToggle");
    if (dateToggle) dateToggle.addEventListener("click", function () {
      var body = document.getElementById("dateBody");
      setDatePanel(!body || body.hidden);
    });
    var startField = modal.querySelector('input[name="startDate"]');
    if (startField) startField.addEventListener("change", syncEndFromStart);
    $all("[data-date-field]", modal).forEach(function (btn) {
      btn.addEventListener("click", function () {
        openDatePicker(btn.getAttribute("data-date-field"));
      });
    });
    ["startDate", "endDate"].forEach(function (n) {
      var inp = modal.querySelector('input[name="' + n + '"]');
      if (inp) inp.addEventListener("input", syncDateSummary);
    });

    modal.addEventListener("click", function (e) {
      if (e.target.closest("[data-close]")) {
        e.preventDefault();
        closeTaskModal();
        return;
      }
      var unitOpt = e.target.closest("#daysUnitPick .sheet-unit-opt");
      if (unitOpt) {
        var nextUnit = unitOpt.getAttribute("data-unit") === "times" ? "times" : "day";
        if (nextUnit !== modalUnit) {
          modalUnit = nextUnit;
          setModalFieldsFor(editingSection || addTargetSection, { keepValues: true });
        }
        return;
      }
      var opt = e.target.closest(".mode-opt");
      if (opt) {
        modalMode = opt.getAttribute("data-mode");
        $all(".mode-opt").forEach(function (o) {
          var on = o === opt;
          o.classList.toggle("is-active", on);
          o.setAttribute("aria-checked", on ? "true" : "false");
        });
        // 切换到「不计时」时隐藏并取消时长必填，切回计时恢复显示
        setModalFieldsFor(editingSection || addTargetSection, { keepValues: true });
      }
    });

    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      if (timerModalEl && !timerModalEl.hidden) {
        if (currentTimerId) {
          var escTm = timers[currentTimerId];
          if (escTm && escTm.state === "paused") {
            // 暂停时按 Esc 只收起，保留暂停的计时，任务卡显示「继续」
            currentTimerId = null;
            closeTimerModal();
          } else {
            stopTimer(currentTimerId);
          }
        }
      } else if (dpRoot() && !dpRoot().hidden) {
        closeDatePicker();
      } else if (modal && !modal.hidden) {
        closeTaskModal();
      }
    });

    var form = document.getElementById("taskForm");
    if (form) {
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var section = editingSection || (SECTIONS[addTargetSection] ? addTargetSection : "study");
        var title = form.querySelector('input[name="title"]');
        var days = form.querySelector('input[name="days"]');
        var minutes = form.querySelector('input[name="minutes"]');
        var urlInput = form.querySelector('input[name="url"]');
        var firstStepInput = form.querySelector('textarea[name="firstStep"]');
        var firstStep = String(firstStepInput && firstStepInput.value || "").trim().slice(0, 160);
        var startInput = form.querySelector('input[name="startDate"]');
        var endInput = form.querySelector('input[name="endDate"]');
        var startDate = startInput ? startInput.value : "";
        var endDate = endInput ? endInput.value : "";
        var unit = section === "reading" ? "day" : modalUnit;
        var repeatRule = section !== "reading" && unit === "day" ? readRepeatRule() : "";
        var perDayInput = form.querySelector('input[name="perDay"]');
        var perDay = unit === "day"
          ? clamp(parseInt(perDayInput && perDayInput.value, 10) || 1, 1, 100)
          : 1;
        var minutesVal = parseInt(minutes && minutes.value, 10) || 0;
        // 每天多次的任务允许不填时长：留空即按次打卡；填了时长才启用计时
        var timed = section === "study" && unit !== "times" && modalMode !== "none" &&
          (perDay <= 1 || minutesVal > 0);
        var needsMinutes = section === "study" && unit !== "times" && modalMode !== "none" && perDay <= 1;
        var url = "";
        var ok = true;
        if (repeatRule === "weekly:") { ok = false; }

        if (!title.value.trim()) { ok = false; title.style.borderColor = "var(--warn)"; }
        if (!days.value || Number(days.value) < 1) { ok = false; days.style.borderColor = "var(--warn)"; }
        if (needsMinutes && minutesVal < 1) { ok = false; minutes.style.borderColor = "var(--warn)"; }
        if (!isoDayParse(startDate)) { ok = false; if (startInput) startInput.style.borderColor = "var(--warn)"; }
        if (!isoDayParse(endDate) || (isoDayParse(startDate) && endDate < startDate)) {
          ok = false;
          if (endInput) endInput.style.borderColor = "var(--warn)";
        }
        if (section === "study" && urlInput && urlInput.value.trim()) {
          url = normalizeTaskUrl(urlInput.value);
          if (!url) { ok = false; urlInput.style.borderColor = "var(--warn)"; }
        }
        if (!ok) {
          if (modalCard) {
            modalCard.animate(
              [{ transform: "translateX(0)" }, { transform: "translateX(-5px)" }, { transform: "translateX(5px)" }, { transform: "translateX(0)" }],
              { duration: 260, easing: "ease-in-out" }
            );
          }
          setTimeout(function () {
            [title, days, minutes, startInput, endInput].forEach(function (x) { if (x) x.style.borderColor = ""; });
          }, 900);
          return;
        }

        var arr = getTasks(section);
        if (editingId) {
          var target = null;
          for (var k = 0; k < arr.length; k++) if (arr[k].id === editingId) { target = arr[k]; break; }
          if (target) {
            target.title = title.value.trim();
            target.firstStep = firstStep;
            target.url = url;
            target.days = clamp(parseInt(days.value, 10) || 21, 1, 9999);
            target.minutes = timed ? clamp(minutesVal, 1, 1440) : 0;
            target.mode = timed ? modalMode : "none";
            target.unit = unit;
            target.perDay = perDay;
            target.repeatRule = repeatRule;
            target.dayCount = Math.min(target.dayCount || 0, perDay);
            target.startDate = startDate;
            target.endDate = endDate;
          }
        } else {
          // 新任务排到最前：取当前最小 sort 再减 1
          var minSort = 0;
          for (var m = 0; m < arr.length; m++) {
            var sv = sortVal(arr[m]);
            if (m === 0 || sv < minSort) minSort = sv;
          }
          arr.push({
            id: uid(),
            title: title.value.trim(),
            firstStep: firstStep,
            url: url,
            days: clamp(parseInt(days.value, 10) || 21, 1, 9999),
            minutes: timed ? clamp(minutesVal, 1, 1440) : 0,
            unit: unit,
            perDay: perDay,
            repeatRule: repeatRule,
            dayCount: 0,
            dayCountDate: "",
            mode: timed ? modalMode : "none",
            startDate: startDate,
            endDate: endDate,
            done: 0,
            doneDates: [],
            createdAt: Date.now(),
            sort: minSort - 1
          });
        }
        setTasks(section, arr);

        form.querySelectorAll("input").forEach(function (x) { x.style.borderColor = ""; });
        editingId = null;
        editingSection = null;
        title.value = "";
        if (firstStepInput) firstStepInput.value = "";
        if (urlInput) urlInput.value = "";
        days.value = section === "reading" ? "120" : "21";
        minutes.value = "30";
        if (perDayInput) perDayInput.value = "1";
        closeTaskModal();
        renderSection(section);
        updateNavCounts();
      });
    }

    document.addEventListener("click", function (e) {
      // 拖动松手后短时间内屏蔽任务卡片内的点击，避免误触按钮
      if (Date.now() < tsClickGuard && e.target.closest && e.target.closest(".task, .todo-card")) return;
      var startBtn = e.target.closest("[data-start]");
      if (startBtn) {
        var list = startBtn.closest("[data-list]");
        var sec = list ? list.getAttribute("data-list") : null;
        var id = startBtn.getAttribute("data-start");
        if (!sec || !id) return;
        if (sec === "study") {
          var task = null;
          getTasks(sec).forEach(function (t) { if (t.id === id) task = t; });
          var taskNorm = task ? norm(task) : null;
          // 「不计时」任务点「完成」直接打卡，不再打开计时器
          if (taskNorm && !isTimedTask(taskNorm, sec)) {
            advance(sec, id);
            return;
          }
          var taskUrl = task ? norm(task).url : "";
          // 有网课网址时先打开新标签，再启动计时器；从暂停恢复时不再重复打开
          if (taskUrl && !timers[id]) window.open(taskUrl, "_blank", "noopener");
          startTimer(sec, id);
        } else if (sec === "exercise") {
          advance(sec, id);
        }
        // 阅读的加号已直接绑定长按事件，此处不处理
        return;
      }
      var editBtn = e.target.closest("[data-edit]");
      if (editBtn) {
        var el = editBtn.closest("[data-list]");
        if (el) openEditModal(el.getAttribute("data-list"), editBtn.getAttribute("data-edit"));
        return;
      }
      var delBtn = e.target.closest("[data-del]");
      if (delBtn) {
        var l = delBtn.closest("[data-list]");
        if (!l) return;
        var section = l.getAttribute("data-list");
        var taskId = delBtn.getAttribute("data-del");
        var target = null;
        getTasks(section).forEach(function (t) { if (t.id === taskId) target = t; });
        var taskTitle = target ? norm(target).title : "";
        openConfirm({
          title: "删除这个任务？",
          text: taskTitle
            ? "「" + taskTitle + "」将从列表中移除，已有进度无法恢复。"
            : "这个任务将从列表中移除，已有进度无法恢复。",
          confirmText: "删除任务",
          danger: true
        }, function () { removeTask(section, taskId); });
      }
    });
  }

  /* ---------- 导航 ---------- */
  var nav = $("#nav");
  var indicator = $("#navIndicator");
  var settingsReturnSection = "study";

  var indicatorTarget = null;

  /* 以 layout 尺寸计算指示器位置：不依赖滚动/过渡中的视觉状态；
     底部导航可横向滚动，用 offset 坐标（内容坐标系）保证滚动时指示器跟随 */
  function applyIndicator(item) {
    if (!indicator || !nav || !item || item.hidden) return;
    if (!item.offsetWidth && !item.offsetHeight) return;
    var isBottom = window.matchMedia("(max-width: 860px)").matches;
    indicator.style.width = isBottom ? item.offsetWidth + "px" : "";
    indicator.style.height = item.offsetHeight + "px";
    indicator.style.transform = isBottom
      ? "translate(" + item.offsetLeft + "px, " + item.offsetTop + "px)"
      : "translate(0px, " + item.offsetTop + "px)";
  }

  function moveIndicator(item) {
    if (!indicator || !item || item.hidden) return;
    indicatorTarget = item;
    applyIndicator(item);
    // 底部导航一屏显示 5 项：切换后把当前项滚到可见区域
    if (window.matchMedia("(max-width: 860px)").matches && nav &&
        nav.scrollWidth > nav.clientWidth + 1) {
      var target = item.offsetLeft - (nav.clientWidth - item.offsetWidth) / 2;
      nav.scrollTo({ left: Math.max(0, Math.min(target, nav.scrollWidth - nav.clientWidth)), behavior: "smooth" });
    }
  }

  /* 视图高度变化/滚动条出现/窗口缩放后，指示器可能停留在旧坐标，重新对齐 */
  function resyncIndicator() {
    var act = indicatorTarget && !indicatorTarget.hidden
      ? indicatorTarget
      : $(".nav-item.is-active");
    if (act && !act.hidden) applyIndicator(act);
  }

  function ripple(item, e) {
    if (!item) return;
    var rect = item.getBoundingClientRect();
    var size = Math.max(rect.width, rect.height);
    var x = (e ? e.clientX : rect.left + rect.width / 2) - rect.left - size / 2;
    var y = (e ? e.clientY : rect.top + rect.height / 2) - rect.top - size / 2;
    var span = el("span", "nav-ripple");
    span.style.width = span.style.height = size + "px";
    span.style.left = x + "px";
    span.style.top = y + "px";
    item.appendChild(span);
    setTimeout(function () { span.remove(); }, 540);
  }

  /* 视图切换可被打断：连点时直接切到最新目标，避免点击被丢弃、指示器落在旧位置 */
  var switchTimer = 0;
  var fadingView = null;

  function stopViewFade() {
    if (switchTimer) { clearTimeout(switchTimer); switchTimer = 0; }
    if (fadingView) {
      fadingView.classList.remove("is-active");
      fadingView.style.transition = "";
      fadingView.style.opacity = "";
      fadingView.style.transform = "";
      fadingView = null;
    }
  }

  function settleSection(name, isSection) {
    if (name === "hub" && window.LingFeatures) window.LingFeatures.open();
    if (name === "today") window.LingToday.open();
    document.dispatchEvent(new CustomEvent("ling:view", {detail:name}));
    if (isSection && SECTIONS[name].tasks) renderSection(name);
    if (name === "quit") loadQuit();
    if (name === "todo") renderTodos();
    if (name === "assistant") loadAssistant();
    if (isSection) window.scrollTo({ top: 0, behavior: "smooth" });
    // 新视图渲染后布局可能变化（滚动条/高度），再校准一次指示器
    requestAnimationFrame(resyncIndicator);
  }

  function switchSection(name, ev) {
    var isSection = !!SECTIONS[name];
    if (!isSection && name !== "settings" && name !== "account") return;
    // 被隐藏的板块不能直接进入，回退到第一个可见板块
    if (isSection && navHidden.indexOf(name) >= 0) {
      name = navOrder[0] || "study";
    }
    if (name === current) {
      var sameItem = $('.nav-item[data-section="' + name + '"]');
      if (sameItem) { moveIndicator(sameItem); ripple(sameItem, ev); }
      return;
    }
    if (name === "settings" && (SECTIONS[current] || current === "account")) settingsReturnSection = current;
    if (name === "account") {
      if (current !== "account" && current !== "settings") accountReturnView = current;
      loadAccountStats();
    }
    if (name === "settings") setSettingsPanel(null);

    var newItem = $('.nav-item[data-section="' + name + '"]');
    var newView = $('.view[data-view="' + name + '"]');
    if (!newView) return;

    stopViewFade();
    var oldItem = $(".nav-item.is-active");
    var oldView = $(".view.is-active");

    current = name;
    if (isSection) document.body.dataset.section = name;
    if (oldItem) oldItem.classList.remove("is-active");
    if (newItem) {
      newItem.classList.add("is-active");
      moveIndicator(newItem);
      ripple(newItem, ev);
    }
    var sBtn = document.getElementById("settingsBtn");
    if (sBtn) sBtn.classList.toggle("is-active", name === "settings");
    var addBtn = document.getElementById("addTaskBtn");
    if (addBtn) {
      var addLabel = name === "todo" ? "添加待办" : "添加任务";
      addBtn.classList.toggle("is-hidden", name === "settings" || name === "account" || name === "assistant" || name === "hub" || name === "today");
      addBtn.setAttribute("aria-label", addLabel);
      addBtn.title = addLabel;
      var addText = addBtn.querySelector(".btn-addtask-label");
      if (addText) addText.textContent = addLabel;
    }
    var hue = isSection ? SECTIONS[name].hue : (SECTIONS[current] ? SECTIONS[current].hue : null);
    if (hue != null) bg.setTarget(hue);

    if (oldView && oldView !== newView) {
      fadingView = oldView;
      oldView.style.transition = "opacity 140ms cubic-bezier(0.22,1,0.36,1), transform 140ms cubic-bezier(0.22,1,0.36,1)";
      oldView.style.opacity = "0";
      oldView.style.transform = "translateY(-6px)";
      switchTimer = setTimeout(function () {
        switchTimer = 0;
        if (fadingView === oldView) {
          oldView.classList.remove("is-active");
          oldView.style.transition = "";
          oldView.style.opacity = "";
          oldView.style.transform = "";
          fadingView = null;
        }
        newView.classList.add("is-active");
        settleSection(name, isSection);
      }, 140);
    } else {
      newView.classList.add("is-active");
      settleSection(name, isSection);
    }
  }

  function bindNav() {
    $all(".nav-item").forEach(function (item) {
      item.addEventListener("click", function (e) {
        switchSection(item.getAttribute("data-section"), e);
      });
    });
    var settingsBtn = document.getElementById("settingsBtn");
    var settingsBack = document.getElementById("settingsBack");
    if (settingsBack) settingsBack.addEventListener("click", function () {
      switchSection(settingsReturnSection);
    });
    if (settingsBtn) {
      settingsBtn.addEventListener("click", function (e) {
        switchSection(current === "settings" ? settingsReturnSection : "settings", e);
      });
    }
    // 底部导航（一屏 5 项）：鼠标滚轮 / 触控板也可横向滑动
    if (nav) {
      nav.addEventListener("wheel", function (e) {
        if (!window.matchMedia("(max-width: 860px)").matches) return;
        if (nav.scrollWidth <= nav.clientWidth + 1) return;
        var d = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
        if (!d) return;
        e.preventDefault();
        nav.scrollLeft += d;
      }, { passive: false });
    }
    window.addEventListener("resize", function () {
      moveIndicator($(".nav-item.is-active"));
    });
    // 导航栏自身尺寸变化（隐藏板块、滚动条出现、字体加载）后重新对齐
    if (window.ResizeObserver && nav) {
      var navObserver = new ResizeObserver(function () {
        resyncIndicator();
      });
      navObserver.observe(nav);
    }
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(function () {
        moveIndicator($(".nav-item.is-active"));
      });
    }
  }

  /* ---------- 账号页 ---------- */
  function renderAccountStats() {
    var loading = accountStatsState.status === "loading";
    var failed = accountStatsState.status === "error";
    if (loading || failed) {
      ["acctStudyDays", "acctExerciseDays", "acctStudyStreak", "acctExerciseStreak"].forEach(function (id) {
        var node = document.getElementById(id);
        if (node) node.textContent = "—";
      });
      var journey = document.getElementById("acctJourney");
      if (journey) journey.textContent = failed ? "账号数据加载失败" : "正在加载账号数据…";
      return;
    }
    /* 学习累计/连续与学习日历同一新口径（calCollect("study") 的 allDone），锻炼仍用后端统计 */
    var sc = studyCheckinCounts(calCollect("study"));
    var sd = document.getElementById("acctStudyDays");
    countUp(sd, sc.total);
    var ed = document.getElementById("acctExerciseDays");
    countUp(ed, taskStats.exerciseDays);
    var ss = document.getElementById("acctStudyStreak");
    countUp(ss, sc.streak);
    var es = document.getElementById("acctExerciseStreak");
    countUp(es, taskStats.exerciseStreak);
    var j = document.getElementById("acctJourney");
    if (j) {
      j.innerHTML = '征程第 <span class="num">' + taskStats.journeyDay + "</span> 天，实力持续上涨";
      countUp(j.querySelector(".num"), taskStats.journeyDay);
    }
  }

  function renderAccountStatsStatus() {
    var box = document.getElementById("accountStatsStatus");
    if (!box) return;
    box.innerHTML = "";
    box.className = "inline-status";
    if (accountStatsState.status === "loading") {
      box.hidden = false;
      box.classList.add("is-loading");
      box.setAttribute("role", "status");
      var spin = el("span", "load-state-spinner");
      spin.setAttribute("aria-hidden", "true");
      box.appendChild(spin);
      box.appendChild(el("span", null, "正在加载账号统计…"));
      return;
    }
    if (accountStatsState.status === "error") {
      box.hidden = false;
      box.classList.add("is-error");
      box.setAttribute("role", "alert");
      box.appendChild(el("span", null,
        "账号数据加载失败：" + describeFailure(accountStatsState.error, "请稍后重试")));
      var btn = el("button", "inline-status-retry", "重试");
      btn.type = "button";
      btn.addEventListener("click", retryAccountStatsLoad);
      box.appendChild(btn);
      return;
    }
    box.hidden = true;
  }

  function retryAccountStatsLoad() {
    if (accountStatsState.status === "loading") return;
    loadAccountStats();
  }

  function loadAccountStats() {
    accountStatsState.status = "loading";
    accountStatsState.error = null;
    renderAccountStats();
    renderAccountStatsStatus();
    return apiJson("/api/account/stats").then(function (data) {
      if (data && data.stats) {
        applyStats(data.stats);
      }
      accountStatsState.status = "ready";
      accountStatsState.error = null;
      markLoadOk("accountStats");
      renderAccountStats();
      renderAccountStatsStatus();
    }).catch(function (err) {
      accountStatsState.status = "error";
      accountStatsState.error = err;
      markLoadFailed("accountStats", retryAccountStatsLoad);
      notifyFailure(err, { context: "账号数据加载失败", key: "account-stats", retry: retryAccountStatsLoad });
      renderAccountStats();
      renderAccountStatsStatus();
    });
  }

  /* ---------- 征程打卡日历 ---------- */
  var checkinState = { year: 0, month: 0, days: null, token: 0, section: "all", status: "idle", error: null };
  var CHECK_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>';
  var CHECKIN_KINDS = {
    all: { title: "征程足迹", hint: "当天有学习、锻炼或阅读记录会显示 ✓" },
    study: { title: "学习打卡", hint: "有学习记录的那天会显示 ✓" },
    exercise: { title: "锻炼打卡", hint: "有训练记录的那天会显示 ✓" }
  };

  function renderCheckinGrid() {
    var grid = document.getElementById("checkinGrid");
    if (!grid) return;
    var label = document.getElementById("checkinMonthLabel");
    var y = checkinState.year;
    var m = checkinState.month;
    if (label) label.textContent = y + " 年 " + m + " 月";
    var days = checkinState.days || [];
    var first = new Date(y, m - 1, 1).getDay();
    var total = new Date(y, m, 0).getDate();
    var now = new Date();
    var isThisMonth = now.getFullYear() === y && now.getMonth() + 1 === m;
    grid.innerHTML = "";
    var i;
    for (i = 0; i < first; i++) grid.appendChild(el("span", "checkin-cell is-empty"));
    for (i = 1; i <= total; i++) {
      var cell = el("span", "checkin-cell");
      if (days.indexOf(i) >= 0) {
        cell.classList.add("has-check");
        var mark = el("span", "checkin-check");
        mark.innerHTML = CHECK_SVG;
        cell.appendChild(mark);
      } else {
        cell.appendChild(el("span", "checkin-empty-slot"));
      }
      cell.appendChild(el("span", "checkin-num", String(i)));
      if (isThisMonth && i === now.getDate()) cell.classList.add("is-today");
      grid.appendChild(cell);
    }
  }

  function loadCheckinMonth() {
    checkinState.status = "loading";
    checkinState.error = null;
    checkinState.days = null;
    renderCheckinGrid();
    renderCheckinStatus();
    var token = ++checkinState.token;
    apiJson("/api/account/checkins?year=" + checkinState.year + "&month=" + checkinState.month
      + "&section=" + checkinState.section)
      .then(function (data) {
        if (token !== checkinState.token) return;
        checkinState.days = (data && data.days) || [];
        checkinState.status = "ready";
        checkinState.error = null;
        markLoadOk("checkin");
        renderCheckinGrid();
        renderCheckinStatus();
      })
      .catch(function (err) {
        if (token !== checkinState.token) return;
        checkinState.status = "error";
        checkinState.error = err;
        checkinState.days = [];
        markLoadFailed("checkin", retryCheckinMonth);
        notifyFailure(err, { context: "打卡记录加载失败", key: "checkin-load", retry: retryCheckinMonth });
        renderCheckinGrid();
        renderCheckinStatus();
      });
  }

  function retryCheckinMonth() {
    if (checkinState.status === "loading") return;
    loadCheckinMonth();
  }

  function renderCheckinStatus() {
    var box = document.getElementById("checkinStatus");
    var grid = document.getElementById("checkinGrid");
    if (!box) return;
    box.innerHTML = "";
    box.className = "checkin-status";
    if (grid) {
      grid.classList.toggle("is-loading", checkinState.status === "loading");
      grid.classList.toggle("is-error", checkinState.status === "error");
    }
    if (checkinState.status === "loading") {
      box.hidden = false;
      box.classList.add("is-loading");
      box.setAttribute("role", "status");
      var spin = el("span", "load-state-spinner");
      spin.setAttribute("aria-hidden", "true");
      box.appendChild(spin);
      box.appendChild(el("span", null, "正在加载打卡记录…"));
      return;
    }
    if (checkinState.status === "error") {
      box.hidden = false;
      box.classList.add("is-error");
      box.setAttribute("role", "alert");
      box.appendChild(el("span", null,
        "打卡记录加载失败：" + describeFailure(checkinState.error, "请稍后重试")));
      var btn = el("button", "checkin-status-retry", "重试");
      btn.type = "button";
      btn.addEventListener("click", retryCheckinMonth);
      box.appendChild(btn);
      return;
    }
    if (checkinState.status === "ready" && (!checkinState.days || !checkinState.days.length)) {
      box.hidden = false;
      box.classList.add("is-empty");
      box.appendChild(el("span", null, "本月还没有打卡记录"));
      return;
    }
    box.hidden = true;
  }

  function shiftCheckinMonth(delta) {
    var m = checkinState.month + delta;
    var y = checkinState.year;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    checkinState.year = y;
    checkinState.month = m;
    loadCheckinMonth();
  }

  function openCheckinModal(kind) {
    var modal = document.getElementById("checkinModal");
    if (!modal) return;
    var conf = CHECKIN_KINDS[kind] || CHECKIN_KINDS.all;
    checkinState.section = CHECKIN_KINDS[kind] ? kind : "all";
    var title = document.getElementById("checkinTitle");
    if (title) title.textContent = conf.title;
    var hint = document.getElementById("checkinHint");
    if (hint) hint.textContent = conf.hint;
    var now = new Date();
    checkinState.year = now.getFullYear();
    checkinState.month = now.getMonth() + 1;
    modal.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () { modal.classList.add("is-open"); });
    loadCheckinMonth();
  }

  function closeCheckinModal() {
    var modal = document.getElementById("checkinModal");
    if (!modal || modal.hidden) return;
    modal.classList.remove("is-open");
    setTimeout(function () {
      if (!modal.classList.contains("is-open")) {
        modal.hidden = true;
        syncModalOpen();
      }
    }, 240);
    var box = document.getElementById("acctJourneyBox");
    if (box && box.focus) box.focus();
  }

  function bindAccount() {
    var back = document.getElementById("accountBack");
    if (back) {
      back.addEventListener("click", function () {
        var target = (SECTIONS[accountReturnView] || accountReturnView === "settings")
          ? accountReturnView
          : (navOrder[0] || "study");
        switchSection(target);
      });
    }

    var journeyBox = document.getElementById("acctJourneyBox");
    if (journeyBox) {
      journeyBox.addEventListener("click", function () { openCheckinModal("all"); });
    }

    $all("[data-checkin]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        openCheckinModal(btn.getAttribute("data-checkin"));
      });
    });

    var ckModal = document.getElementById("checkinModal");
    if (ckModal) {
      ckModal.addEventListener("click", function (e) {
        if (e.target.closest("[data-close]")) {
          e.preventDefault();
          closeCheckinModal();
        }
      });
      var prevBtn = document.getElementById("checkinPrev");
      var nextBtn = document.getElementById("checkinNext");
      if (prevBtn) prevBtn.addEventListener("click", function () { shiftCheckinMonth(-1); });
      if (nextBtn) nextBtn.addEventListener("click", function () { shiftCheckinMonth(1); });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !ckModal.hidden) closeCheckinModal();
      });
    }
  }

  window.ridebookOpenAccount = function () { switchSection("account"); };

  /* ---------- 学习页常驻打卡面板 ---------- */
  var STUDY_QUOTES = [
    "每天进步一点，未来会给出答案。",
    "专注当下，时间会成为你的盟友。",
    "读过的每一页，都在悄悄成就你。",
    "把目标拆小，把坚持变成长。",
    "慢一点没关系，重要的是不停下。",
    "今天所学，是明天从容的底气。",
    "保持好奇，知识会打开新的路。",
    "认真这一刻，收获正在发生。",
    "自律不是束缚，而是选择自由。",
    "持续积累，让平凡日子有光。",
    "别怕开始晚，怕的是从未开始。",
    "用心耕耘，成长自会有回声。"
  ];
  /* 每次页面加载仅随机一次，后续渲染与月份切换都复用此值 */
  var studyQuote = STUDY_QUOTES[Math.floor(Math.random() * STUDY_QUOTES.length)];
  var studyCheckinState = {
    year: 0, month: 0,
    animating: false, pendingDir: 0,
    dragging: false, moved: false, pointerId: -1,
    startY: 0, lastY: 0, lastT: 0, velocity: 0, captured: false,
    suppressClick: false, pageTimer: 0, wheelLock: 0
  };

  /* 学习日历底部提示：只统计学习任务逐日数据（与彩圈/绿√同源 calCollect("study")），
     不使用账号页的 taskStats 旧口径；allDone=当天任务全部完成且日期≤今天 */
  function studyCheckinCounts(cal) {
    var today = new Date();
    var total = 0;
    Object.keys(cal.allDone).forEach(function (k) {
      if (cal.allDone[k]) total++;
    });
    var streak = 0;
    var d = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    /* 今天未完成或无任务：保留昨天起的连续值（从昨天向前算） */
    if (!cal.allDone[calKey(d)]) d.setDate(d.getDate() - 1);
    for (var guard = 0; guard < 3700; guard++) {
      if (cal.allDone[calKey(d)]) {
        streak++;
        d.setDate(d.getDate() - 1);
      } else {
        break;
      }
    }
    return { total: total, streak: streak };
  }

  function renderStudyCheckinHint(cal) {
    var hint = document.getElementById("studyCheckinHint");
    if (!hint) return;
    if (tasksLoadState.status === "loading") {
      hint.textContent = "正在加载打卡数据…";
      return;
    }
    if (tasksLoadState.status === "error") {
      hint.textContent = "打卡数据加载失败，请重试任务加载";
      return;
    }
    cal = cal || calCollect("study");
    var s = studyCheckinCounts(cal);
    hint.textContent = "累计学习 " + s.total + " 天   连续学习 " + s.streak + " 天";
  }

  /* 学习面板月份加偏移：month 为 1-based */
  function studyMonthAdd(year, month, delta) {
    var d = new Date(year, month - 1 + delta, 1);
    return { year: d.getFullYear(), month: d.getMonth() + 1 };
  }

  /* 渲染单个 pane：固定 42 格（6×7），当月格沿用现有彩圈/绿√/数字口径，非当月格空占位 */
  function renderStudyPane(pane, year, month, cal) {
    pane.textContent = "";
    var first = new Date(year, month - 1, 1);
    var gridStart = new Date(year, month - 1, 1 - first.getDay());
    var todayKey = calKey(new Date());
    for (var i = 0; i < 42; i++) {
      var d = new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + i);
      var k = calKey(d);
      if (d.getMonth() + 1 !== month) {
        pane.appendChild(el("span", "cal-cell is-empty"));
        continue;
      }
      var list = cal.days[k] || [];
      var pending = 0;
      list.forEach(function (x) { if (!x.done) pending++; });
      var doneAll = !!cal.allDone[k];
      var cell = el("span", "cal-cell" +
        (pending ? " has-count" : "") +
        (doneAll ? " is-all-done" : "") +
        (k < todayKey ? " is-past" : "") +
        (k === todayKey ? " is-today" : ""));
      if (doneAll) {
        var ring = el("span", "cal-done");
        ring.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>';
        cell.appendChild(ring);
      } else {
        var badge = el("span", "cal-badge", pending > 99 ? "99+" : String(pending));
        badge.dataset.n = String(Math.min(pending, 8));
        cell.appendChild(badge);
      }
      cell.appendChild(el("span", "cal-num", String(d.getDate())));
      pane.appendChild(cell);
    }
  }

  function studyPaneHeight() {
    var pane = document.querySelector("#studyCalTrack .study-cal-pane");
    return pane ? pane.offsetHeight : 0;
  }

  function renderStudyCheckinGrid() {
    var track = document.getElementById("studyCalTrack");
    if (!track) return;
    var label = document.getElementById("studyCheckinMonthLabel");
    var y = studyCheckinState.year;
    var m = studyCheckinState.month;
    if (label) label.textContent = y + " 年 " + m + " 月";
    /* 只统计学习任务，复用日历板块同一套逐日展开与未完成数口径；三屏共用一次结果 */
    var cal = calCollect("study");
    renderStudyCheckinHint(cal);
    $all(".study-cal-pane", track).forEach(function (pane) {
      var off = parseInt(pane.getAttribute("data-offset"), 10) || 0;
      var n = studyMonthAdd(y, m, off);
      renderStudyPane(pane, n.year, n.month, cal);
    });
    var h = studyPaneHeight();
    if (!h) {
      requestAnimationFrame(renderStudyCheckinGrid);
      return;
    }
    /* 瞬时复位到中间屏，避免翻页后闪动 */
    track.classList.add("is-dragging");
    track.style.transform = "translate3d(0," + (-h) + "px,0)";
    void track.offsetHeight;
    track.classList.remove("is-dragging");
  }

  function loadStudyCheckinMonth() {
    renderStudyCheckinGrid();
  }

  /* 翻页：动画锁定 + 330ms 后更新月份并重渲染三屏（与日期选择器一致） */
  function studyPage(dir) {
    var track = document.getElementById("studyCalTrack");
    if (!track || !dir) return;
    if (studyCheckinState.animating) return;
    var h = studyPaneHeight();
    if (!h) return;
    studyCheckinState.animating = true;
    studyCheckinState.pendingDir = dir;
    track.classList.remove("is-dragging");
    track.style.transform = "translate3d(0," + (-h - dir * h) + "px,0)";
    clearTimeout(studyCheckinState.pageTimer);
    studyCheckinState.pageTimer = setTimeout(function () {
      studyCheckinState.animating = false;
      var n = studyMonthAdd(studyCheckinState.year, studyCheckinState.month, studyCheckinState.pendingDir);
      studyCheckinState.pendingDir = 0;
      studyCheckinState.year = n.year;
      studyCheckinState.month = n.month;
      renderStudyCheckinGrid();
    }, 330);
  }

  function studyFinishPage() {
    if (!studyCheckinState.animating) return;
    clearTimeout(studyCheckinState.pageTimer);
    studyCheckinState.animating = false;
    if (studyCheckinState.pendingDir) {
      var n = studyMonthAdd(studyCheckinState.year, studyCheckinState.month, studyCheckinState.pendingDir);
      studyCheckinState.year = n.year;
      studyCheckinState.month = n.month;
      studyCheckinState.pendingDir = 0;
    }
    renderStudyCheckinGrid();
  }

  function studySnapBack() {
    var track = document.getElementById("studyCalTrack");
    if (!track) return;
    track.classList.remove("is-dragging");
    track.style.transform = "translate3d(0," + (-studyPaneHeight()) + "px,0)";
  }

  /* 三屏手势：指针拖动 + 滚轮（照搬日期选择器的模型，仅学习日历 viewport 生效） */
  function studyBindGesture() {
    var vp = document.getElementById("studyCalViewport");
    var track = document.getElementById("studyCalTrack");
    if (!vp || !track || vp.getAttribute("data-study-bound") === "1") return;
    vp.setAttribute("data-study-bound", "1");

    vp.addEventListener("pointerdown", function (ev) {
      if (ev.pointerType === "mouse" && ev.button !== 0) return;
      if (studyCheckinState.animating) studyFinishPage();
      studyCheckinState.dragging = true;
      studyCheckinState.moved = false;
      studyCheckinState.pointerId = ev.pointerId;
      studyCheckinState.startY = ev.clientY;
      studyCheckinState.lastT = ev.timeStamp || Date.now();
      studyCheckinState.lastY = ev.clientY;
      studyCheckinState.velocity = 0;
      studyCheckinState.captured = false;
    });

    vp.addEventListener("pointermove", function (ev) {
      if (!studyCheckinState.dragging || ev.pointerId !== studyCheckinState.pointerId) return;
      var dy = ev.clientY - studyCheckinState.startY;
      if (!studyCheckinState.moved && Math.abs(dy) > 5) {
        studyCheckinState.moved = true;
        track.classList.add("is-dragging");
        try { vp.setPointerCapture(ev.pointerId); studyCheckinState.captured = true; } catch (err) {}
      }
      if (!studyCheckinState.moved) return;
      var now = ev.timeStamp || Date.now();
      var dt = now - studyCheckinState.lastT;
      if (dt > 0) studyCheckinState.velocity = (ev.clientY - studyCheckinState.lastY) / dt;
      studyCheckinState.lastY = ev.clientY;
      studyCheckinState.lastT = now;
      var h = studyPaneHeight();
      var y = -h + dy;
      if (dy > h) y = (dy - h) * 0.3;
      else if (dy < -h) y = -2 * h + (dy + h) * 0.3;
      track.style.transform = "translate3d(0," + y + "px,0)";
      if (ev.cancelable) ev.preventDefault();
    });

    function endDrag(ev) {
      if (!studyCheckinState.dragging || ev.pointerId !== studyCheckinState.pointerId) return;
      studyCheckinState.dragging = false;
      if (studyCheckinState.captured) {
        try { vp.releasePointerCapture(ev.pointerId); } catch (err) {}
        studyCheckinState.captured = false;
      }
      var moved = studyCheckinState.moved;
      var dy = ev.clientY - studyCheckinState.startY;
      var v = studyCheckinState.velocity;
      studyCheckinState.moved = false;
      if (!moved) {
        studySnapBack();
        return;
      }
      studyCheckinState.suppressClick = true;
      setTimeout(function () { studyCheckinState.suppressClick = false; }, 0);
      track.classList.remove("is-dragging");
      var h = studyPaneHeight();
      var threshold = Math.max(26, Math.min(58, h * 0.16));
      if (dy <= -threshold || (dy < -14 && v < -0.42)) studyPage(1);
      else if (dy >= threshold || (dy > 14 && v > 0.42)) studyPage(-1);
      else studySnapBack();
    }

    vp.addEventListener("pointerup", endDrag);
    vp.addEventListener("pointercancel", endDrag);

    vp.addEventListener("wheel", function (ev) {
      if (ev.cancelable) ev.preventDefault();
      if (studyCheckinState.animating) return;
      var now = Date.now();
      if (now < studyCheckinState.wheelLock) return;
      studyCheckinState.wheelLock = now + 420;
      if (ev.deltaY > 0) studyPage(1);
      else if (ev.deltaY < 0) studyPage(-1);
    }, { passive: false });
  }

  function initStudyCheckinPanel() {
    var now = new Date();
    studyCheckinState.year = now.getFullYear();
    studyCheckinState.month = now.getMonth() + 1;
    loadStudyCheckinMonth();
  }

  function bindStudyCheckinPanel() {
    var panel = document.getElementById("studyCheckinPanel");
    if (panel) panel.hidden = false;
    var quote = document.getElementById("studyCheckinQuote");
    if (quote) quote.textContent = studyQuote;

    var prev = document.getElementById("studyCheckinPrev");
    var next = document.getElementById("studyCheckinNext");
    if (prev) prev.addEventListener("click", function () { studyPage(-1); });
    if (next) next.addEventListener("click", function () { studyPage(1); });

    studyBindGesture();
  }

  /* ---------- 锻炼 / 阅读常驻打卡日历（三屏模型，与学习一致；复用 renderStudyPane 与 studyCheckinCounts） ---------- */
  var SECT_CAL = {
    exercise: { label: "锻炼" },
    reading: { label: "阅读" }
  };
  Object.keys(SECT_CAL).forEach(function (k) {
    SECT_CAL[k].state = {
      year: 0, month: 0, animating: false, pendingDir: 0,
      dragging: false, moved: false, pointerId: -1,
      startY: 0, lastY: 0, lastT: 0, velocity: 0, captured: false,
      suppressClick: false, pageTimer: 0, wheelLock: 0
    };
  });

  function sectCalMonthAdd(year, month, delta) {
    var d = new Date(year, month - 1 + delta, 1);
    return { year: d.getFullYear(), month: d.getMonth() + 1 };
  }

  function sectCalPaneHeight(section) {
    var pane = document.querySelector("#" + section + "CalTrack ." + section + "-cal-pane");
    return pane ? pane.offsetHeight : 0;
  }

  function renderSectCalHint(section, cal) {
    var hint = document.getElementById(section + "CheckinHint");
    if (!hint) return;
    if (tasksLoadState.status === "loading") {
      hint.textContent = "正在加载打卡数据…";
      return;
    }
    if (tasksLoadState.status === "error") {
      hint.textContent = "打卡数据加载失败，请重试任务加载";
      return;
    }
    cal = cal || calCollect(section);
    var s = studyCheckinCounts(cal);
    var label = SECT_CAL[section].label;
    hint.textContent = "累计" + label + " " + s.total + " 天   连续" + label + " " + s.streak + " 天";
  }

  function renderSectCalGrid(section) {
    var track = document.getElementById(section + "CalTrack");
    if (!track) return;
    var st = SECT_CAL[section].state;
    var label = document.getElementById(section + "CheckinMonthLabel");
    if (label) label.textContent = st.year + " 年 " + st.month + " 月";
    var cal = calCollect(section);
    renderSectCalHint(section, cal);
    $all("." + section + "-cal-pane", track).forEach(function (pane) {
      var off = parseInt(pane.getAttribute("data-offset"), 10) || 0;
      var n = sectCalMonthAdd(st.year, st.month, off);
      renderStudyPane(pane, n.year, n.month, cal);
    });
    var h = sectCalPaneHeight(section);
    if (!h) {
      requestAnimationFrame(function () { renderSectCalGrid(section); });
      return;
    }
    track.classList.add("is-dragging");
    track.style.transform = "translate3d(0," + (-h) + "px,0)";
    void track.offsetHeight;
    track.classList.remove("is-dragging");
  }

  function initSectCal(section) {
    var now = new Date();
    var st = SECT_CAL[section].state;
    st.year = now.getFullYear();
    st.month = now.getMonth() + 1;
    renderSectCalGrid(section);
  }

  function sectCalPage(section, dir) {
    var track = document.getElementById(section + "CalTrack");
    if (!track || !dir) return;
    var st = SECT_CAL[section].state;
    if (st.animating) return;
    var h = sectCalPaneHeight(section);
    if (!h) return;
    st.animating = true;
    st.pendingDir = dir;
    track.classList.remove("is-dragging");
    track.style.transform = "translate3d(0," + (-h - dir * h) + "px,0)";
    clearTimeout(st.pageTimer);
    st.pageTimer = setTimeout(function () {
      st.animating = false;
      var n = sectCalMonthAdd(st.year, st.month, st.pendingDir);
      st.pendingDir = 0;
      st.year = n.year;
      st.month = n.month;
      renderSectCalGrid(section);
    }, 330);
  }

  function sectCalFinishPage(section) {
    var st = SECT_CAL[section].state;
    if (!st.animating) return;
    clearTimeout(st.pageTimer);
    st.animating = false;
    if (st.pendingDir) {
      var n = sectCalMonthAdd(st.year, st.month, st.pendingDir);
      st.year = n.year;
      st.month = n.month;
      st.pendingDir = 0;
    }
    renderSectCalGrid(section);
  }

  function sectCalSnapBack(section) {
    var track = document.getElementById(section + "CalTrack");
    if (!track) return;
    track.classList.remove("is-dragging");
    track.style.transform = "translate3d(0," + (-sectCalPaneHeight(section)) + "px,0)";
  }

  function bindSectCal(section) {
    var vp = document.getElementById(section + "CalViewport");
    var track = document.getElementById(section + "CalTrack");
    if (!vp || !track || vp.getAttribute("data-sect-bound") === "1") return;
    vp.setAttribute("data-sect-bound", "1");
    var st = SECT_CAL[section].state;

    var prev = document.getElementById(section + "CheckinPrev");
    var next = document.getElementById(section + "CheckinNext");
    if (prev) prev.addEventListener("click", function () { sectCalPage(section, -1); });
    if (next) next.addEventListener("click", function () { sectCalPage(section, 1); });

    vp.addEventListener("pointerdown", function (ev) {
      if (ev.pointerType === "mouse" && ev.button !== 0) return;
      if (st.animating) sectCalFinishPage(section);
      st.dragging = true;
      st.moved = false;
      st.pointerId = ev.pointerId;
      st.startY = ev.clientY;
      st.lastT = ev.timeStamp || Date.now();
      st.lastY = ev.clientY;
      st.velocity = 0;
      st.captured = false;
    });
    vp.addEventListener("pointermove", function (ev) {
      if (!st.dragging || ev.pointerId !== st.pointerId) return;
      var dy = ev.clientY - st.startY;
      if (!st.moved && Math.abs(dy) > 5) {
        st.moved = true;
        track.classList.add("is-dragging");
        try { vp.setPointerCapture(ev.pointerId); st.captured = true; } catch (err) {}
      }
      if (!st.moved) return;
      var now = ev.timeStamp || Date.now();
      var dt = now - st.lastT;
      if (dt > 0) st.velocity = (ev.clientY - st.lastY) / dt;
      st.lastY = ev.clientY;
      st.lastT = now;
      var h = sectCalPaneHeight(section);
      var y = -h + dy;
      if (dy > h) y = (dy - h) * 0.3;
      else if (dy < -h) y = -2 * h + (dy + h) * 0.3;
      track.style.transform = "translate3d(0," + y + "px,0)";
      if (ev.cancelable) ev.preventDefault();
    });
    function endDrag(ev) {
      if (!st.dragging || ev.pointerId !== st.pointerId) return;
      st.dragging = false;
      if (st.captured) {
        try { vp.releasePointerCapture(ev.pointerId); } catch (err) {}
        st.captured = false;
      }
      var moved = st.moved;
      var dy = ev.clientY - st.startY;
      var v = st.velocity;
      st.moved = false;
      if (!moved) {
        sectCalSnapBack(section);
        return;
      }
      st.suppressClick = true;
      setTimeout(function () { st.suppressClick = false; }, 0);
      track.classList.remove("is-dragging");
      var h = sectCalPaneHeight(section);
      var threshold = Math.max(26, Math.min(58, h * 0.16));
      if (dy <= -threshold || (dy < -14 && v < -0.42)) sectCalPage(section, 1);
      else if (dy >= threshold || (dy > 14 && v > 0.42)) sectCalPage(section, -1);
      else sectCalSnapBack(section);
    }
    vp.addEventListener("pointerup", endDrag);
    vp.addEventListener("pointercancel", endDrag);
    vp.addEventListener("wheel", function (ev) {
      if (ev.cancelable) ev.preventDefault();
      if (st.animating) return;
      var now = Date.now();
      if (now < st.wheelLock) return;
      st.wheelLock = now + 420;
      if (ev.deltaY > 0) sectCalPage(section, 1);
      else if (ev.deltaY < 0) sectCalPage(section, -1);
    }, { passive: false });
  }

  function bindSectCalPanels() {
    bindSectCal("exercise");
    bindSectCal("reading");
  }

  /* 学习任务列表滚动条：仅显示滚动状态，不介入渲染与滚动行为 */
  function bindStudyListScrollbar() {
    var list = document.querySelector('.list[data-list="study"]');
    if (!list) return;
    var hideTimer = 0;
    list.addEventListener("scroll", function () {
      list.classList.add("is-scrolling");
      clearTimeout(hideTimer);
      hideTimer = setTimeout(function () { list.classList.remove("is-scrolling"); }, 700);
    }, { passive: true });
  }

  /* 锻炼 / 阅读 / 坚持 / 待办任务列表滚动条：与学习一致的显隐效果，各自独立绑定且只绑定一次 */
  function bindSectionListScrollbars() {
    [
      '.view[data-view="exercise"] .list[data-list="exercise"]',
      '.view[data-view="reading"] .list[data-list="reading"]',
      '.view[data-view="quit"] .list[data-list="quit"]',
      '.view[data-view="todo"] .todo-list'
    ].forEach(function (sel) {
      var list = document.querySelector(sel);
      if (!list || list.getAttribute("data-scroll-bound") === "1") return;
      list.setAttribute("data-scroll-bound", "1");
      var hideTimer = 0;
      list.addEventListener("scroll", function () {
        list.classList.add("is-scrolling");
        clearTimeout(hideTimer);
        hideTimer = setTimeout(function () { list.classList.remove("is-scrolling"); }, 700);
      }, { passive: true });
    });
  }

  /* ---------- 统计卡筛选（学习 / 锻炼 / 阅读） ---------- */
  function toggleStatFilter(section, next) {
    if (!SECTIONS[section] || !SECTIONS[section].tasks) return;
    var cur = listFilter[section] || "active";
    if (next === "active") {
      listFilter[section] = "active";
    } else {
      listFilter[section] = cur === "done" ? "active" : "done";
    }
    renderSection(section);
  }

  function bindStatFilters() {
    function handle(node) {
      var card = node && node.closest ? node.closest("[data-stat-filter]") : null;
      if (!card) return false;
      var box = card.closest("[data-stats]");
      if (!box) return false;
      toggleStatFilter(box.getAttribute("data-stats"), card.getAttribute("data-stat-filter"));
      return true;
    }
    document.addEventListener("click", function (e) { handle(e.target); });
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      if (handle(e.target)) e.preventDefault();
    });
  }

  /* 眼睛筛选：学习 / 锻炼 切换「只看今天 / 显示全部」 */
  function bindEyeToggles() {
    document.addEventListener("click", function (e) {
      var node = e.target;
      var btn = node && node.closest ? node.closest("[data-eye-toggle]") : null;
      if (!btn) return;
      var section = btn.getAttribute("data-eye-toggle");
      if (!onlyToday.hasOwnProperty(section)) return;
      onlyToday[section] = !onlyToday[section];
      renderSection(section);
    });
  }

  /* ---------- 设置：导航顺序 / 背景（按账号保存） ---------- */
  var settingsState = { theme: "dark", borderEffect: "orbit", borderEnabled: true, bgDark: "dark-swallower", bgLight: "light-sky" };

  function normalizeNavList(list) {
    var out = [];
    (Array.isArray(list) ? list : []).forEach(function (name) {
      if (NAV_SECTIONS.indexOf(name) >= 0 && out.indexOf(name) < 0) out.push(name);
    });
    return out;
  }

  /* 保证所有板块都有归属：缺失项默认归入可见 */
  function ensureNavComplete() {
    NAV_SECTIONS.forEach(function (name) {
      if (navOrder.indexOf(name) < 0 && navHidden.indexOf(name) < 0) {
        navOrder.push(name);
      }
    });
  }

  function applyNavOrder() {
    if (!nav) return;
    navOrder.forEach(function (name) {
      var item = nav.querySelector('.nav-item[data-section="' + name + '"]');
      if (item) {
        item.hidden = false;
        nav.appendChild(item);
      }
    });
    navHidden.forEach(function (name) {
      var item = nav.querySelector('.nav-item[data-section="' + name + '"]');
      if (item) item.hidden = true;
    });
  }

  function currentBgId() {
    return document.body.getAttribute("data-bg") || "";
  }

  function saveUserSettings() {
    if (!settingsLoaded) return;
    settingsState.theme = theme;
    settingsState.navOrder = navOrder.slice();
    settingsState.navHidden = navHidden.slice();
    var bgId = currentBgId();
    if (bgId && themeTone() === "light") settingsState.bgLight = bgId;
    if (bgId && themeTone() === "dark") settingsState.bgDark = bgId;
    clearTimeout(settingsSyncTimer);
    settingsSyncTimer = setTimeout(function () {
      apiJson("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settingsState)
      }).catch(function (err) {
        notifyFailure(err, {
          context: "设置保存失败",
          key: "settings-save",
          retry: function () { saveUserSettings(); }
        });
      });
    }, 300);
  }

  function loadUserSettings() {
    settingsLoadState.status = "loading";
    settingsLoadState.error = null;
    return apiJson("/api/settings").then(function (data) {
      var s = data && data.settings;
      if (s) {
        navOrder = normalizeNavList(s.navOrder);
        navHidden = normalizeNavList(s.navHidden);
        ensureNavComplete();
        customBg = s.customBg || "";
        settingsState = {
          theme: validTheme(s.theme),
          borderEffect: s.borderEffect || "orbit",
          borderEnabled: s.borderEnabled !== false,
          bgDark: s.bgDark || "dark-swallower",
          bgLight: s.bgLight || "light-sky"
        };
        try {
          localStorage.setItem(THEME_KEY, settingsState.theme);
          localStorage.setItem(BG_KEY, settingsState.bgDark);
          localStorage.setItem(BG_KEY_LIGHT, settingsState.bgLight);
          if (customBg) localStorage.setItem(CUSTOM_BG_KEY, customBg);
          else localStorage.removeItem(CUSTOM_BG_KEY);
        } catch (err) {}
      }
      settingsLoaded = true;
      settingsLoadState.status = "ready";
      settingsLoadState.error = null;
      markLoadOk("settings");
      if (inited) applyLoadedUserSettings();
    }).catch(function (err) {
      settingsLoadState.status = "error";
      settingsLoadState.error = err;
      markLoadFailed("settings", retrySettingsLoad);
      notifyFailure(err, { context: "设置加载失败", key: "settings-load", retry: retrySettingsLoad });
    });
  }

  function retrySettingsLoad() {
    if (settingsLoadState.status === "loading") return;
    loadUserSettings();
  }

  function applyLoadedUserSettings() {
    if (!inited) return;
    applyNavOrder();
    renderNavOrder();
    renderSettingsSummaries();
    setTheme(settingsState.theme, false);
    var picks = currentPicks();
    var defaultId = settingsState.theme === "light" ? "light-sky" : "dark-swallower";
    var defaults = picks.filter(function (item) { return item.id === defaultId; })[0] || picks[0];
    var saved = savedBgFor(settingsState.theme);
    var pick = picks.filter(function (item) { return item.id === saved; })[0] || defaults;
    applyBackground(pick.id, false);
    renderSettingsSummaries();
  }

  function renderSettingsSummaries() {
    var navNow = document.getElementById("settingsNavNow");
    if (navNow) {
      var visible = navOrder.length;
      var total = NAV_SECTIONS.length;
      navNow.textContent = visible + " / " + total + " 可见";
    }
    var bgNow = document.getElementById("settingsBgNow");
    if (bgNow) {
      var pool = currentPicks();
      var pick = pool.filter(function (item) { return item.id === currentBgId(); })[0];
      bgNow.textContent = (themeTone() === "light" ? "亮调" : "暗调") + (pick ? " · " + pick.name : "");
    }
    document.getElementById("settingsThemeNow").textContent = palettes[theme].name;
    $all("[data-theme-set]").forEach(function (btn) {
      var active = btn.dataset.themeSet === theme;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  }

  var NAV_ICON_EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>';
  var NAV_ICON_EYE_OFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.9 4.2A10.9 10.9 0 0 1 12 4c6.5 0 10 8 10 8a18 18 0 0 1-2.2 3.2"/><path d="M6.6 6.6A18 18 0 0 0 2 12s3.5 7 10 7a10.9 10.9 0 0 0 4.2-.8"/><path d="m2 2 20 20"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';

  function buildNavOrderRow(name, idx, hidden) {
    var source = nav ? nav.querySelector('.nav-item[data-section="' + name + '"] .nav-icon') : null;
    var row = el("div", "nav-order-row" + (hidden ? " is-hidden-row" : ""));
    row.dataset.navSection = name;
    row.dataset.navIndex = String(idx);
    row.appendChild(el("span", "nav-order-index", hidden ? "—" : String(idx + 1).padStart(2, "0")));

    var icon = el("span", "nav-order-icon");
    if (source) icon.innerHTML = source.innerHTML;
    row.appendChild(icon);

    var title = el("span", "nav-order-name", SECTIONS[name].label);
    if (!hidden && idx === 0) title.appendChild(el("span", "nav-order-tag", "默认打开"));
    row.appendChild(title);

    var actions = el("div", "nav-order-actions");
    var btn = el("button", "nav-order-toggle");
    btn.type = "button";
    btn.dataset.navToggle = name;
    // 至少保留一个可见板块，最后一个不能再隐藏
    if (!hidden && navOrder.length <= 1) btn.disabled = true;
    btn.setAttribute("aria-label", (hidden ? "显示" : "隐藏") + SECTIONS[name].label);
    btn.innerHTML = hidden ? NAV_ICON_EYE_OFF : NAV_ICON_EYE;
    actions.appendChild(btn);
    row.appendChild(actions);
    return row;
  }

  function renderNavOrder() {
    var box = document.getElementById("navOrderList");
    if (!box) return;
    box.innerHTML = "";
    navOrder.forEach(function (name, idx) {
      box.appendChild(buildNavOrderRow(name, idx, false));
    });
    navHidden.forEach(function (name) {
      box.appendChild(buildNavOrderRow(name, -1, true));
    });
  }

  var AI_PROVIDERS = [
    { id: "deepseek", name: "DeepSeek", sub: "官方接口", base: "https://api.deepseek.com/v1", model: "deepseek-chat", keyUrl: "https://platform.deepseek.com/api_keys" },
    { id: "qwen", name: "通义千问", sub: "阿里云百炼", base: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus", keyUrl: "https://bailian.console.aliyun.com/?apiKey=1#/api-key" },
    { id: "custom", name: "自定义", sub: "任意 OpenAI 兼容接口", base: "", model: "", keyUrl: "" }
  ];
  var aiConfigState = null;
  var aiProviderId = "deepseek";

  function aiMatchProvider(cfg) {
    var base = String((cfg && cfg.base) || "").replace(/\/+$/, "");
    if (!base) return "custom";
    for (var i = 0; i < AI_PROVIDERS.length; i++) {
      var preset = AI_PROVIDERS[i];
      if (preset.base && preset.base.replace(/\/+$/, "") === base) return preset.id;
    }
    return "custom";
  }

  /* 按当前服务商显示「去哪里获取 API Key」的入口 */
  function renderAiKeyLink() {
    var link = $("#aiKeyLink");
    var text = $("#aiKeyLinkText");
    if (!link || !text) return;
    var preset = AI_PROVIDERS.filter(function (item) { return item.id === aiProviderId; })[0];
    if (!preset || !preset.keyUrl) {
      link.hidden = true;
      link.removeAttribute("href");
      return;
    }
    link.hidden = false;
    link.href = preset.keyUrl;
    text.textContent = "去 " + preset.name + " 获取 API Key";
  }

  function setAiStatus(text, kind) {
    var status = $("#aiStatus");
    if (!status) return;
    status.textContent = text || "";
    status.classList.toggle("is-ok", kind === "ok");
    status.classList.toggle("is-error", kind === "error");
  }

  function renderAiProviders() {
    var box = $("#aiProviders");
    if (!box) return;
    box.innerHTML = "";
    AI_PROVIDERS.forEach(function (preset) {
      var btn = el("button", "ai-provider" + (preset.id === aiProviderId ? " is-active" : ""));
      btn.type = "button";
      btn.dataset.aiProvider = preset.id;
      btn.appendChild(el("span", "ai-provider-name", preset.name));
      btn.appendChild(el("span", "ai-provider-sub", preset.sub));
      btn.addEventListener("click", function () {
        aiProviderId = preset.id;
        renderAiProviders();
        var baseInput = $("#aiBase");
        var modelInput = $("#aiModel");
        if (baseInput) baseInput.value = preset.base;
        if (modelInput) modelInput.value = preset.model;
        if (preset.id === "custom") {
          if (baseInput) baseInput.focus();
        } else {
          setAiStatus("");
        }
      });
      box.appendChild(btn);
    });
    renderAiKeyLink();
  }

  function describeAiSource(cfg) {
    if (!cfg) return "默认 · 豆包";
    if (cfg.configured) {
      var model = cfg.model || (cfg.effective && cfg.effective.model) || "";
      return model || "已配置";
    }
    if (cfg.source === "doubao") return "默认 · 豆包";
    var current = cfg.effective && cfg.effective.model;
    if (!current) return "未配置";
    return "默认 · " + current;
  }

  function renderAiSummary() {
    var now = $("#settingsAiNow");
    if (now) now.textContent = describeAiSource(aiConfigState);
  }

  function fillAiForm(cfg) {
    if (!cfg) return;
    var source = cfg.configured ? cfg : (cfg.effective || {});
    aiProviderId = aiMatchProvider(source);
    renderAiProviders();
    var baseInput = $("#aiBase");
    var modelInput = $("#aiModel");
    var keyInput = $("#aiKey");
    if (baseInput) baseInput.value = cfg.base || source.base || "";
    if (modelInput) modelInput.value = cfg.model || source.model || "";
    if (keyInput) {
      keyInput.value = "";
      keyInput.placeholder = cfg.hasKey
        ? "已保存 " + cfg.keyHint + "，留空保持不变"
        : "填写你的 API Key";
    }
    renderAiSummary();
  }

  function loadAiConfig(fill) {
    return apiJson("/api/ai/config").then(function (data) {
      aiConfigState = data || null;
      renderAiSummary();
      if (fill) fillAiForm(aiConfigState);
    }).catch(function (err) {
      if (err && err.status === 401) return;
      setAiStatus(describeFailure(err, "读取模型配置失败，可稍后重试。"), "error");
    });
  }

  function saveAiConfig() {
    var baseInput = $("#aiBase");
    var modelInput = $("#aiModel");
    var keyInput = $("#aiKey");
    if (!baseInput || !modelInput || !keyInput) return;
    var base = baseInput.value.trim();
    var model = modelInput.value.trim();
    var key = keyInput.value.trim();
    if (!base) { setAiStatus("请填写 Base URL。", "error"); baseInput.focus(); return; }
    if (!model) { setAiStatus("请填写模型名称。", "error"); modelInput.focus(); return; }
    if (!key && !(aiConfigState && aiConfigState.hasKey)) {
      setAiStatus("请填写 API Key。", "error");
      keyInput.focus();
      return;
    }
    var payload = { base: base, model: model };
    if (key) payload.key = key;
    var btn = $("#aiSaveBtn");
    if (btn) btn.disabled = true;
    setAiStatus("正在保存…");
    apiJson("/api/ai/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (data) {
      aiConfigState = data && data.config ? data.config : aiConfigState;
      fillAiForm(aiConfigState);
      setAiStatus("已保存，AI 助手会使用这个模型。", "ok");
    }).catch(function (err) {
      setAiStatus(describeFailure(err, "保存失败，请稍后再试。"), "error");
    }).then(function () {
      if (btn) btn.disabled = false;
    });
  }

  function testAiConfig() {
    var baseInput = $("#aiBase");
    var modelInput = $("#aiModel");
    var keyInput = $("#aiKey");
    if (!baseInput || !modelInput || !keyInput) return;
    var payload = {
      base: baseInput.value.trim(),
      model: modelInput.value.trim(),
      key: keyInput.value.trim()
    };
    var btn = $("#aiTestBtn");
    if (btn) btn.disabled = true;
    setAiStatus("正在连接模型服务…");
    apiJson("/api/ai/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (data) {
      var latency = Number(data && data.latency) || 0;
      setAiStatus("连接成功 · " + (data.model || payload.model) + (latency ? " · " + latency + "ms" : ""), "ok");
    }).catch(function (err) {
      setAiStatus(describeFailure(err, "连接失败，请检查 Base URL、模型和 API Key。"), "error");
    }).then(function () {
      if (btn) btn.disabled = false;
    });
  }

  function clearAiConfig() {
    var btn = $("#aiClearBtn");
    if (btn) btn.disabled = true;
    setAiStatus("正在清除…");
    apiJson("/api/ai/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clear: true })
    }).then(function (data) {
      aiConfigState = data && data.config ? data.config : null;
      fillAiForm(aiConfigState);
      setAiStatus("已清除，改用默认豆包免费模型。", "ok");
    }).catch(function (err) {
      setAiStatus(describeFailure(err, "清除失败，请稍后再试。"), "error");
    }).then(function () {
      if (btn) btn.disabled = false;
    });
  }

  function initAiSettings() {
    var saveBtn = $("#aiSaveBtn");
    var testBtn = $("#aiTestBtn");
    var clearBtn = $("#aiClearBtn");
    var eyeBtn = $("#aiKeyEye");
    if (!saveBtn) return;
    saveBtn.addEventListener("click", saveAiConfig);
    if (testBtn) testBtn.addEventListener("click", testAiConfig);
    if (clearBtn) clearBtn.addEventListener("click", clearAiConfig);
    if (eyeBtn) {
      eyeBtn.addEventListener("click", function () {
        var input = $("#aiKey");
        if (!input) return;
        var show = input.type === "password";
        input.type = show ? "text" : "password";
        eyeBtn.setAttribute("aria-pressed", show ? "true" : "false");
        eyeBtn.setAttribute("aria-label", show ? "隐藏 API Key" : "显示 API Key");
      });
    }
    renderAiProviders();
    loadAiConfig(false);
  }

  function setSettingsPanel(name) {
    var menu = document.getElementById("settingsMenu");
    var navPanel = document.getElementById("settingsNavPanel");
    var bgPanel = document.getElementById("settingsBgPanel");
    var aiPanel = document.getElementById("settingsAiPanel");
    if (!menu || !navPanel || !bgPanel) return;
    menu.hidden = !!name;
    document.getElementById("settingsBorderPanel").hidden = name !== "border";
    document.getElementById("settingsReminderPanel").hidden = name !== "reminders";
    document.getElementById("settingsThemePanel").hidden = name !== "theme";
    navPanel.hidden = name !== "nav";
    bgPanel.hidden = name !== "bg";
    if (aiPanel) aiPanel.hidden = name !== "ai";
    if (name === "nav") renderNavOrder();
    if (name === "bg") {
      buildBgCards();
      renderSettingsSummaries();
    }
    if (name === "ai") {
      if (aiConfigState) fillAiForm(aiConfigState);
      loadAiConfig(true);
    }
  }

  function toggleNavVisibility(name) {
    var vi = navOrder.indexOf(name);
    if (vi >= 0) {
      if (navOrder.length <= 1) return; // 至少保留一个可见
      navOrder.splice(vi, 1);
      navHidden.push(name);
    } else {
      var hi = navHidden.indexOf(name);
      if (hi >= 0) navHidden.splice(hi, 1);
      navOrder.push(name);
    }
    applyNavOrder();
    renderNavOrder();
    renderSettingsSummaries();
    saveUserSettings();
    if (current === name) {
      // 隐藏的正好是当前页：切到第一个可见板块，避免指示器停在已隐藏的项上
      switchSection(navOrder[0] || "study");
    } else {
      moveIndicator($(".nav-item.is-active"));
    }
  }

  /* 长按拖动排序：浮起克隆 + 原位留空隙 + 其它行 FLIP 滑入 + 松手落回空隙 */
  var navDrag = null;
  var navClickGuard = 0;
  var FLOAT_SCALE = 1.04;

  function clearPlaceholder() {
    var list = document.getElementById("navOrderList");
    if (!list) return;
    $all(".nav-order-row.is-placeholder", list).forEach(function (row) {
      row.classList.remove("is-placeholder");
    });
  }

  function applyPlaceholder() {
    if (!navDrag) return;
    clearPlaceholder();
    var list = document.getElementById("navOrderList");
    if (!list) return;
    var row = list.querySelector('.nav-order-row[data-nav-section="' + navDrag.section + '"]');
    if (row) row.classList.add("is-placeholder");
    syncCloneLabel();
  }

  /* 浮起克隆是快照，换位后让它的序号/标签与当前空隙保持一致，避免显示陈旧序号 */
  function syncCloneLabel() {
    if (!navDrag || !navDrag.clone) return;
    var ph = navDrag.list.querySelector(".nav-order-row.is-placeholder");
    if (!ph) return;
    var ci = navDrag.clone.querySelector(".nav-order-index");
    var pi = ph.querySelector(".nav-order-index");
    if (ci && pi) ci.textContent = pi.textContent;
    var ctag = navDrag.clone.querySelector(".nav-order-tag");
    var ptag = ph.querySelector(".nav-order-tag");
    if (ctag) ctag.style.display = ptag ? "" : "none";
    if (ctag && ptag) ctag.textContent = ptag.textContent;
  }

  function removeFloatClone() {
    if (!navDrag || !navDrag.clone) return;
    if (navDrag.clone.parentNode) navDrag.clone.parentNode.removeChild(navDrag.clone);
    navDrag.clone = null;
  }

  function cancelNavDrag() {
    if (!navDrag) return;
    clearTimeout(navDrag.timer);
    removeFloatClone();
    navDrag = null;
    document.body.classList.remove("nav-order-dragging");
    clearPlaceholder();
  }

  function captureRowTops(list) {
    var tops = {};
    $all(".nav-order-row", list).forEach(function (row) {
      tops[row.dataset.navSection] = row.getBoundingClientRect().top;
    });
    return tops;
  }

  /* 重排后，除占位行外的所有行用 FLIP 从旧位置平滑滑到新位置 */
  function flipRows(list, first, draggedSection) {
    $all(".nav-order-row", list).forEach(function (row) {
      if (row.dataset.navSection === draggedSection) return;
      var prev = first[row.dataset.navSection];
      if (prev == null) return;
      var next = row.getBoundingClientRect().top;
      var delta = Math.round(prev - next);
      if (!delta) return;
      row.style.transition = "none";
      row.style.transform = "translateY(" + delta + "px)";
      row.getBoundingClientRect(); // 强制重排，锁住起始位置
      row.style.transition = "transform 300ms cubic-bezier(0.22, 1, 0.36, 1)";
      row.style.transform = "";
      var node = row;
      var done = function () {
        node.style.transition = "";
        node.style.transform = "";
        node.removeEventListener("transitionend", done);
      };
      node.addEventListener("transitionend", done);
    });
  }

  /* 让浮起的克隆跟手：保持按下时的偏移量，整体放大 FLOAT_SCALE */
  function positionFloat(clientX, clientY) {
    if (!navDrag || !navDrag.clone) return;
    var dx = Math.round(clientX - navDrag.grabX - navDrag.baseX);
    var dy = Math.round(clientY - navDrag.grabY - navDrag.baseY);
    // 限制在列表范围内，避免克隆飞出面板
    var listRect = navDrag.list.getBoundingClientRect();
    var half = navDrag.rowH / 2;
    var minY = listRect.top - navDrag.baseY;
    var maxY = listRect.bottom - navDrag.baseY - navDrag.rowH;
    var clampedY = clamp(dy, minY - half * 0.4, maxY + half * 0.4);
    navDrag.clone.style.transition = "none";
    navDrag.clone.style.transform =
      "translate3d(" + dx + "px," + clampedY + "px,0) scale(" + FLOAT_SCALE + ")";
  }

  function dragTargetIndex(list, clientY) {
    var rows = $all(".nav-order-row:not(.is-hidden-row):not(.is-placeholder)", list);
    var target = rows.length; // 默认放到末尾
    for (var i = 0; i < rows.length; i++) {
      var rect = rows[i].getBoundingClientRect();
      if (clientY < rect.top + rect.height / 2) { target = i; break; }
    }
    return clamp(target, 0, rows.length);
  }

  function startNavDrag(e) {
    if (e.button !== undefined && e.button !== 0) return;
    var row = e.target.closest(".nav-order-row");
    if (!row || e.target.closest("button") || row.classList.contains("is-hidden-row")) return;
    cancelNavDrag();
    var idx = parseInt(row.getAttribute("data-nav-index"), 10);
    if (isNaN(idx) || idx < 0) return;
    var list = document.getElementById("navOrderList");
    if (!list) return;
    var rect = row.getBoundingClientRect();
    if (e.pointerId !== undefined) {
      try { list.setPointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
    }
    navDrag = {
      idx: idx,
      section: row.dataset.navSection,
      startX: e.clientX,
      startY: e.clientY,
      grabX: e.clientX - rect.left,
      grabY: e.clientY - rect.top,
      baseX: rect.left,
      baseY: rect.top,
      rowH: rect.height,
      active: false,
      moved: false,
      timer: 0,
      list: list,
      clone: null
    };
    navDrag.timer = setTimeout(function () {
      if (!navDrag) return;
      // 重新测量，确保长按期间没有布局抖动
      var r = row.getBoundingClientRect();
      navDrag.baseX = r.left; navDrag.baseY = r.top; navDrag.rowH = r.height;
      navDrag.grabX = navDrag.startX - r.left;
      navDrag.grabY = navDrag.startY - r.top;
      var clone = row.cloneNode(true);
      clone.classList.add("nav-order-float");
      clone.classList.remove("is-placeholder");
      var cs = clone.style;
      cs.position = "fixed";
      cs.left = r.left + "px";
      cs.top = r.top + "px";
      cs.width = r.width + "px";
      cs.height = r.height + "px";
      cs.margin = "0";
      cs.pointerEvents = "none";
      cs.zIndex = "90";
      cs.transformOrigin = "center center";
      cs.transform = "translate3d(0,0,0) scale(1)";
      cs.transition = "none";
      document.body.appendChild(clone);
      navDrag.clone = clone;
      navDrag.active = true;
      document.body.classList.add("nav-order-dragging");
      applyPlaceholder();
      // 下一帧抬升：放大 + 跟手
      requestAnimationFrame(function () {
        if (!navDrag) return;
        clone.style.transition = "transform 200ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 200ms var(--ease)";
        positionFloat(navDrag.startX, navDrag.startY);
      });
    }, 260);
  }

  function onNavDragMove(e) {
    if (!navDrag) return;
    if (!navDrag.active) {
      if (Math.abs(e.clientY - navDrag.startY) > 8 || Math.abs(e.clientX - navDrag.startX) > 8) {
        cancelNavDrag();
      }
      return;
    }
    navDrag.moved = true;
    e.preventDefault();
    var list = navDrag.list;
    if (!list) return;
    positionFloat(e.clientX, e.clientY);
    var target = dragTargetIndex(list, e.clientY);
    if (target !== navDrag.idx) {
      var first = captureRowTops(list);
      var moved = navOrder.splice(navDrag.idx, 1)[0];
      navOrder.splice(target, 0, moved);
      navDrag.idx = target;
      applyNavOrder();
      renderNavOrder();
      applyPlaceholder();
      flipRows(list, first, navDrag.section);
      var act = $(".nav-item.is-active");
      if (act) moveIndicator(act);
    }
  }

  function endNavDrag() {
    if (!navDrag) return;
    var wasActive = navDrag.active;
    var list = navDrag.list;
    var clone = navDrag.clone;
    var baseX = navDrag.baseX, baseY = navDrag.baseY;
    clearTimeout(navDrag.timer);
    navDrag = null;
    document.body.classList.remove("nav-order-dragging");
    if (!wasActive || !list || !clone) {
      removeFloatCloneSafe(clone);
      clearPlaceholder();
      return;
    }
    navClickGuard = Date.now() + 150; // 防止松手后误触发眼睛切换
    var section = clone.getAttribute("data-nav-section");
    var slot = list.querySelector('.nav-order-row[data-nav-section="' + section + '"]');
    if (!slot) { finalizeDrop(list, clone); return; }
    var sr = slot.getBoundingClientRect();
    var dx = Math.round(sr.left - baseX);
    var dy = Math.round(sr.top - baseY);
    clone.classList.add("is-landing");
    clone.style.transition = "transform 240ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 240ms var(--ease)";
    clone.style.transform = "translate3d(" + dx + "px," + dy + "px,0) scale(1)";
    setTimeout(function () { finalizeDrop(list, clone); }, 250);
  }

  function removeFloatCloneSafe(clone) {
    if (clone && clone.parentNode) clone.parentNode.removeChild(clone);
  }

  function finalizeDrop(list, clone) {
    removeFloatCloneSafe(clone);
    // 若落定动画期间已开始下一次拖动，不要清掉新的占位行
    if (!navDrag) clearPlaceholder();
    renderSettingsSummaries();
    saveUserSettings();
    var act = $(".nav-item.is-active");
    if (act) moveIndicator(act);
  }

  /* ===== 任务列表拖动排序（学习 / 锻炼 / 阅读 / 待办）：与导航栏同款浮起克隆效果 ===== */
  var tsDrag = null;
  var tsClickGuard = 0;
  var TS_SCALE = 1.04;
  var TS_HOLD = 260;
  var TS_CARD = ".task, .todo-card";

  function tsClearPlaceholder(list) {
    if (!list) return;
    $all(TS_CARD + ".is-sortable-placeholder", list).forEach(function (c) {
      c.classList.remove("is-sortable-placeholder");
    });
  }
  function tsApplyPlaceholder() {
    if (!tsDrag) return;
    tsClearPlaceholder(tsDrag.list);
    var card = tsDrag.list.querySelector(TS_CARD + '[data-id="' + tsDrag.id + '"]');
    if (card) card.classList.add("is-sortable-placeholder");
  }
  /* 可参与排序的卡片：排除占位行 */
  function tsDraggableCards(list) {
    return $all(TS_CARD + ":not(.is-sortable-placeholder)", list);
  }
  function tsCaptureTops(list) {
    var tops = {};
    $all(TS_CARD, list).forEach(function (c) { tops[c.dataset.id] = c.getBoundingClientRect().top; });
    return tops;
  }
  /* 重排后，除占位卡片外的所有卡片用 FLIP 从旧位置平滑滑到新位置 */
  function tsFlip(list, first, draggedId) {
    $all(TS_CARD, list).forEach(function (card) {
      if (card.dataset.id === draggedId) return;
      if (card.classList.contains("is-sortable-placeholder")) return;
      var prev = first[card.dataset.id];
      if (prev == null) return;
      var next = card.getBoundingClientRect().top;
      var delta = Math.round(prev - next);
      if (!delta) return;
      card.style.transition = "none";
      card.style.transform = "translateY(" + delta + "px)";
      card.getBoundingClientRect(); // 强制重排，锁住起始位置
      card.style.transition = "transform 300ms cubic-bezier(0.22, 1, 0.36, 1)";
      card.style.transform = "";
      var node = card;
      var done = function () {
        node.style.transition = "";
        node.style.transform = "";
        node.removeEventListener("transitionend", done);
      };
      node.addEventListener("transitionend", done);
    });
  }
  /* 浮起克隆跟手：保持按下时的偏移量，整体放大 TS_SCALE，限制在列表范围内 */
  function tsPosition(clientX, clientY) {
    if (!tsDrag || !tsDrag.clone) return;
    var dx = Math.round(clientX - tsDrag.grabX - tsDrag.baseX);
    var dy = Math.round(clientY - tsDrag.grabY - tsDrag.baseY);
    var listRect = tsDrag.list.getBoundingClientRect();
    var half = tsDrag.rowH / 2;
    var minY = listRect.top - tsDrag.baseY;
    var maxY = listRect.bottom - tsDrag.baseY - tsDrag.rowH;
    var clampedY = clamp(dy, minY - half * 0.4, maxY + half * 0.4);
    tsDrag.clone.style.transition = "none";
    tsDrag.clone.style.transform =
      "translate3d(" + dx + "px," + clampedY + "px,0) scale(" + TS_SCALE + ")";
  }
  function tsTargetIndex(list, clientY) {
    var cards = tsDraggableCards(list);
    var target = cards.length; // 默认放到末尾
    for (var i = 0; i < cards.length; i++) {
      var rect = cards[i].getBoundingClientRect();
      if (clientY < rect.top + rect.height / 2) { target = i; break; }
    }
    return clamp(target, 0, cards.length);
  }
  /* 提交一次换位：更新数据 → 重渲染 → 重新占位 → 其它卡片 FLIP 滑入 */
  function tsCommit(target) {
    if (!tsDrag) return;
    var list = tsDrag.list;
    var first = tsCaptureTops(list);
    var ids = tsDraggableCards(list).map(function (c) { return c.dataset.id; });
    var di = ids.indexOf(tsDrag.id);
    if (di >= 0) ids.splice(di, 1);
    target = clamp(target, 0, ids.length);
    ids.splice(target, 0, tsDrag.id);
    tsDrag.idx = target;
    if (tsDrag.section === "quit") {
      reorderQuit(ids);
    } else if (tsDrag.section === "todo") {
      reorderTodos(ids);
    } else {
      reorderTasks(tsDrag.section, ids);
      renderList(tsDrag.section);
    }
    tsApplyPlaceholder();
    tsFlip(list, first, tsDrag.id);
  }
  function tsStart(e) {
    if (e.button !== undefined && e.button !== 0) return;
    var card = e.target.closest(TS_CARD);
    if (!card) return;
    var blocked = e.target.closest("button, a, summary");
    if (blocked && !blocked.hasAttribute("data-sort-surface")) return; // 点到按钮或链接不触发拖动
    if (card.classList.contains("is-done")) return;   // 已完成任务不可拖动排序
    var list = card.closest("[data-list]");
    if (!list) return;
    var section = list.getAttribute("data-list");
    if (!SECTIONS[section]) return;
    if (section !== "quit" && section !== "todo" && !SECTIONS[section].tasks) return;
    if (tsDrag) tsCancel();
    var rect = card.getBoundingClientRect();
    tsDrag = {
      id: card.dataset.id,
      section: section,
      idx: -1,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      grabX: e.clientX - rect.left,
      grabY: e.clientY - rect.top,
      baseX: rect.left,
      baseY: rect.top,
      rowH: rect.height,
      active: false,
      moved: false,
      timer: 0,
      list: list,
      clone: null
    };
    tsDrag.timer = setTimeout(function () {
      if (!tsDrag) return;
      // 长按成立后才捕获指针：否则普通点击会被重定向到列表容器，卡片内按钮失效
      if (tsDrag.pointerId !== undefined) {
        try { list.setPointerCapture(tsDrag.pointerId); } catch (err) { /* 忽略 */ }
      }
      // 重新测量，确保长按期间没有布局抖动
      var r = card.getBoundingClientRect();
      tsDrag.baseX = r.left; tsDrag.baseY = r.top; tsDrag.rowH = r.height;
      tsDrag.grabX = tsDrag.startX - r.left;
      tsDrag.grabY = tsDrag.startY - r.top;
      var clone = card.cloneNode(true);
      clone.classList.add("sortable-float");
      clone.classList.remove("is-sortable-placeholder");
      var cs = clone.style;
      cs.position = "fixed";
      cs.left = r.left + "px";
      cs.top = r.top + "px";
      cs.width = r.width + "px";
      cs.height = r.height + "px";
      cs.margin = "0";
      cs.pointerEvents = "none";
      cs.zIndex = "90";
      cs.transformOrigin = "center center";
      cs.transform = "translate3d(0,0,0) scale(1)";
      cs.transition = "none";
      document.body.appendChild(clone);
      tsDrag.clone = clone;
      tsDrag.active = true;
      document.body.classList.add("sortable-dragging");
      tsApplyPlaceholder();
      var cards = tsDraggableCards(list);
      for (var i = 0; i < cards.length; i++) if (cards[i].dataset.id === tsDrag.id) { tsDrag.idx = i; break; }
      // 下一帧抬升：放大 + 跟手
      requestAnimationFrame(function () {
        if (!tsDrag) return;
        clone.style.transition = "transform 200ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 200ms var(--ease)";
        tsPosition(tsDrag.startX, tsDrag.startY);
      });
    }, TS_HOLD);
  }
  function tsMove(e) {
    if (!tsDrag) return;
    if (!tsDrag.active) {
      // 激活前若手指/鼠标移动超过 8px，视为滚动手势，取消长按
      if (Math.abs(e.clientY - tsDrag.startY) > 8 || Math.abs(e.clientX - tsDrag.startX) > 8) {
        tsCancel();
      }
      return;
    }
    tsDrag.moved = true;
    e.preventDefault();
    if (!tsDrag.list) return;
    tsPosition(e.clientX, e.clientY);
    var target = tsTargetIndex(tsDrag.list, e.clientY);
    if (target !== tsDrag.idx) tsCommit(target);
  }
  function tsEnd() {
    if (!tsDrag) return;
    var wasActive = tsDrag.active;
    var list = tsDrag.list;
    var clone = tsDrag.clone;
    var id = tsDrag.id;
    var baseX = tsDrag.baseX, baseY = tsDrag.baseY;
    clearTimeout(tsDrag.timer);
    tsDrag = null;
    document.body.classList.remove("sortable-dragging");
    if (!wasActive || !list || !clone) {
      if (clone && clone.parentNode) clone.parentNode.removeChild(clone);
      tsClearPlaceholder(list);
      return;
    }
    tsClickGuard = Date.now() + 150; // 防止松手后误触卡片上的按钮
    var slot = list.querySelector(TS_CARD + '[data-id="' + id + '"]');
    if (!slot) { tsFinalize(list, clone); return; }
    var sr = slot.getBoundingClientRect();
    var dx = Math.round(sr.left - baseX);
    var dy = Math.round(sr.top - baseY);
    clone.classList.add("is-landing");
    clone.style.transition = "transform 240ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 240ms var(--ease)";
    clone.style.transform = "translate3d(" + dx + "px," + dy + "px,0) scale(1)";
    setTimeout(function () { tsFinalize(list, clone); }, 250);
  }
  function tsFinalize(list, clone) {
    if (clone && clone.parentNode) clone.parentNode.removeChild(clone);
    // 若落定动画期间已开始下一次拖动，不要清掉新的占位行
    if (!tsDrag) tsClearPlaceholder(list);
  }
  function tsCancel() {
    if (!tsDrag) return;
    clearTimeout(tsDrag.timer);
    if (tsDrag.clone && tsDrag.clone.parentNode) tsDrag.clone.parentNode.removeChild(tsDrag.clone);
    var list = tsDrag.list;
    tsDrag = null;
    document.body.classList.remove("sortable-dragging");
    tsClearPlaceholder(list);
  }
  function initTaskSorting() {
    document.addEventListener("pointerdown", function (e) { tsStart(e); });
    document.addEventListener("pointermove", tsMove, { passive: false });
    document.addEventListener("pointerup", tsEnd);
    document.addEventListener("pointercancel", tsEnd);
  }

  function initSettings() {
    $all("[data-settings-open]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        setSettingsPanel(btn.getAttribute("data-settings-open"));
      });
    });
    $all("[data-settings-back]").forEach(function (btn) {
      btn.addEventListener("click", function () { setSettingsPanel(null); });
    });
    var list = document.getElementById("navOrderList");
    if (list) {
      list.addEventListener("pointerdown", startNavDrag);
      list.addEventListener("click", function (e) {
        if (Date.now() < navClickGuard) return;
        var btn = e.target.closest("[data-nav-toggle]");
        if (!btn || btn.disabled) return;
        toggleNavVisibility(btn.getAttribute("data-nav-toggle"));
      });
    }
    document.addEventListener("pointermove", onNavDragMove, { passive: false });
    document.addEventListener("pointerup", endNavDrag);
    document.addEventListener("pointercancel", endNavDrag);
    window.LingBorders.init(settingsState.borderEffect, function (id) {
      settingsState.borderEffect = id;
      saveUserSettings();
    }, settingsState.borderEnabled, function (enabled) {
      settingsState.borderEnabled = enabled;
      saveUserSettings();
    });
    var choices = document.getElementById("themeChoices");
    Object.keys(palettes).forEach(function (id) {
      var btn = el("button", "palette-card");
      btn.type = "button";
      btn.dataset.themeSet = id;
      var preview = el("span", "palette-preview");
      preview.setAttribute("aria-hidden", "true");
      btn.append(preview, document.createTextNode(palettes[id].name));
      btn.addEventListener("click", function () {
        if (id === theme) return;
        setTheme(id, true);
        saveUserSettings();
      });
      choices.appendChild(btn);
    });
    renderNavOrder();
    renderSettingsSummaries();
    bindBgUpload();
    initAiSettings();
  }

  /* ---------- 坚持：戒除坏习惯 ---------- */
  var quitCache = { habits: [], failures: [], stats: { active: 0, failures: 0, bestDays: 0 } };
  var quitTicker = 0;
  var quitForeverFlag = false;

  function findQuit(id) {
    for (var i = 0; i < quitCache.habits.length; i++) {
      if (quitCache.habits[i].id === id) return quitCache.habits[i];
    }
    return null;
  }

  function loadQuit() {
    quitLoadState.status = "loading";
    quitLoadState.error = null;
    if (current === "quit") renderQuit();
    return apiJson("/api/quit").then(function (data) {
      quitCache.habits = Array.isArray(data.habits) ? data.habits : [];
      quitCache.failures = Array.isArray(data.failures) ? data.failures : [];
      quitCache.stats = data.stats || { active: 0, failures: 0, bestDays: 0 };
      quitLoadState.status = "ready";
      quitLoadState.error = null;
      markLoadOk("quit");
      renderQuit();
    }).catch(function (err) {
      quitLoadState.status = "error";
      quitLoadState.error = err;
      markLoadFailed("quit", retryQuitLoad);
      notifyFailure(err, { context: "坚持数据加载失败", key: "quit-load", retry: retryQuitLoad });
      if (current === "quit") renderQuit();
    });
  }

  function retryQuitLoad() {
    if (quitLoadState.status === "loading") return;
    loadQuit();
  }

  function elapsedText(ms) {
    var total = Math.max(0, Math.floor(ms / 1000));
    var days = Math.floor(total / 86400);
    var h = Math.floor((total % 86400) / 3600);
    var m = Math.floor((total % 3600) / 60);
    var s = total % 60;
    var two = function (n) { return String(n).padStart(2, "0"); };
    return {
      days: days,
      clock: two(h) + ":" + two(m) + ":" + two(s)
    };
  }

  function elapsedDaysOf(ts) {
    return Math.max(0, Math.floor((Date.now() - ts) / 86400000));
  }

  function renderQuit() {
    var statsEl = document.getElementById("quitStats");
    var listEl = document.getElementById("quitList");
    var countEl = document.getElementById("quitCount");
    if (!statsEl || !listEl) return;
    if (quitLoadState.status === "loading" || quitLoadState.status === "error") {
      statsEl.innerHTML = "";
      var stateMsg = el("div", "stats-load-state" + (quitLoadState.status === "error" ? " is-error" : ""),
        quitLoadState.status === "loading" ? "正在加载坚持统计…" : "坚持统计加载失败");
      stateMsg.setAttribute("role", quitLoadState.status === "error" ? "alert" : "status");
      statsEl.appendChild(stateMsg);
      listEl.innerHTML = "";
      if (quitLoadState.status === "loading") {
        listEl.appendChild(buildLoadState("loading", "加载中…", "正在读取坚持数据"));
        if (countEl) countEl.textContent = "加载中…";
      } else {
        listEl.appendChild(buildLoadState("error", "坚持数据加载失败",
          describeFailure(quitLoadState.error, "请稍后重试"), retryQuitLoad));
        if (countEl) countEl.textContent = "加载失败";
      }
      stopQuitTicker();
      return;
    }
    var st = quitCache.stats || {};
    statsEl.innerHTML =
      '<div class="stat">' +
        '<div class="stat-label">进行中</div>' +
        '<div class="stat-value">' + (st.active || 0) + '<span class="unit">个</span></div>' +
        '<div class="stat-delta">开始后持续计时</div>' +
        '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
      '<div class="stat quit-stat-click" id="quitFailStat">' +
        '<div class="stat-label">累计失败</div>' +
        '<div class="stat-value">' + (st.failures || 0) + '<span class="unit">次</span></div>' +
        '<div class="stat-delta">点击查看失败记录</div>' +
        '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>' +
      '<div class="stat quit-stat-click" id="quitDaysStat">' +
        '<div class="stat-label">坚持天数</div>' +
        '<div class="stat-value">' + (st.bestDays || 0) + '<span class="unit">天</span></div>' +
        '<div class="stat-delta">熬下去，成功才配属于你！</div>' +
        '<div class="stat-bar" style="visibility:hidden"><i></i></div></div>';
    var failStat = document.getElementById("quitFailStat");
    if (failStat) failStat.addEventListener("click", openQuitFailures);
    var daysStat = document.getElementById("quitDaysStat");
    if (daysStat) daysStat.addEventListener("click", openQuitDone);
    if (countEl) countEl.textContent = quitCache.habits.length + " 个";

    listEl.innerHTML = "";
    if (!quitCache.habits.length) {
      listEl.appendChild(el("p", "quit-empty", "还没有要戒掉的坏习惯，点右下角「添加任务」开始。"));
      stopQuitTicker();
      return;
    }
    quitCache.habits.forEach(function (h) {
      listEl.appendChild(buildQuitCard(h));
    });
    startQuitTicker();
  }

  function buildQuitCard(h) {
    var started = h.startAt > 0;
    var target = h.targetDays > 0 ? h.targetDays : 0;
    var days = started ? elapsedDaysOf(h.startAt) : 0;
    var reached = target > 0 && days >= target;
    var card = el("article", "task quit-card" + (reached ? " is-done" : ""));
    card.dataset.habitId = h.id;
    card.dataset.id = h.id;

    var head = el("div", "task-head");
    head.appendChild(el("h3", "task-title", h.title));
    var deadline = el("span", "task-deadline");
    if (!target) {
      deadline.textContent = "一直坚持";
    } else if (reached) {
      deadline.textContent = "已达成";
      deadline.classList.add("is-done");
    } else {
      var left = target - days;
      deadline.textContent = "剩 " + left + " 天";
      if (left <= 3) deadline.classList.add("is-urgent");
    }
    head.appendChild(deadline);
    card.appendChild(head);

    var foot = el("div", "task-foot");
    var note = el("span", "task-note");
    if (started) {
      note.appendChild(el("span", "quit-elapsed-text", "已坚持 0 天 00:00:00"));
    } else {
      note.textContent = "还没开始 · 点「开始」后一直计时";
    }
    foot.appendChild(note);

    var actions = el("div", "task-actions");
    var meter = el("div", "task-meter");
    if (target) {
      var ratio = started ? Math.min(1, (Date.now() - h.startAt) / (target * 86400000)) : 0;
      meter.appendChild(makeRing(ratio * 100));
    }
    var count = el("span", "task-count");
    count.appendChild(el("b", null, String(days)));
    if (target) {
      count.appendChild(document.createTextNode(" / " + target + " "));
      count.appendChild(el("em", null, "天"));
    } else {
      count.appendChild(document.createTextNode(" "));
      count.appendChild(el("em", null, "天"));
    }
    meter.appendChild(count);
    actions.appendChild(meter);

    if (!started) {
      var startBtn = el("button", "btn-start", "开始");
      startBtn.type = "button";
      startBtn.addEventListener("click", function () { startQuit(h.id, startBtn); });
      actions.appendChild(startBtn);
    } else if (reached) {
      var reachedBtn = el("button", "btn-start", "已达成");
      reachedBtn.type = "button";
      reachedBtn.disabled = true;
      actions.appendChild(reachedBtn);
    } else {
      var failBtn = el("button", "btn-start btn-start--fail", "我失败了");
      failBtn.type = "button";
      failBtn.addEventListener("click", function () { failQuit(h); });
      actions.appendChild(failBtn);
    }

    var del = el("button", "btn-del");
    del.type = "button";
    del.setAttribute("aria-label", "删除习惯");
    del.innerHTML = SVG.trash;
    del.addEventListener("click", function () { deleteQuit(h); });
    actions.appendChild(del);

    foot.appendChild(actions);
    card.appendChild(foot);
    if (started) refreshQuitElapsed(card, h);
    return card;
  }

  function refreshQuitElapsed(card, h) {
    if (!card || !h.startAt) return;
    var info = elapsedText(Date.now() - h.startAt);
    var text = card.querySelector(".quit-elapsed-text");
    if (text) text.textContent = "已坚持 " + info.days + " 天 " + info.clock;
    var daysEl = card.querySelector(".task-count b");
    if (daysEl) daysEl.textContent = String(info.days);
    var fill = card.querySelector(".ring-fill");
    if (fill && h.targetDays > 0) {
      var ratio = Math.min(1, (Date.now() - h.startAt) / (h.targetDays * 86400000));
      fill.style.strokeDashoffset = CIRC * (1 - ratio);
    }
  }

  function startQuitTicker() {
    stopQuitTicker();
    quitTicker = setInterval(function () {
      if (current !== "quit" || document.hidden) return;
      var needRender = false;
      $all(".quit-card").forEach(function (card) {
        var h = findQuit(card.dataset.habitId);
        if (!h || !h.startAt) return;
        if (h.targetDays > 0 && !card.classList.contains("is-done") && elapsedDaysOf(h.startAt) >= h.targetDays) {
          needRender = true;
          return;
        }
        refreshQuitElapsed(card, h);
      });
      if (needRender) renderQuit();
    }, 1000);
  }

  function stopQuitTicker() {
    if (quitTicker) {
      clearInterval(quitTicker);
      quitTicker = 0;
    }
  }

  function startQuit(id, btn) {
    if (btn) btn.disabled = true;
    apiJson("/api/quit/" + encodeURIComponent(id) + "/start", { method: "POST" })
      .then(function (data) {
        if (data && data.stats) quitCache.stats = data.stats;
        return loadQuit();
      })
      .catch(function (err) {
        if (btn) btn.disabled = false;
        notifyFailure(err, {
          context: "开始坚持失败",
          key: "quit-start",
          retry: function () { startQuit(id, btn); }
        });
      });
  }

  function failQuit(h) {
    openConfirm({
      title: "记录一次失败？",
      text: "会把这当作一次失败，并从现在起重新计时。",
      confirmText: "我失败了",
      danger: true,
      icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 5 6v6c0 4.2 2.9 7.7 7 9 4.1-1.3 7-4.8 7-9V6Z"/><path d="m9 15 6-6"/><path d="m15 15-6-6"/></svg>'
    }, function () {
      apiJson("/api/quit/" + encodeURIComponent(h.id) + "/fail", { method: "POST" })
        .then(function () { return loadQuit(); })
        .catch(function (err) { notifyFailure(err, { context: "记录失败失败", key: "quit-fail" }); });
    });
  }

  function deleteQuit(h) {
    openConfirm({
      title: "删除这个习惯？",
      text: "失败记录会保留，这个习惯的坚持进度会被清除。",
      confirmText: "删除",
      danger: true,
      icon: SVG.trash
    }, function () {
      apiJson("/api/quit/" + encodeURIComponent(h.id), { method: "DELETE" })
        .then(function () { return loadQuit(); })
        .catch(function (err) { notifyFailure(err, { context: "删除习惯失败", key: "quit-delete" }); });
    });
  }

  function fmtFailDay(ts) {
    var d = new Date(ts);
    var two = function (n) { return String(n).padStart(2, "0"); };
    return d.getFullYear() + "." + two(d.getMonth() + 1) + "." + two(d.getDate());
  }

  function openQuitFailures() {
    var modalEl = document.getElementById("quitFailModal");
    var list = document.getElementById("quitFailList");
    if (!modalEl || !list) return;
    list.innerHTML = "";
    if (!quitCache.failures.length) {
      list.appendChild(el("p", "quit-empty", "还没有失败记录，继续保持。"));
    } else {
      quitCache.failures.forEach(function (f) {
        var item = el("div", "quit-fail-item");
        item.appendChild(el("span", "quit-fail-title", f.title));
        item.appendChild(el("span", "quit-fail-meta",
          "坚持 " + f.days + " 天后失败 · " + fmtFailDay(f.failedAt)));
        list.appendChild(item);
      });
    }
    modalEl.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () { modalEl.classList.add("is-open"); });
  }

  function closeQuitFailures() {
    var modalEl = document.getElementById("quitFailModal");
    if (!modalEl) return;
    modalEl.classList.remove("is-open");
    setTimeout(function () {
      if (!modalEl.classList.contains("is-open")) {
        modalEl.hidden = true;
        syncModalOpen();
      }
    }, 320);
    syncModalOpen();
  }

  /* 坚持天数：列出已经达到目标天数的习惯（一直坚持的目标为 0，不参与） */
  function openQuitDone() {
    var modalEl = document.getElementById("quitDoneModal");
    var list = document.getElementById("quitDoneList");
    if (!modalEl || !list) return;
    var reached = quitCache.habits.filter(function (h) {
      return h.targetDays > 0 && h.startAt > 0 && elapsedDaysOf(h.startAt) >= h.targetDays;
    }).sort(function (a, b) { return elapsedDaysOf(b.startAt) - elapsedDaysOf(a.startAt); });
    list.innerHTML = "";
    if (!reached.length) {
      list.appendChild(el("p", "quit-empty", "还没有达到目标天数的习惯，再坚持一下。"));
    } else {
      reached.forEach(function (h) {
        var days = elapsedDaysOf(h.startAt);
        var item = el("div", "quit-fail-item");
        item.appendChild(el("span", "quit-fail-title", h.title));
        item.appendChild(el("span", "quit-fail-meta",
          "目标 " + h.targetDays + " 天 · 已坚持 " + days + " 天"));
        list.appendChild(item);
      });
    }
    modalEl.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () { modalEl.classList.add("is-open"); });
  }

  function closeQuitDone() {
    var modalEl = document.getElementById("quitDoneModal");
    if (!modalEl) return;
    modalEl.classList.remove("is-open");
    setTimeout(function () {
      if (!modalEl.classList.contains("is-open")) {
        modalEl.hidden = true;
        syncModalOpen();
      }
    }, 320);
    syncModalOpen();
  }

  function setQuitMode(mode) {
    quitForeverFlag = mode === "forever";
    $all("#quitMode .quit-mode-opt").forEach(function (b) {
      var on = (b.getAttribute("data-mode") === "forever") === quitForeverFlag;
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    var daysRow = document.getElementById("quitDaysRow");
    var foreverRow = document.getElementById("quitForeverRow");
    if (daysRow) daysRow.classList.toggle("is-hidden", quitForeverFlag);
    if (foreverRow) foreverRow.classList.toggle("is-hidden", !quitForeverFlag);
    var daysInput = document.querySelector('#quitForm input[name="quitDays"]');
    if (daysInput) daysInput.disabled = quitForeverFlag;
  }

  function openQuitModal() {
    var modalEl = document.getElementById("quitModal");
    var form = document.getElementById("quitForm");
    if (!modalEl || !form) return;
    form.reset();
    var daysInput = form.querySelector('input[name="quitDays"]');
    if (daysInput) daysInput.value = "21";
    setQuitMode("days");
    modalEl.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () {
      modalEl.classList.add("is-open");
      var titleInput = form.querySelector('input[name="quitTitle"]');
      if (titleInput) titleInput.focus();
    });
  }

  function closeQuitModal() {
    var modalEl = document.getElementById("quitModal");
    if (!modalEl) return;
    modalEl.classList.remove("is-open");
    setTimeout(function () {
      if (!modalEl.classList.contains("is-open")) {
        modalEl.hidden = true;
        syncModalOpen();
      }
    }, 320);
    syncModalOpen();
  }

  function bindQuit() {
    var modalEl = document.getElementById("quitModal");
    var form = document.getElementById("quitForm");
    var failModal = document.getElementById("quitFailModal");
    var modeEl = document.getElementById("quitMode");

    if (modeEl) {
      modeEl.addEventListener("click", function (e) {
        var opt = e.target.closest(".quit-mode-opt");
        if (opt) setQuitMode(opt.getAttribute("data-mode"));
      });
    }
    var daysInput = form ? form.querySelector('input[name="quitDays"]') : null;
    var bumpDays = function (delta) {
      if (!daysInput) return;
      daysInput.value = String(clamp((parseInt(daysInput.value, 10) || 21) + delta, 1, 3650));
    };
    var minusBtn = document.getElementById("quitDaysMinus");
    var plusBtn = document.getElementById("quitDaysPlus");
    if (minusBtn) minusBtn.addEventListener("click", function () { bumpDays(-1); });
    if (plusBtn) plusBtn.addEventListener("click", function () { bumpDays(1); });
    if (modalEl) {
      modalEl.addEventListener("click", function (e) {
        if (e.target.closest("[data-quit-close]")) {
          e.preventDefault();
          closeQuitModal();
        }
      });
    }
    if (failModal) {
      failModal.addEventListener("click", function (e) {
        if (e.target.closest("[data-quitfail-close]")) {
          e.preventDefault();
          closeQuitFailures();
        }
      });
    }
    var doneModal = document.getElementById("quitDoneModal");
    if (doneModal) {
      doneModal.addEventListener("click", function (e) {
        if (e.target.closest("[data-quitdone-close]")) {
          e.preventDefault();
          closeQuitDone();
        }
      });
    }
    if (form) {
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var titleInput = form.querySelector('input[name="quitTitle"]');
        var title = titleInput ? titleInput.value.trim() : "";
        if (!title) {
          if (titleInput) titleInput.focus();
          return;
        }
        var daysInput = form.querySelector('input[name="quitDays"]');
        var targetDays = quitForeverFlag ? 0 : clamp(parseInt(daysInput && daysInput.value, 10) || 21, 1, 3650);
        var submit = form.querySelector('button[type="submit"]');
        if (submit) submit.disabled = true;
        apiJson("/api/quit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: title, targetDays: targetDays })
        }).then(function (data) {
          if (data && data.stats) quitCache.stats = data.stats;
          closeQuitModal();
          return loadQuit();
        }).catch(function (err) {
          notifyFailure(err, { context: "添加习惯失败", key: "quit-add" });
        }).then(function () {
          if (submit) submit.disabled = false;
        });
      });
    }
  }

  function activateInitial(name) {
    if (!SECTIONS[name]) name = "study";
    current = name;
    document.body.dataset.section = name;
    $all(".nav-item").forEach(function (item) {
      item.classList.toggle("is-active", item.getAttribute("data-section") === name);
    });
    $all(".view").forEach(function (view) {
      view.classList.toggle("is-active", view.getAttribute("data-view") === name);
    });
    bg.setTarget(SECTIONS[name].hue);
    if (name === "today") window.LingToday.open();
    if (name === "hub") window.LingFeatures.open();
    document.dispatchEvent(new CustomEvent("ling:view", {detail:name}));
    if (SECTIONS[name].tasks) renderSection(name);
    if (name === "quit") loadQuit();
    if (name === "todo") renderTodos();
    if (name === "assistant") loadAssistant();
    var addBtn = document.getElementById("addTaskBtn");
    if (addBtn) {
      var addLabel = name === "todo" ? "添加待办" : "添加任务";
      addBtn.classList.toggle("is-hidden", ["today","assistant","hub"].includes(name));
      addBtn.setAttribute("aria-label", addLabel);
      addBtn.title = addLabel;
      var addText = addBtn.querySelector(".btn-addtask-label");
      if (addText) addText.textContent = addLabel;
    }
  }

  document.addEventListener("keydown", function (e) {
    if (document.querySelector("dialog[open]") || (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName))) return;
    if (e.key === "1") switchSection("study");
    else if (e.key === "2") switchSection("exercise");
    else if (e.key === "3") switchSection("reading");
    else if (e.key === "4") switchSection("settings");
  });

  /* ---------- 氛围：光束漂移 + 浮尘 ---------- */
  var bg = (function () {
    var canvas = document.getElementById("bg");
    var ctx = canvas.getContext("2d");
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var W = 0, H = 0;
    var hue = 205, targetHue = 205;
    var streaks = [];
    var motes = [];
    var running = !document.hidden;
    var last = 0;
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function resize() {
      W = window.innerWidth;
      H = window.innerHeight;
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      canvas.style.width = W + "px";
      canvas.style.height = H + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function init() {
      streaks = [];
      for (var i = 0; i < 12; i++) {
        streaks.push({
          y: Math.random(),
          w: 0.25 + Math.random() * 0.55,
          x: Math.random(),
          sp: 0.000018 + Math.random() * 0.000026,
          ph: Math.random() * Math.PI * 2,
          a: 0.016 + Math.random() * 0.028
        });
      }
      motes = [];
      for (var j = 0; j < 22; j++) {
        motes.push({
          x: Math.random() * W,
          y: Math.random() * H,
          r: 0.7 + Math.random() * 1.4,
          vy: 0.08 + Math.random() * 0.18,
          vx: (Math.random() - 0.5) * 0.12,
          a: 0.03 + Math.random() * 0.06,
          tw: Math.random() * Math.PI * 2
        });
      }
    }

    function draw(ts) {
      if (!running) return;
      requestAnimationFrame(draw);
      // 背景漂移很慢，30fps 足够；跳过一半帧可显著降低 CPU / 电量占用
      if (last && ts - last < 32) return;
      var dt = last ? Math.min(ts - last, 64) : 16;
      last = ts;

      var diff = targetHue - hue;
      if (Math.abs(diff) > 180) diff = diff > 0 ? diff - 360 : diff + 360;
      hue += diff * 0.02;

      ctx.clearRect(0, 0, W, H);

      // 水面反光：横向长条光带缓慢漂移
      for (var i = 0; i < streaks.length; i++) {
        var s = streaks[i];
        var cx = ((s.x + Math.sin(ts * s.sp + s.ph) * 0.06) % 1) * W;
        var cy = s.y * H;
        var rx = s.w * W;
        var ry = 26 + 20 * Math.sin(ts * s.sp * 2 + s.ph);
        ctx.save();
        ctx.translate(cx, cy);
        ctx.scale(1, Math.max(0.12, ry / rx));
        var g = ctx.createRadialGradient(0, 0, 0, 0, 0, rx);
        g.addColorStop(0, "hsla(" + hue + ", 60%, 92%, " + s.a + ")");
        g.addColorStop(1, "hsla(" + hue + ", 60%, 92%, 0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(0, 0, rx, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }

      // 浮尘
      for (var k = 0; k < motes.length; k++) {
        var m = motes[k];
        m.y -= m.vy * (dt / 16);
        m.x += m.vx * (dt / 16);
        m.tw += 0.018;
        if (m.y < -8) { m.y = H + 8; m.x = Math.random() * W; }
        if (m.x < -8) m.x = W + 8;
        if (m.x > W + 8) m.x = -8;
        ctx.fillStyle = "hsla(" + hue + ", 30%, 40%, " + (m.a * (0.6 + 0.4 * Math.sin(m.tw))) + ")";
        ctx.beginPath();
        ctx.arc(m.x, m.y, m.r, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    window.addEventListener("resize", function () { resize(); init(); });
    document.addEventListener("visibilitychange", function () {
      running = !document.hidden;
      if (running && !reduce) { last = 0; requestAnimationFrame(draw); }
    });

    resize();
    init();
    if (!reduce) requestAnimationFrame(draw);

    return { setTarget: function (h) { targetHue = h; } };
  })();

  /* ---------- 背景：可选壁纸（暗调 / 亮调） ---------- */
  var BG_KEY = "ridebook.background";          // 暗调背景
  var BG_KEY_LIGHT = "ridebook.background.light"; // 亮调背景
  var THEME_KEY = "ridebook.theme";
  var CUSTOM_BG_KEY = "ridebook.background.custom";
  var CUSTOM_BG_ID = "custom";
  var palettes = {
    dark:   { name: "暗色", tone: "dark" },
    light:  { name: "亮色", tone: "light" },
    grove:  { name: "林间苔影", tone: "dark" },
    dusk:   { name: "暮紫星云", tone: "dark" },
    linen:  { name: "琥珀手札", tone: "light" },
    harbor: { name: "海盐蓝调", tone: "light" }
  };
  var theme = "dark";
  function themeTone() { return palettes[theme].tone; }
  function validTheme(id) { return Object.hasOwn(palettes, id) ? id : "dark"; }
  var customBg = "";
  try { customBg = localStorage.getItem(CUSTOM_BG_KEY) || ""; } catch (err) {}

  var BACKGROUNDS = [
    {
      id: "light-sky", theme: "light", name: "天空系列v1", desc: "亮调 · 雪山霞光",
      thumb: "assets/backgrounds/light-sky/preview.jpg?v=20261220f",
      src: "assets/backgrounds/light-sky/wallpaper.jpg",
      type: "image"
    },
    {
      id: "light-snow-forest", theme: "light", name: "雪林·冬境", desc: "亮调 · 雪原森林",
      thumb: "assets/backgrounds/2211790705/preview.jpg",
      src: "assets/backgrounds/2211790705/wallpaper.jpg",
      type: "image"
    },
    {
      id: "light-saber", theme: "light", name: "吾王美如画", desc: "亮调 · Saber",
      thumb: "assets/backgrounds/2626380607/preview.jpg",
      src: "assets/backgrounds/2626380607/wallpaper.jpg",
      type: "image"
    },
    {
      id: "light-mountain-evening", theme: "light", name: "山晚·三叶", desc: "亮调 · 三叶漫剪",
      thumb: "assets/backgrounds/3272717573/preview.jpg",
      src: "assets/backgrounds/3272717573/wallpaper.jpg",
      type: "image"
    },
    {
      id: "dark-swallower", theme: "dark", name: "杀招 · 暗漩", desc: "暗调 · 静态壁纸",
      thumb: "assets/backgrounds/dark-swallower/preview.jpg",
      src: "assets/backgrounds/dark-swallower/wallpaper.jpg",
      type: "image"
    },
    {
      id: "dark-deep-sea", theme: "dark", name: "深海·她的房间", desc: "暗调 · 画师JW插画",
      thumb: "assets/backgrounds/2035555250/wallpaper.jpg",
      src: "assets/backgrounds/2035555250/wallpaper.jpg",
      type: "image"
    },
    {
      id: "dark-nebula", theme: "dark", name: "旋涡星云", desc: "暗调 · 4K 星云",
      thumb: "assets/backgrounds/3402865802/wallpaper.jpg",
      src: "assets/backgrounds/3402865802/wallpaper.jpg",
      type: "image"
    },
    {
      id: "dark-darth-vader", theme: "dark", name: "黑武士", desc: "暗调 · Star Wars",
      thumb: "assets/backgrounds/2843660311/wallpaper.jpg",
      src: "assets/backgrounds/2843660311/wallpaper.jpg",
      type: "image"
    }
  ];

  var CHECK_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7"/></svg>';

  function customBgPick() {
    return {
      id: CUSTOM_BG_ID, theme: themeTone(), name: "我的背景", desc: "自定义 · 已保存到账号",
      thumb: customBg, src: customBg, words: []
    };
  }

  function currentPicks() {
    var picks = BACKGROUNDS.filter(function (item) { return item.theme === themeTone(); });
    if (customBg) picks.push(customBgPick());
    return picks;
  }

  function buildBgCards() {
    var grid = document.getElementById("bgGrid");
    if (!grid) return;
    grid.innerHTML = "";
    currentPicks().forEach(function (item) {
      var card = document.createElement("button");
      card.type = "button";
      card.className = "bg-card";
      card.setAttribute("data-bg", item.id);
      card.setAttribute("aria-pressed", "false");
      card.innerHTML =
        '<span class="bg-thumb"><img src="' + item.thumb + '" alt="" loading="lazy" />' +
        '<span class="bg-check" aria-hidden="true">' + CHECK_SVG + "</span></span>" +
        '<span class="bg-meta"><span class="bg-name">' + item.name + "</span>" +
        '<span class="bg-desc">' + item.desc + "</span></span>";
      card.addEventListener("click", function () { applyBackground(item.id); });
      grid.appendChild(card);
    });
  }

  /* 自定义背景：压到 1920 宽以内，转 JPEG，控制体积后再保存 */
  function compressImage(file, done, fail) {
    function bad(msg) {
      if (typeof fail === "function") { fail(msg); return; }
      window.alert(msg);
    }
    if (!/^image\//.test(file.type)) {
      bad("请选择图片文件");
      return;
    }
    if (file.size > 12 * 1024 * 1024) {
      bad("图片太大，请选择 12MB 以内的图片");
      return;
    }
    var reader = new FileReader();
    reader.onload = function () {
      var img = new Image();
      img.onload = function () {
        var maxW = 1920;
        var maxH = 1280;
        var scale = Math.min(1, maxW / img.width, maxH / img.height);
        var canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(img.width * scale));
        canvas.height = Math.max(1, Math.round(img.height * scale));
        var ctx = canvas.getContext("2d");
        ctx.fillStyle = "#08090b";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

        var quality = 0.82;
        var out = canvas.toDataURL("image/jpeg", quality);
        while (out.length > 1400000 && quality > 0.46) {
          quality -= 0.1;
          out = canvas.toDataURL("image/jpeg", quality);
        }
        if (out.length > 2900000) {
          bad("图片压缩后仍然过大，请换一张");
          return;
        }
        done(out);
      };
      img.onerror = function () { bad("图片读取失败"); };
      img.src = reader.result;
    };
    reader.onerror = function () { bad("图片读取失败"); };
    reader.readAsDataURL(file);
  }

  /* BMP/TIFF 等其余图片：直接读成 dataURL，不压缩 */
  function readAsBackgroundDataURL(file, done) {
    var isVideo = /^video\//.test(file.type);
    var limit = 15 * 1024 * 1024; // 15MB 原始文件
    var label = isVideo ? "视频" : "图片（GIF/动图）";
    if (file.size > limit) {
      window.alert(label + "太大，请选择 15MB 以内的文件");
      return;
    }
    var reader = new FileReader();
    reader.onload = function () {
      var dataUrl = reader.result;
      if (dataUrl.length > 30000000) {
        window.alert(label + "过大，编码后超出限制，请换一张更小的");
        return;
      }
      done(dataUrl);
    };
    reader.onerror = function () { window.alert(label + "读取失败"); };
    reader.readAsDataURL(file);
  }

  function bindBgUpload() {
    var input = document.getElementById("bgUploadInput");
    var btn = document.getElementById("bgUploadBtn");
    if (!input || !btn || btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", function () { input.click(); });
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      if (!file) return;
      var mimeType = file.type || "";
      var handler;
      if (/^image\/(gif|jpeg|jpg|png|webp)$/.test(mimeType)) {
        handler = compressImage;
      } else if (/^image\//.test(mimeType)) {
        handler = readAsBackgroundDataURL; // bmp/tiff 等不压缩
      } else {
        window.alert("仅支持图片（JPG/PNG/GIF/WEBP）");
        input.value = "";
        return;
      }
      handler(file, function (dataUrl) {
        customBg = dataUrl;
        try { localStorage.setItem(CUSTOM_BG_KEY, dataUrl); } catch (err) {}
        buildBgCards();
        applyBackground(CUSTOM_BG_ID);
        renderSettingsSummaries();
        if (settingsLoaded) {
          saveCustomBackground(dataUrl);
        } else {
          showAppNotice("自定义背景已应用到本机，但账号设置未加载，暂时无法同步到账号", {
            kind: "error",
            key: "custom-bg-settings-not-loaded"
          });
        }
      });
      input.value = ""; // 允许连续选同一个文件
    });
  }

  function saveCustomBackground(dataUrl) {
    apiJson("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ customBg: dataUrl })
    }).catch(function (err) {
      notifyFailure(err, {
        context: "自定义背景保存失败",
        key: "custom-bg-save",
        retry: function () { saveCustomBackground(dataUrl); }
      });
    });
  }

  function markActiveBg(id) {
    $all(".bg-card").forEach(function (card) {
      var on = card.getAttribute("data-bg") === id;
      card.classList.toggle("is-active", on);
      card.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  function applyBackground(id, persist) {
    var pool = currentPicks();
    var pick = pool.filter(function (item) { return item.id === id; })[0] || pool[0];
    var image = document.getElementById("bgImage");
    if (image) {
      image.classList.add("is-on");
      image.innerHTML = "";
      image.style.backgroundImage = "";
      if (pick.type === "web") {
        var iframe = document.createElement("iframe");
        iframe.src = pick.src;
        iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-popups allow-forms allow-modals");
        iframe.setAttribute("referrerpolicy", "no-referrer");
        image.appendChild(iframe);
      } else if (pick.type === "video") {
        var video = document.createElement("video");
        video.src = pick.src;
        video.autoplay = true;
        video.loop = true;
        video.muted = true;
        video.playsInline = true;
        video.setAttribute("preload", "auto");
        image.appendChild(video);
      } else {
        image.style.backgroundImage = 'url("' + pick.src + '")';
      }
    }

    document.body.setAttribute("data-bg", pick.id);
    markActiveBg(pick.id);
    if (persist !== false) {
      var key = pick.theme === "light" ? BG_KEY_LIGHT : BG_KEY;
      try { localStorage.setItem(key, pick.id); } catch (err) {}
      saveUserSettings();
    }
  }

  function setTheme(next, persist) {
    theme = validTheme(next);
    var tone = themeTone();
    document.body.dataset.theme = tone;
    document.body.dataset.palette = theme;
    document.getElementById("bgGroupTitle").textContent = "背景 · " + (tone === "light" ? "亮调" : "暗调");
    var saved = tone === "light" ? settingsState.bgLight : settingsState.bgDark;
    try {
      if (!settingsLoaded) saved = localStorage.getItem(tone === "light" ? BG_KEY_LIGHT : BG_KEY);
      if (persist) localStorage.setItem(THEME_KEY, theme);
    } catch (err) {}
    buildBgCards();
    var picks = currentPicks();
    var pick = picks.find(function (item) { return item.id === saved; }) || picks[0];
    applyBackground(pick.id, false);
    renderSettingsSummaries();
  }

  function initBackgrounds() {
    var saved = settingsState.theme;
    if (!settingsLoaded) {
      try { saved = localStorage.getItem(THEME_KEY); } catch (err) {}
    }
    setTheme(saved, false);
  }

  /* ---------- 通用确认弹窗 ---------- */
  var confirmAction = null;
  var confirmReturn = null;
  var confirmIconDefault = null;

  function openConfirm(opts, onConfirm) {
    var modal = $("#confirmModal");
    if (!modal) {
      if (window.confirm(opts.title + " " + opts.text)) onConfirm();
      return;
    }
    var title = $("#confirmTitle");
    var text = $("#confirmText");
    confirmAction = onConfirm;
    confirmReturn = document.activeElement;
    if (title) title.textContent = opts.title;
    if (text) text.textContent = opts.text;
    var icon = $("#confirmIcon");
    if (icon) {
      if (confirmIconDefault === null) confirmIconDefault = icon.innerHTML;
      icon.innerHTML = opts.icon || confirmIconDefault;
    }
    var okBtn = $("#confirmOk");
    if (okBtn) {
      okBtn.textContent = opts.confirmText || "确认";
      okBtn.classList.toggle("confirm-btn-danger", opts.danger !== false);
    }
    modal.hidden = false;
    requestAnimationFrame(function () { modal.classList.add("is-open"); });
    setTimeout(function () {
      var cancel = $("#confirmCancel");
      if (cancel) cancel.focus();
    }, 80);
  }

  function closeConfirm() {
    var modal = $("#confirmModal");
    if (!modal || modal.hidden) return;
    confirmAction = null;
    modal.classList.remove("is-open");
    setTimeout(function () {
      if (!modal.classList.contains("is-open")) modal.hidden = true;
    }, 240);
    if (confirmReturn && confirmReturn.focus) confirmReturn.focus();
    confirmReturn = null;
  }

  function bindConfirm() {
    var modal = $("#confirmModal");
    if (!modal) return;
    modal.addEventListener("click", function (e) {
      if (e.target.closest("[data-confirm-close]")) closeConfirm();
    });
    var okBtn = $("#confirmOk");
    if (okBtn) {
      okBtn.addEventListener("click", function () {
        var action = confirmAction;
        closeConfirm();
        if (action) action();
      });
    }
    document.addEventListener("keydown", function (e) {
      if (modal.hidden || e.key !== "Escape") return;
      closeConfirm();
    });
  }

  /* ---------- 会话重命名弹窗 ---------- */
  var sessionRenameAction = null;
  var sessionRenameReturn = null;

  function openSessionRename(current, onSave) {
    var modal = $("#renameSessionModal");
    var input = $("#renameSessionInput");
    if (!modal || !input) {
      var v = window.prompt("将会话重命名为：", current);
      if (v !== null) onSave(String(v).trim());
      return;
    }
    input.value = current || "";
    input.classList.remove("is-invalid");
    sessionRenameAction = onSave;
    sessionRenameReturn = document.activeElement;
    modal.hidden = false;
    requestAnimationFrame(function () { modal.classList.add("is-open"); });
    setTimeout(function () { input.focus(); input.select(); }, 80);
  }

  function closeSessionRename() {
    var modal = $("#renameSessionModal");
    if (!modal || modal.hidden) return;
    sessionRenameAction = null;
    modal.classList.remove("is-open");
    setTimeout(function () {
      if (!modal.classList.contains("is-open")) modal.hidden = true;
    }, 240);
    if (sessionRenameReturn && sessionRenameReturn.focus) sessionRenameReturn.focus();
    sessionRenameReturn = null;
  }

  function submitSessionRename() {
    var input = $("#renameSessionInput");
    var label = input ? String(input.value || "").trim() : "";
    if (!label) {
      if (input) {
        input.classList.add("is-invalid");
        input.focus();
        setTimeout(function () { input.classList.remove("is-invalid"); }, 900);
      }
      return;
    }
    var action = sessionRenameAction;
    closeSessionRename();
    if (action) action(label.slice(0, 60));
  }

  function bindSessionRename() {
    var modal = $("#renameSessionModal");
    if (!modal) return;
    modal.addEventListener("click", function (e) {
      if (e.target.closest("[data-rename-close]")) closeSessionRename();
    });
    var ok = $("#renameSessionOk");
    if (ok) ok.addEventListener("click", submitSessionRename);
    var input = $("#renameSessionInput");
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); submitSessionRename(); }
      });
    }
    document.addEventListener("keydown", function (e) {
      if (modal.hidden || e.key !== "Escape") return;
      closeSessionRename();
    });
  }

  /* ---------- AI 教练 ---------- */
  var assistantState = {
    messages: [], seeded: false, busy: false, sessionId: "", restored: false,
    status: "active", sessions: [], sessionsStatus: "idle", sessionsError: null
  };
  // 待发送图片（JPEG data URL）：与当前会话同生命周期，切换/新建会话、发送成功后清空
  var assistantImage = "";
  var assistantVideo = "";
  var ASSISTANT_SID_KEY = "ridebook.assistant.sid";

  function assistantSaveSid(sid) {
    try {
      if (sid) localStorage.setItem(ASSISTANT_SID_KEY, sid);
      else localStorage.removeItem(ASSISTANT_SID_KEY);
    } catch (e) { /* 隐私模式下 localStorage 不可用，忽略 */ }
  }

  function assistantReadSid() {
    try { return localStorage.getItem(ASSISTANT_SID_KEY) || ""; } catch (e) { return ""; }
  }

  function assistantEsc(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function setAssistantHint(text, isError) {
    var hint = $("#assistantHint");
    if (!hint) return;
    hint.hidden = !text;
    hint.textContent = text || "";
    hint.classList.toggle("is-error", !!isError);
  }

  function assistantBubble(role, html) {
    var box = $("#assistantMessages");
    if (!box) return null;
    var wrap = el("div", "assistant-msg" + (role === "user" ? " is-user" : ""));
    wrap.appendChild(el("span", "assistant-who", role === "user" ? "我" : "AI 助手"));
    var body = el("div", "assistant-text");
    body.innerHTML = html;
    wrap.appendChild(body);
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    return wrap;
  }

  function assistantWelcome() {
    if (assistantState.seeded) return;
    assistantState.seeded = true;
    assistantBubble("assistant",
      "我是你的自律教练。可以聊聊目标、问今天的进度，也可以让我直接建任务、改任务。" +
      '<span class="assistant-tip">涉及任务状态的问题，我会先查真实数据再回答。</span>');
  }

  /* ---------- 会话列表：多会话持久保存与切换（「新会话」不再顶掉旧会话） ---------- */
  var assistantSearchTimer = 0;
  var assistantSessionsCursor = { before: "", q: "", hasMore: false };
  function assistantLoadSessions(q, beforeId, append) {
    var url = "/api/ai/sessions";
    var params = [];
    q = String(q || "").trim();
    if (q) params.push("q=" + encodeURIComponent(q));
    if (beforeId) params.push("before_id=" + encodeURIComponent(beforeId));
    params.push("limit=20");
    if (params.length) url += "?" + params.join("&");
    if (!append) {
      assistantState.sessionsStatus = "loading";
      assistantState.sessionsError = null;
      assistantRenderSessions();
    }
    return apiJson(url).then(function (data) {
      var newList = (data && data.sessions) || [];
      if (append) {
        assistantState.sessions = assistantState.sessions.concat(newList);
      } else {
        assistantState.sessions = newList;
      }
      assistantSessionsCursor.hasMore = !!(data && data.hasMore);
      assistantSessionsCursor.before = (data && data.nextBeforeId) || "";
      assistantSessionsCursor.q = q;
      assistantState.sessionsStatus = "ready";
      assistantState.sessionsError = null;
      markLoadOk("sessions");
      assistantRenderSessions();
      assistantRenderSessionsMore();
    }).catch(function (err) {
      if (!append) {
        assistantState.sessions = [];
        assistantSessionsCursor.hasMore = false;
        assistantState.sessionsStatus = "error";
        assistantState.sessionsError = err;
        assistantRenderSessionsMore();
        assistantRenderSessions();
      }
      markLoadFailed("sessions", retryAssistantSessions);
      notifyFailure(err, {
        context: append ? "加载更多会话失败" : "会话列表加载失败",
        key: append ? "sessions-more" : "sessions-load",
        retry: append ? assistantLoadMoreSessions : retryAssistantSessions
      });
    });
  }
  function retryAssistantSessions() {
    if (assistantState.sessionsStatus === "loading") return;
    var search = $("#assistantSessionsSearch");
    assistantLoadSessions(search ? search.value : assistantSessionsCursor.q);
  }
  function assistantLoadMoreSessions() {
    if (!assistantSessionsCursor.hasMore || !assistantSessionsCursor.before) return;
    assistantLoadSessions(assistantSessionsCursor.q, assistantSessionsCursor.before, true);
  }
  function assistantRenderSessionsMore() {
    var panel = $("#assistantSessionsPanel");
    if (!panel) return;
    var existing = panel.querySelector(".assistant-sessions-more");
    if (!assistantSessionsCursor.hasMore) { if (existing) existing.remove(); return; }
    if (existing) return;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "assistant-sessions-more";
    btn.textContent = "加载更多";
    btn.setAttribute("aria-label", "加载更多会话");
    btn.addEventListener("click", function (e) { e.stopPropagation(); assistantLoadMoreSessions(); });
    panel.appendChild(btn);
  }

  function assistantRenderSessions() {
    var list = $("#assistantSessionsList");
    if (!list) return;
    var count = $("#assistantSessionsCount");
    if (count) count.textContent = assistantState.sessions.length ? assistantState.sessions.length + " 条会话" : "";
    var status = assistantState.sessionsStatus;
    var html = "";
    if (status === "loading") {
      html += '<div class="assistant-sessions-loading" role="status">正在加载会话记录…</div>';
    } else if (status === "error") {
      html += '<div class="assistant-sessions-state is-error" role="alert">' +
        '<span class="assistant-sessions-state-text">会话列表加载失败：' +
        assistantEsc(describeFailure(assistantState.sessionsError, "请稍后重试")) + "</span>" +
        '<button type="button" class="assistant-sessions-retry" data-sessions-retry="1">重试</button>' +
        "</div>";
    } else if (!assistantState.sessions.length) {
      html += '<div class="assistant-sessions-empty">还没有会话记录</div>';
      list.innerHTML = html;
      return;
    }
    if (assistantState.sessions.length) {
      html += assistantState.sessions.map(function (s) {
        var ended = s.status === "ended";
        var isCurrent = s.id === assistantState.sessionId;
        var sidEsc = assistantEsc(s.id);
        return '<div class="assistant-session-item' + (ended ? " is-ended" : "") + (isCurrent ? " is-current" : "") +
          '" role="option" aria-selected="' + (isCurrent ? "true" : "false") + '" data-sid="' + sidEsc + '">' +
          '<button type="button" class="assistant-session-main" data-sid="' + sidEsc + '">' +
          '<span class="assistant-session-title">' + assistantEsc(s.title || "新会话") + "</span>" +
          '<span class="assistant-session-meta num">' + assistantEsc(formatShortTime(s.updatedAt)) + " · " + (s.messageCount || 0) + " 条</span>" +
          "</button>" +
          '<span class="assistant-session-badge' + (ended ? " is-ended" : "") + '">' + (ended ? "已结束" : "进行中") + "</span>" +
          '<span class="assistant-session-actions">' +
            (ended ? '<button type="button" class="assistant-session-action" data-action="reopen" data-sid="' + sidEsc + '" title="继续对话" aria-label="继续对话">续</button>' : "") +
            '<button type="button" class="assistant-session-action" data-action="rename" data-sid="' + sidEsc + '" title="重命名" aria-label="重命名">✎</button>' +
            '<button type="button" class="assistant-session-action" data-action="delete" data-sid="' + sidEsc + '" title="删除会话" aria-label="删除会话">✕</button>' +
          "</span>" +
          "</div>";
      }).join("");
    }
    list.innerHTML = html;
  }

  function assistantSessionsToggle(open) {
    var panel = $("#assistantSessionsPanel");
    var btn = $("#assistantSessionsBtn");
    if (!panel || !btn) return;
    var show = open != null ? open : panel.hidden;
    panel.hidden = !show;
    btn.setAttribute("aria-expanded", show ? "true" : "false");
    if (show) {
      assistantRenderSessions();
      assistantLoadSessions();  // 打开时刷新一次
    }
  }

  function assistantUpdateComposer() {
    var input = $("#assistantInput");
    var ended = assistantState.status === "ended";
    if (input) {
      input.placeholder = ended
        ? "该会话已结束，发送消息将开启新会话"
        : "例如：把背单词任务改成每天 40 个，然后切到暗色主题";
    }
  }

  /* 打开历史会话：完整加载消息（含工具行），active 会话可继续发言 */
  function assistantOpenSession(sid, opts) {
    sid = String(sid || "").trim();
    var fallback = !!(opts && opts.fallback);
    if (!sid || assistantState.busy) return Promise.resolve();
    if (sid === assistantState.sessionId) {
      assistantSessionsToggle(false);
      return Promise.resolve();
    }
    return apiJson("/api/ai/session?id=" + encodeURIComponent(sid)).then(function (data) {
      var sess = data && data.session;
      if (!sess) throw new Error("会话不存在");
      assistantRenderSession(sess, data.messages, data);
      assistantSessionsToggle(false);
    }).catch(function (err) {
      // 会话不可用（已删除/换账号）：清掉本地记录
      assistantSaveSid("");
      assistantLoadSessions();
      if (fallback) {
        assistantRestoreLatest();
      } else {
        assistantSessionsToggle(false);
        setAssistantHint((err && err.status === 404) ? "会话不存在或已被删除。" : describeFailure(err, "会话加载失败"), true);
      }
    });
  }

  /* 渲染一个会话：气泡重放 + 工具行 + 输入区状态 + 列表高亮 */
  function assistantRenderSession(sess, messages, raw) {
    assistantState.sessionId = sess.id;
    assistantState.status = sess.status === "ended" ? "ended" : "active";
    assistantState.messages = [];
    clearAssistantImage();  // 切换会话不保留上一个会话的待发图片
    clearAssistantVideo();
    cancelSpeech();  // 切换会话停止朗读
    assistantSaveSid(sess.id);
    var box = $("#assistantMessages");
    if (box) box.innerHTML = "";
    assistantState.seeded = true;  // 历史会话不再补欢迎气泡
    var data = raw || {};
    if (data.truncated) {
      var hint = document.createElement("div");
      hint.className = "assistant-truncated-hint";
      hint.textContent = "仅显示最近 200 条，更早的消息已被折叠";
      if (box) box.appendChild(hint);
    }
    (messages || []).forEach(function (m) {
      // 工具过程行在对应正文之前，与实时对话的顺序一致
      if (m.role === "assistant" && Array.isArray(m.tools)) {
        m.tools.forEach(function (t) { assistantToolRow(t); });
      }
      if ((m.role === "user" || m.role === "assistant") && m.content) {
        assistantState.messages.push({ role: m.role, content: m.content });
        assistantBubble(m.role, assistantFormatReply(m.content));
      }
    });
    assistantRenderSessions();
    assistantUpdateComposer();
    if (assistantState.status === "active") setAssistantHint("");
    else setAssistantHint("该会话已结束，可回看历史；发送消息会自动开启新会话。");
    if (!(messages || []).length) setAssistantHint("这个会话还没有消息记录。");
  }

  function assistantRestoreLatest() {
    // 刷新后恢复最近一次进行中的会话（L1 持久化）
    apiJson("/api/ai/session").then(function (data) {
      markLoadOk("assistantRestore");
      var sess = data && data.session;
      if (!sess) return;
      assistantRenderSession(sess, data.messages, data);
    }).catch(function (err) {
      markLoadFailed("assistantRestore", assistantRestoreLatest);
      notifyFailure(err, {
        context: "会话恢复失败",
        key: "assistant-restore",
        retry: assistantRestoreLatest
      });
    });
  }

  function loadAssistant() {
    assistantWelcome();
    if (assistantState.restored) return;
    assistantState.restored = true;
    assistantLoadSessions();
    // 刷新后停留上次所在会话：localStorage 记住 sessionId，失效则回退最近 active
    var saved = assistantReadSid();
    if (saved) assistantOpenSession(saved, { fallback: true });
    else assistantRestoreLatest();
  }

  function assistantFormatReply(text) {
    return assistantEsc(text).replace(/\n/g, "<br />");
  }

  function refreshAssistantViews() {
    return flushTasks().then(loadTasks).then(function () {
      updateNavCounts();
      if (ORDER.indexOf(current) >= 0) {
        renderSection(current);
      }
      if (current === "account") loadAccountStats();
    });
  }

  function assistantToolName(name) {
    return name === "list_tasks" ? "读取任务"
      : name === "create_task" ? "创建任务"
      : name === "update_task" ? "修改任务"
      : name === "review_stats" ? "复盘统计"
      : name === "search_knowledge" ? "检索知识库"
      : String(name || "");
  }

  function assistantToolRow(data) {
    var box = $("#assistantMessages");
    if (!box) return;
    var ok = !!data.ok;
    var row = el("div", "assistant-tool" + (ok ? "" : " is-fail"));
    row.innerHTML =
      '<span class="assistant-tool-name">' + assistantEsc(assistantToolName(data.name)) + "</span>" +
      '<span class="assistant-tool-args">' + assistantEsc(data.summary || "") + "</span>" +
      '<span class="assistant-tool-state">' + (ok ? "完成" : "失败") + "</span>";
    box.appendChild(row);
    box.scrollTop = box.scrollHeight;
  }

  function sendAssistantMessage(raw) {
    var text = String(raw || "").trim();
    var img = assistantImage || "";
    var vid = assistantVideo || "";
    if ((!text && !img && !vid) || assistantState.busy) return;
    cancelSpeech();  // 新发送先停掉上一段朗读
    var input = $("#assistantInput");
    var send = $("#assistantSend");
    assistantState.messages.push({ role: "user", content: text });
    var userNode = assistantBubble("user", assistantFormatReply(text));
    if (img && userNode) {
      // 缩略图仅本次显示，不写入本地会话历史（历史里是服务端存的「[图片] 原文」）
      var shot = document.createElement("img");
      shot.className = "assistant-bubble-img";
      shot.src = img;
      shot.alt = "已发送的图片";
      userNode.querySelector(".assistant-text").appendChild(shot);
    }
    if (input) {
      input.value = "";
      input.style.height = "auto";
    }
    assistantState.busy = true;
    if (send) {
      send.disabled = true;
      send.textContent = "生成中";
    }
    setAssistantHint("正在思考，可能需要几秒。");
    var pending = assistantBubble("assistant",
      '<span class="assistant-typing"><i></i><i></i><i></i></span>');
    var bubble = null;
    var streamText = "";

    function ensureBubble() {
      if (!bubble) bubble = assistantBubble("assistant", "");
      return bubble;
    }

    function handleEvent(chunk) {
      var event = "";
      var dataLines = [];
      chunk.split("\n").forEach(function (line) {
        if (line.indexOf("event:") === 0) event = line.slice(6).trim();
        else if (line.indexOf("data:") === 0) dataLines.push(line.slice(5).trim());
      });
      if (!dataLines.length) return;
      var data;
      try {
        data = JSON.parse(dataLines.join("\n"));
      } catch (e) {
        return;
      }
      if (event === "meta") {
        assistantState.sessionId = data.sessionId || assistantState.sessionId;
        assistantSaveSid(assistantState.sessionId);
        if (assistantState.status === "ended") {
          // 在已结束会话下发言：coach 自动开启新会话，旧会话保持 ended 不变
          assistantState.status = "active";
          assistantUpdateComposer();
          setAssistantHint("已开启新会话，旧会话仍可在「会话历史」里回看。");
        }
      } else if (event === "delta") {
        var node = ensureBubble();
        streamText += data.text || "";
        if (node) node.querySelector(".assistant-text").innerHTML = assistantFormatReply(streamText);
        var box = $("#assistantMessages");
        if (box) box.scrollTop = box.scrollHeight;
      } else if (event === "tool") {
        // 工具过程行：正文先到就先落定，下一段回复另起气泡
        if (bubble && !streamText) bubble.remove();
        bubble = null;
        streamText = "";
        assistantToolRow(data);
      } else if (event === "done") {
        assistantState.sessionId = data.sessionId || assistantState.sessionId;
        assistantSaveSid(assistantState.sessionId);
        var reply = data.reply || streamText || "";
        if (reply) assistantState.messages.push({ role: "assistant", content: reply });
        if (bubble) {
          bubble.querySelector(".assistant-text").innerHTML = assistantFormatReply(streamText);
        } else if (reply) {
          assistantBubble("assistant", assistantFormatReply(reply));
        }
        setAssistantHint("");
        refreshAssistantViews();
        assistantLoadSessions();  // 新会话落库/标题更新后刷新列表
        if (reply) speakAssistantReply(reply);  // 回复定稿后朗读（含图片识别结果）
        if (img) clearAssistantImage();  // 发送成功才清空待发图片
        if (vid) clearAssistantVideo();
      } else if (event === "error") {
        var failMsg = (data && data.message) || "生成失败，请稍后再试。";
        // 服务端图文失败文案已含「去掉图片」引导，避免重复追加
        if (img && failMsg.indexOf("去掉图片") < 0) failMsg += " 可以先去掉图片，用文字重试。";
        throw new Error(failMsg);
      }
    }

    fetch("/api/ai/coach", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sessionId: assistantState.sessionId || "", message: text, image: img || undefined, video: vid || undefined })
    }).then(function (res) {
      if (!res.ok || !res.body) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          var msg = (data && data.error) || (res.status === 401 ? "登录后才能使用教练助手，请先登录。" : "生成失败，请稍后再试。");
          var err = new Error(msg);
          err.status = res.status;
          throw err;
        });
      }
      if (pending) pending.remove();
      var reader = res.body.getReader();
      var decoder = new TextDecoder("utf-8");
      var buffer = "";
      function pump() {
        return reader.read().then(function (result) {
          if (result.done) return;
          buffer += decoder.decode(result.value, { stream: true });
          var idx;
          while ((idx = buffer.indexOf("\n\n")) >= 0) {
            var chunk = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 2);
            if (chunk.trim()) handleEvent(chunk);
          }
          return pump();
        });
      }
      return pump();
    }).catch(function (err) {
      if (pending) pending.remove();
      if (bubble && !streamText) bubble.remove();
      var msg = err && err.status === 401
        ? "登录后才能使用教练助手，请先登录。"
        : (err && err.status === 503
          ? (err.message || "AI 还没有配置。")
          : describeFailure(err, "生成失败，请稍后再试。"));
      assistantBubble("assistant", '<span class="assistant-error">' + assistantEsc(msg) + "</span>");
      setAssistantHint(msg, true);
    }).then(function () {
      assistantState.busy = false;
      if (send) {
        send.disabled = false;
        send.textContent = "发送";
      }
      if (input) input.focus();
    });
  }

  /* ---------- 语音输入（优先服务端 ASR，未配置时回退浏览器识别） ---------- */
  function initVoiceInput(input, mic, hint) {
    if (!input || !mic) return;
    var Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    var say = typeof hint === "function" ? hint : function () {};
    var useServer = false;
    var rec = null;
    var recording = false;
    var failed = false;
    var baseText = "";
    var recorder = null;
    var chunks = [];
    var stream = null;
    var stopTimer = 0;

    function setRecording(on) {
      recording = on;
      mic.classList.toggle("is-recording", on);
      mic.setAttribute("aria-pressed", on ? "true" : "false");
      mic.setAttribute("aria-label", on ? "停止语音输入" : "语音输入");
      mic.title = on ? "停止语音输入" : "语音输入";
    }

    function stopStream() {
      if (stream) {
        stream.getTracks().forEach(function (t) { t.stop(); });
        stream = null;
      }
    }

    function appendText(text) {
      baseText = input.value.replace(/\s+$/, "");
      if (baseText && /[A-Za-z0-9]$/.test(baseText)) baseText += " ";
      input.value = baseText + text;
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }

    /* 录音（webm/opus）→ 16kHz 单声道 WAV，NLS 一句话识别只接受固定采样率的音频 */
    function encodeWav(pcm, rate) {
      var buf = new ArrayBuffer(44 + pcm.length * 2);
      var view = new DataView(buf);
      var put = function (off, s) { for (var i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
      put(0, "RIFF");
      view.setUint32(4, 36 + pcm.length * 2, true);
      put(8, "WAVE");
      put(12, "fmt ");
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true);
      view.setUint16(22, 1, true);
      view.setUint32(24, rate, true);
      view.setUint32(28, rate * 2, true);
      view.setUint16(32, 2, true);
      view.setUint16(34, 16, true);
      put(36, "data");
      view.setUint32(40, pcm.length * 2, true);
      for (var i = 0, off = 44; i < pcm.length; i++, off += 2) view.setInt16(off, pcm[i], true);
      return new Blob([view], { type: "audio/wav" });
    }

    function toWav(blob) {
      return blob.arrayBuffer().then(function (buf) {
        var AC = window.AudioContext || window.webkitAudioContext;
        var ctx = new AC();
        return ctx.decodeAudioData(buf).then(function (audioBuf) {
          var ch = audioBuf.numberOfChannels;
          var mono = new Float32Array(audioBuf.getChannelData(0));
          for (var c = 1; c < ch; c++) {
            var d = audioBuf.getChannelData(c);
            for (var i = 0; i < d.length; i++) mono[i] += d[i];
          }
          if (ch > 1) for (var k = 0; k < mono.length; k++) mono[k] /= ch;
          var ratio = audioBuf.sampleRate / 16000;
          var outLen = Math.floor(mono.length / ratio);
          var pcm = new Int16Array(outLen);
          for (var j = 0; j < outLen; j++) {
            var v = Math.max(-1, Math.min(1, mono[Math.floor(j * ratio)]));
            pcm[j] = v < 0 ? v * 0x8000 : v * 0x7FFF;
          }
          if (ctx.close) ctx.close();
          return encodeWav(pcm, 16000);
        });
      });
    }

    function uploadAudio(blob) {
      say("正在识别…");
      toWav(blob).then(function (wav) {
        var fd = new FormData();
        fd.append("audio", wav, "voice.wav");
        return fetch("/api/asr", { method: "POST", credentials: "same-origin", body: fd });
      }).then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) throw new Error((data && data.error) || "语音识别失败");
          return data;
        });
      }).then(function (data) {
        var text = String((data && data.text) || "").trim();
        if (!text) { say("没有识别到内容，再说一次试试。", true); return; }
        appendText(text);
        say("");
      }).catch(function (err) {
        say((err && err.message) || "语音识别失败，请改用文字输入。", true);
      });
    }

    function startServerRecord() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof window.MediaRecorder === "undefined") {
        say("当前浏览器不支持录音，请改用文字输入。", true);
        return;
      }
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (s) {
        stream = s;
        chunks = [];
        var mime = "";
        try {
          if (window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {
            mime = "audio/webm;codecs=opus";
          }
        } catch (e) { /* 忽略能力探测异常 */ }
        recorder = mime ? new MediaRecorder(s, { mimeType: mime }) : new MediaRecorder(s);
        recorder.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
        recorder.onstop = function () {
          clearTimeout(stopTimer);
          setRecording(false);
          stopStream();
          var blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          recorder = null;
          uploadAudio(blob);
        };
        recorder.start();
        setRecording(true);
        say("正在录音，再点一次结束（最长 60 秒）。");
        stopTimer = setTimeout(function () {
          if (recorder && recorder.state === "recording") recorder.stop();
        }, 60000);
      }).catch(function (err) {
        stopStream();
        say(err && err.name === "NotAllowedError"
          ? "麦克风没有权限，请在浏览器里允许后重试。"
          : "无法打开麦克风，请检查设备后重试。", true);
      });
    }

    mic.addEventListener("click", function () {
      if (useServer) {
        if (recorder && recorder.state === "recording") {
          try { recorder.stop(); } catch (e) { /* 忽略停止异常 */ }
          return;
        }
        startServerRecord();
        return;
      }
      if (!Rec) {
        say("当前浏览器不支持语音输入，请改用文字。", true);
        return;
      }
      if (recording) {
        try { rec && rec.stop(); } catch (e) { /* 忽略停止异常 */ }
        return;
      }
      rec = new Rec();
      rec.lang = "zh-CN";
      rec.interimResults = true;
      rec.continuous = false;
      // 已有文字时接在后面说，英文单词之间补一个空格
      baseText = input.value.replace(/\s+$/, "");
      if (baseText && /[A-Za-z0-9]$/.test(baseText)) baseText += " ";
      failed = false;

      rec.onstart = function () {
        setRecording(true);
        say("正在听，说完后会自动转成文字。");
      };
      rec.onresult = function (ev) {
        var text = "";
        for (var i = 0; i < ev.results.length; i++) text += ev.results[i][0].transcript;
        input.value = baseText + text;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      };
      rec.onerror = function (ev) {
        failed = true;
        var code = ev && ev.error;
        var msg = "";
        if (code === "not-allowed" || code === "service-not-allowed") {
          msg = "麦克风没有权限，请在浏览器里允许后重试。";
        } else if (code === "no-speech") {
          msg = "没有听到声音，再说一次试试。";
        } else if (code === "audio-capture") {
          msg = "没有检测到麦克风。";
        } else if (code === "network") {
          msg = "浏览器语音识别依赖 Chrome / Edge 的境外云端，当前网络不可用，请改用文字输入。";
        }
        say(msg, !!msg);
      };
      rec.onend = function () {
        setRecording(false);
        rec = null;
        if (!failed) say("");
        input.focus();
      };

      try {
        rec.start();
      } catch (e) {
        rec = null;
        setRecording(false);
        say("语音输入启动失败，请重试。", true);
      }
    });

    // 先探测服务端 ASR：可用就走录音上传，否则保持浏览器识别；两者都没有就隐藏入口
    apiJson("/api/asr").then(function (data) {
      useServer = !!(data && data.enabled);
      if (!useServer && !Rec) mic.hidden = true;
    }).catch(function () {
      if (!Rec) mic.hidden = true;
    });
  }

  /* ---------- 助手图片：选图 / 压缩 / 预览 ---------- */
  function assistantImagePreview(show) {
    var wrap = $("#assistantImgPreview");
    var thumb = $("#assistantImgThumb");
    var btn = $("#assistantImgBtn");
    if (thumb && assistantImage) thumb.src = assistantImage;
    if (wrap) wrap.hidden = !show;
    if (btn) btn.classList.toggle("has-image", !!show);
  }

  function clearAssistantImage() {
    assistantImage = "";
    var input = $("#assistantImgInput");
    if (input) input.value = "";
    var thumb = $("#assistantImgThumb");
    if (thumb) thumb.removeAttribute("src");
    assistantImagePreview(false);
  }

  function initAssistantImage() {
    var btn = $("#assistantImgBtn");
    var input = $("#assistantImgInput");
    var remove = $("#assistantImgRemove");
    if (!btn || !input) return;
    btn.addEventListener("click", function () { input.click(); });
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      input.value = "";  // 允许连续选择同一张图片
      if (!file) return;
      if (!/^image\/(jpeg|png|webp)$/i.test(file.type)) {
        setAssistantHint("仅支持 JPG / PNG / WEBP 图片", true);
        return;
      }
      if (file.size > 5 * 1024 * 1024) {
        setAssistantHint("图片不能超过 5MB，请换一张", true);
        return;
      }
      setAssistantHint("正在处理图片…");
      compressImage(file, function (dataUrl) {
        assistantImage = dataUrl;
        assistantImagePreview(true);
        setAssistantHint("");
      }, function (msg) {
        // 压缩函数与背景上传共用，这里统一换成助手侧的文案
        clearAssistantImage();
        setAssistantHint(String(msg || "").indexOf("读取失败") >= 0
          ? "图片读取失败，请换一张"
          : "图片压缩失败，请换一张或直接用文字提问", true);
      });
    });
    if (remove) remove.addEventListener("click", function () {
      clearAssistantImage();
      setAssistantHint("");
    });
  }

  /* ---------- 助手视频：选片 / 预览 / 发送（V4，仅画面无音轨） ---------- */
  function assistantVideoPreview(show) {
    var wrap = $("#assistantVideoPreview");
    var btn = $("#assistantVideoBtn");
    if (wrap) wrap.hidden = !show;
    if (btn) btn.classList.toggle("has-image", !!show);
    if (!show) { var t = $("#assistantVideoThumb"); if (t) { try { t.pause(); } catch (e) {} } }
  }

  function clearAssistantVideo() {
    assistantVideo = "";
    var input = $("#assistantVideoInput");
    if (input) input.value = "";
    var thumb = $("#assistantVideoThumb");
    if (thumb) { thumb.removeAttribute("src"); if (thumb.load) thumb.load(); }
    assistantVideoPreview(false);
  }

  function initAssistantVideo() {
    var btn = $("#assistantVideoBtn");
    var input = $("#assistantVideoInput");
    var remove = $("#assistantVideoRemove");
    if (!btn || !input) return;
    btn.addEventListener("click", function () { input.click(); });
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      input.value = "";
      if (!file) return;
      if (!/^video\/(mp4|webm|ogg|quicktime)$/i.test(file.type)) { setAssistantHint("仅支持 MP4 / WEBM / OGG / MOV 视频", true); return; }
      if (file.size > 10 * 1024 * 1024) { setAssistantHint("视频不能超过 10MB，请换一段或改用文字", true); return; }
      setAssistantHint("正在读取视频…");
      var reader = new FileReader();
      reader.onload = function () {
        assistantVideo = String(reader.result || "");
        var thumb = $("#assistantVideoThumb");
        if (thumb) thumb.src = assistantVideo;
        assistantVideoPreview(true);
        setAssistantHint("");
      };
      reader.onerror = function () { clearAssistantVideo(); setAssistantHint("视频读取失败，请换一段", true); };
      reader.readAsDataURL(file);
    });
    if (remove) remove.addEventListener("click", function () { clearAssistantVideo(); setAssistantHint(""); });
  }

  /* ---------- 朗读回复（Web Speech Synthesis，纯前端、无后端依赖） ---------- */
  var ASSISTANT_TTS_KEY = "ridebook.tts";
  var assistantTtsOn = true;

  function ttsSupported() {
    return typeof window.speechSynthesis !== "undefined" &&
      typeof window.SpeechSynthesisUtterance === "function";
  }

  // 只取可朗读的纯文本：去掉代码块、链接、 markdown 记号，避免读出符号
  function ttsText(raw) {
    var s = String(raw || "");
    s = s.replace(/```[\s\S]*?```/g, " 代码块已省略。");
    s = s.replace(/`([^`]*)`/g, "$1");
    s = s.replace(/!\[[^\]]*\]\([^)]*\)/g, "");
    s = s.replace(/\[([^\]]*)\]\([^)]*\)/g, "$1");
    s = s.replace(/https?:\/\/\S+/g, "");
    s = s.replace(/[#>*_~|]/g, "");
    s = s.replace(/^[\s\-•]+/gm, "");
    s = s.replace(/\s+/g, " ").trim();
    return s.slice(0, 600);  // 最长读 600 字，避免长清单读太久
  }

  function cancelSpeech() {
    if (!ttsSupported()) return;
    try { window.speechSynthesis.cancel(); } catch (e) { /* 忽略 */ }
  }

  function speakAssistantReply(reply) {
    if (!assistantTtsOn || !ttsSupported()) return;
    var text = ttsText(reply);
    if (!text) return;
    try {
      window.speechSynthesis.cancel();  // 上一段直接停
      var u = new window.SpeechSynthesisUtterance(text);
      u.lang = "zh-CN";
      u.rate = 1;
      window.speechSynthesis.speak(u);
    } catch (e) { /* 朗读失败不影响文字回复 */ }
  }

  function setAssistantTts(on) {
    assistantTtsOn = !!on;
    try { localStorage.setItem(ASSISTANT_TTS_KEY, assistantTtsOn ? "1" : "0"); } catch (e) { /* 忽略 */ }
    var btn = $("#assistantTtsBtn");
    if (btn) {
      btn.classList.toggle("is-on", assistantTtsOn);
      btn.setAttribute("aria-pressed", assistantTtsOn ? "true" : "false");
      btn.title = assistantTtsOn ? "朗读已开启" : "朗读已关闭";
    }
    if (!assistantTtsOn) cancelSpeech();
  }

  function initAssistantTts() {
    var btn = $("#assistantTtsBtn");
    var saved = null;
    try { saved = localStorage.getItem(ASSISTANT_TTS_KEY); } catch (e) { /* 忽略 */ }
    setAssistantTts(saved === null ? true : saved === "1");  // 默认开
    if (!ttsSupported()) {
      if (btn) { btn.disabled = true; btn.title = "当前浏览器不支持朗读"; }
      return;  // 静默降级：文字与图片功能不受影响
    }
    if (btn) btn.addEventListener("click", function () { setAssistantTts(!assistantTtsOn); });
  }

  function initAssistant() {
    var form = $("#assistantForm");
    if (!form) return;
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      sendAssistantMessage($("#assistantInput").value);
    });

    var input = $("#assistantInput");
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendAssistantMessage(input.value);
      }
    });
    input.addEventListener("input", function () {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 140) + "px";
    });
    initVoiceInput(input, $("#assistantMic"), setAssistantHint);
    initAssistantImage();
    initAssistantVideo();
    initAssistantTts();

    var chips = $("#assistantChips");
    if (chips) {
      chips.addEventListener("click", function (e) {
        var chip = e.target.closest("[data-assistant-prompt]");
        if (chip) sendAssistantMessage(chip.getAttribute("data-assistant-prompt"));
      });
    }

    // 结束会话（L3）：生成摘要与档案更新后关闭当前会话；会话保留在列表可回看
    var endBtn = $("#assistantEnd");
    if (endBtn) endBtn.addEventListener("click", function () {
      cancelSpeech();  // 结束会话停止朗读
      if (!assistantState.sessionId) {
        setAssistantHint("当前没有进行中的会话。");
        return;
      }
      if (assistantState.status === "ended") {
        setAssistantHint("该会话已经是结束状态。");
        return;
      }
      var sid = assistantState.sessionId;
      // 保留 sessionId：结束后仍可回看该会话，输入区提示已结束
      setAssistantHint("正在收尾会话，生成摘要…");
      apiJson("/api/ai/session/end", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sessionId: sid })
      }).then(function () {
        assistantState.status = "ended";
        assistantUpdateComposer();
        assistantLoadSessions();
        setAssistantHint("会话已结束，要点已存入长期记忆；发送下一条消息会自动开启新会话。");
      }).catch(function (err) {
        setAssistantHint(describeFailure(err, "结束会话失败"), true);
      });
    });

    // 新会话：真正新建——只清空当前视图，不动任何旧会话的状态与数据
    var newBtn = $("#assistantNew");
    if (newBtn) newBtn.addEventListener("click", function () {
      if (assistantState.busy) return;
      assistantState.sessionId = "";
      assistantState.status = "active";
      assistantState.messages = [];
      clearAssistantImage();  // 新建会话清空待发图片
      clearAssistantVideo();
      cancelSpeech();  // 新建会话停止朗读
      assistantSaveSid("");
      var box = $("#assistantMessages");
      if (box) box.innerHTML = "";
      assistantState.seeded = false;
      assistantWelcome();
      assistantRenderSessions();
      assistantUpdateComposer();
      setAssistantHint("已开始新会话，旧会话仍保留在「会话历史」里。");
      assistantLoadSessions();
    });

    // 会话历史面板：开关 / 选择 / 外点关闭 / Esc 关闭
    var sessionsBtn = $("#assistantSessionsBtn");
    if (sessionsBtn) {
      sessionsBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        assistantSessionsToggle();
      });
      document.addEventListener("click", function (e) {
        var panel = $("#assistantSessionsPanel");
        if (!panel || panel.hidden) return;
        if (e.target.closest("#assistantSessionsWrap")) return;
        assistantSessionsToggle(false);
      });
      document.addEventListener("keydown", function (e) {
        if (e.key !== "Escape") return;
        var panel = $("#assistantSessionsPanel");
        if (panel && !panel.hidden) assistantSessionsToggle(false);
      });
    }
    var sessionsList = $("#assistantSessionsList");
    if (sessionsList) {
      sessionsList.addEventListener("click", function (e) {
        if (e.target.closest("[data-sessions-retry]")) {
          e.preventDefault();
          e.stopPropagation();
          retryAssistantSessions();
          return;
        }
        var actionBtn = e.target.closest("[data-action]");
        if (actionBtn) {
          e.stopPropagation();
          var sid = actionBtn.getAttribute("data-sid");
          var action = actionBtn.getAttribute("data-action");
          if (!sid) return;
          if (action === "delete") assistantDeleteSession(sid);
          else if (action === "rename") assistantRenameSession(sid);
          else if (action === "reopen") assistantReopenSession(sid);
          return;
        }
        var mainBtn = e.target.closest(".assistant-session-main");
        if (mainBtn) {
          assistantOpenSession(mainBtn.getAttribute("data-sid"));
          return;
        }
      });
    }
    var searchBox = $("#assistantSessionsSearch");
    if (searchBox) {
      searchBox.addEventListener("input", function () {
        clearTimeout(assistantSearchTimer);
        assistantSearchTimer = setTimeout(function () {
          assistantLoadSessions(searchBox.value);
        }, 220);
      });
    }
  }

  function assistantDeleteSession(sid) {
    var sess = (assistantState.sessions || []).filter(function (s) { return s.id === sid; })[0];
    var label = (sess && sess.title) ? sess.title : "该会话";
    openConfirm({
      title: "删除这个会话？",
      text: "「" + label + "」的全部消息会被移除，删除后不可恢复。",
      confirmText: "删除会话",
      danger: true
    }, function () {
      apiJson("/api/ai/sessions/" + encodeURIComponent(sid), { method: "DELETE" }).then(function () {
        // 如果删的是当前会话，清掉当前视图
        if (assistantState.sessionId === sid) {
          assistantState.sessionId = "";
          assistantState.status = "active";
          assistantState.messages = [];
          assistantSaveSid("");
          var box = $("#assistantMessages");
          if (box) box.innerHTML = "";
          assistantState.seeded = false;
          assistantWelcome();
          assistantUpdateComposer();
        }
        var search = searchBox = $("#assistantSessionsSearch");
        assistantLoadSessions(search ? search.value : "");
      }).catch(function (err) {
        setAssistantHint(describeFailure(err, "删除失败"), true);
      });
    });
  }

  function assistantRenameSession(sid) {
    var sess = (assistantState.sessions || []).filter(function (s) { return s.id === sid; })[0];
    var current = sess ? (sess.title || "") : "";
    openSessionRename(current, function (label) {
      apiJson("/api/ai/sessions/" + encodeURIComponent(sid), {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: label })
      }).then(function () {
        var search = $("#assistantSessionsSearch");
        assistantLoadSessions(search ? search.value : "");
      }).catch(function (err) {
        setAssistantHint(describeFailure(err, "重命名失败"), true);
      });
    });
  }

  function assistantReopenSession(sid) {
    apiJson("/api/ai/sessions/" + encodeURIComponent(sid) + "/reopen", {
      method: "PUT"
    }).then(function (data) {
      var sess = data && data.session;
      if (!sess) return;
      // 载入完整消息历史到当前视图
      return apiJson("/api/ai/session?id=" + encodeURIComponent(sid)).then(function (data2) {
        assistantRenderSession(data2.session, data2.messages, data2);
        var search = $("#assistantSessionsSearch");
        assistantLoadSessions(search ? search.value : "");
        setAssistantHint("会话已恢复，可继续对话。");
      });
    }).catch(function (err) {
      setAssistantHint(describeFailure(err, "恢复失败"), true);
    });
  }


  /* ---------- 短时间格式（AI 会话列表使用） ---------- */
  function formatShortTime(ts) {
    var d = new Date(Number(ts));
    if (isNaN(d.getTime())) return "";
    var hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    if (d.toDateString() === new Date().toDateString()) return hm;
    return (d.getMonth() + 1) + "-" + d.getDate() + " " + hm;
  }


  /* ---------- 修改密码 ---------- */
  function bindPasswordForm() {
    var form = document.getElementById("passwordForm");
    if (!form) return;
    var msg = document.getElementById("passwordMsg");
    var submit = document.getElementById("passwordSubmit");

    var modal = document.getElementById("passwordModal");
    var opener = document.getElementById("openPassword");
    function closePassword() {
      modal.classList.remove("is-open");
      modal.hidden = true;
      form.reset();
      msg.hidden = true;
      syncModalOpen();
      opener.focus();
    }
    opener.addEventListener("click", function () {
      modal.hidden = false;
      modal.classList.add("is-open");
      syncModalOpen();
      document.getElementById("pwdOld").focus();
    });
    modal.querySelectorAll("[data-password-close]").forEach(function (el) {
      el.addEventListener("click", closePassword);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !modal.hidden) closePassword();
    });

    function show(text, isOk) {
      if (!msg) return;
      msg.textContent = text || "";
      msg.hidden = !text;
      msg.classList.toggle("is-ok", !!isOk);
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var oldInput = document.getElementById("pwdOld");
      var newInput = document.getElementById("pwdNew");
      var confirmInput = document.getElementById("pwdConfirm");
      var oldPassword = oldInput ? oldInput.value : "";
      var newPassword = newInput ? newInput.value : "";
      var confirmPassword = confirmInput ? confirmInput.value : "";
      if (!oldPassword) { show("请输入当前密码"); return; }
      if (newPassword.length < 8 || newPassword.length > 64) { show("密码长度需为 8 到 64 位"); return; }
      if (/^\d+$/.test(newPassword)) { show("密码不能全是数字"); return; }
      if (newPassword !== confirmPassword) { show("两次输入的密码不一致"); return; }
      if (submit) submit.disabled = true;
      apiJson("/api/account/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          oldPassword: oldPassword,
          newPassword: newPassword,
          confirmPassword: confirmPassword
        })
      }).then(function () {
        form.reset();
        show("密码已更新，下次登录请用新密码", true);
      }).catch(function (err) {
        show(describeFailure(err, "修改密码失败"));
      }).then(function () {
        if (submit) submit.disabled = false;
      });
    });
  }

  /* ---------- 待办清单 ---------- */
  var todosCache = [];
  var todoFilter = "active";
  var todoEditingId = "";
  var todoDate = "";
  var todoSubtasks = [];
  // 子待办展开状态：默认展开，收起后记住（重新渲染不丢）
  var todoSubtaskOpen = {};
  var todoSaving = false;

  function normalizeTodo(raw) {
    var t = raw || {};
    return {
      id: String(t.id || ""),
      title: String(t.title || ""),
      date: /^\d{4}-\d{2}-\d{2}$/.test(t.date || "") ? t.date : "",
      time: /^([01]\d|2[0-3]):[0-5]\d$/.test(t.time || "") ? t.time : "",
      duration: Math.max(0, Math.min(1440, Number(t.duration) || 0)),
      repeat: ["none", "daily", "weekly", "monthly"].indexOf(t.repeat) >= 0 ? t.repeat : "none",
      priority: ["none", "high", "medium", "low"].indexOf(t.priority) >= 0 ? t.priority : "none",
      category: ["yellow", "green", "blue", "purple", "red"].indexOf(t.category) >= 0 ? t.category : "yellow",
      location: String(t.location || ""),
      subtasks: Array.isArray(t.subtasks) ? t.subtasks.map(function (s, i) {
        return { id: String(s.id || ("s" + i)), text: String(s.text || ""), done: !!s.done };
      }).filter(function (s) { return s.text; }) : [],
      done: !!t.done,
      completedAt: Number(t.completedAt) || 0,
      createdAt: Number(t.createdAt) || 0,
      updatedAt: Number(t.updatedAt) || 0,
      sort: Number(t.sort) || 0
    };
  }

  function loadTodos() {
    todosLoadState.status = "loading";
    todosLoadState.error = null;
    if (inited && current === "todo") renderTodos();
    return apiJson("/api/todos").then(function (data) {
      todosCache = (Array.isArray(data.todos) ? data.todos : []).map(normalizeTodo);
      todosLoadState.status = "ready";
      todosLoadState.error = null;
      markLoadOk("todos");
      if (current === "todo") renderTodos();
      updateNavCounts();
    }).catch(function (err) {
      // 保留已有缓存，失败时展示失败态与重试，不把空列表当成加载成功
      todosLoadState.status = "error";
      todosLoadState.error = err;
      markLoadFailed("todos", retryTodosLoad);
      notifyFailure(err, { context: "待办加载失败", key: "todos-load", retry: retryTodosLoad });
      if (current === "todo") renderTodos();
    });
  }

  function retryTodosLoad() {
    if (todosLoadState.status === "loading") return;
    loadTodos().then(function () {
      if (todosLoadState.status !== "ready") return;
      if (current === "todo") renderTodos();
      updateNavCounts();
    });
  }

  function todoDateText(t) {
    if (!t.date) return "无日期";
    var today = isoDay(new Date());
    if (t.date === today) return "今天";
    if (t.date === isoDayAdd(today, 1)) return "明天";
    if (t.date === isoDayAdd(today, -1)) return "昨天";
    var parts = t.date.split("-");
    return Number(parts[1]) + "月" + Number(parts[2]) + "日";
  }

  function todoRepeatText(value) {
    return { daily: "每天", weekly: "每周", monthly: "每月" }[value] || "";
  }

  /* 待办日期：可为空；折叠行摘要 + 日期按钮文案同步 */
  function syncTodoDateUI() {
    var form = $("#todoForm");
    var input = form ? form.elements.namedItem("date") : null;
    if (input) input.value = todoDate || "";
    var text = todoDate ? todoDateText({ date: todoDate }) : "未设置";
    var label = $("#todoDateLabel");
    if (label) {
      label.textContent = text;
      label.classList.toggle("is-empty", !todoDate);
    }
    var sum = $("#todoDateSummary");
    if (sum) sum.textContent = text;
  }

  function setTodoDateOpen(open) {
    var group = $("#todoDateGroup");
    var body = $("#todoDateBody");
    var toggle = $("#todoDateToggle");
    if (!group || !body || !toggle) return;
    group.classList.toggle("is-open", !!open);
    body.hidden = !open;
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  }

  /* 待办固定按优先级分组：高 → 中 → 低 → 无；组内按拖动后的 sort 排列 */
  var TODO_PRIORITY_RANK = { high: 0, medium: 1, low: 2, none: 3 };
  function todoRank(t) {
    var r = TODO_PRIORITY_RANK[t.priority];
    return r === undefined ? 3 : r;
  }

  function todoCompare(a, b) {
    var ra = todoRank(a), rb = todoRank(b);
    if (ra !== rb) return ra - rb;
    var sa = sortVal(a), sb = sortVal(b);
    if (sa !== sb) return sa - sb;
    if (!!a.done !== !!b.done) return a.done ? 1 : -1;
    if (a.done && b.done) return (b.completedAt || b.updatedAt) - (a.completedAt || a.updatedAt);
    if (a.date && b.date && a.date !== b.date) return a.date < b.date ? -1 : 1;
    if (a.date !== b.date) return a.date ? -1 : 1;
    return (b.createdAt || 0) - (a.createdAt || 0);
  }

  /* 拖动重排待办：可见卡片按拖动后的顺序落位，再按优先级稳定排序归组 */
  function reorderTodos(ids) {
    var byId = {};
    todosCache.forEach(function (t) { byId[t.id] = t; });
    var ordered = todosCache.slice().sort(todoCompare);
    var visible = {};
    ids.forEach(function (id) { if (byId[id]) visible[id] = true; });
    var next = [];
    var k = 0;
    ordered.forEach(function (t) {
      if (!visible[t.id]) { next.push(t); return; }
      while (k < ids.length && !byId[ids[k]]) k++;
      next.push(k < ids.length ? byId[ids[k++]] : t);
    });
    // 稳定排序：跨优先级拖动不会打散分组，只会落回同组末尾
    next.sort(function (a, b) { return todoRank(a) - todoRank(b); });
    next.forEach(function (t, i) { t.sort = i; });
    renderTodos();
    saveTodoOrder(next);
  }

  var todoOrderTimer = 0;
  function saveTodoOrder(list) {
    clearTimeout(todoOrderTimer);
    var ids = list.map(function (t) { return t.id; });
    todoOrderTimer = setTimeout(function () {
      apiJson("/api/todos/order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: ids })
      }).catch(function (err) {
        notifyFailure(err, {
          context: "待办排序保存失败",
          key: "todos-order",
          retry: function () { saveTodoOrder(todosCache.slice().sort(todoCompare)); }
        });
      });
    }, 300);
  }

  function showTodoNotice(text) {
    if (!text) return;
    showAppNotice(text, { kind: "info", key: "todo-notice", duration: 2800 });
  }

  function buildTodoCard(t) {
    var card = el("article", "todo-card" + (t.done ? " is-done" : ""));
    card.dataset.category = t.category;
    card.dataset.todoId = t.id;
    card.dataset.id = t.id;

    var check = el("button", "todo-check");
    check.type = "button";
    check.dataset.todoToggle = t.id;
    check.setAttribute("aria-label", t.done ? "恢复待办「" + t.title + "」" : "完成待办「" + t.title + "」");
    check.setAttribute("aria-pressed", t.done ? "true" : "false");
    check.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 12 4 4 8-9"/></svg>';

    var main = el("button", "todo-card-main");
    main.type = "button";
    // 点击卡片主体 = 完成 / 恢复该待办；编辑走右侧「编辑」按钮
    main.dataset.todoToggle = t.id;
    main.dataset.sortSurface = "1";
    main.setAttribute("aria-label", t.done ? "恢复待办「" + t.title + "」" : "完成待办「" + t.title + "」");
    var title = el("span", "todo-card-title", t.title);
    main.appendChild(title);
    var meta = el("span", "todo-card-meta");
    var dateBit = el("span", "todo-meta-date" + (t.date && t.date < isoDay(new Date()) && !t.done ? " is-overdue" : ""), todoDateText(t));
    meta.appendChild(dateBit);
    var repeat = todoRepeatText(t.repeat);
    if (repeat) meta.appendChild(el("span", "", repeat));
    if (t.location) meta.appendChild(el("span", "todo-meta-location", t.location));
    if (t.priority !== "none") {
      var priorities = { high: "高优先级", medium: "中优先级", low: "低优先级" };
      meta.appendChild(el("span", "todo-priority is-" + t.priority, priorities[t.priority]));
    }
    main.appendChild(meta);

    card.appendChild(check);
    card.appendChild(main);

    var side = el("div", "todo-card-side");
    if (!t.done && t.date && t.date <= isoDay(new Date())) {
      var rescheduleBtn = el("button", "todo-reschedule-btn", "挪到明天");
      rescheduleBtn.type = "button";
      rescheduleBtn.dataset.todoReschedule = t.id;
      rescheduleBtn.setAttribute("aria-label", "将待办「" + t.title + "」挪到明天");
      side.appendChild(rescheduleBtn);
    }
    if (t.subtasks.length) {
      // 子待办：右侧「数量 + 箭头」控制展开/收起，展开后左对齐到标题下方
      var subsOpen = todoSubtaskOpen[t.id] !== false;
      var subsToggle = el("button", "todo-subs-toggle");
      subsToggle.type = "button";
      subsToggle.dataset.todoSubsToggle = t.id;
      subsToggle.setAttribute("aria-expanded", subsOpen ? "true" : "false");
      subsToggle.setAttribute("aria-label", (subsOpen ? "收起" : "展开") + "「" + t.title + "」的子待办");
      subsToggle.appendChild(el("span", "todo-subs-count", String(t.subtasks.length)));
      subsToggle.insertAdjacentHTML("beforeend",
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 15 6-6 6 6"/></svg>');
      side.appendChild(subsToggle);
    }

    // 与学习任务卡片同款编辑 / 删除按钮：只有点它们才进入编辑或删除
    var editBtn = el("button", "btn-edit todo-edit-btn");
    editBtn.type = "button";
    editBtn.dataset.todoEdit = t.id;
    editBtn.setAttribute("aria-label", "编辑待办「" + t.title + "」");
    editBtn.innerHTML = SVG.edit + "<span>编辑</span>";
    side.appendChild(editBtn);
    if (!t.done) {
      var convert = el("button","btn-edit task-link-btn","转任务");
      convert.type="button";
      convert.addEventListener("click",function () { window.LingRecords.convert(t); });
      side.appendChild(convert);
    }

    var delBtn = el("button", "btn-del todo-del-btn");
    delBtn.type = "button";
    delBtn.dataset.todoDel = t.id;
    delBtn.setAttribute("aria-label", "删除待办「" + t.title + "」");
    delBtn.innerHTML = SVG.trash;
    side.appendChild(delBtn);

    card.appendChild(side);

    if (t.subtasks.length) {
      var subsBox = el("div", "todo-card-subs");
      subsBox.hidden = !subsOpen;
      var subList = el("div", "todo-card-subtask-list");
      t.subtasks.forEach(function (s, index) {
        var btn = el("button", "todo-inline-subtask" + (s.done ? " is-done" : ""));
        btn.type = "button";
        btn.dataset.todoSubtaskToggle = t.id;
        btn.dataset.subtaskIndex = String(index);
        btn.setAttribute("aria-pressed", s.done ? "true" : "false");
        btn.appendChild(el("span", "todo-inline-subtask-text", s.text));
        subList.appendChild(btn);
      });
      subsBox.appendChild(subList);
      card.appendChild(subsBox);
    }
    return card;
  }

  /* 待办顶部三格统计：复用学习页 .stats / .stat 的结构与样式 */
  function renderTodoStats() {
    var wrap = $('[data-stats="todo"]');
    if (!wrap) return;
    if (todosLoadState.status === "loading" || todosLoadState.status === "error") {
      var stateMsg = el("div", "stats-load-state" + (todosLoadState.status === "error" ? " is-error" : ""),
        todosLoadState.status === "loading" ? "加载中…" : "待办统计加载失败");
      stateMsg.setAttribute("role", todosLoadState.status === "error" ? "alert" : "status");
      wrap.innerHTML = "";
      wrap.appendChild(stateMsg);
      return;
    }
    var today = isoDay(new Date());
    var active = todosCache.filter(function (t) { return !t.done; }).length;
    var todayCount = todosCache.filter(function (t) { return !t.done && t.date === today; }).length;
    var done = todosCache.filter(function (t) { return t.done; }).length;
    var total = todosCache.length;
    var donePct = total ? Math.round(done / total * 100) : 0;
    var hiddenBar = '<div class="stat-bar" style="visibility:hidden"><i></i></div>';
    function card(filter, label, value, delta, barHtml) {
      var on = todoFilter === filter;
      return '<div class="stat' + (on ? ' is-filter' : '') + '" data-todo-stat="' + filter + '" role="button" tabindex="0">' +
        '<div class="stat-label">' + label + '</div>' +
        '<div class="stat-value">' + value + '<span class="unit">项</span></div>' +
        '<div class="stat-delta">' + delta + '</div>' + barHtml + '</div>';
    }
    wrap.innerHTML =
      card("active", "进行中", active, "共 " + total + " 条待办", hiddenBar) +
      card("today", "今日待办", todayCount, todayCount ? "今天到期 " + todayCount + " 项" : "今天没有待办", hiddenBar) +
      card("done", "已完成", done, donePct + "% 的待办完成", '<div class="stat-bar"><i style="width:' + donePct + '%"></i></div>');
  }

  /* 顶部方框切换待办筛选 */
  function setTodoFilter(next) {
    if (!next || todoFilter === next) return;
    todoFilter = next;
    renderTodos();
  }

  function renderTodos() {
    var list = $("#todoList");
    if (!list) return;
    var empty = $("#todoEmpty");
    if (todosLoadState.status === "loading" || todosLoadState.status === "error") {
      list.innerHTML = "";
      if (todosLoadState.status === "loading") {
        list.appendChild(buildLoadState("loading", "加载中…", "正在读取待办"));
      } else {
        list.appendChild(buildLoadState("error", "待办加载失败",
          describeFailure(todosLoadState.error, "请稍后重试"), retryTodosLoad));
      }
      if (empty) empty.hidden = true;
      renderTodoStats();
      updateNavCounts();
      return;
    }
    var query = String(($("#todoSearch") || {}).value || "").trim().toLowerCase();
    var today = isoDay(new Date());
    var filtered = todosCache.filter(function (t) {
      if (todoFilter === "active" && t.done) return false;
      if (todoFilter === "done" && !t.done) return false;
      if (todoFilter === "today" && (t.done || t.date !== today)) return false;
      if (!query) return true;
      return (t.title + " " + t.location + " " + t.subtasks.map(function (s) { return s.text; }).join(" ")).toLowerCase().indexOf(query) >= 0;
    }).sort(todoCompare);

    list.innerHTML = "";
    filtered.forEach(function (t) { list.appendChild(buildTodoCard(t)); });
    if (empty) {
      empty.hidden = filtered.length > 0;
      var title = empty.querySelector("strong");
      var hint = empty.querySelector("span:last-child");
      if (title) title.textContent = query ? "没有匹配的待办" : (todoFilter === "done" ? "还没有已完成待办" : (todoFilter === "today" ? "今天没有待办" : "清单还是空的"));
      if (hint) hint.textContent = query ? "换个关键词试试" : (todoFilter === "active" ? "点右上角「添加待办」，写下第一件要做的事" : "完成的事会在这里留下痕迹");
    }
    renderTodoStats();
    updateNavCounts();
  }

  /* 下拉框：自绘浮层，替代原生 option 列表 */
  var TODO_SELECT_META = {
    repeat: { none: "一次性待办", daily: "每天", weekly: "每周", monthly: "每月" },
    priority: { none: "无", high: "高", medium: "中", low: "低" },
    category: { yellow: "黄色", green: "绿色", blue: "蓝色", purple: "紫色", red: "红色" }
  };
  var todoSelectValues = { repeat: "none", priority: "none", category: "yellow" };

  function setTodoSelect(field, value) {
    var host = $('[data-todo-select="' + field + '"]');
    var meta = TODO_SELECT_META[field];
    if (!host || !meta) return;
    if (!Object.prototype.hasOwnProperty.call(meta, value)) value = Object.keys(meta)[0];
    todoSelectValues[field] = value;
    var input = host.querySelector('input[type="hidden"]');
    if (input) input.value = value;
    var text = host.querySelector("[data-todo-select-text]");
    if (text) text.textContent = meta[value];
    $all('[role="option"]', host).forEach(function (li) {
      var on = li.getAttribute("data-value") === value;
      li.classList.toggle("is-selected", on);
      li.setAttribute("aria-selected", on ? "true" : "false");
    });
    if (field === "category") {
      var dot = $("#todoCategoryDot");
      if (dot) dot.dataset.category = value;
    }
  }

  function closeTodoSelect(focusBack) {
    var host = $(".todo-field-select.is-open");
    if (!host) return;
    var menu = host.querySelector(".todo-select-menu");
    var trigger = host.querySelector(".todo-select-trigger");
    host.classList.remove("is-open", "is-up");
    if (menu) menu.hidden = true;
    if (trigger) {
      trigger.setAttribute("aria-expanded", "false");
      if (focusBack) trigger.focus();
    }
  }

  function openTodoSelect(field, focusSelected) {
    closeTodoSelect();
    var host = $('[data-todo-select="' + field + '"]');
    if (!host) return;
    var menu = host.querySelector(".todo-select-menu");
    var trigger = host.querySelector(".todo-select-trigger");
    if (!menu || !trigger) return;
    host.classList.add("is-open");
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    // 下方空间不足时向上展开，避免被面板底部裁切
    var body = $("#todoModal .sheet-body");
    var hostRect = host.getBoundingClientRect();
    var menuRect = menu.getBoundingClientRect();
    var limit = body ? body.getBoundingClientRect().bottom : window.innerHeight - 12;
    if (hostRect.bottom + menuRect.height + 12 > limit) host.classList.add("is-up");
    if (focusSelected) {
      var items = $all('[role="option"]', host);
      items.forEach(function (li) { li.tabIndex = -1; });
      var current = items.filter(function (li) { return li.getAttribute("aria-selected") === "true"; })[0] || items[0];
      if (current) current.focus();
    }
  }

  function renderTodoSubtaskEditor() {
    var box = $("#todoSubtaskEditor");
    if (!box) return;
    box.innerHTML = "";
    todoSubtasks.forEach(function (s, index) {
      var row = el("div", "todo-subtask-edit-row" + (s.done ? " is-done" : ""));
      var toggle = el("button", "todo-subtask-edit-check");
      toggle.type = "button";
      toggle.dataset.todoSubCheck = String(index);
      toggle.setAttribute("aria-label", s.done ? "恢复子待办" : "完成子待办");
      toggle.setAttribute("aria-pressed", s.done ? "true" : "false");
      toggle.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m6 12 4 4 8-9"/></svg>';
      var input = el("input", "todo-subtask-edit-input");
      input.type = "text";
      input.maxLength = 120;
      input.placeholder = "子待办 " + (index + 1);
      input.value = s.text;
      input.dataset.todoSubInput = String(index);
      var remove = el("button", "todo-subtask-edit-remove", "×");
      remove.type = "button";
      remove.dataset.todoSubRemove = String(index);
      remove.setAttribute("aria-label", "删除子待办");
      row.appendChild(toggle); row.appendChild(input); row.appendChild(remove);
      box.appendChild(row);
    });
    var count = $("#todoSubtaskCount");
    if (count) count.textContent = String(todoSubtasks.length);
  }

  function openTodoModal(todo) {
    var modal = $("#todoModal");
    var form = $("#todoForm");
    if (!modal || !form) return;
    var t = todo ? normalizeTodo(todo) : null;
    todoEditingId = t ? t.id : "";
    form.elements.namedItem("title").value = t ? t.title : "";
    todoDate = t ? t.date : "";
    setTodoSelect("repeat", t ? t.repeat : "none");
    setTodoSelect("priority", t ? t.priority : "none");
    setTodoSelect("category", t ? t.category : "yellow");
    form.elements.namedItem("location").value = t ? t.location : "";
    todoSubtasks = t ? t.subtasks.map(function (s) { return { id: s.id, text: s.text, done: s.done }; }) : [];
    syncTodoDateUI();
    setTodoDateOpen(false);
    closeTodoSelect();
    renderTodoSubtaskEditor();
    $("#todoModalTitle").textContent = t ? "编辑待办" : "新建待办";
    $("#todoSubmitBtn").textContent = t ? "保存修改" : "创建待办";
    $("#todoDeleteBtn").hidden = !t;
    modal.hidden = false;
    syncModalOpen();
    requestAnimationFrame(function () {
      modal.classList.add("is-open");
      form.elements.namedItem("title").focus();
    });
  }

  function closeTodoModal() {
    var modal = $("#todoModal");
    if (!modal || modal.hidden) return;
    closeTodoSelect();
    modal.classList.remove("is-open");
    setTimeout(function () {
      if (!modal.classList.contains("is-open")) {
        modal.hidden = true;
        syncModalOpen();
      }
    }, 300);
    syncModalOpen();
  }

  function saveTodoFromForm() {
    var form = $("#todoForm");
    if (!form || todoSaving) return;
    var title = form.elements.namedItem("title").value.trim();
    if (!title) {
      form.elements.namedItem("title").focus();
      form.elements.namedItem("title").style.borderColor = "var(--warn)";
      setTimeout(function () { form.elements.namedItem("title").style.borderColor = ""; }, 900);
      return;
    }
    var payload = {
      title: title,
      date: todoDate,
      repeat: form.elements.namedItem("repeat").value,
      priority: form.elements.namedItem("priority").value,
      category: form.elements.namedItem("category").value,
      location: form.elements.namedItem("location").value.trim(),
      subtasks: todoSubtasks.filter(function (s) { return s.text.trim(); })
    };
    todoSaving = true;
    $("#todoSubmitBtn").disabled = true;
    var editing = !!todoEditingId;
    apiJson(editing ? "/api/todos/" + encodeURIComponent(todoEditingId) : "/api/todos", {
      method: editing ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (data) {
      var saved = normalizeTodo(data.todo);
      if (editing) {
        todosCache = todosCache.map(function (t) { return t.id === saved.id ? saved : t; });
      } else {
        todosCache.push(saved);
      }
      closeTodoModal();
      renderTodos();
    }).catch(function (err) {
      notifyFailure(err, { context: "保存待办失败", key: "todo-save" });
    }).then(function () {
      todoSaving = false;
      $("#todoSubmitBtn").disabled = false;
    });
  }

  function initTodos() {
    var modal = $("#todoModal");
    var form = $("#todoForm");
    if (!modal || !form) return;
    form.addEventListener("submit", function (e) { e.preventDefault(); saveTodoFromForm(); });
    modal.addEventListener("click", function (e) {
      if (e.target.closest("[data-todo-close]")) { e.preventDefault(); closeTodoModal(); return; }
      var trigger = e.target.closest(".todo-select-trigger");
      if (trigger) {
        var host = trigger.closest("[data-todo-select]");
        if (host.classList.contains("is-open")) closeTodoSelect();
        else openTodoSelect(host.getAttribute("data-todo-select"));
        return;
      }
      var option = e.target.closest('.todo-select-menu [role="option"]');
      if (option) {
        var field = option.closest("[data-todo-select]").getAttribute("data-todo-select");
        setTodoSelect(field, option.getAttribute("data-value"));
        closeTodoSelect(true);
      }
    });
    modal.addEventListener("keydown", function (e) {
      var trigger = e.target.closest(".todo-select-trigger");
      if (trigger && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        e.preventDefault();
        openTodoSelect(trigger.closest("[data-todo-select]").getAttribute("data-todo-select"), true);
        return;
      }
      var host = $(".todo-field-select.is-open");
      if (!host) return;
      var items = $all('[role="option"]', host);
      if (!items.length) return;
      var index = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeTodoSelect(true); return; }
      if (e.key === "Tab") { closeTodoSelect(); return; }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        var dir = e.key === "ArrowDown" ? 1 : -1;
        items[(index + dir + items.length) % items.length].focus();
      } else if (e.key === "Home") {
        e.preventDefault();
        items[0].focus();
      } else if (e.key === "End") {
        e.preventDefault();
        items[items.length - 1].focus();
      } else if (e.key === "Enter" || e.key === " ") {
        if (index >= 0) {
          e.preventDefault();
          setTodoSelect(host.getAttribute("data-todo-select"), items[index].getAttribute("data-value"));
          closeTodoSelect(true);
        }
      }
    });
    $("#todoDateToggle").addEventListener("click", function () {
      setTodoDateOpen($("#todoDateBody").hidden);
    });
    $("#todoDateBtn").addEventListener("click", function () {
      openDatePicker("todoDate");
    });
    $("#todoSubtaskAdd").addEventListener("click", function () {
      if (todoSubtasks.length >= 20) { showTodoNotice("子待办最多 20 条"); return; }
      todoSubtasks.push({ id: uid(), text: "", done: false });
      renderTodoSubtaskEditor();
      var inputs = $all("[data-todo-sub-input]", $("#todoSubtaskEditor"));
      if (inputs.length) inputs[inputs.length - 1].focus();
    });
    $("#todoSubtaskEditor").addEventListener("input", function (e) {
      var index = e.target.dataset ? e.target.dataset.todoSubInput : undefined;
      if (index !== undefined && todoSubtasks[Number(index)]) todoSubtasks[Number(index)].text = e.target.value;
    });
    $("#todoSubtaskEditor").addEventListener("click", function (e) {
      var check = e.target.closest("[data-todo-sub-check]");
      var remove = e.target.closest("[data-todo-sub-remove]");
      if (check) {
        var i = Number(check.getAttribute("data-todo-sub-check"));
        if (todoSubtasks[i]) todoSubtasks[i].done = !todoSubtasks[i].done;
        renderTodoSubtaskEditor();
      } else if (remove) {
        todoSubtasks.splice(Number(remove.getAttribute("data-todo-sub-remove")), 1);
        renderTodoSubtaskEditor();
      }
    });
    $("#todoDeleteBtn").addEventListener("click", function () {      var id = todoEditingId;
      var target = todosCache.filter(function (t) { return t.id === id; })[0];
      if (!target) return;
      openConfirm({ title: "删除这个待办？", text: "「" + target.title + "」将被移除，无法恢复。", confirmText: "删除待办", danger: true }, function () {
        apiJson("/api/todos/" + encodeURIComponent(id), { method: "DELETE" }).then(function () {
          todosCache = todosCache.filter(function (t) { return t.id !== id; });
          closeTodoModal();
          renderTodos();
        }).catch(function (err) { notifyFailure(err, { context: "删除待办失败", key: "todo-delete" }); });
      });
    });
    $("#todoList").addEventListener("click", function (e) {
      var reschedule = e.target.closest("[data-todo-reschedule]");
      var toggle = e.target.closest("[data-todo-toggle]");
      var edit = e.target.closest("[data-todo-edit]");
      var subToggle = e.target.closest("[data-todo-subtask-toggle]");
      var subsToggle = e.target.closest("[data-todo-subs-toggle]");
      var delBtn = e.target.closest("[data-todo-del]");
      // 点卡片空白处（非按钮）同样视为完成 / 恢复该待办
      if (!toggle && !edit && !subToggle && !subsToggle && !delBtn) {
        var cardBox = e.target.closest(".todo-card");
        if (cardBox && !e.target.closest("button, a, summary")) {
          toggle = cardBox.querySelector("[data-todo-toggle]");
        }
      }
      if (reschedule) {
        var rescheduleId = reschedule.getAttribute("data-todo-reschedule");
        var rescheduleTarget = todosCache.filter(function (t) { return t.id === rescheduleId; })[0];
        if (!rescheduleTarget || rescheduleTarget.done) return;
        reschedule.disabled = true;
        apiJson("/api/todos/" + encodeURIComponent(rescheduleId), {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ date: isoDayAdd(isoDay(new Date()), 1) })
        }).then(function (data) {
          var saved = normalizeTodo(data.todo);
          todosCache = todosCache.map(function (t) { return t.id === rescheduleId ? saved : t; });
          renderTodos();
          showTodoNotice("已挪到明天");
        }).catch(function (err) {
          reschedule.disabled = false;
          notifyFailure(err, { context: "调整待办日期失败", key: "todo-reschedule" });
        });
      } else if (toggle) {
        var id = toggle.getAttribute("data-todo-toggle");
        var target = todosCache.filter(function (t) { return t.id === id; })[0];
        if (!target) return;
        toggle.disabled = true;
        apiJson("/api/todos/" + encodeURIComponent(id), {
          method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ done: !target.done })
        }).then(function (data) {
          var saved = normalizeTodo(data.todo);
          todosCache = todosCache.map(function (t) { return t.id === id ? saved : t; });
          renderTodos();
          if (data.advanced) showTodoNotice("已完成，下次：" + todoDateText(saved));
        }).catch(function (err) {
          toggle.disabled = false;
          notifyFailure(err, { context: "更新待办失败", key: "todo-update" });
        });
      } else if (subToggle) {
        var sid = subToggle.getAttribute("data-todo-subtask-toggle");
        var index = Number(subToggle.getAttribute("data-subtask-index"));
        var parent = todosCache.filter(function (t) { return t.id === sid; })[0];
        if (!parent || !parent.subtasks[index]) return;
        var next = parent.subtasks.map(function (s) { return { id: s.id, text: s.text, done: s.done }; });
        next[index].done = !next[index].done;
        apiJson("/api/todos/" + encodeURIComponent(sid), {
          method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ subtasks: next })
        }).then(function (data) {
          var saved = normalizeTodo(data.todo);
          todosCache = todosCache.map(function (t) { return t.id === sid ? saved : t; });
          renderTodos();
        }).catch(function (err) { notifyFailure(err, { context: "更新待办失败", key: "todo-update" }); });
      } else if (subsToggle) {
        var subsId = subsToggle.getAttribute("data-todo-subs-toggle");
        var subsCard = subsToggle.closest(".todo-card");
        var subsBox = subsCard ? subsCard.querySelector(".todo-card-subs") : null;
        if (!subsBox) return;
        var willOpen = subsBox.hidden;
        subsBox.hidden = !willOpen;
        todoSubtaskOpen[subsId] = willOpen;
        subsToggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
        subsToggle.setAttribute("aria-label", (willOpen ? "收起" : "展开") + "子待办");
      } else if (edit) {
        var editId = edit.getAttribute("data-todo-edit");
        openTodoModal(todosCache.filter(function (t) { return t.id === editId; })[0]);
      } else if (delBtn) {
        var delId = delBtn.getAttribute("data-todo-del");
        var delTarget = todosCache.filter(function (t) { return t.id === delId; })[0];
        if (!delTarget) return;
        openConfirm({
          title: "删除这个待办？",
          text: "「" + delTarget.title + "」将从列表中移除，无法恢复。",
          confirmText: "删除待办",
          danger: true
        }, function () {
          apiJson("/api/todos/" + encodeURIComponent(delId), { method: "DELETE" }).then(function () {
            todosCache = todosCache.filter(function (t) { return t.id !== delId; });
            renderTodos();
          }).catch(function (err) { notifyFailure(err, { context: "删除待办失败", key: "todo-delete" }); });
        });
      }
    });
    $("#todoSearch").addEventListener("input", renderTodos);
    var statsBox = $('[data-stats="todo"]');
    if (statsBox) {
      statsBox.addEventListener("click", function (e) {
        var card = e.target.closest("[data-todo-stat]");
        if (card) setTodoFilter(card.getAttribute("data-todo-stat"));
      });
      statsBox.addEventListener("keydown", function (e) {
        if (e.key !== "Enter" && e.key !== " ") return;
        var card = e.target.closest("[data-todo-stat]");
        if (!card) return;
        e.preventDefault();
        setTodoFilter(card.getAttribute("data-todo-stat"));
      });
    }
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !modal.hidden) closeTodoModal();
    });
    // 在捕获阶段处理，避免弹窗内部拦截点击后菜单仍保持打开。
    function closeSelectOutside(e) {
      var open = document.querySelector(".todo-field-select.is-open");
      if (open && !open.contains(e.target)) closeTodoSelect();
    }
    document.addEventListener("pointerdown", closeSelectOutside, true);
    document.addEventListener("focusin", closeSelectOutside, true);
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || !document.querySelector(".todo-field-select.is-open")) return;
      e.preventDefault();
      e.stopPropagation();
      closeTodoSelect(true);
    }, true);
    window.addEventListener("blur", function () { closeTodoSelect(); });
  }

  /* ---------- 启动 ---------- */
  var inited = false;
  var adjustmentTarget = null;
  function openAdjustment(section, id) {
    var task = getTasks(section).find(function (t) { return t.id === id; });
    if (!task) return;
    adjustmentTarget = { section: section, id: id };
    var dialog = document.getElementById("adjustmentDialog");
    var form = document.getElementById("adjustmentForm");
    form.reset();
    syncStyledSelect(form.elements.kind);
    form.elements.day.dataset.min = task.startDate || isoDay(new Date(task.createdAt));
    form.elements.day.value = [isoDayAdd(isoDay(new Date()), -1), form.elements.day.dataset.min].sort().pop();
    document.getElementById("adjustmentDateLabel").textContent = form.elements.day.value.replace(/-/g, ".");
    form.elements.count.max = String(task.perDay || 1);
    form.elements.count.value = String(task.perDay || 1);
    document.getElementById("adjustmentCountField").style.display = "";
    document.getElementById("adjustmentMinutesField").style.display = section === "study" ? "" : "none";
    document.getElementById("adjustmentTitle").textContent = task.title;
    document.getElementById("adjustmentMessage").textContent = "达到每日次数后累计一天。修改已有调整可先撤销再填写。";
    var history = document.getElementById("adjustmentHistory");
    history.replaceChildren();
    (task.adjustments || []).slice().sort(function (a, b) { return b.day.localeCompare(a.day); }).forEach(function (a) {
      var row = el("div", "sheet-row");
      row.appendChild(el("span", "sheet-label", a.day + " · " + (a.kind === "leave" ? "请假" : "补签 " + a.count + " 次") + " · " + a.note));
      var undo = el("button", "btn-ghost", "撤销");
      undo.type = "button";
      undo.addEventListener("click", function () { submitAdjustment(a.day, "undo", ""); });
      row.appendChild(undo);
      history.appendChild(row);
    });
    if (!dialog.open) dialog.showModal();
  }
  function submitAdjustment(day, kind, note, count, minutes) {
    if (!adjustmentTarget) return;
    var target = adjustmentTarget;
    var message = document.getElementById("adjustmentMessage");
    message.textContent = "正在保存…";
    var dialog = document.getElementById("adjustmentDialog");
    dialog.inert = true;
    saveTaskSection(target.section).then(function () {
      return apiJson("/api/tasks/" + target.section + "/" + encodeURIComponent(target.id) + "/adjustment", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ day: day, kind: kind, note: note, count: count || 1, minutes: minutes || 0 })
      });
    }).then(function () {
      dialog.close();
      return loadTasks();
    }).then(function () {
      if (tasksLoadState.status === "ready") renderSection(target.section);
    }).catch(function (err) { message.textContent = err.message || "保存失败"; })
      .finally(function () { dialog.inert = false; });
  }
  function bindAdjustments() {
    var form = document.getElementById("adjustmentForm");
    document.getElementById("adjustmentDateBtn").addEventListener("click", function () {
      document.getElementById("adjustmentDialog").close();
      openDatePicker("adjustmentDate");
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      submitAdjustment(form.elements.day.value, form.elements.kind.value, form.elements.note.value.trim(),
        Number(form.elements.count.value), Number(form.elements.minutes.value));
    });
    form.elements.kind.addEventListener("change", function () {
      var leave = form.elements.kind.value === "leave";
      document.getElementById("adjustmentCountField").style.display = leave ? "none" : "";
      if (adjustmentTarget && adjustmentTarget.section === "study")
        document.getElementById("adjustmentMinutesField").style.display = leave ? "none" : "";
    });
    document.getElementById("adjustmentClose").addEventListener("click", function () {
      document.getElementById("adjustmentDialog").close();
    });
    document.getElementById("adjustmentCancel").addEventListener("click", function () {
      document.getElementById("adjustmentDialog").close();
    });
  }
  function initReminders() {
    var enabled = document.getElementById("reminderEnabled");
    var time = document.getElementById("reminderTime");
    var deadline = document.getElementById("reminderDeadline");
    var start = document.getElementById("quietStart");
    var end = document.getElementById("quietEnd");
    var status = document.getElementById("reminderStatus");
    var key = "ling-reminders-" + (currentUid || "guest");
    var prefs = { enabled: false, time: "20:00", deadline: true, start: "22:00", end: "08:00", sent: {} };
    try { Object.assign(prefs, JSON.parse(localStorage.getItem(key) || "{}")); } catch (e) {}
    function persist() {
      try { localStorage.setItem(key, JSON.stringify(prefs)); } catch (e) {}
    }
    function display() {
      enabled.checked = !!prefs.enabled;
      time.value = prefs.time;
      deadline.checked = !!prefs.deadline;
      start.value = prefs.start;
      end.value = prefs.end;
      status.textContent = "页面保持打开时发送提醒，浏览器通知需要授权。";
      if (!("Notification" in window)) status.textContent = "当前浏览器不支持系统通知，仍可显示页面内提醒。";
      else if (Notification.permission === "denied") status.textContent = "浏览器已禁用通知，请在网站权限中开启。页面内提醒仍可使用。";
    }
    enabled.addEventListener("change", function () {
      prefs.enabled = enabled.checked;
      persist();
      if (prefs.enabled && "Notification" in window && Notification.permission === "default") {
        Notification.requestPermission().then(display).catch(display);
      } else display();
    });
    [[time, "time"], [deadline, "deadline"], [start, "start"], [end, "end"]].forEach(function (pair) {
      pair[0].addEventListener("change", function () {
        if (pair[0].type === "time" && !pair[0].value) { display(); return; }
        prefs[pair[1]] = pair[0].type === "checkbox" ? pair[0].checked : pair[0].value;
        persist();
      });
    });
    function check() {
      if (!prefs.enabled || !currentUid) return;
      var now = new Date(), day = isoDay(now);
      var clock = String(now.getHours()).padStart(2, "0") + ":" + String(now.getMinutes()).padStart(2, "0");
      var quiet = prefs.start === prefs.end ? false : prefs.start < prefs.end ?
        clock >= prefs.start && clock < prefs.end : clock >= prefs.start || clock < prefs.end;
      if (quiet) return;
      if (prefs.sent.day !== day) prefs.sent = { day: day };
      var pending = [], due = [];
      ORDER.forEach(function (section) {
        getTasks(section).forEach(function (task) {
          var t = norm(task);
          if (t.done >= t.days) return;
          if (taskScheduledOn(task, day) && !isDoneToday(task)) pending.push(t.title);
          if (t.endDate === day && !prefs.sent["due-" + t.id]) due.push(t);
        });
      });
      function announce(message) {
        showAppNotice(message, { kind: "info", duration: 7000 });
        if ("Notification" in window && Notification.permission === "granted") {
          try { new Notification("凌时提醒", { body: message }); } catch (e) {}
        }
      }
      if (clock >= prefs.time && !prefs.sent.daily) {
        prefs.sent.daily = true;
        if (pending.length) announce("今日还有 " + pending.length + " 项任务待完成。");
      }
      if (prefs.deadline && due.length) {
        due.forEach(function (t) { prefs.sent["due-" + t.id] = true; });
        announce("今天到期 " + due.length + " 项：" + due.map(function (t) { return t.title; }).join("、"));
      }
      persist();
    }
    display();
    check();
    setInterval(check, 60000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) check(); });
  }
  var styledOpen = null;
  function syncStyledSelect(select) {
    if (!select || !select._styledSelect) return;
    var ui = select._styledSelect;
    ui.value.textContent = select.options[select.selectedIndex] ? select.options[select.selectedIndex].textContent : "";
    Array.prototype.forEach.call(ui.menu.children, function (item) {
      item.setAttribute("aria-selected", item.dataset.value === select.value ? "true" : "false");
    });
  }
  function closeStyledSelect(focusBack) {
    if (!styledOpen) return;
    var ui = styledOpen;
    styledOpen = null;
    if (ui.menu.hidePopover) {
      try { ui.menu.hidePopover(); } catch (e) {}
    }
    ui.menu.classList.remove("is-open");
    ui.trigger.setAttribute("aria-expanded", "false");
    if (focusBack) ui.trigger.focus({ preventScroll: true });
  }
  function initStyledSelects() {
    document.querySelectorAll('#repeatField select, #adjustmentForm select').forEach(function (select, index) {
      var host = document.createElement("span");
      host.className = "styled-select";
      select.parentNode.insertBefore(host, select);
      host.appendChild(select);
      select.hidden = true;
      select.classList.add("styled-select-native");
      var trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "styled-select-trigger";
      trigger.setAttribute("aria-haspopup", "listbox");
      trigger.setAttribute("aria-expanded", "false");
      var value = document.createElement("span");
      trigger.appendChild(value);
      var arrow = document.createElement("span");
      arrow.className = "styled-select-arrow";
      arrow.setAttribute("aria-hidden", "true");
      trigger.appendChild(arrow);
      host.appendChild(trigger);
      var menu = document.createElement("div");
      menu.className = "styled-select-menu";
      menu.id = "styledSelectMenu" + index;
      menu.setAttribute("role", "listbox");
      menu.setAttribute("popover", "manual");
      trigger.setAttribute("aria-controls", menu.id);
      host.appendChild(menu);
      var ui = { host: host, trigger: trigger, menu: menu, value: value, select: select };
      select._styledSelect = ui;
      Array.prototype.forEach.call(select.options, function (option) {
        var item = document.createElement("button");
        item.type = "button";
        item.className = "styled-select-option";
        item.setAttribute("role", "option");
        item.dataset.value = option.value;
        item.textContent = option.textContent;
        item.disabled = option.disabled;
        item.addEventListener("click", function (e) {
          e.preventDefault();
          var changed = select.value !== item.dataset.value;
          select.value = item.dataset.value;
          syncStyledSelect(select);
          closeStyledSelect(true);
          if (changed) select.dispatchEvent(new Event("change", { bubbles: true }));
        });
        menu.appendChild(item);
      });
      function open() {
        closeStyledSelect();
        styledOpen = ui;
        syncStyledSelect(select);
        var rect = trigger.getBoundingClientRect();
        menu.style.width = Math.max(150, rect.width) + "px";
        menu.classList.add("is-open");
        if (menu.showPopover) menu.showPopover();
        var height = menu.getBoundingClientRect().height;
        var top = rect.bottom + 6;
        if (top + height > window.innerHeight - 8) top = Math.max(8, rect.top - height - 6);
        menu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - menu.offsetWidth - 8)) + "px";
        menu.style.top = top + "px";
        trigger.setAttribute("aria-expanded", "true");
        var current = menu.querySelector('[aria-selected="true"]') || menu.firstElementChild;
        if (current) current.focus({ preventScroll: true });
      }
      trigger.addEventListener("click", function (e) {
        e.preventDefault();
        if (styledOpen === ui) closeStyledSelect();
        else open();
      });
      trigger.addEventListener("keydown", function (e) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(); }
      });
      menu.addEventListener("keydown", function (e) {
        var items = Array.from(menu.querySelectorAll("button:not(:disabled)"));
        var i = items.indexOf(document.activeElement);
        if (e.key === "Tab") { closeStyledSelect(true); return; }
        if (["ArrowDown", "ArrowUp", "Home", "End"].indexOf(e.key) < 0) return;
        e.preventDefault();
        var next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 :
          (i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        if (items[next]) items[next].focus({ preventScroll: true });
      });
      select.addEventListener("change", function () { syncStyledSelect(select); });
      syncStyledSelect(select);
    });
    function outside(e) {
      if (styledOpen && !styledOpen.host.contains(e.target)) closeStyledSelect();
    }
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("focusin", outside, true);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && styledOpen) {
        e.preventDefault(); e.stopPropagation(); closeStyledSelect(true);
      }
    }, true);
    document.addEventListener("scroll", function (e) {
      if (styledOpen && !styledOpen.menu.contains(e.target)) closeStyledSelect();
    }, true);
    window.addEventListener("resize", function () { closeStyledSelect(); });
    window.addEventListener("blur", function () { closeStyledSelect(); });
    document.addEventListener("close", function () { closeStyledSelect(); }, true);
  }
  function init() {
    if (inited) return;
    inited = true;
    clearBootLoading();
    restoreTimers();   // 任务已加载完，先把上次未结束的计时恢复成 paused
    applyNavOrder();
    bindTaskModal();
    bindAdjustments();
    initStyledSelects();
    initReminders();
    bindDatePicker();
    bindTimerModal();
    bindQuit();
    bindNav();
    bindAccount();
    bindStudyCheckinPanel();
    bindSectCalPanels();
    bindStudyListScrollbar();
    bindSectionListScrollbars();
    bindStatFilters();
    bindEyeToggles();
    initTaskSorting();
    initBackgrounds();
    bindConfirm();
    bindSessionRename();
    initAssistant();
    initSettings();
    initTodos();
    bindPasswordForm();
    var bootSection = "";
    try { bootSection = new URLSearchParams(location.search).get("section") || ""; } catch (e) { bootSection = ""; }
    if (!SECTIONS[bootSection] || navHidden.indexOf(bootSection) >= 0) bootSection = navOrder[0] || "study";
    activateInitial(bootSection);
    updateNavCounts();
    var act = $(".nav-item.is-active");
    if (act) moveIndicator(act);
  }

  function boot(user) {
    renderLevels(null);
    currentUid = String((user && (user.id || user.userId || user.uid)) || "");
    var hasUser = !!user;
    tasksLoadState.status = hasUser ? "loading" : "ready";
    tasksLoadState.error = null;
    todosLoadState.status = hasUser ? "loading" : "ready";
    todosLoadState.error = null;
    if (hasUser) showBootLoading();
    var tasks = hasUser ? loadTasks() : Promise.resolve();
    var todos = hasUser ? loadTodos() : Promise.resolve();
    var settings = loadUserSettings();
    Promise.all([tasks, todos, settings])
      .then(function () { init(); if (hasUser && window.LingCoach) window.LingCoach.start(); })
      .catch(function () { init(); });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setupConnectivity);
  } else {
    setupConnectivity();
  }

  window.ridebookBoot = boot;

  if (!window.RidebookAuth) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", function () { boot(null); });
    } else {
      boot(null);
    }
  }
})();
