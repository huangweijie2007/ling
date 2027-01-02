/* 成长中心 */
(function () {
  "use strict";
  var tab = "overview", year = new Date().getFullYear();
  var tabs = [{ id: "overview", name: "数据中心" }, { id: "backup", name: "备份恢复" }];
  var renderers = {};
  var content = function () { return document.getElementById("featureContent"); };
  var status = function (s) { document.getElementById("featureStatus").textContent = s || ""; };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };
  async function api(path, body) {
    var res = await fetch("/api/features/" + path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    });
    var data = await res.json();
    if (!res.ok) throw new Error(data.error || "操作失败");
    return data;
  }
  function card(title, desc, inner) {
    return '<section class="feature-card"><header><h2>' + esc(title) + '</h2><p>' + esc(desc) + '</p></header>' + inner + '</section>';
  }
  function download(name, data) {
    var url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    var a = document.createElement("a"); a.href = url; a.download = name; a.click();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  async function overview() {
    var data = await api("overview?year=" + year);
    var days = data.days, totals = { study: 0, exercise: 0, reading: 0, minutes: 0, pages: 0 };
    Object.keys(days).forEach(function (k) {
      Object.keys(totals).forEach(function (s) { totals[s] += days[k][s] || 0; });
    });
    var metrics = [["学习天数", totals.study], ["锻炼天数", totals.exercise], ["阅读天数", totals.reading],
      ["学习分钟", totals.minutes], ["阅读页数", totals.pages]];
    var tiles = '<div class="feature-metrics">' + metrics.map(function (m) {
      return '<div><small>' + m[0] + '</small><strong>' + m[1] + '</strong></div>';
    }).join("") + '</div>';
    var start = new Date(year, 0, 1), end = new Date(year + 1, 0, 1);
    var cells = "";
    for (var i = 0; i < start.getDay(); i++) cells += '<i class="heat-empty"></i>';
    for (var d = new Date(start); d < end; d.setDate(d.getDate() + 1)) {
      var key = d.getFullYear() + "-" + String(d.getMonth()+1).padStart(2,"0") + "-" + String(d.getDate()).padStart(2,"0");
      var r = days[key] || {}, n = (r.study || 0) + (r.exercise || 0) + (r.reading || 0);
      cells += '<i class="heat-cell heat-' + Math.min(4,n) + '" title="' + key + ' · ' + n + ' 个板块有记录"></i>';
    }
    content().innerHTML = card("年度概览", "按年汇总有记录的日期与学习阅读量", tiles) +
      card("年度热力图", "颜色越亮，当天有记录的板块越多", '<div class="heat-controls"><label>年份 <input id="featureYear" type="number" min="1970" max="9998" value="' + year + '"></label><span>少 <i class="heat-cell heat-0"></i><i class="heat-cell heat-2"></i><i class="heat-cell heat-4"></i> 多</span></div><div class="heat-scroll"><div class="heat-grid">' + cells + '</div></div>');
    document.getElementById("featureYear").onchange = function (e) {
      var y = Number(e.target.value); if (y >= 1970 && y <= 9998) { year = y; show(); }
    };
  }
  async function restoreData(data) {
    if (!data || data.format !== "ling-backup-1" || !data.tables) throw Error("请选择凌时备份文件");
    await LingTasks.flush();
    var current = await api("backup");
    var diff = Object.entries({tasks:"任务",todos:"待办",quit_habits:"坚持",daily_progress:"活跃记录",feature_records:"成长记录",activity_log:"执行明细"}).map(function (entry) {
      return entry[1] + "  " + current.tables[entry[0]].length + " → " + (data.tables[entry[0]] || []).length;
    });
    if (!confirm("恢复将替换本账号记录，系统会保留恢复前快照。\n" + diff.join("\n") + "\n确认恢复？")) return;
    await api("restore",data); await LingTasks.refresh(true); await backup(); status("恢复成功，任务与待办已更新。");
  }
  async function backup() {
    content().innerHTML = card("数据备份", "导出任务、待办、坚持、打卡、经验和成长记录。账号密码与密钥不会导出。",
      '<div class="feature-actions"><button data-faction="export">下载 JSON 备份</button></div>') +
      card("恢复备份", "恢复会替换当前账号的上述记录。请先下载现有备份。",
      '<div class="feature-actions"><button data-faction="restore">选择备份文件</button><input id="featureRestore" type="file" accept=".json,application/json" hidden></div><div id="restoreSnapshots" class="feature-actions"></div>');
    document.getElementById("featureRestore").onchange = async function (e) {
      var file = e.target.files[0]; if (!file) return;
      try {
        var data = JSON.parse(await file.text());
        await restoreData(data);
      } catch (err) { status(err.message); }
      finally { e.target.value = ""; }
    };
    var box = document.getElementById("restoreSnapshots");
    var saved = await api("snapshots");
    saved.items.forEach(function (entry) {
      var b = document.createElement("button");
      b.textContent = (entry.reason === "restore" ? "恢复前快照 " : "自动快照 ") + entry.created_at;
      b.onclick = async function () { try { await restoreData(await api("snapshots?key=" + encodeURIComponent(entry.id))); } catch (err) { status(err.message); } };
      box.appendChild(b);
    });
  }
  let generation = 0;
  async function show() {
    const pending = window.LingFeatures.pending;
    if (pending && tabs.some(t => t.id === pending)) tab = pending;
    window.LingFeatures.pending = null;
    const token = ++generation;
    status("");
    document.getElementById("featureTabs").innerHTML = tabs.map(function (t) {
      return '<button role="tab" aria-selected="' + (t.id === tab) + '" data-ftab="' + t.id + '">' + esc(t.name) + '</button>';
    }).join("");
    content().innerHTML = '<p class="feature-status">正在加载…</p>';
    try {
      if (tab === "overview") await overview();
      else if (tab === "backup") await backup();
      else if (renderers[tab]) await renderers[tab]();
    } catch (err) { if (token === generation) { status(err.message); content().innerHTML = ""; } }
  }
  document.addEventListener("click", async function (e) {
    var t = e.target.closest("[data-ftab]");
    if (t) { tab = t.dataset.ftab; show(); return; }
    var a = e.target.closest("[data-faction]");
    if (!a) return;
    try {
      if (a.dataset.faction === "export") await LingTasks.flush();
      if (a.dataset.faction === "export") download("ling-backup-" + new Date().toISOString().slice(0,10) + ".json", await api("backup"));
      if (a.dataset.faction === "restore") document.getElementById("featureRestore").click();
    } catch (err) { status(err.message); }
  });
  window.LingFeatures = { open: show, api: api, card: card, esc: esc, status: status, content: content,
    addTab: function (id, name, render) { tabs.push({ id: id, name: name }); renderers[id] = render; },
    select: function (id) { if (tabs.some(t=>t.id===id)) { tab = id; return show(); } },
    get tab() { return tab; }, get generation() { return generation; }, show: show };
})();
