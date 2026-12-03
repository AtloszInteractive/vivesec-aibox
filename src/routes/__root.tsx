import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  Outlet,
  Link,
  createRootRouteWithContext,
  useRouter,
  HeadContent,
  Scripts,
} from "@tanstack/react-router";

import appCss from "../styles.css?url";
import bootCss from "../styles.css?inline";
import { THEME_INIT_SCRIPT } from "@/components/vivesec/theme";

// Vite bakes the deploy prefix in at build time; keeps the PWA assets resolvable
// when ViVeSec mounts the embed bundle under a sub-path.
const BASE = import.meta.env.BASE_URL;

function NotFoundComponent() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <div className="max-w-md text-center">
        <h1 className="text-7xl font-bold text-foreground">404</h1>
        <h2 className="mt-4 text-xl font-semibold text-foreground">Page not found</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          The page you're looking for doesn't exist or has been moved.
        </p>
        <div className="mt-6">
          <Link
            to="/"
            className="inline-flex items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
          >
            Go home
          </Link>
        </div>
      </div>
    </div>
  );
}

function ErrorComponent({ error, reset }: { error: Error; reset: () => void }) {
  console.error(error);
  const router = useRouter();

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <div className="max-w-md text-center">
        <h1 className="text-xl font-semibold tracking-tight text-foreground">
          This page didn't load
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Something went wrong on our end. You can try refreshing or head back home.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          <button
            onClick={() => {
              router.invalidate();
              reset();
            }}
            className="inline-flex items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
          >
            Try again
          </button>
          <a
            href="/"
            className="inline-flex items-center justify-center rounded-md border border-input bg-background px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-accent"
          >
            Go home
          </a>
        </div>
      </div>
    </div>
  );
}

export const Route = createRootRouteWithContext<{ queryClient: QueryClient }>()({
  head: () => ({
    meta: [
      { charSet: "utf-8" },
      { name: "viewport", content: "width=device-width, initial-scale=1" },
      { title: "ViVeSec AI Box" },
      {
        name: "description",
        content:
          "Offline-first enterprise AI workspace with encrypted chat, agents, and secure document drive.",
      },
      { name: "author", content: "ViVeTech" },
      { property: "og:title", content: "ViVeSec AI Box" },
      {
        property: "og:description",
        content:
          "Offline-first enterprise AI workspace with encrypted chat, agents, and secure document drive.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
      { name: "theme-color", content: "#1B272D" },
      { name: "mobile-web-app-capable", content: "yes" },
      { name: "apple-mobile-web-app-capable", content: "yes" },
      { name: "apple-mobile-web-app-status-bar-style", content: "black-translucent" },
      { name: "apple-mobile-web-app-title", content: "ViVeSec" },
    ],
    links: [
      // The Matrix and Office AI bundles carry their CSS in a <style> element
      // (RootShell): a data: stylesheet link is refused by the ViVeSec page's
      // Content-Security-Policy (style-src 'self' 'unsafe-inline').
      ...(__AIBOX_BOOT_APP__ ? [] : [{ rel: "stylesheet", href: appCss }]),
      { rel: "manifest", href: `${BASE}manifest.webmanifest` },
      { rel: "apple-touch-icon", href: `${BASE}icons/apple-touch-icon.png` },
      { rel: "icon", type: "image/x-icon", href: `${BASE}favicon.ico` },
    ],
  }),
  shellComponent: RootShell,
  component: RootComponent,
  notFoundComponent: NotFoundComponent,
  errorComponent: ErrorComponent,
});

function RootShell({ children }: { children: React.ReactNode }) {
  // The server renders the dark theme; the head script switches to the stored or
  // system theme before the first paint, hence the expected class mismatch.
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <head>
        <HeadContent />
        {__AIBOX_BOOT_APP__ ? (
          // The prerendered CSS and the client's differ only in minification.
          <style suppressHydrationWarning dangerouslySetInnerHTML={{ __html: bootCss }} />
        ) : null}
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        {children}
        <Scripts />
        <script
          dangerouslySetInnerHTML={{
            // Skipped under the ViVeSec embedding: a service worker would
            // intercept fetches and bypass their frame-socket transport.
            __html: `if(!self.frameSocketFetcher&&'serviceWorker' in navigator){window.addEventListener('load',function(){navigator.serviceWorker.register('${BASE}sw.js').catch(function(e){console.error('SW registration failed',e)})})}`,
          }}
        />
      </body>
    </html>
  );
}

function RootComponent() {
  const { queryClient } = Route.useRouteContext();

  return (
    <QueryClientProvider client={queryClient}>
      {/* Required: nested routes render here. Removing <Outlet /> breaks all child routes. */}
      <Outlet />
    </QueryClientProvider>
  );
}
