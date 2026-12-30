/* ============================================================
   凌时 · 账号（登录 / 注册 / 头像 / 退出）
   ============================================================ */
(function () {
  "use strict";

  window.RidebookAuth = true;

  var $ = function (s) { return document.querySelector(s); };
  var mode = "login";
  var user = null;
  var busy = false;

  var authScreen, authForm, authTitle, authSub, authTabs, authSubmit, authError, authSwitch, authSwitchText;
  var confirmField, avatarInput, avatarError, avatarPickBtn, logoutBtn;
  var NETWORK_ERROR_TEXT = "网络异常，请检查网络后重试";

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

  function isNetworkError(err) {
    if (!err || err.status) return false;
    var name = String(err.name || "");
    var msg = String(err.message || "");
    if (name === "TypeError" || name === "NetworkError") return true;
    if (/failed to fetch|networkerror|load failed|fetch failed|network request failed|network connection was lost|internet disconnected|offline/i.test(msg)) return true;
    return typeof navigator !== "undefined" && navigator.onLine === false;
  }

  function describeAuthError(err, fallback) {
    if (!err) return fallback || "操作失败，请稍后重试";
    if (isNetworkError(err)) return NETWORK_ERROR_TEXT;
    var detail = errorDetailText(err.detail || err.error || (err.message !== "请求失败" ? err.message : ""));
    if (err.status === 401) return detail || "请先登录";
    if (detail) return detail;
    if (err.status) return "操作失败（" + err.status + "）";
    return fallback || "操作失败，请稍后重试";
  }

  function api(url, options) {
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

  function showError(node, message) {
    if (!node) return;
    node.textContent = message || "";
    node.hidden = !message;
  }

  function setMode(next) {
    mode = next;
    authTabs.forEach(function (tab) {
      var on = tab.dataset.authTab === next;
      tab.classList.toggle("is-active", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
    confirmField.hidden = next !== "register";
    authTitle.textContent = next === "register" ? "注册" : "登录";
    authSub.textContent = next === "register"
      ? "创建一个账号，开始记录每天的计划"
      : "继续你的学习、锻炼与阅读记录";
    authSubmit.textContent = next === "register" ? "注册并进入" : "登录";
    authSwitchText.textContent = next === "register" ? "已有账号" : "还没有账号";
    authSwitch.textContent = next === "register" ? "去登录" : "去注册";
    var pwd = authForm.elements.password;
    pwd.setAttribute("autocomplete", next === "register" ? "new-password" : "current-password");
    showError(authError, "");
  }

  function showAuth() {
    document.body.classList.add("is-locked");
    authScreen.hidden = false;
    setMode("login");
    var first = authForm.elements.username;
    if (first) setTimeout(function () { first.focus(); }, 60);
  }

  function avatarNode(imgId, wrapSel) {
    var img = document.getElementById(imgId);
    var wrap = document.querySelector(wrapSel);
    return { img: img, wrap: wrap };
  }

  function renderUser(u) {
    user = u;
    var name = u ? u.username : "未登录";
    $("#sidebarName").textContent = name;
    $("#accountUsername").textContent = name;
    $("#accountBtn").setAttribute("aria-label", u ? "我的账号 · " + name : "我的账号");

    [["sidebarAvatarImg", "#sidebarAvatar"], ["accountAvatarImg", "#accountAvatarLg"]].forEach(function (pair) {
      var node = avatarNode(pair[0], pair[1]);
      if (!node.img || !node.wrap) return;
      if (u && u.avatar) {
        node.img.src = u.avatar;
        node.img.hidden = false;
        node.wrap.classList.add("has-photo");
      } else {
        node.img.removeAttribute("src");
        node.img.hidden = true;
        node.wrap.classList.remove("has-photo");
      }
    });
  }

  function enterApp(u) {
    renderUser(u);
    authScreen.hidden = true;
    document.body.classList.remove("is-locked");
    if (typeof window.ridebookBoot === "function") window.ridebookBoot(u);
  }

  function submitAuth(event) {
    event.preventDefault();
    if (busy) return;
    showError(authError, "");

    var username = authForm.elements.username.value.trim();
    var password = authForm.elements.password.value;
    var confirm = authForm.elements.confirmPassword.value;

    if (!username) return showError(authError, "请输入用户名");
    if (!password) return showError(authError, "请输入密码");
    if (mode === "register") {
      if (password.length < 8 || password.length > 64) return showError(authError, "密码需为 8 到 64 位");
      if (/^\d+$/.test(password)) return showError(authError, "密码不能全是数字");
      if (username.length < 3) return showError(authError, "用户名至少 3 位");
      if (password !== confirm) return showError(authError, "两次输入的密码不一致");
    }

    busy = true;
    authSubmit.disabled = true;
    var label = authSubmit.textContent;
    authSubmit.textContent = mode === "register" ? "注册中…" : "登录中…";

    var payload = mode === "register"
      ? { username: username, password: password, confirmPassword: confirm }
      : { username: username, password: password };

    api("/api/" + mode, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })
      .then(function (data) {
        authForm.reset();
        enterApp(data.user);
      })
      .catch(function (err) {
        showError(authError, describeAuthError(err, "登录失败，请稍后再试"));
      })
      .then(function () {
        busy = false;
        authSubmit.disabled = false;
        authSubmit.textContent = label;
      });
  }

  function openAccount() {
    if (!user) {
      showAuth();
      return;
    }
    if (typeof window.ridebookOpenAccount === "function") window.ridebookOpenAccount();
  }

  /* 头像先压到 512px 以内再上传，手机原图也能直接选；GIF 保留原图以保动画 */
  function compressAvatar(file, done) {
    if (file.type === "image/gif") {
      done(file, "");
      return;
    }
    var reader = new FileReader();
    reader.onload = function () {
      var img = new Image();
      img.onload = function () {
        try {
          var max = 512;
          var scale = Math.min(1, max / Math.max(img.width, img.height));
          var w = Math.max(1, Math.round(img.width * scale));
          var h = Math.max(1, Math.round(img.height * scale));
          var canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          var ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);

          var data = canvas.toDataURL("image/webp", 0.9);
          var isWebp = data.indexOf("data:image/webp") === 0;
          if (!isWebp) data = canvas.toDataURL("image/png");
          var bin = atob(data.split(",")[1]);
          var bytes = new Uint8Array(bin.length);
          for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          var name = (file.name || "avatar").replace(/\.[^.]+$/, "") + (isWebp ? ".webp" : ".png");
          done(new File([bytes], name, { type: isWebp ? "image/webp" : "image/png" }), "");
        } catch (e) {
          done(null, "图片处理失败，请换一张");
        }
      };
      img.onerror = function () { done(null, "图片读取失败，请换一张"); };
      img.src = reader.result;
    };
    reader.onerror = function () { done(null, "图片读取失败，请换一张"); };
    reader.readAsDataURL(file);
  }

  function uploadAvatar(file) {
    if (!file) return;
    if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
      return showError(avatarError, "只支持 PNG、JPG、WEBP、GIF 图片");
    }
    if (file.size > 15 * 1024 * 1024) {
      return showError(avatarError, "图片太大，请选择 15MB 以内的图片");
    }

    showError(avatarError, "");
    avatarPickBtn.disabled = true;
    avatarPickBtn.textContent = "处理中…";

    compressAvatar(file, function (out, message) {
      if (!out) {
        avatarPickBtn.disabled = false;
        avatarPickBtn.textContent = "上传新头像";
        avatarInput.value = "";
        return showError(avatarError, message);
      }

      var body = new FormData();
      body.append("avatar", out);
      avatarPickBtn.textContent = "上传中…";

      api("/api/avatar", { method: "POST", body: body })
        .then(function (data) {
          user.avatar = data.avatar + "?v=" + Date.now();
          renderUser(user);
        })
        .catch(function (err) {
          showError(avatarError, describeAuthError(err, "头像上传失败，请稍后再试"));
        })
        .then(function () {
          avatarPickBtn.disabled = false;
          avatarPickBtn.textContent = "上传新头像";
          avatarInput.value = "";
        });
    });
  }

  function logout() {
    logoutBtn.disabled = true;
    logoutBtn.textContent = "正在退出…";
    api("/api/logout", { method: "POST" })
      .catch(function () {})
      .then(function () { location.reload(); });
  }

  function bind() {
    authScreen = $("#authScreen");
    authForm = $("#authForm");
    authTitle = $("#authTitle");
    authSub = $("#authSub");
    authTabs = Array.prototype.slice.call(document.querySelectorAll("[data-auth-tab]"));
    authSubmit = $("#authSubmit");
    authError = $("#authError");
    authSwitch = $("#authSwitch");
    authSwitchText = $("#authSwitchText");
    confirmField = $("#confirmField");
    avatarInput = $("#avatarInput");
    avatarError = $("#avatarError");
    avatarPickBtn = $("#avatarPickBtn");
    logoutBtn = $("#logoutBtn");

    authTabs.forEach(function (tab) {
      tab.addEventListener("click", function () { setMode(tab.dataset.authTab); });
    });
    authSwitch.addEventListener("click", function () {
      setMode(mode === "login" ? "register" : "login");
    });
    authForm.addEventListener("submit", submitAuth);

    $("#accountBtn").addEventListener("click", openAccount);

    avatarPickBtn.addEventListener("click", function () { avatarInput.click(); });
    avatarInput.addEventListener("change", function () { uploadAvatar(avatarInput.files[0]); });
    logoutBtn.addEventListener("click", logout);
  }

  function start() {
    bind();
    setMode("login");

    api("/api/me")
      .then(function (data) { enterApp(data.user); })
      .catch(function (err) {
        if (err.status === 401) showAuth();
        else if (isNetworkError(err)) {
          showAuth();
          showError(authError, NETWORK_ERROR_TEXT);
        }
        else enterApp(null);
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
