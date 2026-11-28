import { createFileRoute } from "@tanstack/react-router";
import { NoAccessPage } from "@/components/vivesec/AuthPages";

export const Route = createFileRoute("/no-access")({
  head: () => ({
    meta: [{ title: "ViVeSec AI Box" }, { name: "robots", content: "noindex" }],
  }),
  component: NoAccessPage,
});
