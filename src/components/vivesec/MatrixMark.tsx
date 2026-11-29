import { MATRIX_NAME, OFFICE_NAME } from "./brand";

/** The product's name in place of the ViVeSec logo, which the ViVeSec app
 *  around the bootloader builds already shows. */
export function MatrixMark() {
  return (
    <span className="select-none whitespace-nowrap text-lg font-semibold tracking-[0.18em] text-ink">
      {__AIBOX_BOOT_APP__ === "office" ? OFFICE_NAME : MATRIX_NAME}
    </span>
  );
}
