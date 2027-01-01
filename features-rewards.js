(function () {
  "use strict";
  var f = window.LingFeatures;
  async function render() {
    var s = await f.api("rewards");
    f.content().innerHTML = f.card("金币与称号", "完成任务获得金币，领取成就奖励并兑换称号。",
      '<div class="feature-metrics"><div><small>可用金币</small><strong>' + s.balance +
      '</strong></div><div><small>当前称号</small><strong>' + f.esc((s.titles.find(function (t) { return t.id === s.equipped; }) || {}).name || "未装备") + '</strong></div></div>') +
      f.card("成就系统", "按账号累计任务完成记录，成就奖励可领取一次。",
        '<div class="growth-grid">' + s.achievements.map(function (a) {
          return '<article class="growth-tile"><h3>' + f.esc(a.name) + '</h3><p>' + f.esc(a.description) +
            ' · ' + a.coins + ' 金币</p><progress max="' + a.target + '" value="' + a.progress + '"></progress>' +
            '<div class="feature-actions"><small>' + a.progress + ' / ' + a.target + '</small><button data-reward="claim" data-id="' + a.id + '"' +
            (a.claimed || a.progress < a.target ? ' disabled' : '') + '>' + (a.claimed ? '已领取' : '领取') + '</button></div></article>';
        }).join("") + '</div>') +
      f.card("奖励商店", "兑换称号后可装备在成长中心。",
        '<div class="growth-grid">' + s.titles.map(function (t) {
          return '<article class="growth-tile"><h3>' + f.esc(t.name) + '</h3><p>' + t.price + ' 金币</p>' +
            '<div class="feature-actions"><button data-reward="' + (t.owned ? "equip" : "purchase") + '" data-id="' + t.id + '"' +
            (s.equipped === t.id || (!t.owned && s.balance < t.price) ? ' disabled' : '') + '>' +
            (s.equipped === t.id ? '已装备' : t.owned ? '装备' : '兑换') + '</button></div></article>';
        }).join("") + '</div>');
  }
  document.addEventListener("click", async function (e) {
    var b = e.target.closest("[data-reward]"); if (!b) return;
    b.disabled = true;
    try { await f.api("rewards/" + b.dataset.reward, { id: b.dataset.id }); await render(); f.status("操作成功"); }
    catch (err) { f.status(err.message); b.disabled = false; }
  });
  f.addTab("rewards", "成就与商店", render);
})();
