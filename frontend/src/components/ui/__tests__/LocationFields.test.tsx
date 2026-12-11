import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LocationFields } from "../LocationFields";

function TestHarness() {
  const [country, setCountry] = useState("");
  const [state, setState] = useState("");
  const [city, setCity] = useState("");

  return (
    <LocationFields
      idPrefix="test"
      country={country}
      state={state}
      city={city}
      onCountryChange={setCountry}
      onStateChange={setState}
      onCityChange={setCity}
      required
    />
  );
}

describe("LocationFields (Country -> State -> City)", () => {
  it("renders Country followed by State followed by City with dropdown buttons", () => {
    render(<TestHarness />);

    const inputs = screen.getAllByRole("combobox");
    expect(inputs.map((el) => el.id)).toEqual(["test-country", "test-state", "test-city"]);

    expect(screen.getByTestId("test-country-toggle")).toBeTruthy();
    expect(screen.getByTestId("test-state-toggle")).toBeTruthy();
    expect(screen.getByTestId("test-city-toggle")).toBeTruthy();
  });

  it("allows picking Country -> State -> City from dropdowns with cascading options", () => {
    render(<TestHarness />);

    // Open Country dropdown via button and pick India
    fireEvent.click(screen.getByTestId("test-country-toggle"));
    fireEvent.mouseDown(screen.getByRole("option", { name: "India" }));
    expect((screen.getByLabelText(/Country/i) as HTMLInputElement).value).toBe("India");

    // Open State dropdown via button and pick Maharashtra
    fireEvent.click(screen.getByTestId("test-state-toggle"));
    fireEvent.mouseDown(screen.getByRole("option", { name: "Maharashtra" }));
    expect((screen.getByLabelText(/State/i) as HTMLInputElement).value).toBe("Maharashtra");

    // Open City dropdown via button and pick Pune
    fireEvent.click(screen.getByTestId("test-city-toggle"));
    fireEvent.mouseDown(screen.getByRole("option", { name: "Pune" }));
    expect((screen.getByLabelText(/City/i) as HTMLInputElement).value).toBe("Pune");
  });

  it("allows typing custom free-text values not present in the dropdown", () => {
    render(<TestHarness />);

    const countryInput = screen.getByLabelText(/Country/i) as HTMLInputElement;
    const stateInput = screen.getByLabelText(/State/i) as HTMLInputElement;
    const cityInput = screen.getByLabelText(/City/i) as HTMLInputElement;

    fireEvent.change(countryInput, { target: { value: "Wakanda" } });
    fireEvent.change(stateInput, { target: { value: "Golden Tribe" } });
    fireEvent.change(cityInput, { target: { value: "Birnin Zana" } });

    expect(countryInput.value).toBe("Wakanda");
    expect(stateInput.value).toBe("Golden Tribe");
    expect(cityInput.value).toBe("Birnin Zana");
  });
});
