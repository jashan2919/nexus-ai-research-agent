import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../lib/auth";
import type { DemoInfo, User } from "../lib/types";
import { DemoBanner, DemoSuggestions, StartDemoButton, formatDuration } from "./Demo";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const INFO: DemoInfo = {
  enabled: true,
  ttl_minutes: 240,
  documents: ["energy_report_2024.txt", "audit_2024.txt"],
  suggested_questions: [
    { label: "Fact lookup", question: "How much electricity did the solar farm generate in 2024?", mode: "auto" },
    { label: "Summary", question: "Summarize the NTX-401 Phase II trial.", mode: "summarize" },
  ],
};

const DEMO_USER: User = {
  id: "d1",
  email: "demo-abc@demo.invalid",
  full_name: "Demo visitor",
  created_at: "2026-12-09T10:00:00Z",
  is_demo: true,
  demo_expires_at: new Date(Date.now() + 90 * 60_000).toISOString(),
};

/** Answers by path; anything unexpected fails the test loudly instead of hanging. */
function stubApi(routes: Record<string, (init?: RequestInit) => Response>) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${new URL(url, "http://x").pathname.replace(/^\/api\/v1/, "")}`;
    const handler = routes[key];
    if (!handler) throw new Error(`unexpected request ${key}`);
    return handler(init);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderAt(element: ReactNode, path = "/") {
  const router = createMemoryRouter(
    [
      { path: "/", element },
      { path: "/app/research", element: <p>research workspace</p> },
      { path: "/register", element: <p>register page</p> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return router;
}

function signInAs(user: User) {
  sessionStorage.setItem("nexus.session", JSON.stringify({ token: "jwt", expiresAt: Date.now() + 3_600_000, user }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

describe("StartDemoButton", () => {
  it("renders nothing when the server has the demo switched off", async () => {
    const fetchMock = stubApi({ "GET /auth/demo": () => json({ ...INFO, enabled: false, documents: [], suggested_questions: [] }) });
    renderAt(<StartDemoButton />);
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /demo/i })).toBeNull();
  });

  it("starts a real demo workspace, keeps the session in this tab and opens research", async () => {
    const fetchMock = stubApi({
      "GET /auth/demo": () => json(INFO),
      "POST /auth/demo": () => json({ access_token: "demo-jwt", token_type: "bearer", expires_in: 14_400, user: DEMO_USER }, 201),
      "GET /auth/me": () => json(DEMO_USER),
    });
    const router = renderAt(<StartDemoButton />);
    await userEvent.click(await screen.findByRole("button", { name: "Try the live demo" }));
    expect(await screen.findByText("research workspace")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/app/research");
    expect(JSON.parse(sessionStorage.getItem("nexus.session") ?? "{}").user.is_demo).toBe(true);
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true);
  });

  it("explains why the demo could not start", async () => {
    stubApi({
      "GET /auth/demo": () => json(INFO),
      "POST /auth/demo": () => json({ error: { code: "service_unavailable", message: "All demo workspaces are in use. Please try again later, or create an account." } }, 503),
    });
    renderAt(<StartDemoButton />);
    await userEvent.click(await screen.findByRole("button", { name: "Try the live demo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("All demo workspaces are in use");
    expect(screen.getByRole("button", { name: "Try the live demo" })).toBeEnabled();
  });
});

describe("DemoBanner", () => {
  it("shows when the workspace is deleted, and offers a real account", async () => {
    signInAs(DEMO_USER);
    stubApi({ "GET /auth/me": () => json(DEMO_USER) });
    const router = renderAt(<DemoBanner />);
    const banner = await screen.findByRole("note", { name: "Demo workspace" });
    expect(banner).toHaveTextContent(/deleted at .+ \(in 1 h 30 min\)/);
    await userEvent.click(screen.getByRole("button", { name: "Create an account to keep your work" }));
    expect(await screen.findByText("register page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/register");
    expect(sessionStorage.getItem("nexus.session")).toBeNull();
  });

  it("is absent for a regular account", async () => {
    const regular: User = { id: "u1", email: "ada@example.com", full_name: "Ada", created_at: "2026-12-01T00:00:00Z" };
    signInAs(regular);
    stubApi({ "GET /auth/me": () => json(regular) });
    renderAt(
      <>
        <DemoBanner />
        <p>page</p>
      </>,
    );
    await screen.findByText("page");
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("DemoSuggestions", () => {
  it("lists the server's sample questions and hands back question and mode, without sending anything", async () => {
    signInAs(DEMO_USER);
    const fetchMock = stubApi({ "GET /auth/me": () => json(DEMO_USER), "GET /auth/demo": () => json(INFO) });
    const onPick = vi.fn();
    renderAt(<DemoSuggestions onPick={onPick} />);
    await userEvent.click(await screen.findByRole("button", { name: /Summarize the NTX-401 Phase II trial/ }));
    expect(onPick).toHaveBeenCalledWith("Summarize the NTX-401 Phase II trial.", "summarize");
    expect(fetchMock.mock.calls.every(([, init]) => (init?.method ?? "GET") === "GET")).toBe(true);
  });
});

describe("formatDuration", () => {
  it.each([
    [0.2, "1 min"],
    [45, "45 min"],
    [60, "1 h"],
    [240, "4 h"],
    [90, "1 h 30 min"],
    [239.98, "4 h"],
    [59.7, "1 h"],
  ])("%s minutes → %s", (minutes, text) => expect(formatDuration(minutes)).toBe(text));
});
