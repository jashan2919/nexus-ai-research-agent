import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { AgentStep } from "../lib/types";
import { AgentTimeline } from "./AgentTimeline";

const base = { tool: null, detail: {}, duration_ms: null };
const t = (s: number) => new Date(1_700_000_000_000 + s * 1000).toISOString();

describe("AgentTimeline", () => {
  it("shows a waiting state before the first step arrives", () => {
    render(<AgentTimeline steps={[]} active />);
    expect(screen.getByText(/Waiting for the agent to start/)).toBeInTheDocument();
  });

  it("renders merged steps with phase, tool, offset and expandable detail", async () => {
    const steps: AgentStep[] = [
      { ...base, seq: 1, step_key: "plan", phase: "planning", status: "started", title: "Planning the research", created_at: t(0) },
      { ...base, seq: 2, step_key: "plan", phase: "planning", status: "completed", title: "Planned 2 sub-questions", duration_ms: 120, created_at: t(0.1) },
      {
        ...base,
        seq: 3,
        step_key: "search-1",
        phase: "retrieval",
        status: "completed",
        tool: "document_search",
        title: "Searched for battery efficiency",
        duration_ms: 35,
        detail: { input: { query: "round-trip efficiency" }, output: { hits: 5 } },
        created_at: t(1.5),
      },
    ];
    render(<AgentTimeline steps={steps} active={false} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("Planned 2 sub-questions")).toBeInTheDocument();
    expect(screen.getByText("document_search")).toBeInTheDocument();
    expect(screen.getByText("+1.50s")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: /Searched for battery efficiency/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("round-trip efficiency")).toBeInTheDocument();
  });
});
