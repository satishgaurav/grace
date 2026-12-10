import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vite-plus/test";
import type { FieldSpec } from "../types";
import { FieldInput } from "./Field";

afterEach(cleanup);

const spec = (over: Partial<FieldSpec>): FieldSpec => ({
  key: "iq",
  label: "Quiescent current Iq",
  type: "float",
  default: 0,
  unit: "uA",
  scale: 1e-6,
  lo: 0,
  hi: 1e6,
  decimals: 3,
  choices: [],
  tip: "",
  ...over,
});

describe("FieldInput", () => {
  it("shows numbers in the field's unit and stores them in SI", () => {
    const onChange = vi.fn();
    render(<FieldInput spec={spec({})} value={5e-5} onChange={onChange} />);
    const input = screen.getByRole("textbox");
    expect((input as HTMLInputElement).value).toBe("50"); // 50 uA
    fireEvent.change(input, { target: { value: "120" } });
    fireEvent.blur(input);
    expect(onChange).toHaveBeenCalledWith(1.2e-4);
  });

  it("clamps to the field's range and ignores invalid input", () => {
    const onChange = vi.fn();
    render(
      <FieldInput
        spec={spec({ unit: "%", scale: 0.01, lo: 0, hi: 1 })}
        value={0.2}
        onChange={onChange}
      />,
    );
    const input = screen.getByRole("textbox") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "250" } });
    fireEvent.blur(input);
    expect(onChange).toHaveBeenLastCalledWith(1); // 100 %
    fireEvent.change(input, { target: { value: "abc" } });
    fireEvent.blur(input);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("follows the value when it changes outside the input (undo)", () => {
    const { rerender } = render(
      <FieldInput
        spec={spec({ type: "str", unit: "", scale: 1 })}
        value="LT3045"
        onChange={() => {}}
      />,
    );
    rerender(
      <FieldInput
        spec={spec({ type: "str", unit: "", scale: 1 })}
        value="LT3033"
        onChange={() => {}}
      />,
    );
    expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("LT3033");
  });

  it("renders choices as a select", () => {
    const onChange = vi.fn();
    render(
      <FieldInput
        spec={spec({ type: "choice", choices: ["on", "idle", "off"] })}
        value="idle"
        onChange={onChange}
      />,
    );
    const select = screen.getByRole("combobox") as HTMLSelectElement;
    expect(select.value).toBe("idle");
    fireEvent.change(select, { target: { value: "off" } });
    expect(onChange).toHaveBeenCalledWith("off");
  });
});

describe("FieldInput with a choice of units", () => {
  const rate = spec({
    key: "lane_rate",
    label: "Lane rate",
    unit: "Mbit/s",
    scale: 1e6,
    hi: 1e15,
    units: [
      ["Mbit/s", 1e6],
      ["Gbit/s", 1e9],
      ["MB/s", 8e6],
    ],
  });

  it("shows the value in the unit chosen and stores what is typed in base units", () => {
    const onChange = vi.fn();
    const onUnit = vi.fn();
    const { rerender } = render(
      <FieldInput spec={rate} value={2.5e9} onChange={onChange} unit={undefined} onUnit={onUnit} />,
    );
    const input = screen.getByRole("textbox") as HTMLInputElement;
    expect(input.value).toBe("2500"); // the field's own unit until another is picked
    fireEvent.change(screen.getByRole("combobox", { name: "Lane rate unit" }), {
      target: { value: "Gbit/s" },
    });
    expect(onUnit).toHaveBeenCalledWith("Gbit/s");
    rerender(
      <FieldInput spec={rate} value={2.5e9} onChange={onChange} unit="Gbit/s" onUnit={onUnit} />,
    );
    expect(input.value).toBe("2.5");
    rerender(
      <FieldInput spec={rate} value={2.5e9} onChange={onChange} unit="MB/s" onUnit={onUnit} />,
    );
    expect(input.value).toBe("312.5");
    fireEvent.change(input, { target: { value: "100" } });
    fireEvent.blur(input);
    expect(onChange).toHaveBeenCalledWith(800e6); // 100 MB/s = 800 Mbit/s
  });
});
