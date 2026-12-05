// The organisation's logo (R-A2) on the company profile page: the box checks
// and cleans the picture, keeps it with the (shared) company profile and puts
// it in the built-in look of every file it writes. An own Word frame or slide
// master (Templates) replaces the built-in look, and its logo with it.

import { useCallback, useEffect, useRef, useState } from "react";
import { ImageIcon, Trash2, Upload } from "lucide-react";

import {
  deleteCompanyLogo,
  readCompanyLogoImage,
  uploadCompanyLogo,
  type CompanyState,
} from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { Button, Card, Notice, errorText, fill } from "./ui";

export function CompanyLogoCard({
  state,
  onState,
}: {
  state: CompanyState;
  onState: (next: CompanyState) => void;
}) {
  const { tm } = useLang();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<"upload" | "delete" | null>(null);
  const [feedback, setFeedback] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [image, setImage] = useState<string | null>(null);
  const logo = state.logo ?? null;
  const sha = logo?.sha256 ?? "";

  const loadImage = useCallback(async () => {
    if (!sha) {
      setImage(null);
      return;
    }
    try {
      setImage(await readCompanyLogoImage());
    } catch {
      setImage(null);
    }
  }, [sha]);

  useEffect(() => {
    void loadImage();
  }, [loadImage]);

  async function act(kind: "upload" | "delete", work: () => Promise<CompanyState>, done: string) {
    setBusy(kind);
    setFeedback(null);
    try {
      onState(await work());
      setFeedback({ tone: "ok", text: done });
    } catch (err) {
      setFeedback({ tone: "error", text: errorText(err, tm) });
    } finally {
      setBusy(null);
    }
  }

  const limits = state.logo_limits;
  return (
    <Card
      title={tm("Logo")}
      icon={<ImageIcon className="h-4 w-4" />}
      actions={
        <>
          <input
            ref={input}
            type="file"
            accept="image/png,image/jpeg,.png,.jpg,.jpeg"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file)
                void act("upload", () => uploadCompanyLogo(file), tm("The logo was saved."));
            }}
          />
          <Button
            kind="primary"
            busy={busy === "upload"}
            disabled={!state.configured || !!busy}
            onClick={() => input.current?.click()}
          >
            <Upload className="h-3.5 w-3.5" />
            {logo ? tm("Replace the logo") : tm("Upload a logo")}
          </Button>
          {logo && (
            <Button
              kind="danger"
              busy={busy === "delete"}
              disabled={!!busy}
              onClick={() => void act("delete", deleteCompanyLogo, tm("The logo was removed."))}
            >
              <Trash2 className="h-3.5 w-3.5" />
              {tm("Remove")}
            </Button>
          )}
        </>
      }
    >
      <p className="text-xs text-ink/65">
        {tm(
          "The logo appears in the page header of the Word and PDF files and on the slides the AI Box makes in its built-in look. A Word frame or a default slide master set under Templates replaces the built-in look, with its own logo.",
        )}
      </p>
      {limits && (
        <p className="mt-1 text-[11px] text-ink/50">
          {fill(tm("PNG or JPEG, at most {kb} KB and {px} pixels."), {
            kb: Math.round(limits.max_bytes / 1024),
            px: String(limits.max_pixels),
          })}
        </p>
      )}
      {logo ? (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <div className="grid h-16 min-w-24 place-items-center rounded-lg border border-ink/10 bg-white px-3">
            {image ? (
              <img src={image} alt={tm("Logo")} className="max-h-12 max-w-48 object-contain" />
            ) : (
              <ImageIcon className="h-5 w-5 text-ink/30" />
            )}
          </div>
          <p className="text-[11px] text-ink/60">
            {fill(tm("{format}, {w} × {h} pixels, {kb} KB"), {
              format: logo.format.toUpperCase(),
              w: logo.width,
              h: logo.height,
              kb: Math.max(1, Math.round(logo.size / 1024)),
            })}
          </p>
        </div>
      ) : (
        <p className="mt-3 text-xs text-ink/45">{tm("No logo yet.")}</p>
      )}
      {feedback && (
        <div className="mt-3">
          <Notice tone={feedback.tone}>{feedback.text}</Notice>
        </div>
      )}
    </Card>
  );
}
