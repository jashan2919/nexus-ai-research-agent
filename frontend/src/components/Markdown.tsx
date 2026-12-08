import { memo, useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { citeRefFromHref, linkCitations } from "../lib/citations";
import { cx } from "./ui";

interface MarkdownProps {
  children: string;
  /** Citation numbers that exist for this answer; other [n] markers are left as plain text. */
  citations?: ReadonlySet<number>;
  activeCitation?: number | null;
  onCitationClick?: (ref: number) => void;
  compact?: boolean;
  className?: string;
}

/**
 * Renders model/report Markdown safely: raw HTML is never rendered (react-markdown escapes it and
 * sanitises link protocols), external links open in a new tab without referrer, and citation
 * markers become footnote buttons wired to the source panel.
 */
export const Markdown = memo(function Markdown({ children, citations, activeCitation, onCitationClick, compact, className }: MarkdownProps) {
  const source = useMemo(() => (citations?.size ? linkCitations(children, citations) : children), [children, citations]);
  const components = useMemo<Components>(
    () => ({
      a({ href, children: label }) {
        const ref = citeRefFromHref(href);
        if (ref !== null) {
          return (
            <button
              type="button"
              className="cite"
              data-active={activeCitation === ref}
              aria-label={`Source ${ref}`}
              title={`Show source ${ref}`}
              onClick={() => onCitationClick?.(ref)}
            >
              {ref}
            </button>
          );
        }
        return (
          <a href={href} target="_blank" rel="noopener noreferrer nofollow">
            {label}
          </a>
        );
      },
      img({ alt }) {
        // Images in model output could be used to exfiltrate data via URLs; show alt text only.
        return <span className="text-paper-mute italic">[image: {alt}]</span>;
      },
      table({ children: rows }) {
        return (
          <div className="overflow-x-auto">
            <table>{rows}</table>
          </div>
        );
      },
    }),
    [activeCitation, onCitationClick],
  );
  return (
    <div className={cx("md", compact && "md-compact", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {source}
      </ReactMarkdown>
    </div>
  );
});
