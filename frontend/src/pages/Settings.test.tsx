import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "../lib/auth";
import type { SettingsResponse } from "../lib/types";
import SettingsPage, { settingsProblems } from "./Settings";

// The server's defaults for a new account (backend/app/core/config.py).
const settings: SettingsResponse = {
  user: { llm_provider: "demo", llm_model: "extractive-demo", search_mode: "hybrid", top_k: 8, rerank_enabled: true, compression_enabled: true, chunk_size: 350, chunk_overlap: 60 },
  server: {
    llm_provider_default: "demo",
    available_models: { demo: ["extractive-demo"] },
    providers_configured: { demo: true, anthropic: false, openai: false },
    demo_mode: true,
    embedding_model: "hash",
    embedding_semantic: false,
    reranker: "heuristic",
    vector_store: "qdrant-embedded",
    task_backend: "inline",
    max_upload_mb: 25,
    allowed_file_types: [".pdf", ".docx", ".txt"],
    injection_policy: "redact",
  },
};

describe("SettingsPage", () => {
  it("accepts the server's own defaults, so the browser never blocks saving them", () => {
    const client = new QueryClient();
    client.setQueryData(["settings"], settings);
    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter>
            <SettingsPage />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );
    // A `step` on the number inputs once made 350/60 fail native validation ("nearest valid values are 336 and 352").
    const inputs = [screen.getByLabelText("Passages per search"), screen.getByLabelText("Chunk size (tokens)"), screen.getByLabelText("Overlap (tokens)")] as HTMLInputElement[];
    expect(inputs.map((i) => [i.id, i.validity.valid])).toEqual([["top_k", true], ["chunk_size", true], ["chunk_overlap", true]]);
    expect(settingsProblems(settings.user)).toEqual([]);
  });
});
