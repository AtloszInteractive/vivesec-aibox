// Runs first inside ViveFlow's page on a ViVeSecBox tile (viveflow-frame.ts puts it there).
// The frame is sandboxed without an origin of its own, so it reaches neither the app around it
// nor the ViVeSecBox; its one way out is a message port to its parent. Every request the page
// makes on its own (fetch, WebSocket, pictures, downloads, navigation) goes there.
// Plain script, no build step: it is inlined as it is, after `window.__vfTexts`.
(function () {
  "use strict";
  var bridge = connect(window.__vfTexts);
  var ORIGIN = "https://viveflow.invalid";
  var HELD = "data-vf-src";
  var FRAMED = /^(IMG|IFRAME|VIDEO|AUDIO|SOURCE|SCRIPT|LINK)$/;

  try {
    window.localStorage.getItem("sa.lang");
  } catch (e) {
    // A third-party frame may have no storage; the page expects one.
    var kept = {};
    Object.defineProperty(window, "localStorage", {
      value: {
        getItem: function (key) {
          return Object.prototype.hasOwnProperty.call(kept, key) ? kept[key] : null;
        },
        setItem: function (key, value) {
          kept[key] = String(value);
        },
        removeItem: function (key) {
          delete kept[key];
        },
      },
    });
  }

  /** The parent's bridge (viveflow-frame.ts serveBridge) over a port made here. */
  function connect(texts) {
    var channel = new MessageChannel();
    var port = channel.port1;
    var waiting = {};
    var sockets = {};
    var last = 0;
    function tell(kind) {
      return function (value) {
        port.postMessage({ kind: kind, value: value });
      };
    }
    port.onmessage = function (event) {
      var data = event.data;
      if (data.socket) {
        var events = sockets[data.socket];
        if (data.event === "close") delete sockets[data.socket];
        if (events) events[data.event].apply(null, data.args);
        return;
      }
      var call = waiting[data.id];
      delete waiting[data.id];
      if (data.error) call.reject(new Error(data.error));
      else call.resolve(data.answer);
    };
    window.parent.postMessage("viveflow", "*", [channel.port2]);
    return {
      texts: texts,
      leave: tell("leave"),
      reload: tell("reload"),
      show: tell("show"),
      failed: function (error) {
        port.postMessage({ kind: "failed", value: String((error && error.message) || error) });
      },
      request: function (request) {
        last += 1;
        var id = last;
        return new Promise(function (resolve, reject) {
          waiting[id] = { resolve: resolve, reject: reject };
          port.postMessage({ kind: "request", id: id, value: request });
        });
      },
      socket: function (path, events) {
        last += 1;
        var id = last;
        sockets[id] = events;
        port.postMessage({ kind: "socket", id: id, value: path });
        // A binary message is read first; the texts after it must not overtake it.
        var line = Promise.resolve();
        return {
          send: function (data) {
            line = line
              .then(function () {
                return data;
              })
              .then(function (ready) {
                port.postMessage({ kind: "send", id: id, value: ready });
              });
          },
          close: function () {
            line = line.then(function () {
              port.postMessage({ kind: "close", id: id });
            });
          },
        };
      },
    };
  }

  /** The program's path of an address the page uses, or null for anything else. */
  function pathOf(address) {
    var url = String(address === null || address === undefined ? "" : address);
    if (/^\/(?!\/)/.test(url)) return url;
    if (url === ORIGIN || url.indexOf(ORIGIN + "/") === 0) return url.slice(ORIGIN.length) || "/";
    // An element or a Request resolved it against the frame's base, the ViVeSecBox page.
    var base = new URL(document.baseURI).origin;
    if (/^https?:/.test(base) && url.indexOf(base + "/api/") === 0) return url.slice(base.length);
    return null;
  }

  // -- navigation -----------------------------------------------------------------
  function navigate(address) {
    var path = pathOf(address);
    if (path === null) {
      if (/^https?:/.test(String(address))) nativeOpen(address, "_blank", "noopener");
    } else if (path === "/") bridge.reload();
    else if (/^\/login(\?|$)/.test(path)) bridge.leave();
    else save(path);
  }
  // `location` cannot be replaced; the loader renames it in the page's scripts.
  window.__vfLocation = {
    origin: ORIGIN,
    protocol: "https:",
    host: "viveflow.invalid",
    hostname: "viveflow.invalid",
    port: "",
    pathname: "/",
    search: "",
    hash: "",
    get href() {
      return ORIGIN + "/";
    },
    set href(address) {
      navigate(address);
    },
    assign: navigate,
    replace: navigate,
    reload: function () {
      bridge.reload();
    },
    toString: function () {
      return ORIGIN + "/";
    },
  };
  // Modules cannot be loaded through the tile.
  window.__vfImport = function () {
    return Promise.reject(new Error(bridge.texts.direct));
  };

  // -- requests -------------------------------------------------------------------
  var nativeFetch = window.fetch.bind(window);
  function get(path, script) {
    var request = { method: "GET", path: path, type: "", accept: "", body: null };
    if (script) request.script = true;
    return bridge.request(request);
  }
  window.fetch = function (input, init) {
    var path = pathOf(input instanceof Request ? input.url : input);
    if (path === null) return nativeFetch(input, init);
    var signal = (init && init.signal) || (input instanceof Request ? input.signal : null);
    var request;
    try {
      request = new Request(input instanceof Request ? input : ORIGIN + path, init);
    } catch (e) {
      return Promise.reject(e);
    }
    var bodyless = request.method === "GET" || request.method === "HEAD";
    var work = (bodyless ? Promise.resolve(null) : request.arrayBuffer())
      .then(function (body) {
        return bridge.request({
          method: request.method,
          path: path,
          type: bodyless ? "" : request.headers.get("content-type") || "",
          accept: request.headers.get("accept") || "",
          body: body,
        });
      })
      .then(function (answer) {
        var headers = new Headers({ "content-type": answer.type || "application/octet-stream" });
        if (answer.disposition) headers.set("content-disposition", answer.disposition);
        var empty = answer.status === 204 || answer.status === 205 || answer.status === 304;
        var known = answer.status >= 200 && answer.status <= 599;
        return new Response(empty ? null : answer.body, {
          status: known ? answer.status : 502,
          headers: headers,
        });
      });
    if (!signal) return work;
    return new Promise(function (resolve, reject) {
      var stop = function () {
        reject(signal.reason || new DOMException("aborted", "AbortError"));
      };
      if (signal.aborted) {
        stop();
        return;
      }
      signal.addEventListener("abort", stop, { once: true });
      work.then(resolve, reject);
    });
  };

  // -- WebSocket ------------------------------------------------------------------
  function FrameSocket(address) {
    var target = new EventTarget();
    var self = this;
    ["addEventListener", "removeEventListener", "dispatchEvent"].forEach(function (name) {
      self[name] = target[name].bind(target);
    });
    self.url = String(address);
    self.readyState = 0;
    self.binaryType = "blob";
    self.bufferedAmount = 0;
    self.protocol = "";
    self.extensions = "";
    self.onopen = self.onmessage = self.onclose = self.onerror = null;
    function emit(event) {
      var handler = self["on" + event.type];
      if (typeof handler === "function") handler.call(self, event);
      self.dispatchEvent(event);
    }
    var path = /^wss?:\/\/[^/]*(\/.*)$/.exec(self.url);
    self._link = bridge.socket(path ? path[1] : self.url, {
      open: function () {
        if (self.readyState !== 0) return;
        self.readyState = 1;
        emit(new Event("open"));
      },
      text: function (data) {
        emit(new MessageEvent("message", { data: data }));
      },
      bytes: function (buffer) {
        // Copied into this frame's own type.
        var own = new Uint8Array(new Uint8Array(buffer)).buffer;
        var data = self.binaryType === "arraybuffer" ? own : new Blob([own]);
        emit(new MessageEvent("message", { data: data }));
      },
      close: function (code, reason) {
        if (self.readyState === 3) return;
        self.readyState = 3;
        if (code === 1006) emit(new Event("error"));
        emit(new CloseEvent("close", { code: code, reason: reason, wasClean: code !== 1006 }));
      },
    });
  }
  FrameSocket.prototype.send = function (data) {
    if (this.readyState === 0) throw new DOMException("still connecting", "InvalidStateError");
    if (this.readyState !== 1) return;
    this._link.send(typeof data === "string" ? data : new Response(data).arrayBuffer());
  };
  FrameSocket.prototype.close = function () {
    if (this.readyState >= 2) return;
    this.readyState = 2;
    this._link.close();
  };
  ["CONNECTING", "OPEN", "CLOSING", "CLOSED"].forEach(function (name, value) {
    FrameSocket[name] = FrameSocket.prototype[name] = value;
  });
  window.WebSocket = FrameSocket;

  // -- downloads and new windows --------------------------------------------------
  function nameOf(path, answer) {
    var star = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(answer.disposition || "");
    var plain = /filename="?([^";]+)"?/i.exec(answer.disposition || "");
    try {
      if (star) return decodeURIComponent(star[1].trim());
    } catch (e) {
      // The plain name, then.
    }
    if (plain) return plain[1].trim();
    var asked = new URLSearchParams(path.split("?")[1] || "").get("path") || path.split("?")[0];
    return asked.split("/").filter(Boolean).pop() || "viveflow";
  }
  var nativeClick = HTMLAnchorElement.prototype.click;
  function save(path, name) {
    get(path)
      .then(function (answer) {
        if (answer.status !== 200) throw new Error("HTTP " + answer.status);
        var link = document.createElement("a");
        // A type of its own, so that the browser saves it and never shows it.
        link.href = URL.createObjectURL(
          new Blob([answer.body], { type: "application/octet-stream" }),
        );
        link.download = name || nameOf(path, answer);
        document.body.appendChild(link);
        nativeClick.call(link);
        link.remove();
        setTimeout(URL.revokeObjectURL, 60000, link.href);
      })
      .catch(function (error) {
        bridge.failed(error);
      });
  }
  function openPath(path, name) {
    // A page of the program in a window of its own needs the direct address.
    if (/^\/(app|app-preview|verify-ai|approvals|addin)(\/|\?|$)/.test(path))
      bridge.failed(new Error(bridge.texts.direct));
    else if (/^\/about(\?|$)/.test(path)) bridge.show(path);
    else save(path, name);
  }
  function follow(link) {
    var path = pathOf(link.getAttribute("href"));
    if (path === null) return false;
    openPath(path, link.getAttribute("download"));
    return true;
  }
  function onLink(event) {
    if (!event.defaultPrevented && follow(event.currentTarget)) event.preventDefault();
  }
  // The page stops some clicks on their way up, so the link itself listens: added when the click
  // sets out, it comes after the page's own handlers, which may have dealt with the click.
  window.addEventListener(
    "click",
    function (event) {
      var link = event.target && event.target.closest ? event.target.closest("a[href]") : null;
      if (!link || pathOf(link.getAttribute("href")) === null) return;
      link.removeEventListener("click", onLink);
      link.addEventListener("click", onLink, { once: true });
    },
    true,
  );
  HTMLAnchorElement.prototype.click = function () {
    if (this.isConnected || !follow(this)) nativeClick.call(this);
  };
  var nativeOpen = window.open.bind(window);
  window.open = function (address, target, features) {
    var path = address ? pathOf(address) : null;
    if (path === null) return nativeOpen(address, target, features);
    openPath(path);
    return null;
  };

  // -- pictures, media, frames, styles and scripts --------------------------------
  // An address of the program is held in an attribute, so that the browser never asks the
  // ViVeSecBox for it; the element is filled through the bridge.
  var native = {};
  function hold(element, address) {
    var path = pathOf(address);
    if (path === null) return false;
    setAttribute.call(element, HELD, path);
    // A picture loads before it is in the document (preloading); the rest when it gets there.
    if (element.isConnected || element.tagName === "IMG") fill(element);
    return true;
  }
  [
    ["HTMLImageElement", "src"],
    ["HTMLIFrameElement", "src"],
    ["HTMLMediaElement", "src"],
    ["HTMLSourceElement", "src"],
    ["HTMLScriptElement", "src"],
    ["HTMLLinkElement", "href"],
  ].forEach(function (pair) {
    var property = Object.getOwnPropertyDescriptor(window[pair[0]].prototype, pair[1]);
    native[pair[0]] = property.set;
    Object.defineProperty(window[pair[0]].prototype, pair[1], {
      configurable: true,
      enumerable: true,
      get: property.get,
      set: function (address) {
        if (!hold(this, address)) property.set.call(this, address);
      },
    });
  });
  var setAttribute = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    var key = String(name).toLowerCase();
    var loads = FRAMED.test(this.tagName) && key === (this.tagName === "LINK" ? "href" : "src");
    if (!loads || !hold(this, value)) setAttribute.call(this, name, value);
  };
  var LOADING =
    /(<(?:img|iframe|video|audio|source)\b[^>]*?\s)src=(["'])(?=\/(?!\/)|https:\/\/viveflow\.invalid\/)/gi;
  function held(html) {
    return String(html).replace(LOADING, "$1" + HELD + "=$2");
  }
  ["innerHTML", "outerHTML"].forEach(function (name) {
    var property = Object.getOwnPropertyDescriptor(Element.prototype, name);
    Object.defineProperty(Element.prototype, name, {
      configurable: true,
      enumerable: true,
      get: property.get,
      set: function (html) {
        property.set.call(this, html === null ? null : held(html));
      },
    });
  });
  var insertAdjacentHTML = Element.prototype.insertAdjacentHTML;
  Element.prototype.insertAdjacentHTML = function (where, html) {
    insertAdjacentHTML.call(this, where, held(html));
  };

  function textOf(answer) {
    return new TextDecoder().decode(answer.body);
  }
  function put(element, kind, source) {
    var fresh = document.createElement(kind);
    fresh.textContent = source;
    element.parentNode.insertBefore(fresh, element);
    element.dispatchEvent(new Event("load"));
  }
  function show(element, answer) {
    var address = URL.createObjectURL(new Blob([answer.body], { type: answer.type }));
    var tag = element.tagName;
    var set =
      tag === "IMG"
        ? native.HTMLImageElement
        : tag === "IFRAME"
          ? native.HTMLIFrameElement
          : tag === "SOURCE"
            ? native.HTMLSourceElement
            : native.HTMLMediaElement;
    set.call(element, address);
    if (tag === "SOURCE" && element.parentNode && element.parentNode.load)
      element.parentNode.load();
    if (tag === "IMG")
      element.addEventListener("load", URL.revokeObjectURL.bind(URL, address), { once: true });
  }
  function fill(element) {
    var path = pathOf(element.getAttribute(HELD));
    var tag = element.tagName;
    if (path === null || element.__vfPath === path) return;
    element.__vfPath = path;
    if (tag === "LINK" && element.rel !== "stylesheet") return;
    if (tag === "IFRAME" && /^\/app(-preview)?\//.test(path)) {
      bridge.failed(new Error(bridge.texts.direct));
      return;
    }
    get(path, tag === "SCRIPT")
      .then(function (answer) {
        if (element.__vfPath !== path) return;
        if (answer.status !== 200) throw new Error("HTTP " + answer.status);
        if (tag === "SCRIPT") put(element, "script", textOf(answer));
        else if (tag === "LINK") put(element, "style", textOf(answer));
        else if (tag === "IFRAME" && /^application\/pdf/i.test(answer.type))
          // The browser's own viewer does not run in a sandbox: the parent shows it.
          bridge.show(path);
        else if (tag === "IFRAME" && /^text\/html/i.test(answer.type))
          element.srcdoc = textOf(answer);
        else show(element, answer);
      })
      .catch(function () {
        element.dispatchEvent(new Event("error"));
      });
  }
  new MutationObserver(function (records) {
    records.forEach(function (record) {
      record.addedNodes.forEach(function (node) {
        if (node.nodeType !== 1) return;
        if (node.hasAttribute(HELD)) fill(node);
        node.querySelectorAll("[" + HELD + "]").forEach(fill);
      });
    });
  }).observe(document, { childList: true, subtree: true });
})();
