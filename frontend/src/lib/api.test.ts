import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, buildUrl, errorFromResponse, errorMessage, request, setAuthToken, setUnauthorizedHandler } from "./api";

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });

afterEach(() => {
  setAuthToken(null);
  setUnauthorizedHandler(null);
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("builds URLs without empty query values", () => {
    expect(buildUrl("/documents", { status: "indexed", q: "", collection_id: null, limit: 5 })).toBe("/api/v1/documents?status=indexed&limit=5");
  });

  it("parses the backend error envelope", async () => {
    const err = await errorFromResponse(json(429, { error: { code: "rate_limited", message: "Slow down", request_id: "req-1" } }, { "Retry-After": "12" }));
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.message, err.requestId, err.retryAfter]).toEqual([429, "rate_limited", "Slow down", "req-1", 12]);
  });

  it("falls back to a readable message for non-JSON errors", async () => {
    const err = await errorFromResponse(new Response("<html>bad gateway</html>", { status: 503 }));
    expect(err.message).toBe("A backend service is unavailable.");
  });

  it("sends the bearer token and reports 401s to the session handler", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(401, { error: { code: "unauthorized", message: "Token expired" } }));
    vi.stubGlobal("fetch", fetchMock);
    const onUnauthorized = vi.fn();
    setAuthToken("tok");
    setUnauthorizedHandler(onUnauthorized);
    await expect(request("/auth/me")).rejects.toMatchObject({ status: 401, message: "Token expired" });
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer tok");
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("turns network failures into a clear ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(request("/dashboard")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("formats validation errors with the offending field", () => {
    const err = new ApiError(422, "validation_error", "Some fields are invalid", { details: [{ loc: ["body", "question"], msg: "too short" }] });
    expect(errorMessage(err)).toBe("Some fields are invalid: question — too short");
  });
});
