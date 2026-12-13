// The case numbers tab: the card of the case number settings on a page of its
// own. Without a template folder (ADAPTER_TEMPLATES_DIR) the box cannot keep
// them, so the tab says why there is no case numbering instead.

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

import { readCompany } from "@/lib/auth/admin-client";
import { useLang } from "../i18n";
import { CaseNumberCard } from "./CaseNumberCard";
import { Button, Notice, errorText } from "./ui";

export function CaseNumbersTab() {
  const { tm } = useLang();
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setConfigured((await readCompany()).configured);
      setError("");
    } catch (err) {
      setError(errorText(err, tm));
    } finally {
      setLoading(false);
    }
  }, [tm]);

  useEffect(() => {
    void load();
  }, [load]);

  if (configured === null) {
    return (
      <div className="space-y-4">
        {error && <Notice tone="error">{error}</Notice>}
        <Button busy={loading} onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" />
          {tm("Refresh")}
        </Button>
      </div>
    );
  }
  if (!configured) {
    return (
      <Notice tone="warn">
        {tm(
          "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR), so there is no case numbering: users type the case number freely.",
        )}
      </Notice>
    );
  }
  return <CaseNumberCard onSaved={() => undefined} />;
}
