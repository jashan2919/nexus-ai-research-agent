import { describe, expect, it } from "vitest";
import { fileExtension, validateFile } from "./upload";

const rules = { maxMb: 2, allowed: ["pdf", "docx", "txt"] };

describe("validateFile", () => {
  it("accepts supported files within the limit", () => {
    expect(validateFile({ name: "Report.PDF", size: 1024 }, rules)).toBeNull();
  });

  it("rejects unsupported or missing extensions", () => {
    expect(validateFile({ name: "notes.md", size: 10 }, rules)).toMatch(/Unsupported file type "\.md"/);
    expect(validateFile({ name: "README", size: 10 }, rules)).toMatch(/Unsupported file type\./);
    expect(validateFile({ name: ".pdf", size: 10 }, rules)).toMatch(/Unsupported/);
  });

  it("rejects empty and oversized files", () => {
    expect(validateFile({ name: "a.txt", size: 0 }, rules)).toBe("The file is empty.");
    expect(validateFile({ name: "a.txt", size: 2 * 1024 * 1024 + 1 }, rules)).toMatch(/2 MB limit/);
  });

  it("extracts lowercase extensions", () => {
    expect(fileExtension("a.b.DOCX")).toBe("docx");
    expect(fileExtension("noext")).toBe("");
  });
});
