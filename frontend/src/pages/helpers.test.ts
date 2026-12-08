import { describe, expect, it } from "vitest";
import { passwordProblems } from "./Auth";
import { groupByDate, showLastQuestion } from "./History";
import { settingsProblems } from "./Settings";

describe("passwordProblems", () => {
  it("mirrors the API's password policy", () => {
    expect(passwordProblems("short1")).toEqual(["at least 10 characters"]);
    expect(passwordProblems("0123456789")).toEqual(["a letter"]);
    expect(passwordProblems("abcdefghijk")).toEqual(["a digit"]);
    expect(passwordProblems("correct horse 9")).toEqual([]);
  });
});

describe("settingsProblems", () => {
  it("enforces the API's bounds and the overlap rule", () => {
    expect(settingsProblems({ top_k: 8, chunk_size: 512, chunk_overlap: 64 })).toEqual([]);
    expect(settingsProblems({ top_k: 0, chunk_size: 512, chunk_overlap: 64 })).toHaveLength(1);
    expect(settingsProblems({ top_k: 8, chunk_size: 100, chunk_overlap: 0 })[0]).toMatch(/Chunk size/);
    expect(settingsProblems({ top_k: 8, chunk_size: 300, chunk_overlap: 151 })[0]).toMatch(/at most half/);
    expect(settingsProblems({ top_k: 8, chunk_size: 300, chunk_overlap: 150 })).toEqual([]);
  });
});

describe("groupByDate", () => {
  it("buckets by local-day recency", () => {
    const now = new Date(2026, 11, 8, 15, 0);
    const at = (d: number, h = 10) => new Date(2026, 11, d, h).toISOString();
    const groups = groupByDate([{ d: at(8) }, { d: at(7) }, { d: at(3) }, { d: at(1, 9) }, { d: new Date(2026, 9, 1).toISOString() }], (x) => x.d, now);
    expect(groups.map((g) => [g.label, g.items.length])).toEqual([
      ["Today", 1],
      ["Yesterday", 1],
      ["Previous 7 days", 2],
      ["Older", 1],
    ]);
  });
});

describe("showLastQuestion", () => {
  const long = "How do the Helios inverter efficiency figures in the field report compare with the  datasheet, and which one is more recent?";
  it("hides the last question when the title is that question, whole or shortened", () => {
    expect(showLastQuestion({ title: "What is the warranty?", last_question: "What is the warranty?" })).toBe(false);
    const title = long.split(/\s+/).join(" ").slice(0, 119).trimEnd() + "…";
    expect(showLastQuestion({ title, last_question: long })).toBe(false);
    expect(showLastQuestion({ title: "Anything", last_question: null })).toBe(false);
  });
  it("shows it after a rename or a different follow-up", () => {
    expect(showLastQuestion({ title: "Inverter review", last_question: "What is the warranty?" })).toBe(true);
    expect(showLastQuestion({ title: "What is the warranty?", last_question: "Who signed the memo?" })).toBe(true);
    expect(showLastQuestion({ title: "How do the Helios…", last_question: "Who signed the memo?" })).toBe(true);
  });
});
