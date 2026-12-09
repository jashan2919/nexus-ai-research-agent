import { describe, expect, it } from "vitest";
import { PAGE_SIZE, nextArrayOffset, nextPagedOffset, uniqueById } from "./paging";

const items = (n: number, from = 0) => Array.from({ length: n }, (_, i) => ({ id: `i${from + i}` }));

describe("nextArrayOffset", () => {
  it("asks for the next page after a full one and stops after a short one", () => {
    const first = items(PAGE_SIZE);
    expect(nextArrayOffset(first, [first])).toBe(PAGE_SIZE);
    const second = items(3, PAGE_SIZE);
    expect(nextArrayOffset(second, [first, second])).toBeUndefined();
    expect(nextArrayOffset([], [[]])).toBeUndefined();
  });
});

describe("nextPagedOffset", () => {
  it("continues until the total is loaded", () => {
    const first = { items: items(50), total: 120 };
    expect(nextPagedOffset(first, [first])).toBe(50);
    const last = { items: items(20, 100), total: 120 };
    expect(nextPagedOffset(last, [first, { items: items(50, 50), total: 120 }, last])).toBeUndefined();
    // An empty page ends the list even if the total moved on meanwhile (rows deleted under us).
    expect(nextPagedOffset({ items: [], total: 120 }, [first, { items: [], total: 120 }])).toBeUndefined();
  });
});

describe("uniqueById", () => {
  it("keeps the first copy of an item that shifted into the next page", () => {
    expect(uniqueById([[{ id: "a" }, { id: "b" }], [{ id: "b" }, { id: "c" }]]).map((i) => i.id)).toEqual(["a", "b", "c"]);
    expect(uniqueById(undefined)).toEqual([]);
  });
});
