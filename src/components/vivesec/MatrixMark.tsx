import { useEffect, useState } from "react";

import { currentApp } from "@/lib/app-switch";
import { MATRIX_NAME, OFFICE_NAME } from "./brand";

/** The product's name in place of the ViVeSec logo, which the ViVeSec app
 *  around the bootloader builds already shows. The build names the first
 *  render; the tile's stored app choice is only known in the browser. */
export function MatrixMark() {
  const [office, setOffice] = useState(__AIBOX_BOOT_APP__ === "office");
  useEffect(() => {
    setOffice(currentApp() === "office");
  }, []);
  return (
    <span className="select-none whitespace-nowrap text-lg font-semibold tracking-[0.18em] text-ink">
      {office ? OFFICE_NAME : MATRIX_NAME}
    </span>
  );
}
