// Whether the signed-in user has the admin role, for hints only an
// administrator should see. The box checks the role again on every admin call.

import { useEffect, useState } from "react";

import { fetchGateSession } from "@/lib/auth/client";
import { ADMIN_ROLE } from "@/lib/auth/protocol";
import { adapterSession, embeddedAccount, isEmbedded } from "@/lib/rag/adapter-client";

export function useIsAdmin(): boolean {
  const [admin, setAdmin] = useState(false);
  useEffect(() => {
    let cancelled = false;
    const done = (value: boolean) => {
      if (!cancelled) setAdmin(value);
    };
    if (isEmbedded()) {
      void adapterSession()
        .then((s) => done(Boolean(embeddedAccount(s)?.roles.includes(ADMIN_ROLE))))
        .catch(() => undefined);
    } else {
      void fetchGateSession()
        .then((s) =>
          done(s.ok && s.standalone && s.authenticated && s.user.roles.includes(ADMIN_ROLE)),
        )
        .catch(() => undefined);
    }
    return () => {
      cancelled = true;
    };
  }, []);
  return admin;
}
