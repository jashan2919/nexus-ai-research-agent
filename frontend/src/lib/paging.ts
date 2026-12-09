/** Page size for the "Load more" lists (sessions, runs, reports, the document picker). */
export const PAGE_SIZE = 50;

/**
 * Next offset for an endpoint that returns a plain array (no total): a short page is the last one.
 * Use as `getNextPageParam` of an infinite query.
 */
export function nextArrayOffset<T>(last: T[], pages: T[][], size = PAGE_SIZE): number | undefined {
  return last.length < size ? undefined : pages.reduce((n, page) => n + page.length, 0);
}

/** Next offset for an endpoint that returns `{ items, total }`. */
export function nextPagedOffset<T>(last: { items: T[]; total: number }, pages: { items: T[] }[]): number | undefined {
  const loaded = pages.reduce((n, page) => n + page.items.length, 0);
  return last.items.length > 0 && loaded < last.total ? loaded : undefined;
}

/**
 * The items of every loaded page, each once. Offset paging over a list sorted by recency shifts when an
 * item moves up between two page loads (a session that got a new run), which would show it twice.
 */
export function uniqueById<T extends { id: string }>(pages: T[][] | undefined): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const page of pages ?? []) {
    for (const item of page) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        out.push(item);
      }
    }
  }
  return out;
}
