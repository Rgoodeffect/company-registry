import { describe, expect, it } from "vitest";
import { daysLabel, dash, fmtDate, fmtDateTime, fmtSize } from "./format";

describe("format", () => {
  it("shows times in Tripoli (UTC+2) with Latin digits", () => {
    expect(fmtDateTime("2026-12-22T22:30:00Z")).toBe("2026-12-23 00:30");
    expect(fmtDateTime(null)).toBe("—");
  });
  it("keeps dates as stored", () => {
    expect(fmtDate("2027-01-31")).toBe("2027-01-31");
    expect(fmtDate(undefined)).toBe("—");
  });
  it("labels remaining days", () => {
    expect(daysLabel(30)).toBe("30 يوم");
    expect(daysLabel(0)).toBe("ينتهي اليوم");
    expect(daysLabel(-3)).toBe("منتهٍ منذ 3 يوم");
    expect(daysLabel(null)).toBe("—");
  });
  it("formats sizes and empty values", () => {
    expect(fmtSize(512)).toBe("512 بايت");
    expect(fmtSize(2048)).toBe("2 ك.ب");
    expect(fmtSize(5 * 1024 * 1024)).toBe("5.0 م.ب");
    expect(dash("")).toBe("—");
    expect(dash(0)).toBe("0");
  });
});
