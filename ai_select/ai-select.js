/*
 * AI selector of the ViVeSec "AI" tab (ViVeSec AI Box).
 *
 * The ViVeSec loads this static page into its iframe. It shows the Office AI
 * and the Matrix AI; a click tells the parent page which one the user picked,
 * and the ViVeSec opens it (the Office AI or Matrix AI bootloader). The page
 * loads nothing and calls no API.
 *
 * To the parent (window.parent.postMessage, target origin "*": the messages
 * carry nothing but the choice):
 *   {type: "vivesec-ai-ready",  protocol: 1, apps: ["office", "matrix"]}
 *   {type: "vivesec-ai-select", protocol: 1, app: "office" | "matrix"}
 *
 * From the parent, all optional (later wins, invalid values are ignored):
 *   query string  ?lang=hu|en&theme=dark|light|system&apps=office,matrix
 *   message       {type: "vivesec-ai-config", lang, theme, apps}
 * Without them the language and the theme follow the browser.
 */
(function () {
  "use strict";

  var PROTOCOL = 1;
  var APPS = ["office", "matrix"];
  var THEMES = ["dark", "light"];

  var TEXT = {
    hu: {
      title: "AI",
      select: "Kiválaszt",
      "office.description":
        "Szerkessz, elemezz és automatizálj irodai dokumentumokat, táblázatokat és prezentációkat az intelligens asszisztenssel.",
      "office.documents": "Dokumentumok",
      "office.spreadsheets": "Táblázatok",
      "office.analysis": "Elemzés",
      "office.generation": "Generálás",
      "matrix.description":
        "Kapcsolódj komplex adathálózatokhoz, végezz mélyreható elemzéseket és vizualizációkat több forrásból.",
      "matrix.databases": "Adatbázisok",
      "matrix.relationships": "Kapcsolatok",
      "matrix.visualisation": "Vizualizáció",
      "matrix.prediction": "Predikció",
    },
    en: {
      title: "AI",
      select: "Select",
      "office.description":
        "Edit, analyse and automate office documents, spreadsheets and presentations with the intelligent assistant.",
      "office.documents": "Documents",
      "office.spreadsheets": "Spreadsheets",
      "office.analysis": "Analysis",
      "office.generation": "Generation",
      "matrix.description":
        "Connect to complex data networks and run in-depth analyses and visualisations across several sources.",
      "matrix.databases": "Databases",
      "matrix.relationships": "Relationships",
      "matrix.visualisation": "Visualisation",
      "matrix.prediction": "Prediction",
    },
  };

  var root = document.documentElement;
  var systemDark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  // What the parent asked for; null follows the browser.
  var wanted = { lang: null, theme: null, apps: null };

  function langOf(value) {
    var code = String(value || "")
      .slice(0, 2)
      .toLowerCase();
    return TEXT[code] ? code : null;
  }

  function themeOf(value) {
    var theme = String(value || "").toLowerCase();
    if (theme === "system" || theme === "auto") return "system";
    return THEMES.indexOf(theme) >= 0 ? theme : null;
  }

  function appsOf(value) {
    var list = typeof value === "string" ? value.split(",") : value;
    if (!Array.isArray(list)) return null;
    var apps = APPS.filter(function (app) {
      return list.some(function (item) {
        return String(item).trim().toLowerCase() === app;
      });
    });
    // Hiding every card would leave an empty tab: such a list is ignored.
    return apps.length ? apps : null;
  }

  function browserLang() {
    var list = navigator.languages || [navigator.language || ""];
    for (var i = 0; i < list.length; i++) {
      var code = langOf(list[i]);
      if (code) return code;
    }
    return "en";
  }

  function apply() {
    var lang = wanted.lang || browserLang();
    var text = TEXT[lang];
    root.lang = lang;
    document.title = text.title;
    [].forEach.call(document.querySelectorAll("[data-text]"), function (node) {
      var value = text[node.getAttribute("data-text")];
      if (value) node.textContent = value;
    });

    var theme = wanted.theme && wanted.theme !== "system" ? wanted.theme : null;
    if (!theme) theme = systemDark && !systemDark.matches ? "light" : "dark";
    root.setAttribute("data-theme", theme);

    var apps = wanted.apps || APPS;
    [].forEach.call(document.querySelectorAll("[data-app]"), function (card) {
      card.hidden = apps.indexOf(card.getAttribute("data-app")) < 0;
    });
  }

  function configure(source) {
    if (!source || typeof source !== "object") return;
    var lang = langOf(source.lang);
    var theme = themeOf(source.theme);
    var apps = appsOf(source.apps);
    if (lang) wanted.lang = lang;
    if (theme) wanted.theme = theme;
    if (apps) wanted.apps = apps;
    apply();
  }

  function post(type, extra) {
    if (window.parent === window) return;
    var message = { type: type, protocol: PROTOCOL };
    for (var key in extra) message[key] = extra[key];
    window.parent.postMessage(message, "*");
  }

  var query = {};
  try {
    var params = new URLSearchParams(window.location.search);
    query = { lang: params.get("lang"), theme: params.get("theme"), apps: params.get("apps") };
  } catch (e) {
    /* no query string support: the browser decides */
  }
  configure(query);

  if (systemDark) {
    var follow = function () {
      if (!wanted.theme || wanted.theme === "system") apply();
    };
    if (systemDark.addEventListener) systemDark.addEventListener("change", follow);
    else if (systemDark.addListener) systemDark.addListener(follow);
  }

  // Only the page that holds the frame may configure it.
  window.addEventListener("message", function (event) {
    if (event.source !== window.parent || window.parent === window) return;
    var data = event.data;
    if (data && data.type === "vivesec-ai-config") configure(data);
  });

  [].forEach.call(document.querySelectorAll("[data-select]"), function (button) {
    button.addEventListener("click", function () {
      post("vivesec-ai-select", { app: button.getAttribute("data-select") });
    });
  });

  post("vivesec-ai-ready", { apps: APPS.slice() });
})();
