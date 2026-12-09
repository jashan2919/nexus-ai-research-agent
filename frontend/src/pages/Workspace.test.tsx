import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../lib/auth";
import type { DemoInfo, DocumentItem, User } from "../lib/types";
import { Composer, DocumentPicker } from "./Workspace";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const INFO: DemoInfo = { enabled: true, ttl_minutes: 240, documents: ["energy_report_2024.txt", "audit_2024.txt"], suggested_questions: [] };

const DEMO_USER: User = {
  id: "d1",
  email: "demo-abc@demo.invalid",
  full_name: "Demo visitor",
  created_at: "2026-12-09T10:00:00Z",
  is_demo: true,
  demo_expires_at: new Date(Date.now() + 90 * 60_000).toISOString(),
};

function doc(n: number, filename = `report_${n}.txt`): DocumentItem {
  return {
    id: `doc${n}`, collection_id: null, filename, title: null, file_type: "txt", size_bytes: 100, status: "indexed", error_message: null,
    page_count: 1, chunk_count: 1, token_count: 10, flagged_chunk_count: 0, chunk_size: 800, chunk_overlap: 100, embedding_model: null,
    processing_ms: 5, created_at: "2026-12-09T10:00:00Z", updated_at: "2026-12-09T10:00:00Z", reindex_required: false,
  };
}

/** Answers GET /documents by its status/q/offset parameters; records every documents request. */
function stubDocuments(answer: (params: URLSearchParams) => { items: DocumentItem[]; total: number }) {
  const calls: URLSearchParams[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const u = new URL(url, "http://x");
      const path = u.pathname.replace(/^\/api\/v1/, "");
      if (path === "/documents") {
        calls.push(u.searchParams);
        return json(answer(u.searchParams));
      }
      if (path === "/auth/demo") return json(INFO);
      if (path === "/collections") return json([]);
      if (path === "/settings") return json({ error: { code: "not_found", message: "not stubbed" } }, 404);
      throw new Error(`unexpected request ${path}`);
    }),
  );
  return calls;
}

function renderWithApp(element: ReactNode) {
  sessionStorage.setItem("nexus.session", JSON.stringify({ token: "jwt", expiresAt: Date.now() + 3_600_000, user: DEMO_USER }));
  const router = createMemoryRouter([{ path: "/", element }], { initialEntries: ["/"] });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

const composer = <Composer conversation={null} draft={null} onDraftConsumed={() => {}} onCreated={() => {}} />;
const flush = (ms = 50) => new Promise((resolve) => setTimeout(resolve, ms));

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

describe("Composer in a demo workspace", () => {
  it("shows indexing progress while sample documents are still being processed", async () => {
    stubDocuments((p) => ({ items: [], total: p.get("status") === "indexed" ? 1 : p.get("status") === "pending" ? 1 : 0 }));
    renderWithApp(composer);
    expect(await screen.findByText(/Indexing the sample documents: 1 of 2 ready/)).toBeInTheDocument();
  });

  it("drops the banner and stops polling once nothing is left to index, even if a sample failed", async () => {
    // One of the two sample documents failed: one indexed, none pending or processing.
    const calls = stubDocuments((p) => ({ items: [], total: p.get("status") === "indexed" ? 1 : 0 }));
    renderWithApp(composer);
    await vi.waitFor(() => expect(calls.some((p) => p.get("status") === "processing")).toBe(true));
    await vi.waitFor(() => expect(calls.some((p) => p.get("status") === "indexed")).toBe(true));
    await flush();
    expect(screen.queryByText(/Indexing the sample documents/)).toBeNull();
    const seen = calls.length;
    await flush(2300); // the old banner polled every 2 s for good
    expect(calls.length).toBe(seen);
  });
});

describe("DocumentPicker", () => {
  it("searches indexed documents on the server and pages past the first 50", async () => {
    const all = Array.from({ length: 120 }, (_, i) => doc(i));
    const calls = stubDocuments((p) => {
      const q = p.get("q") ?? "";
      const matching = all.filter((d) => d.filename.includes(q));
      const offset = Number(p.get("offset") ?? 0);
      return { items: matching.slice(offset, offset + Number(p.get("limit"))), total: matching.length };
    });
    renderWithApp(<DocumentPicker onClose={() => {}} initial={[]} onApply={() => {}} />);
    expect(await screen.findByText("report_0.txt")).toBeInTheDocument();
    expect(calls[0].get("status")).toBe("indexed");

    await userEvent.click(screen.getByRole("button", { name: /Load more/ }));
    expect(await screen.findByText("report_99.txt")).toBeInTheDocument();
    expect(calls.at(-1)?.get("offset")).toBe("50");

    await userEvent.type(screen.getByRole("searchbox", { name: "Filter documents" }), "report_119");
    expect(await screen.findByText("report_119.txt")).toBeInTheDocument(); // never loaded before: found by the server
    expect(calls.at(-1)?.get("q")).toBe("report_119");
    expect(screen.queryByRole("button", { name: /Load more/ })).toBeNull();
  });
});
