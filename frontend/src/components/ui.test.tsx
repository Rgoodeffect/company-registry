import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { ErrorBox, Field, Pagination, ReasonDialog } from "./ui";

describe("Field", () => {
  it("names the control by its label and links the hint", () => {
    render(<Field label="رقم الملف" hint="كما في الملف الورقي"><input /></Field>);
    const input = screen.getByRole("textbox", { name: "رقم الملف" });
    expect(input).toHaveAccessibleDescription("كما في الملف الورقي");
  });
});

describe("ReasonDialog", () => {
  it("requires the minimum length and closes after success", async () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();
    render(<ReasonDialog title="إلغاء الشهادة" minLength={10} confirmLabel="إلغاء نهائي" onConfirm={onConfirm} onClose={onClose} />);
    const btn = screen.getByRole("button", { name: "إلغاء نهائي" });
    await userEvent.type(screen.getByRole("textbox", { name: /السبب/ }), "قصير");
    expect(btn).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: /السبب/ }), " بما يكفي الآن");
    await userEvent.click(btn);
    expect(onConfirm).toHaveBeenCalledWith("قصير بما يكفي الآن");
    expect(onClose).toHaveBeenCalled();
  });
  it("shows the server error and stays open", async () => {
    const onClose = vi.fn();
    render(<ReasonDialog title="رفض" onConfirm={() => Promise.reject(new ApiError(403, "فصل المهام: لا يجوز لك هذا الإجراء"))} onClose={onClose} />);
    await userEvent.type(screen.getByRole("textbox"), "سبب كافٍ");
    await userEvent.click(screen.getByRole("button", { name: "تأكيد" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("فصل المهام");
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("ErrorBox and Pagination", () => {
  it("lists problems", () => {
    render(<ErrorBox error={new ApiError(409, "الطلب غير جاهز", ["الرخصة منتهية", "لا سجل تجاري"])} />);
    expect(screen.getByRole("alert")).toHaveTextContent("الرخصة منتهية");
    expect(screen.getByText("لا سجل تجاري")).toBeInTheDocument();
  });
  it("pages", async () => {
    const onPage = vi.fn();
    render(<Pagination page={1} pageSize={25} total={60} onPage={onPage} />);
    await userEvent.click(screen.getByRole("button", { name: /التالي/ }));
    expect(onPage).toHaveBeenCalledWith(2);
  });
});
