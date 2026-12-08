/** Citation markers the agent writes after claims: [1], [2, 3], [4; 5]. Not followed by "(" (a real link). */
const MARKER_RE = /\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\()/g;
/** Fenced code blocks and inline code are left untouched. */
const CODE_RE = /(```[\s\S]*?```|`[^`\n]*`)/g;

export const CITE_PREFIX = "#cite-";

/**
 * Rewrite citation markers into Markdown links (`[1](#cite-1)`) so the renderer can turn them
 * into interactive citation marks. Only numbers that correspond to a real citation are linked;
 * anything else stays as plain text, so the UI can never present an invented reference as a source.
 */
export function linkCitations(markdown: string, valid: ReadonlySet<number>): string {
  return markdown
    .split(CODE_RE)
    .map((part, i) =>
      i % 2 === 1
        ? part
        : part.replace(MARKER_RE, (whole, nums: string) => {
            const refs = nums.split(/\s*[,;]\s*/).map(Number);
            if (!refs.every((n) => valid.has(n))) return whole;
            return refs.map((n) => `[${n}](${CITE_PREFIX}${n})`).join("");
          }),
    )
    .join("");
}

export function citeRefFromHref(href: string | undefined): number | null {
  if (!href?.startsWith(CITE_PREFIX)) return null;
  const n = Number(href.slice(CITE_PREFIX.length));
  return Number.isInteger(n) ? n : null;
}
