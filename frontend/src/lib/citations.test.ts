import { describe, expect, it } from "vitest";
import { citeRefFromHref, linkCitations } from "./citations";

describe("linkCitations", () => {
  const valid = new Set([1, 2, 3]);

  it("links valid single and grouped markers", () => {
    expect(linkCitations("Output fell [1]. Both agree [2, 3].", valid)).toBe("Output fell [1](#cite-1). Both agree [2](#cite-2)[3](#cite-3).");
  });

  it("never links a marker that does not map to a real citation", () => {
    expect(linkCitations("Invented [7] and mixed [1, 9].", valid)).toBe("Invented [7] and mixed [1, 9].");
  });

  it("leaves code and existing links untouched", () => {
    const md = "Use `arr[1]` and see [2](https://example.com).\n```\nx[3]\n```";
    expect(linkCitations(md, valid)).toBe(md);
  });

  it("parses cite hrefs", () => {
    expect(citeRefFromHref("#cite-12")).toBe(12);
    expect(citeRefFromHref("https://x.y/#cite-1")).toBeNull();
    expect(citeRefFromHref(undefined)).toBeNull();
  });
});
