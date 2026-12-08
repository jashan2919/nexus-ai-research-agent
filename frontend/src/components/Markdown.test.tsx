import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Markdown } from "./Markdown";

describe("Markdown", () => {
  it("turns only real citation markers into source buttons", async () => {
    const onCite = vi.fn();
    render(
      <Markdown citations={new Set([1, 2])} activeCitation={2} onCitationClick={onCite}>
        {"Output fell 4% [1]. Audit disagrees [2]. Invented claim [9]."}
      </Markdown>,
    );
    expect(screen.getByRole("button", { name: "Source 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Source 2" })).toHaveAttribute("data-active", "true");
    expect(screen.queryByRole("button", { name: "Source 9" })).not.toBeInTheDocument();
    expect(screen.getByText(/Invented claim \[9\]/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Source 1" }));
    expect(onCite).toHaveBeenCalledWith(1);
  });

  it("never renders raw HTML or remote images, and isolates external links", () => {
    const { container } = render(<Markdown>{'<script>alert(1)</script>\n\n![tracker](https://evil.example/p.png)\n\n[docs](https://example.com)'}</Markdown>);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("[image: tracker]")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "docs" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  });
});
