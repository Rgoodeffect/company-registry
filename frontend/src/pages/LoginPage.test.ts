import { describe, expect, it } from "vitest";
import { safeNext } from "./LoginPage";

describe("safeNext", () => {
  it("accepts internal paths", () => {
    expect(safeNext("/companies?q=x#top")).toBe("/companies?q=x#top");
    expect(safeNext("/requests/1")).toBe("/requests/1");
  });
  it.each([null, "", "https://evil.example", "//evil.example", "/\\evil.example", "/\t/evil.example", "/\n/evil.example", "javascript:alert(1)"])(
    "rejects %j", (v) => expect(safeNext(v)).toBe("/"));
});
