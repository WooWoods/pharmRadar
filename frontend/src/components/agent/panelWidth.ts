export const PANEL_MIN_WIDTH = 420;
export const PANEL_DEFAULT_WIDTH = 560;
/** Leave at least this much of the main content visible beside the panel. */
export const MAIN_MIN_WIDTH = 360;

export function clampPanelWidth(width: number, available: number): number {
  const max = Math.max(PANEL_MIN_WIDTH, available);
  return Math.min(Math.max(width, PANEL_MIN_WIDTH), max);
}
