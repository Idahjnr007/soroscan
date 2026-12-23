import { act, fireEvent, render, screen } from "@testing-library/react";
import OrgSettingsExportImport from "./OrgSettingsExportImport";

async function selectSettingsFile(
  container: HTMLElement,
  content: string,
  name = "settings.json"
) {
  const input = container.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) {
    throw new Error("Settings file input was not rendered.");
  }

  const file = new File([content], name, { type: "application/json" });
  await act(async () => {
    fireEvent.change(input, { target: { files: [file] } });
  });
}

describe("OrgSettingsExportImport", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("shows Zod validation messages unchanged and applies no invalid settings", async () => {
    const { container } = render(<OrgSettingsExportImport />);

    await selectSettingsFile(
      container,
      JSON.stringify({
        version: 1,
        exportedAt: "not-a-date",
        notifications: { webhookUrl: "not-a-url" },
      })
    );

    expect(
      await screen.findByText("Validate passed. Review the JSON below before applying.")
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Confirm and apply imported settings" })
    );

    expect(
      await screen.findByText(/Import failed — no changes were applied/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/exportedAt: exportedAt must be an ISO-8601 datetime/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/notifications\.webhookUrl: webhookUrl must be a valid URL/)
    ).toBeInTheDocument();
    expect(localStorage.getItem("theme")).toBeNull();
    expect(localStorage.getItem("notificationPrefs")).toBeNull();
  });

  it("applies a valid settings file after confirmation", async () => {
    const { container } = render(<OrgSettingsExportImport />);

    await selectSettingsFile(
      container,
      JSON.stringify({
        version: 1,
        exportedAt: "2026-12-23T12:00:00.000Z",
        theme: "light",
        notifications: { webhookUrl: "https://hooks.example.com" },
      })
    );

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Confirm and apply imported settings",
      })
    );

    expect(
      await screen.findByText("✓ Settings applied successfully")
    ).toBeInTheDocument();
    expect(localStorage.getItem("theme")).toBe("light");
    expect(JSON.parse(localStorage.getItem("notificationPrefs") ?? "{}"))
      .toEqual({ webhookUrl: "https://hooks.example.com" });
  });

  it("shows a clear error for malformed JSON", async () => {
    const { container } = render(<OrgSettingsExportImport />);

    await selectSettingsFile(container, "{ invalid JSON");

    expect(await screen.findByText(/File is not valid JSON\./)).toBeInTheDocument();
  });
});
