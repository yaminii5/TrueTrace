import { COUNTRIES, getCitiesForState, getStatesForCountry } from "../../lib/locations";
import { Combobox } from "./Combobox";

export interface LocationFieldsProps {
  idPrefix: string;
  country: string;
  state: string;
  city: string;
  onCountryChange: (value: string) => void;
  onStateChange: (value: string) => void;
  onCityChange: (value: string) => void;
  countryError?: string;
  stateError?: string;
  cityError?: string;
  required?: boolean;
}

export function LocationFields({
  idPrefix,
  country,
  state,
  city,
  onCountryChange,
  onStateChange,
  onCityChange,
  countryError,
  stateError,
  cityError,
  required = false,
}: LocationFieldsProps) {
  const stateOptions = getStatesForCountry(country);
  const cityOptions = getCitiesForState(country, state);

  return (
    <>
      <Combobox
        id={`${idPrefix}-country`}
        label="Country"
        value={country}
        onChange={onCountryChange}
        onSelectOption={(nextCountry) => {
          if (nextCountry.trim().toLowerCase() !== country.trim().toLowerCase()) {
            onStateChange("");
            onCityChange("");
          }
        }}
        options={COUNTRIES}
        placeholder="India"
        required={required}
        error={countryError}
      />
      <Combobox
        id={`${idPrefix}-state`}
        label="State"
        value={state}
        onChange={onStateChange}
        onSelectOption={(nextState) => {
          if (nextState.trim().toLowerCase() !== state.trim().toLowerCase()) {
            onCityChange("");
          }
        }}
        options={stateOptions}
        placeholder="Maharashtra"
        required={required}
        error={stateError}
        emptyMessage={
          country.trim()
            ? "No preset states — type any state or province"
            : "Select or type a country first, or type any state"
        }
      />
      <Combobox
        id={`${idPrefix}-city`}
        label="City"
        value={city}
        onChange={onCityChange}
        options={cityOptions}
        placeholder="Pune"
        required={required}
        error={cityError}
        emptyMessage={
          state.trim()
            ? "No preset cities — type any city"
            : "Select or type a state first, or type any city"
        }
      />
    </>
  );
}
