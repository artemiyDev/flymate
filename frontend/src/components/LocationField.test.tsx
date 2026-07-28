import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { ApiClient } from "../api";
import { translations } from "../i18n";
import { LocationField } from "./LocationField";


it("searches the airport directory and selects an IATA code", async () => {
  const searchLocations = vi.fn().mockResolvedValue([
    {
      code: "SVO",
      name: "Шереметьево",
      kind: "airport",
      country_code: "RU",
    },
  ]);
  const onChange = vi.fn();

  render(
    <LocationField
      id="origin"
      label="Откуда"
      value=""
      onChange={onChange}
      client={{ searchLocations } as unknown as ApiClient}
      copy={translations("ru")}
    />,
  );

  fireEvent.change(screen.getByLabelText("Откуда"), { target: { value: "шер" } });
  await waitFor(() => expect(searchLocations).toHaveBeenCalledWith("шер"));
  fireEvent.mouseDown(await screen.findByRole("button", { name: /SVO.*Шереметьево.*RU/i }));

  expect(onChange).toHaveBeenLastCalledWith("SVO");
  expect(screen.getByLabelText("Откуда")).toHaveValue("SVO");
});
