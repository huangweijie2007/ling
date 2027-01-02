(function () {
  "use strict";
  var f = window.LingFeatures, active = "", generation = 0;
  var content = document.getElementById("accountRewardContent");
  var status = document.getElementById("accountRewardStatus");
  function updateButtons() {
    document.querySelectorAll("[data-account-reward]").forEach(function (button) {
      button.setAttribute("aria-expanded", String(button.dataset.accountReward === active));
    });
  }
  async function render() {
    var requested = active, request = ++generation;
    content.hidden = false;
    content.innerHTML = '<p class="feature-status">正在加载…</p>';
    try {
      var s = await f.api("rewards");
      if (request !== generation || active !== requested) return;
      var summary = f.card("金币与称号", "完成任务获得金币，领取成就奖励并兑换称号。",
        '<div class="feature-metrics"><div><small>可用金币</small><strong>' + s.balance +
        '</strong></div><div><small>当前称号</small><strong>' + f.esc((s.titles.find(function (t) { return t.id === s.equipped; }) || {}).name || "未装备") + '</strong></div></div>');
      var details = requested === "achievements" ? f.card("成就", "按账号累计任务完成记录，成就奖励可领取一次。",
        '<div class="growth-grid">' + s.achievements.map(function (a) {
          return '<article class="growth-tile"><h3>' + f.esc(a.name) + '</h3><p>' + f.esc(a.description) +
            ' · ' + a.coins + ' 金币</p><progress max="' + a.target + '" value="' + a.progress + '"></progress>' +
            '<div class="feature-actions"><small>' + a.progress + ' / ' + a.target + '</small><button data-reward="claim" data-id="' + a.id + '"' +
            (a.claimed || a.progress < a.target ? ' disabled' : '') + '>' + (a.claimed ? '已领取' : '领取') + '</button></div></article>';
        }).join("") + '</div>') : f.card("商店", "兑换称号后可装备。",
        '<div class="growth-grid">' + s.titles.map(function (t) {
          return '<article class="growth-tile"><h3>' + f.esc(t.name) + '</h3><p>' + t.price + ' 金币</p>' +
            '<div class="feature-actions"><button data-reward="' + (t.owned ? "equip" : "purchase") + '" data-id="' + t.id + '"' +
            (s.equipped === t.id || (!t.owned && s.balance < t.price) ? ' disabled' : '') + '>' +
            (s.equipped === t.id ? '已装备' : t.owned ? '装备' : '兑换') + '</button></div></article>';
        }).join("") + '</div>');
      content.innerHTML = summary + details;
    } catch (err) {
      if (request === generation) { content.innerHTML = ''; status.textContent = err.message || "加载失败"; }
    }
  }
  document.addEventListener("click", async function (e) {
    var entry = e.target.closest("[data-account-reward]");
    if (entry) {
      active = active === entry.dataset.accountReward ? "" : entry.dataset.accountReward;
      status.textContent = "";
      updateButtons();
      if (active) render();
      else { generation++; content.hidden = true; content.innerHTML = ""; }
      return;
    }
    var b = e.target.closest("[data-reward]");
    if (!b || !content.contains(b)) return;
    b.disabled = true;
    try {
      await f.api("rewards/" + b.dataset.reward, { id: b.dataset.id });
      if (active) await render();
      status.textContent = "操作成功";
    } catch (err) { status.textContent = err.message || "操作失败"; b.disabled = false; }
  });
})();
