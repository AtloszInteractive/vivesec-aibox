import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Loader2 } from "lucide-react";

import { viveflowPrefix } from "@/lib/app-switch";
import {
  FlowChannel,
  FlowError,
  loadFile,
  openFlowPage,
  REFUSED,
  serveBridge,
} from "@/lib/viveflow-frame";
import { useLang } from "./i18n";

const ERROR_TEXT: Record<string, string> = {
  viveflow_forbidden:
    "Your account may not use ViveFlow. Ask an administrator for the “viveflow” role.",
  viveflow_license: "ViveFlow's licence has no free user left. Tell an administrator.",
  viveflow_unavailable: "ViveFlow does not answer now. Try again in a minute.",
};
const DIRECT_TEXT =
  "This part of ViveFlow does not open inside the ViVeSecBox. It works in ViveFlow's own tab, from the web page of the AI Box.";

/** ViveFlow on a ViVeSecBox tile, over the whole page; `back`: the app under it. */
export function ViveflowFrame({ back, onClose }: { back: string; onClose: () => void }) {
  const { tm } = useLang();
  const [page, setPage] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  // Shown outside the sandbox: an HTML text (still sandboxed, no scripts) or a PDF's address.
  const [shown, setShown] = useState<{ html?: string; src?: string; name?: string } | null>(null);
  const [round, setRound] = useState(0);
  // The frame outlives a change of these: it is loaded once per round.
  const latest = useRef({ tm, onClose });
  const frame = useRef<HTMLIFrameElement>(null);
  const greeted = useRef(false);
  useEffect(() => {
    latest.current = { tm, onClose };
  });

  useEffect(() => {
    const prefix = viveflowPrefix();
    const fetcher = globalThis.frameSocketFetcher;
    if (!prefix || !fetcher) return;
    let gone = false;
    const channel = new FlowChannel(fetcher, prefix);
    const failed = (error: unknown) => {
      if (gone) return;
      if (error instanceof FlowError) {
        const refused = REFUSED.has(error.code);
        const text = refused ? ERROR_TEXT.viveflow_forbidden : ERROR_TEXT.viveflow_unavailable;
        setNotice(latest.current.tm(ERROR_TEXT[error.code] ?? text));
        if (refused) setPage(null);
      } else setNotice(error instanceof Error ? error.message : String(error));
    };
    const show = (path: string) => {
      loadFile(channel, path)
        .then(({ type, body }) => {
          if (gone) return;
          if (/^application\/pdf/i.test(type)) {
            const src = URL.createObjectURL(new Blob([body], { type: "application/pdf" }));
            const asked = new URLSearchParams(path.split("?")[1]).get("path") ?? "viveflow.pdf";
            setShown({ src, name: asked.split("/").pop() });
          } else setShown({ html: new TextDecoder().decode(body) });
        })
        .catch(failed);
    };
    // The page's first message brings the port it speaks on; only its own frame may.
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.data !== "viveflow") return;
      if (!event.source || !event.ports[0]) return;
      greeted.current = true;
      serveBridge(event.ports[0], channel, {
        leave: () => latest.current.onClose(),
        reload: () => setRound((n) => n + 1),
        failed,
        show,
      });
    };
    window.addEventListener("message", onMessage);
    setPage(null);
    setNotice("");
    greeted.current = false;
    openFlowPage(channel, { direct: tm(DIRECT_TEXT) })
      .then((html) => !gone && setPage(html))
      .catch(failed);
    return () => {
      gone = true;
      window.removeEventListener("message", onMessage);
      channel.end();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per round, not per language
  }, [round]);

  useEffect(() => {
    const src = shown?.src;
    return src ? () => URL.revokeObjectURL(src) : undefined;
  }, [shown]);

  return (
    <div className="fixed inset-0 z-[90] flex flex-col bg-surface-1">
      <div className="flex items-center gap-3 border-b border-ink/10 px-3 py-1.5 text-xs text-ink/85">
        <button
          type="button"
          onClick={() => (shown ? setShown(null) : onClose())}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-ink/10 bg-ink/5 px-2.5 py-1 transition hover:bg-ink/10"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          {tm("Back to {app}").replace("{app}", shown ? "ViveFlow" : back)}
        </button>
        <span className="font-medium">ViveFlow</span>
        {shown?.src && (
          // The ViVeSecBox may not let its page show a PDF in a frame.
          <a href={shown.src} download={shown.name} className="underline">
            {tm("Download")}
          </a>
        )}
        {notice && (
          <span role="alert" className="min-w-0 flex-1 text-ink/70">
            {notice}
          </span>
        )}
      </div>
      {page === null && !notice && (
        <p className="flex flex-1 items-center justify-center gap-2 text-sm text-ink/70">
          <Loader2 className="h-4 w-4 animate-spin" />
          {tm("Opening {app}…").replace("{app}", "ViveFlow")}
        </p>
      )}
      {page !== null && (
        <iframe
          key={round}
          ref={frame}
          title="ViveFlow"
          srcDoc={page}
          sandbox="allow-scripts allow-forms allow-modals allow-downloads allow-popups allow-popups-to-escape-sandbox"
          allow="clipboard-write"
          onLoad={() => {
            // Loaded without a greeting: the page went somewhere the bridge did not catch,
            // and its address is not here.
            if (!greeted.current) setRound((n) => n + 1);
            greeted.current = false;
          }}
          className={`w-full flex-1 border-0 ${shown ? "hidden" : ""}`}
        />
      )}
      {shown?.html !== undefined && (
        <iframe
          title="ViveFlow"
          srcDoc={shown.html}
          sandbox=""
          className="w-full flex-1 border-0 bg-white"
        />
      )}
      {shown?.src && (
        <iframe title="ViveFlow" src={shown.src} className="w-full flex-1 border-0 bg-white" />
      )}
    </div>
  );
}
