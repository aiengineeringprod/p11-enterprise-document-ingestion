// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import App from "./App";

afterEach(cleanup);

test("renders the disconnected workspace and every knowledge navigation item", () => {
  render(<App />);
  expect(screen.getByLabelText("API key")).toBeTruthy();
  for (const name of [
    "About this Project", "From the Book", "Code Explained",
    "Tools & Frameworks", "Term Glossary", "API Explorer",
  ]) {
    expect(screen.getByRole("button", { name })).toBeTruthy();
  }
});
