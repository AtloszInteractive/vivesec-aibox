// Questions from the documents (E34 F3b/F5): what the box generated for each
// room from the documents every user of the room may see. The administrator
// sees them all, hides a single one or makes a room's again at once. A question
// drawn from a document this administrator may not see shows no text.

import { useCallback, useEffect, useState } from "react";
import { Eye, EyeOff, MessageSquareText, RefreshCw, Sparkles } from "lucide-react";

import {
  hideDocQuestion,
  listDocQuestions,
  regenerateDocQuestions,
  type AdminDocQuestionDrive,
  type AdminDocQuestions,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Badge, Button, Card, Notice, errorText, fill, formatTime } from "./ui";

const STATUS_TEXT: Record<AdminDocQuestionDrive["status"], string> = {
  ok: "Generated",
  empty: "No questions",
  failed: "Generation failed",
  none: "Not generated yet",
};

export function QuestionsTab() {
  const { tm, lang } = useLang();
  const [data, setData] = useState<AdminDocQuestions | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const code = lang.toLowerCase() as "en" | "hu" | "da" | "de";

  const load = useCallback(async () => {
    setBusy("load");
    setError("");
    try {
      setData(await listDocQuestions());
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setBusy(null);
    }
  }, [tm]);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(key: string, work: () => Promise<unknown>, done?: string) {
    setBusy(key);
    setError("");
    setNotice("");
    try {
      await work();
      if (done) setNotice(done);
      setData(await listDocQuestions());
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card
      title={tm("Questions from the documents")}
      icon={<MessageSquareText className="h-4 w-4" />}
      actions={
        <Button busy={busy === "load"} onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      }
    >
      <p className="mb-3 text-xs text-ink/60">
        {tm(
          "After documents are added, the AI writes a few typical questions for each room, only from the documents every user of the room may see. Users see them under “Based on your documents”, without approval.",
        )}
      </p>
      {data && !data.enabled && (
        <Notice tone="warn">
          {tm("Questions from the documents are turned off on this box.")}
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {notice && <Notice tone="ok">{notice}</Notice>}
      <div className="mt-3 space-y-3">
        {data?.drives.length === 0 && (
          <p className="text-xs text-ink/50">{tm("There are no rooms with documents yet.")}</p>
        )}
        {data?.drives.map((d) => (
          <div key={d.drive} className="rounded-xl border border-ink/10 p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{d.name}</span>
              <Badge tone={d.status === "failed" ? "bad" : d.status === "ok" ? "ok" : "neutral"}>
                {tm(STATUS_TEXT[d.status])}
              </Badge>
              {d.pending && <Badge tone="accent">{tm("In progress")}</Badge>}
              {d.generated_at ? (
                <span className="text-[11px] text-ink/50">{formatTime(d.generated_at, lang)}</span>
              ) : null}
              <div className="ml-auto">
                <Button
                  busy={busy === `regen:${d.drive}`}
                  disabled={!data.enabled || d.pending || busy !== null}
                  onClick={() =>
                    void act(
                      `regen:${d.drive}`,
                      () => regenerateDocQuestions(d.drive),
                      tm("The questions of the room are being made again."),
                    )
                  }
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  {tm("Generate again")}
                </Button>
              </div>
            </div>
            {d.status === "failed" && d.error && (
              <p className="mb-2 text-[11px] text-rose-700 dark:text-rose-200">{d.error}</p>
            )}
            <ul className="space-y-1">
              {d.questions.map((q) => (
                <li
                  key={q.id}
                  className={`flex items-start gap-2 text-xs ${q.hidden ? "opacity-50" : ""}`}
                >
                  <span className="min-w-0 flex-1">
                    {q.text ? (
                      (q.text[code] ?? q.text.en)
                    ) : (
                      <span className="italic text-ink/50">
                        {tm("Drawn from a document you may not see")}
                      </span>
                    )}
                    <span className="ml-2 text-[10.5px] text-ink/40">
                      {fill(tm("{n} documents"), { n: q.sources })}
                    </span>
                  </span>
                  {q.hidden && <Badge>{tm("Hidden")}</Badge>}
                  <Button
                    busy={busy === `hide:${d.drive}:${q.id}`}
                    disabled={busy !== null}
                    title={q.hidden ? tm("Show to users") : tm("Hide from users")}
                    onClick={() =>
                      void act(`hide:${d.drive}:${q.id}`, () =>
                        hideDocQuestion(d.drive, q.id, !q.hidden),
                      )
                    }
                  >
                    {q.hidden ? (
                      <Eye className="h-3.5 w-3.5" />
                    ) : (
                      <EyeOff className="h-3.5 w-3.5" />
                    )}
                    {q.hidden ? tm("Show") : tm("Hide")}
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}
