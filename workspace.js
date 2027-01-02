/* 统一的日程视图和键盘可访问的对话框。任务始终由原模块维护。 */
(() => {
  "use strict";
  const F = window.LingFeatures, T = window.LingTasks, esc = F.esc, api = F.api;
  const $ = (s, root = document) => root.querySelector(s);
  const names = {study:"学习", exercise:"锻炼", reading:"阅读", todo:"待办", mistake:"错题"};
  const modules = ["study","exercise","reading"];
  const day = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset()*60000).toISOString().slice(0,10);
  function plus(key, n) {
    const d = new Date(key + "T12:00:00");
    d.setDate(d.getDate()+n); return day(d);
  }
  function dialog(title, body, wide = false) {
    const node = document.createElement("dialog");
    node.className = "ls-dialog" + (wide ? " ls-wide" : "");
    node.setAttribute("aria-label", title);
    node.innerHTML = '<header class="ls-row"><h2>' + esc(title) + '</h2><button class="ls-btn ls-x" type="button" aria-label="关闭">×</button></header><div class="ls-content">' +
      body + '</div><p role="status" class="ls-status"></p>';
    document.body.append(node);
    node.addEventListener("close", () => node.remove(), {once:true});
    $(".ls-x",node).onclick = () => node.close();
    node.addEventListener("click", e => {
      if (e.target !== node) return;
      const r = node.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) node.close();
    });
    node.showModal(); return node;
  }
  function toast(message, parent = document) {
    let dest = $(".ls-status",parent);
    if (parent !== document && dest) { dest.textContent = message; return; }
    let box = $("#lsToast");
    if (!box) {
      box = document.createElement("div"); box.id = "lsToast"; box.setAttribute("role","status"); document.body.append(box);
    }
    box.textContent = message; box.hidden = false;
    clearTimeout(box.timer); box.timer = setTimeout(() => box.hidden = true, 3500);
  }
  async function busy(button, fn) {
    if (button && button.disabled) return;
    const host = button?.closest("dialog") || document;
    if (button) button.disabled = true;
    try { await fn(); }
    catch (err) { toast(err.message || "操作失败，请重试", host.isConnected ? host : document); }
    finally { if (button) button.disabled = false; }
  }
  function hub(tab) {
    if (!T.visible("hub")) { toast("请先在设置中显示成长中心"); return; }
    if (T.section === "hub") return F.select(tab);
    F.pending = tab; T.go("hub");
  }
  function download(filename, text, mime="application/json;charset=utf-8") {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(text instanceof Blob ? text : new Blob([text], {type:mime}));
    a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  window.LingUI = { $, esc, api, dialog, toast, busy, hub, day, plus, download, names, modules };

  const presets = {
    study:{title:"专注学习", days:7, minutes:25, perDay:1, mode:"countdown"},
    exercise:{title:"快走或拉伸", days:7, minutes:0, perDay:1, mode:"none"},
    reading:{title:"读完一本书", days:7, pages:70, minutes:0, mode:"none"}
  };
  let state, serial = 0, filter = "", entries = [];
  const root = $("#todayView");
  function collect() {
    const result = [], now = day();
    modules.forEach(section => {
      T.list(section).forEach(t => {
        const read = section === "reading", done = T.done(t), ended = t.done >= t.days;
        if ((!T.scheduled(t,now) && !done) || (ended && !done)) return;
        const timed = T.timed(t,section);
        const detail = read ? t.done + " / " + t.days + " 页" : t.unit === "times" ? t.done + " / " + t.days + " 次" :
          (t.perDay > 1 ? T.count(t) + " / " + t.perDay + " 次 · " : "") + t.done + " / " + t.days + " 天";
        result.push({section, id:t.id, title:t.title, done, ended, timed, task:t,
          detail:detail + (timed && t.minutes ? " · " + t.minutes + " 分钟" : ""),
          action:read ? "记页数" : timed ? (T.running(t.id) ? "继续" : "开始专注") : (t.perDay > 1 || t.unit === "times" ? "＋ 1 次" : "打卡")});
      });
    });
    T.todos.filter(t => (!t.date || t.date <= now) && (!t.done || day(new Date(t.completedAt)) === now)).forEach(t =>
      result.push({id:t.id, section:"todo", title:t.title, done:t.done, detail:[t.date && t.date < now ? t.date+" 到期" : t.time || "待办", t.priority==="high"?"高优先级":"",t.location].filter(Boolean).join(" · "), action:"完成",rank:t.priority==="high"?1:0}));
    (state.due || []).forEach(t => result.push({id:t.id,section:"mistake",title:t.title,detail:t.due+" 待复习",action:"复习",rank:1}));
    result.forEach(t => { t.key = t.section+"-"+t.id; t.pin = state.prefs.pin === t.key; });
    return result.sort((a,b) => Number(!!a.done)-Number(!!b.done) || Number(b.pin)-Number(a.pin) || (b.rank||0)-(a.rank||0));
  }
  function render() {
    if (!state || T.section !== "today") return;
    entries = collect();
    const count = entries.filter(x=>x.done).length, total = entries.length;
    const fraction = total ? Math.round(count*100/total) : 0;
    const show = entries.filter(x=>(!filter||filter===x.section) && (!state.prefs.hideDone || !x.done));
    const days = state.week.filter(d=>d.study||d.exercise||d.reading).length;
    const levels = T.stats.levels || {};
    const strip = state.week.map((d,i)=>'<span class="'+(d.study||d.exercise||d.reading?"active ":"")+(day()===d.day?"current":"")+'" title="'+d.day+'"><small>'+"一二三四五六日"[i]+'</small><b>'+Number(d.day.slice(-2))+'</b></span>').join("");
    const suggestion = entries.find(x=>!x.done);
    const action = suggestion?.section === "mistake" ? "复习错题" : suggestion ? "查看日程" : "看本周复盘";
    const welcome = state.prefs.welcome && !total ? '<section class="ls-panel day-welcome"><span class="ls-tag">开始使用</span><h2>这周想坚持什么？</h2><p>从一个小目标开始，天数、次数和页数都能改。</p><div class="ls-buttons">'+
      ["study","exercise","reading","all"].map(k=>'<button class="ls-btn" data-template="'+k+'">'+(names[k] || "综合计划")+'</button>').join("")+'<button class="ls-btn ls-subtle" data-do="skip">跳过</button></div></section>' : "";
    const rows = show.map(item => '<article class="day-item'+(item.done?' is-done':'')+'" data-item="'+entries.indexOf(item)+'">'+
      '<button class="ls-tag" data-do="visit">'+names[item.section]+'</button><div class="day-copy"><h3>'+esc(item.title)+'</h3><small>'+esc(item.detail)+'</small></div><div class="ls-buttons">'+
      (item.done ? '<span class="ls-complete">✓ 已完成</span>' : '<button class="ls-btn ls-pin" title="'+(item.pin?"取消置顶":"置顶")+'" aria-pressed="'+item.pin+'" data-do="pin">'+(item.pin?"★":"☆")+'</button>')+
      (!item.done || (item.section==="reading" && !item.ended) ? '<button class="ls-btn ls-primary" data-do="act">'+item.action+'</button>' : "")+'</div></article>').join("");
    const topics = ["", ...Object.keys(names).filter(k=>entries.some(x=>x.section===k))];
    root.innerHTML = (!T.ready ? '<div class="ls-panel ls-row">任务或待办加载不完整<button class="ls-btn" data-do="retry">重试</button></div>' : "")+
      welcome+'<div class="day-grid"><div class="ls-stack"><section class="ls-panel"><div class="ls-row"><div><span class="ls-tag">今日进度</span><h2 class="day-total">'+count+' <small>/ '+total+' 项</small></h2></div><b class="day-pct">'+fraction+'%</b></div>'+
      '<progress class="ls-progress" aria-label="今日进度" value="'+count+'" max="'+(total||1)+'"></progress></section>'+
      '<section class="ls-panel"><div class="ls-row"><h2>我的日程</h2><label class="ls-check"><input type="checkbox" id="hideFinished" '+(state.prefs.hideDone?"checked":"")+'>隐藏已完成</label></div>'+
      (topics.length>1?'<div class="ls-buttons day-filters">'+topics.map(k=>'<button class="ls-btn" data-filter="'+k+'" aria-pressed="'+(k===filter)+'">'+(names[k]||"全部")+'</button>').join("")+'</div>':"")+
      (rows || '<div class="ls-empty">'+(total ? '当前筛选下没有待处理的日程' : '还没有今天的安排。可以新建任务或选择一个模板。')+'</div>')+
      '</section></div><aside class="ls-stack"><section class="ls-panel"><div class="ls-row"><h2>本周足迹</h2><span class="ls-tag">活跃 '+days+' 天</span></div><div class="day-week">'+strip+'</div>'+
      modules.map(k=>'<div class="day-level"><span>'+names[k]+' <small>Lv. '+(levels[k]?.level||1)+'</small></span><progress class="ls-progress" aria-label="'+names[k]+'等级" max="'+(levels[k]?.required||20)+'" value="'+(levels[k]?.current||0)+'"></progress><small>'+state.week.filter(w=>w[k]).length+' 天</small></div>').join("")+
      '</section><section class="ls-panel day-next"><span class="ls-tag">下一步</span><h2>'+esc(suggestion?.title || (total?"今日安排已完成":"回顾本周记录"))+'</h2><p>'+esc(suggestion?.task?.firstStep || suggestion?.detail || "查看进展，为下一周安排时间。")+'</p><button class="ls-btn" data-do="next">'+action+' →</button></section><div id="todayExtra" class="ls-stack"></div></aside></div>';
    $("#hideFinished").onchange = e => busy(e.target, () => prefs({hideDone:e.target.checked}));
    document.dispatchEvent(new CustomEvent("ling:today", {detail:state}));
  }
  async function open() {
    if (T.section !== "today") return;
    const token = ++serial;
    if (!state) root.innerHTML = '<p class="ls-panel">正在汇总日程…</p>';
    try {
      const data = await api("today");
      if (token !== serial) return;
      state = data;
      if (filter && !collect().some(x=>x.section===filter)) filter = "";
      $("#todayDate").textContent = new Date().toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"long"});
      render();
    } catch (err) {
      if (token === serial) root.innerHTML = '<div class="ls-panel ls-row">日程暂时无法同步<button class="ls-btn" data-do="retry">重新加载</button></div>';
    }
  }
  async function prefs(changes) { state.prefs = await api("today",changes); render(); }

  function chooseTemplate(which) {
    const d = dialog("定制一周计划", '<p>选择需要的项目。确认后，任务会同步到对应板块。</p><form class="ls-stack">'+modules.map(k=>{
      const t = presets[k], read = k==="reading", study = k==="study";
      return '<fieldset class="ls-fieldset" data-kind="'+k+'"><label class="ls-check"><input type="checkbox" name="active" '+(which===k||which==="all"?"checked":"")+'>'+names[k]+'</label>'+
        '<div class="ls-fields"><label>名称<input name="title" maxlength="120" value="'+t.title+'" required></label><label>计划天数<input name="days" type="number" min="1" max="90" value="7" required></label>'+
        '<label>'+(read?"总页数":study?"每天分钟数":"每天次数")+'<input name="target" type="number" min="'+(study?0:1)+'" max="'+(read?9999:study?240:100)+'" value="'+(read?t.pages:study?t.minutes:t.perDay)+'" required></label></div></fieldset>';
    }).join("")+'<small>学习填 0 分钟可改为不计时。阅读按总页数记录进度。</small><button class="ls-btn ls-primary" type="submit">创建所选任务</button></form>',true);
    const fields = [...d.querySelectorAll("fieldset")];
    fields.forEach(box => {
      const check = $("input",box);
      check.onchange = () => { $(".ls-fields",box).hidden = !check.checked; box.querySelectorAll(".ls-fields input").forEach(i=>i.disabled=!check.checked); };
      check.onchange();
    });
    const operation = LingSync.operation();
    $("form",d).onsubmit = e => {
      e.preventDefault();
      busy(e.submitter, async () => {
        const items = fields.filter(b=>$("input",b).checked).map(b=>{
          const k = b.dataset.kind, target = Number($('[name="target"]',b).value);
          return {section:k,title:$('[name="title"]',b).value,days:Number($('[name="days"]',b).value),startDate:day(),
            minutes:k==="study"?target:0,perDay:k==="exercise"?target:1,pages:k==="reading"?target:1,mode:k==="study"&&target?"countdown":"none"};
        });
        if (!items.length) throw Error("请至少选择一个项目");
        await T.flush();
        await api("plan/import",{items,capacity:1440,operation});
        d.close(); filter = ""; await api("today",{welcome:false}); await T.refresh(); await open();
        toast("已创建 "+items.length+" 项任务");
      });
    };
  }
  function readPages(item) {
    const t = item.task;
    const d = dialog("记录阅读",'<form class="ls-stack"><p>'+esc(t.title)+' · 还剩 '+(t.days-t.done)+' 页</p><label>本次阅读页数<input type="number" required autofocus min="1" max="'+(t.days-t.done)+'" value="1"></label><button class="ls-btn ls-primary">保存进度</button></form>');
    $("form",d).onsubmit = e => {
      e.preventDefault();
      busy(e.submitter,async()=>{ await T.mark("reading",t.id,Number($("input",d).value)); d.close(); await open(); });
    };
  }
  async function act(item) {
    if (item.section === "mistake") {
      if (window.LingReview) return window.LingReview.open(item.id);
      return hub("mistake");
    }
    if (item.section === "todo") await T.finishTodo(item.id);
    else if (item.section === "reading") return readPages(item);
    else if (item.timed) return T.timer(item.section,item.id);
    else await T.mark(item.section,item.id,1);
    await open();
  }
  root.onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    const item = entries[b.closest("[data-item]")?.dataset.item];
    if (b.dataset.template) return chooseTemplate(b.dataset.template);
    if (b.dataset.filter !== undefined) { filter = b.dataset.filter; render(); return; }
    busy(b,async()=>{
      switch (b.dataset.do) {
        case "retry": await T.refresh(true); return open();
        case "act": return act(item);
        case "visit": return item.section === "mistake" ? hub("mistake") : T.go(item.section);
        case "pin": return prefs({pin:item.pin?"":item.key});
        case "skip": return prefs({welcome:false});
        case "next": {
          const next = entries.find(t=>!t.done);
          if (!next) return hub("coach");
          if (next.section==="mistake") return act(next);
          filter=next.section; render();
          $('[data-do="act"]',root)?.focus(); break;
        }
      }
    });
  };
  $("#chooseTemplate").onclick = () => chooseTemplate("all");
  $("#todayAdd").onclick = () => {
    const d = dialog("新建",'<div class="ls-fields">'+[...modules,"todo"].filter(T.visible).map(k=>'<button class="ls-btn" data-new="'+k+'">'+names[k]+'</button>').join("")+'</div><p>可在导航栏设置中显示更多板块。</p>');
    d.querySelectorAll("[data-new]").forEach(b=>b.onclick=()=>{d.close();T.add(b.dataset.new);});
  };
  $("#tryDemo").onclick = () => {
    const d = dialog("体验今天",'<p>示例计划只在本窗口生效，关闭后清空。</p><progress class="ls-progress" value="0" max="3" aria-label="示例进度"></progress>'+
      modules.map(k=>'<div class="day-item"><span class="ls-tag">'+names[k]+'</span><h3>'+presets[k].title+'</h3><button class="ls-btn" data-demo>打卡</button></div>').join("")+
      '<button class="ls-btn ls-primary" id="demoRegister">注册并创建我的计划</button>');
    d.querySelectorAll("[data-demo]").forEach(b=>b.onclick=()=>{b.disabled=true;b.textContent="✓ 已完成";$("progress",d).value++;});
    $("#demoRegister",d).onclick=()=>{d.close();if($("#authTitle").textContent==="登录")$("#authSwitch").click();};
  };
  document.addEventListener("ling:saved",open);
  document.addEventListener("ling:refresh",open);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden&&T.section==="today")open();});
  window.LingToday = {open, render, chooseTemplate, collect};
})();
