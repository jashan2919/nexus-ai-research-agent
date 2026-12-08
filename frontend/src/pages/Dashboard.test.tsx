import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { StatusBreakdown } from "./Dashboard";

describe("StatusBreakdown", () => {
  it("labels every status with its count and share, not colour alone", () => {
    render(<StatusBreakdown indexed={6} progress={1} failed={1} />);
    expect(screen.getByRole("img")).toHaveAccessibleName("Indexed 6, In progress 1, Failed 1");
    const legend = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(legend).toEqual(["Indexed675%", "In progress113%", "Failed113%"]);
  });

  it("names the hovered segment", async () => {
    render(<StatusBreakdown indexed={3} progress={0} failed={1} />);
    await userEvent.hover(screen.getByTitle("Failed: 1 (25%)"));
    expect(screen.getByText("Failed: 1 document (25%)")).toBeInTheDocument();
  });

  it("draws an empty track when there are no documents", () => {
    render(<StatusBreakdown indexed={0} progress={0} failed={0} />);
    expect(screen.queryByTitle(/Indexed:/)).toBeNull();
  });
});
