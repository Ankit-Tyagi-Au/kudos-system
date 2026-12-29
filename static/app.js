// All user text is added with textContent, never innerHTML, so messages cannot run as code.
(function () {
  "use strict";

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function api(method, path, body) {
    var options = { method: method, headers: {} };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    return fetch(path, options).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) {
          if (res.status === 401 && path !== "/api/login") { window.location = "/login"; }
          throw new Error(data.error || "Something went wrong. Please try again.");
        }
        return data;
      });
    });
  }

  function showMessage(text, kind) {
    var box = document.getElementById("form-message");
    if (!box) return;
    box.textContent = text || "";
    box.className = "message " + (kind || "");
  }

  function formatTime(iso) {
    var d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleString();
  }

  var logout = document.getElementById("logout");
  if (logout) logout.addEventListener("click", function () {
    api("POST", "/api/logout").then(function () { window.location = "/login"; });
  });

  // ----- sign in -----
  var loginForm = document.getElementById("login-form");
  if (loginForm) loginForm.addEventListener("submit", function (e) {
    e.preventDefault();
    var f = new FormData(loginForm);
    api("POST", "/api/login", { email: f.get("email"), password: f.get("password") })
      .then(function () { window.location = "/"; })
      .catch(function (err) { showMessage(err.message, "error"); });
  });

  // ----- dashboard -----
  var feed = document.getElementById("feed");
  if (feed) {
    var page = 1;
    var loadMore = document.getElementById("load-more");

    var renderKudos = function (k) {
      var card = el("div", "kudos");
      card.appendChild(el("strong", "", k.sender + " thanked " + k.recipient));
      card.appendChild(el("p", "", k.message));
      card.appendChild(el("div", "meta", formatTime(k.created_at)));
      return card;
    };

    var loadFeed = function (reset) {
      if (reset) { page = 1; feed.textContent = ""; }
      api("GET", "/api/kudos?page=" + page).then(function (data) {
        if (!data.kudos.length && page === 1) feed.appendChild(el("p", "", "No kudos yet. Be the first!"));
        data.kudos.forEach(function (k) { feed.appendChild(renderKudos(k)); });
        loadMore.hidden = !data.has_more;
      }).catch(function (err) { showMessage(err.message, "error"); });
    };

    api("GET", "/api/users").then(function (users) {
      var select = document.getElementById("recipient");
      users.forEach(function (u) {
        var opt = el("option", "", u.name);
        opt.value = u.id;
        select.appendChild(opt);
      });
    });

    var message = document.getElementById("message");
    var counter = document.getElementById("counter");
    message.addEventListener("input", function () { counter.textContent = message.value.length + " / 500"; });

    document.getElementById("kudos-form").addEventListener("submit", function (e) {
      e.preventDefault();
      var button = e.target.querySelector("button[type=submit]");
      button.disabled = true;  // stops accidental double clicks
      api("POST", "/api/kudos", {
        recipient_id: document.getElementById("recipient").value,
        message: message.value
      }).then(function () {
        message.value = "";
        counter.textContent = "0 / 500";
        showMessage("Kudos sent!", "ok");
        loadFeed(true);
      }).catch(function (err) {
        showMessage(err.message, "error");
      }).then(function () { button.disabled = false; });
    });

    loadMore.addEventListener("click", function () { page += 1; loadFeed(false); });
    loadFeed(true);
  }

  // ----- moderation -----
  var modList = document.getElementById("mod-list");
  if (modList) {
    var filter = document.getElementById("status-filter");

    var act = function (id, action) {
      var body = {};
      if (action !== "unhide") {
        var reason = window.prompt("Reason for this action (required, max 200 characters):");
        if (reason === null) return;
        body.reason = reason;
      }
      api("POST", "/api/admin/kudos/" + id + "/" + action, body)
        .then(function () { showMessage("Done.", "ok"); loadMod(); })
        .catch(function (err) { showMessage(err.message, "error"); });
    };

    var button = function (label, cls, id, action) {
      var b = el("button", cls, label);
      b.type = "button";
      b.addEventListener("click", function () { act(id, action); });
      return b;
    };

    var loadMod = function () {
      api("GET", "/api/admin/kudos?status=" + encodeURIComponent(filter.value)).then(function (items) {
        modList.textContent = "";
        if (!items.length) modList.appendChild(el("p", "", "Nothing to show."));
        items.forEach(function (k) {
          var item = el("div", "mod-item");
          item.appendChild(el("strong", "", k.sender + " to " + k.recipient + " "));
          item.appendChild(el("span", "badge " + k.status, k.status));
          item.appendChild(el("p", "", k.message));
          var meta = formatTime(k.created_at);
          if (k.moderation_reason) meta += " | Reason: " + k.moderation_reason;
          item.appendChild(el("div", "meta", meta));
          var actions = el("div", "actions");
          if (k.status === "visible") actions.appendChild(button("Hide", "secondary", k.id, "hide"));
          if (k.status === "hidden") actions.appendChild(button("Unhide", "secondary", k.id, "unhide"));
          if (k.status !== "deleted") actions.appendChild(button("Delete", "danger", k.id, "delete"));
          item.appendChild(actions);
          modList.appendChild(item);
        });
      }).catch(function (err) { showMessage(err.message, "error"); });
    };

    filter.addEventListener("change", loadMod);
    loadMod();
  }
})();
