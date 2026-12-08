# AI selector (ViVeSec "AI" tab)

The page that replaces the two tiles of the ViVeSec **AI** tab ("Document AI" and
"Matrix AI") with one selector for the **Office AI** and the **Matrix AI**, in dark
and light mode. It is a static page, delivered like the bootloaders: the ViVeSec
hosts the files and loads `index.html` into the iframe of the tab.

The page loads nothing and calls no API: it needs no frame socket. A click on
"Kiválaszt" / "Select" tells the parent page which app the user picked; the
ViVeSec then opens that app as today (the Office AI bootloader under the UI version
the paired AI Box names, the Matrix AI bootloader).

## Files

| File           |                                                       |
| -------------- | ----------------------------------------------------- |
| `index.html`   | the page, with its styles inline                      |
| `ai-select.js` | language, theme, visible apps, messages to the parent |
| `img/*.webp`   | the illustrations, a dark and a light one per app     |
| `version.json` | the page's version and the commit it comes from       |

The page is the same for every release channel of the AI Box: it has a version of
its own (`ai-select-<version>.zip`), raised with every change sent to the ViVeSec.

The page needs `script-src 'self'` (one external script, no inline script),
`style-src 'unsafe-inline'` (inline styles) and `img-src 'self'` (the images next to
it), like the bootloaders.

## Messages to the parent page

`window.parent.postMessage(message, "*")`; the messages carry nothing but the choice.

```js
{ type: "vivesec-ai-ready",  protocol: 1, apps: ["office", "matrix"] } // page loaded
{ type: "vivesec-ai-select", protocol: 1, app: "office" }              // or "matrix"
```

Example on the ViVeSec side:

```js
window.addEventListener("message", (event) => {
  if (event.source !== aiFrame.contentWindow) return;
  const data = event.data;
  if (data?.type === "vivesec-ai-ready") {
    aiFrame.contentWindow.postMessage(
      { type: "vivesec-ai-config", lang: currentLanguage, theme: currentTheme },
      "*",
    );
  }
  if (data?.type === "vivesec-ai-select" && (data.app === "office" || data.app === "matrix")) {
    openAiApp(data.app); // what "Kiválaszt" does today
  }
});
```

## Settings from the parent page (optional)

Both ways may be used; a later message overrides the query string. Unknown values
are ignored.

| Setting | Values                                | Without it                                                                      |
| ------- | ------------------------------------- | ------------------------------------------------------------------------------- |
| `lang`  | `hu`, `en` (also `hu-HU`, `en-GB`, …) | the browser's language when it is Hungarian or English, else English            |
| `theme` | `dark`, `light`, `system`             | the browser's (`prefers-color-scheme`)                                          |
| `apps`  | `office`, `matrix` (a list)           | both; to show only the app(s) the room has. An empty or unknown list shows both |

- In the iframe URL: `index.html?lang=hu&theme=dark&apps=office,matrix`
- As a message, also later (e.g. when the user switches the theme):

  ```js
  aiFrame.contentWindow.postMessage({ type: "vivesec-ai-config", lang: "hu", theme: "light" }, "*");
  ```

  The page takes the message only from its parent window.

## Layout

The two cards share the height of the frame (at least 240 px each; below that the
page scrolls). Below 760 px width the illustrations are hidden.
