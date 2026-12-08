/** Collection colour names accepted by the API (`^[a-z]{3,16}$`) mapped to swatches. */
export const COLLECTION_COLORS: Record<string, string> = {
  ember: "#ff6b3d",
  ochre: "#e8b44f",
  mint: "#86d5b0",
  sky: "#8fb6ff",
  indigo: "#a59bff",
  rose: "#ff6476",
  stone: "#b8b0a0",
};

export const COLOR_NAMES = Object.keys(COLLECTION_COLORS);

export function collectionColor(name: string | null | undefined): string {
  return (name && COLLECTION_COLORS[name]) || COLLECTION_COLORS.stone;
}
