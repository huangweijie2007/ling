(function () {
  "use strict";
  var f = window.LingFeatures, running = false;
  async function render() {
    var s = await f.api("coach"), p = s.preferences;
    f.content().innerHTML = f.card("AI 成长教练", "结合近 14 天记录和当前任务，生成复盘与个性化建议。",
      '<div class="feature-actions"><button data-coach="review">生成复盘</button></div>' +
      '<div class="coach-settings"><label><input type="checkbox" id="coachDaily"' + (p.daily ? ' checked' : '') +
      '> 打开应用时每天自动复盘</label><label><input type="checkbox" id="coachAuto"' + (p.auto ? ' checked' : '') +
      '> 自动调整未开始任务的时长</label><small>自动调整需开启每日复盘。单次调整不超过原时长的 25%，已开始的任务不会修改。</small></div>') +
      f.card("复盘记录", "手动选择建议可应用到任务。需要 AI 模型配置。",
        s.reviews.length ? s.reviews.map(function (r) {
          return '<article class="growth-tile coach-review"><small>' + f.esc(r.day) + '</small><h3>成长复盘</h3><p>' +
            f.esc(r.summary) + '</p><ul>' + (r.advice || []).map(function (a) { return '<li>' + f.esc(a) + '</li>'; }).join("") + '</ul>' +
            (r.proposals || []).map(function (a) {
              var done = (r.applied || []).indexOf(a.id) >= 0;
              return '<label class="coach-proposal"><input type="checkbox" data-proposal="' + f.esc(a.id) + '"' +
                (done ? ' disabled' : '') + '> ' + f.esc(a.title) + ' · ' + a.before + ' → ' + a.minutes + ' 分钟' +
                (done ? ' · 已调整' : '') + '<small>' + f.esc(a.reason) + '</small></label>';
            }).join("") +
            ((r.proposals || []).length ? '<button data-coach="apply" data-id="' + f.esc(r.id) + '">应用选中建议</button>' : '') +
            '</article>';
        }).join("") : '<p>还没有复盘记录。</p>');
  }
  document.addEventListener("change", async function (e) {
    if (!e.target.matches("#coachDaily,#coachAuto")) return;
    var daily = document.getElementById("coachDaily"), auto = document.getElementById("coachAuto");
    if (e.target === auto && auto.checked) daily.checked = true;
    if (e.target === daily && !daily.checked) auto.checked = false;
    try { await f.api("coach/preferences", { daily: daily.checked, auto: auto.checked }); f.status("设置已保存"); }
    catch (err) { f.status(err.message); await render(); }
  });
  document.addEventListener("click", async function (e) {
    var b = e.target.closest("[data-coach]"); if (!b) return;
    b.disabled = true; f.status("正在处理…");
    try {
      if (b.dataset.coach === "review") {
        await f.api("coach/review", { automatic: false });
      } else {
        var ids = Array.from(b.closest(".coach-review").querySelectorAll("[data-proposal]:checked")).map(function (x) { return x.dataset.proposal; });
        if (!ids.length) throw new Error("请先选择建议");
        if (!confirm("将选中的时长建议应用到尚未开始的任务？")) { f.status(""); return; }
        var result = await f.api("coach/apply", { reviewId: b.dataset.id, ids: ids });
        await LingTasks.refresh();
        f.status("已调整 " + result.changed + " 项，任务列表已更新。");
      }
      await render();
      if (b.dataset.coach === "review") f.status("复盘已生成");
    } catch (err) { f.status(err.message); }
    finally { b.disabled = false; }
  });
  function notice() {
    var box = document.createElement("div"); box.className = "coach-notice";
    box.innerHTML = '<span>今日 AI 成长复盘已生成</span><button data-open-coach>查看</button><button data-dismiss-coach aria-label="关闭">×</button>';
    document.body.appendChild(box);
    box.querySelector("[data-dismiss-coach]").onclick = function () { box.remove(); };
    box.querySelector("[data-open-coach]").onclick = function () {
      var nav = document.querySelector('.nav-item[data-section="hub"]');
      if (nav) { nav.click(); f.select("coach"); } else { location.href = "/?section=hub"; }
      box.remove();
    };
  }
  async function start() {
    if (running) return; running = true;
    try {
      var s = await f.api("coach");
      if (s.preferences.daily && !s.reviews.some(function (r) { return r.day === s.today; })) {
        var result = await f.api("coach/review", { automatic: true });
        if (result.review) { if (result.review.applied.length) await LingTasks.refresh(); notice(); }
      }
    } catch (err) { /* 自动复盘失败时可在教练页手动重试 */ }
  }
  f.addTab("coach", "AI 成长教练", render);
  window.LingCoach = { start: start };
})();
