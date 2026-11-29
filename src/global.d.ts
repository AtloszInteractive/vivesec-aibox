// Transport hook for the ViVeSec embedding: when the AIBox UI is loaded inside
// the ViVeSecBox iframe, the embedding index.html defines this global before the
// app bundle runs, and every server-function call is tunnelled through it.
declare global {
  // eslint-disable-next-line no-var
  var frameSocketFetcher: typeof fetch | undefined;
  /** Set by the Matrix bootloader (matrix_boot/): the API prefix of the tunnel. */
  var matrixApiPrefix: string | undefined;
  /** Release identity injected by vite.config.ts (see src/lib/build-info.ts). */
  const __AIBOX_BUILD__: import("./lib/build-info").BuildInfo;
  /** The app of a bootloader build (`npm run build:matrix`, `npm run build:office`),
   *  which runs inside the ViVeSec app; "" in every other build. */
  const __AIBOX_BOOT_APP__: "matrix" | "office" | "";
}

export {};
