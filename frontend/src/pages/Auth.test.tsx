import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../lib/auth";
import { AuthPage } from "./Auth";

function renderAuth(mode: "login" | "register", initial = `/${mode}`) {
  const router = createMemoryRouter(
    [
      { path: "/login", element: <AuthPage mode="login" /> },
      { path: "/register", element: <AuthPage mode="register" /> },
      { path: "/app/*", element: <p>workspace home</p> },
    ],
    { initialEntries: [initial] },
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

const user = { id: "u1", email: "ada@example.com", full_name: "Ada", created_at: "2026-12-01T00:00:00Z" };

const jsonResponse = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Sign-in answers with `body`; the demo-availability probe answers "disabled" unless `demo` is given. */
function stubAuthApi(status: number, body: unknown, demo: unknown = { enabled: false, ttl_minutes: 240, documents: [], suggested_questions: [] }) {
  const fetchMock = vi.fn(async (url: string) => (url.endsWith("/auth/demo") ? jsonResponse(200, demo) : jsonResponse(status, body)));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("AuthPage", () => {
  it("blocks weak passwords on registration before calling the API", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderAuth("register");
    await userEvent.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(screen.getByText(/Password needs at least 10 characters, a digit/)).toBeInTheDocument();
    // The page may ask whether the demo is offered; it must never have tried to register.
    expect(fetchMock.mock.calls.map(([url]) => String(url)).filter((url) => !url.endsWith("/auth/demo"))).toEqual([]);
  });

  it("signs in, stores the session in this tab and follows a safe ?next", async () => {
    stubAuthApi(200, { access_token: "jwt", token_type: "bearer", expires_in: 3600, user });
    const router = renderAuth("login", "/login?next=%2Fapp%2Flibrary");
    await userEvent.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse 9");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("workspace home")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/app/library");
    expect(JSON.parse(sessionStorage.getItem("nexus.session") ?? "{}").token).toBe("jwt");
  });

  it("ignores off-site redirect targets", async () => {
    stubAuthApi(200, { access_token: "jwt", token_type: "bearer", expires_in: 3600, user });
    const router = renderAuth("login", "/login?next=https%3A%2F%2Fevil.example");
    await userEvent.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse 9");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("workspace home");
    expect(router.state.location.pathname).toBe("/app");
  });

  it("shows the API's error message on failed sign-in", async () => {
    stubAuthApi(401, { error: { code: "invalid_credentials", message: "Incorrect email or password" } });
    renderAuth("login");
    await userEvent.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong password 1");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password");
  });

  it("offers the no-sign-up demo only when the server enables it", async () => {
    stubAuthApi(401, {}, { enabled: true, ttl_minutes: 240, documents: ["a.txt", "b.txt", "c.pdf"], suggested_questions: [] });
    renderAuth("login");
    expect(await screen.findByRole("button", { name: "Explore the demo workspace" })).toBeInTheDocument();
    expect(screen.getByText(/3 sample documents.+deleted after 4 h/)).toBeInTheDocument();
  });

  it("hides the demo option when the server disables it", async () => {
    const fetchMock = stubAuthApi(401, {});
    renderAuth("login");
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByText("Just looking?")).toBeNull();
  });
});

describe("auth routing with the real route guards", () => {
  it("returns to the protected page that triggered sign-in", async () => {
    const { routes } = await import("../App");
    const me = { ...user };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/auth/login")) {
          return new Response(JSON.stringify({ access_token: "jwt", token_type: "bearer", expires_in: 3600, user: me }), { status: 200, headers: { "Content-Type": "application/json" } });
        }
        // Everything the protected pages load: keep them pending so only routing is under test.
        return new Promise<Response>(() => {});
      }),
    );
    const router = createMemoryRouter(routes, { initialEntries: ["/app/library"] });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>,
    );
    expect(router.state.location.pathname).toBe("/login");
    await userEvent.type(await screen.findByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse 9");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await vi.waitFor(() => expect(router.state.location.pathname).toBe("/app/library"));
  });
});
