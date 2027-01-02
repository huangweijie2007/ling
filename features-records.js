(function () {
  "use strict";
  var f = window.LingFeatures;
  var configs = {
    mistake: { name: "错题本", desc: "记录错题并按间隔复习。", fields: [
      ["title","错题名称","text",true],["question","题目","textarea",true],["answer","正确答案","textarea"],["note","错因与笔记","textarea"]] },
    book: { name: "阅读书架", desc: "记录书籍和阅读进度。", fields: [
      ["title","书名","text",true],["author","作者","text"],["total","总页数","number",true],["read","已读页数","number"],["note","读书笔记","textarea"]] },
    workout: { name: "专业锻炼记录", desc: "记录力量、有氧和拉伸训练。", fields: [
      ["title","训练项目","text",true],["mode","训练类型","select"],["day","日期","date",true],
      ["sets","组数","number"],["reps","每组次数","number"],["weight","重量 kg","number"],
      ["minutes","时长（分钟）","number"],["distance","距离 km","number"],["note","训练备注","textarea"]] }
  };
  var modes = { strength: "力量", cardio: "有氧", mobility: "拉伸", other: "其他" };
  var lists = {};
  function today() {
    var d = new Date();
    return d.getFullYear() + "-" + String(d.getMonth()+1).padStart(2,"0") + "-" + String(d.getDate()).padStart(2,"0");
  }
  function describe(kind, r) {
    if (kind === "mistake") return '<p>' + f.esc(r.question) + '</p><small>复习 ' + r.reviews + ' 次 · 下次 ' + f.esc(r.due) + '</small>';
    if (kind === "book") return '<p>' + f.esc(r.author || "未知作者") + ' · ' + r.read + ' / ' + r.total + ' 页</p>' +
      '<progress max="' + r.total + '" value="' + r.read + '"></progress><small>' + (r.read === r.total ? "已读完" : "阅读中") + '</small>';
    return '<p>' + f.esc(modes[r.mode]) + ' · ' + f.esc(r.day) + '</p><small>' +
      r.sets + ' 组 × ' + r.reps + ' 次 · ' + r.weight + ' kg · ' + r.minutes + ' 分钟 · ' + r.distance + ' km</small>';
  }
  async function render(kind) {
    var cfg = configs[kind], data = await f.api("records/" + kind);
    lists[kind] = data.items;
    f.content().innerHTML = f.card(cfg.name, cfg.desc,
      '<div class="feature-actions"><button data-record-new="' + kind + '">新增记录</button></div>' +
      '<div class="growth-grid">' + data.items.map(function (r) {
        return '<article class="growth-tile"><h3>' + f.esc(r.title) + '</h3>' + describe(kind, r) +
          '<div class="feature-actions"><button data-record-edit="' + kind + '" data-id="' + f.esc(r.id) + '">编辑</button>' +
          (kind === "mistake" ? '<button data-record-review="' + f.esc(r.id) + '">完成复习</button>' : '') +
          '<button data-record-delete="' + kind + '" data-id="' + f.esc(r.id) + '">删除</button></div></article>';
      }).join("") + '</div>' + (!data.items.length ? '<p>暂无记录，点击新增开始。</p>' : ''));
  }
  function editor(kind, r) {
    r = r || {};
    var dlg = document.createElement("dialog"); dlg.className = "growth-dialog";
    var prompts = {
      mistake: { title: "给错题起个名字", question: "记录题目内容，方便以后回顾", answer: "写下正确答案与解题过程", note: "记录出错原因和需要注意的地方" },
      book: { title: "输入书名", author: "输入作者", total: "例如 300", read: "例如 50", note: "记录阅读感想或摘录" },
      workout: { title: "例如深蹲、跑步", sets: "例如 3", reps: "例如 12", weight: "例如 20", minutes: "例如 30", distance: "例如 5", note: "记录训练感受或注意事项" }
    };
    dlg.setAttribute("aria-labelledby", "growthDialogTitle");
    dlg.innerHTML = '<form><header class="growth-dialog-header"><div><span class="growth-dialog-kicker">成长记录</span><h2 id="growthDialogTitle">' +
      (r.id ? "编辑" : "新增") + configs[kind].name + '</h2><p>' + configs[kind].desc +
      '</p></div><button type="button" class="growth-dialog-close" data-close aria-label="关闭">×</button></header>' +
      '<div class="growth-fields">' +
      configs[kind].fields.map(function (field) {
        var key = field[0], type = field[2], value = r[key] == null ? (type === "date" ? today() : "") : r[key];
        var attrs = ' name="' + key + '"' + (field[3] ? ' required' : '') +
          (prompts[kind][key] ? ' placeholder="' + f.esc(prompts[kind][key]) + '"' : '');
        var input = type === "textarea" ? '<textarea rows="3"' + attrs + '>' + f.esc(value) + '</textarea>' :
          type === "select" ? '<select' + attrs + '>' + Object.keys(modes).map(function (m) {
            return '<option value="' + m + '"' + (value === m ? ' selected' : '') + '>' + modes[m] + '</option>';
          }).join("") + '</select>' : '<input type="' + type + '"' + attrs +
            (type === "number" ? ' min="0" step="any"' : '') + ' value="' + f.esc(value) + '">';
        return '<label class="growth-field' + (type === "textarea" ? ' growth-field-wide' : '') + '"><span>' + field[1] +
          (field[3] ? ' <em aria-label="必填">*</em>' : '') + '</span>' + input + '</label>';
      }).join("") + '</div><p class="growth-dialog-error" role="alert" hidden></p>' +
      '<footer class="growth-dialog-footer"><span>带 * 的项目为必填</span><div><button type="button" class="growth-dialog-cancel" data-close>取消</button>' +
      '<button type="submit" class="growth-dialog-submit">保存记录</button></div></footer></form>';
    document.body.appendChild(dlg);
    dlg.addEventListener("close", function () { dlg.remove(); });
    dlg.querySelectorAll("[data-close]").forEach(function (button) {
      button.onclick = function () { dlg.close(); };
    });
    dlg.querySelector("form").onsubmit = async function (e) {
      e.preventDefault(); var body = Object.fromEntries(new FormData(e.target)); body.id = r.id || "";
      var submit = e.target.querySelector("[type=submit]"); submit.disabled = true;
      try { await f.api("records/" + kind + "/save", body); dlg.close(); await render(kind); f.status("已保存"); }
      catch (err) {
        var error = dlg.querySelector(".growth-dialog-error");
        error.textContent = err.message || "保存失败，请稍后重试";
        error.hidden = false;
      }
      finally { submit.disabled = false; }
    };
    dlg.showModal();
  }
  document.addEventListener("click", async function (e) {
    var b = e.target.closest("[data-record-new],[data-record-edit],[data-record-delete],[data-record-review]");
    if (!b) return;
    if (b.dataset.recordNew) { editor(b.dataset.recordNew); return; }
    if (b.dataset.recordEdit) {
      var k = b.dataset.recordEdit; editor(k, lists[k].find(function (r) { return r.id === b.dataset.id; })); return;
    }
    var kind = b.dataset.recordDelete || "mistake", id = b.dataset.id || b.dataset.recordReview;
    if (b.dataset.recordDelete && !confirm("确定删除这条记录？")) return;
    b.disabled = true;
    try { await f.api("records/" + kind + "/" + (b.dataset.recordDelete ? "delete" : "review"), { id: id });
      await render(kind); f.status("操作成功"); }
    catch (err) { f.status(err.message); b.disabled = false; }
  });
  Object.keys(configs).forEach(function (kind) { f.addTab(kind, configs[kind].name, function () { return render(kind); }); });
})();
