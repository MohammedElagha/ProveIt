(function () {
  "use strict";
  var root = document.documentElement;
  var search = document.getElementById("search");
  var expand = document.getElementById("expand");
  var items = Array.prototype.slice.call(document.querySelectorAll("main .item:not(.plain), main .row"));
  var folds = Array.prototype.slice.call(document.querySelectorAll("details"));
  var severity = "";

  function store(value) {
    try {
      if (value === undefined) { return localStorage.getItem("proveit-theme"); }
      localStorage.setItem("proveit-theme", value);
    } catch (error) { /* storage can be unavailable for local files */ }
    return null;
  }

  function apply() {
    var words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    var shown = 0;
    items.forEach(function (item) {
      var text = item.textContent.toLowerCase();
      var visible = words.every(function (word) { return text.indexOf(word) !== -1; });
      if (severity) { visible = visible && item.getAttribute("data-severity") === severity; }
      item.hidden = !visible;
      if (visible) { shown += 1; }
    });
    var filtering = words.length > 0 || severity !== "";
    document.querySelectorAll("main section").forEach(function (section) {
      var any = Array.prototype.some.call(section.querySelectorAll(".item:not(.plain), .row"), function (item) { return !item.hidden; });
      section.hidden = filtering && !any;
    });
    document.getElementById("empty").hidden = !(filtering && shown === 0);
  }

  search.addEventListener("input", apply);
  document.querySelectorAll(".filters button").forEach(function (button) {
    button.addEventListener("click", function () {
      severity = button.getAttribute("data-severity");
      document.querySelectorAll(".filters button").forEach(function (other) {
        other.setAttribute("aria-pressed", String(other === button));
      });
      apply();
    });
  });
  expand.addEventListener("click", function () {
    var open = folds.some(function (fold) { return !fold.open; });
    folds.forEach(function (fold) { fold.open = open; });
    expand.textContent = expand.getAttribute(open ? "data-close" : "data-open");
  });

  var saved = store();
  if (saved === "light" || saved === "dark") { root.setAttribute("data-theme", saved); }
  document.getElementById("theme").addEventListener("click", function () {
    var current = root.getAttribute("data-theme") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = current === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    store(next);
  });

  document.getElementById("print").addEventListener("click", function () { window.print(); });
  var closed = [];
  window.addEventListener("beforeprint", function () {
    closed = folds.filter(function (fold) { return !fold.open; });
    closed.forEach(function (fold) { fold.open = true; });
  });
  window.addEventListener("afterprint", function () { closed.forEach(function (fold) { fold.open = false; }); });

  function reveal() {
    var target = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (target && target.tagName === "DETAILS") { target.open = true; target.scrollIntoView(); }
  }
  window.addEventListener("hashchange", reveal);
  reveal();
}());
