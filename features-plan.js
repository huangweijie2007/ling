(function () {
  "use strict";
  var f = window.LingFeatures, draft = [];
  function render() {
    f.content().innerHTML = f.card("AI 批量导入计划", "粘贴计划或转写视频音轨，预览后确认创建任务。",
      '<label class="feature-field">计划内容<textarea id="planText" rows="5" placeholder="例如：从周一开始学习 Python，每天 30 分钟，坚持 7 天"></textarea></label>' +
      '<div class="feature-actions"><label class="feature-file">选择视频<input id="planVideo" type="file" accept="video/mp4,video/webm,video/quicktime,.mkv"></label>' +
      '<button data-plan="transcribe">转写音轨</button><label>每日容量 <input id="planCapacity" type="number" min="30" max="1440" value="120"> 分钟</label>' +
      '<button data-plan="preview">生成排期预览</button></div>') +
      '<div id="planPreview"></div>';
    draw();
  }
  function draw() {
    var box = document.getElementById("planPreview");
    if (!box) return;
    if (!draft.length) { box.innerHTML = ""; return; }
    box.innerHTML = f.card("排期预览", "已参考现有任务和每日容量。可调整后确认导入。",
      draft.map(function (item, i) {
        return '<div class="feature-record" data-plan-row="' + i + '"><label>任务名称<input data-pfield="title" value="' + f.esc(item.title) + '"></label>' +
          '<label>板块<select data-pfield="section">' + [["study","学习"],["exercise","锻炼"],["reading","阅读"]].map(function (s) {
            return '<option value="' + s[0] + '"' + (item.section === s[0] ? " selected" : "") + '>' + s[1] + '</option>';
          }).join("") + '</select></label><label>持续天数<input type="number" min="1" max="90" data-pfield="days" value="' + item.days + '"></label>' +
          '<label>每日分钟<input type="number" min="0" max="1440" data-pfield="minutes" value="' + item.minutes + '"></label>' +
          '<label>阅读页数<input type="number" min="1" max="9999" data-pfield="pages" value="' + item.pages + '"></label>' +
          '<label>开始日期<input type="date" data-pfield="startDate" value="' + f.esc(item.startDate) + '"></label>' +
          '<button data-plan="remove" data-index="' + i + '">移除</button></div>';
      }).join("") + '<div class="feature-actions"><button data-plan="import">确认导入 ' + draft.length + ' 项</button></div>');
  }
  function collect() {
    document.querySelectorAll("[data-plan-row]").forEach(function (row) {
      var item = draft[Number(row.dataset.planRow)];
      row.querySelectorAll("[data-pfield]").forEach(function (el) {
        item[el.dataset.pfield] = el.type === "number" ? Number(el.value) : el.value;
      });
    });
  }
  document.addEventListener("click", async function (e) {
    var btn = e.target.closest("[data-plan]"); if (!btn) return;
    var action = btn.dataset.plan;
    btn.disabled = true; f.status("正在处理…");
    try {
      if (action === "transcribe") {
        var file = document.getElementById("planVideo").files[0];
        if (!file) throw new Error("请先选择视频");
        var form = new FormData(); form.append("video", file);
        var res = await fetch("/api/features/plan/video", { method: "POST", body: form });
        var data = await res.json(); if (!res.ok) throw new Error(data.error);
        document.getElementById("planText").value = data.text;
        f.status("音轨已转写，请检查文字。");
      } else if (action === "preview") {
        var result = await f.api("plan/preview", { text: document.getElementById("planText").value,
          capacity: Number(document.getElementById("planCapacity").value) });
        draft = result.items; draw(); f.status("预览已生成。");
      } else if (action === "remove") {
        collect(); draft.splice(Number(btn.dataset.index), 1); draw(); f.status("");
      } else if (action === "import") {
        collect();
        if (!confirm("确认创建这些任务？")) { f.status(""); return; }
        var result = await f.api("plan/import", { items: draft });
        draft = []; draw(); f.status("已导入 " + result.count + " 项，请刷新页面查看任务。");
        var refresh = document.createElement("button"); refresh.textContent = "刷新任务";
        refresh.onclick = function () { location.href = "/?section=hub"; };
        document.getElementById("planPreview").appendChild(refresh);
      }
    } catch (err) { f.status(err.message || "操作失败"); }
    finally { btn.disabled = false; }
  });
  f.addTab("plan", "AI 排期", render);
})();
