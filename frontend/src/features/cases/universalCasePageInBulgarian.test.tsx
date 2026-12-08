/**
 * A universal case page, rendered with the Bulgarian strings, shows Bulgarian
 * steps (AUD-080, AUD-110).
 *
 * The dev server cannot run in the sandbox this was written in, so this is the
 * rendered check: the real CasesPage at a real case address, with `t` reading
 * the shipped bg bundle and falling back to the English default exactly as
 * i18next does for a missing key. A step still in English shows up here as
 * English text on the page.
 */

import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import React from "react";

import { useCasesStore } from "./useCasesStore";
import { CasesPage } from "./CasesPage";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual<typeof import("react-router-dom")>("react-router-dom");
  return { ...actual };
});

/* A stable `t` over the Bulgarian bundle (see casesProjectContext.test.tsx for
   why a per-call `t` makes the list re-render without end). */
vi.mock("react-i18next", async () => {
  const { default: bg } = await vi.importActual<{ default: { translation: Record<string, string> } }>(
    "@/app/locales/bg",
  );
  const fill = (template: string, opts: Record<string, unknown>) =>
    template.replace(/\{\{(\w+)\}\}/g, (_m, name: string) => (name in opts ? String(opts[name]) : `{{${name}}}`));
  const stableT = (key: string, opts?: Record<string, unknown>) => {
    const o = (typeof opts === "object" && opts !== null ? opts : {}) as Record<string, unknown>;
    const own = bg.translation[key];
    if (typeof own === "string") return fill(own, o);
    if (typeof o.defaultValue === "string") return fill(o.defaultValue, o);
    return key;
  };
  const translation = { t: stableT, i18n: { language: "bg", changeLanguage: vi.fn() } };
  return {
    useTranslation: () => translation,
    Trans: ({ children }: { children: React.ReactNode }) => children,
    initReactI18next: { type: "3rdParty", init: () => {} },
    I18nextProvider: ({ children }: { children: React.ReactNode }) => children,
  };
});

vi.mock("@/app/i18n", () => {
  const bgLang = { code: "bg", name: "Български", flag: "bg", country: "bg" };
  return {
    CORE_LANGUAGES: [bgLang],
    EXTRA_LANGUAGES: [],
    SUPPORTED_LANGUAGES: [bgLang],
    getLanguageByCode: () => bgLang,
    default: {
      use: () => ({ use: () => ({ use: () => ({ init: vi.fn() }) }) }),
      t: (key: string) => key,
      language: "bg",
      changeLanguage: vi.fn(),
    },
  };
});

vi.mock("@tanstack/react-query", () => {
  const settled = (data: unknown) => ({
    data,
    isLoading: false,
    isError: false,
    isSuccess: true,
    error: null,
    refetch: vi.fn(),
  });
  return {
    useQuery: (opts: { queryKey?: unknown[] }) => {
      const root = String(opts?.queryKey?.[0] ?? "");
      if (root === "projects") return settled([]);
      return { ...settled(undefined), isSuccess: false };
    },
    useMutation: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }),
    useQueryClient: () => ({ invalidateQueries: vi.fn(), setQueryData: vi.fn() }),
    QueryClient: vi.fn(),
    QueryClientProvider: ({ children }: { children: React.ReactNode }) => children,
  };
});

vi.mock("@/shared/lib/api", () => ({
  API_BASE: "/api",
  getAuthToken: () => "mock-token",
  extractErrorMessageFromBody: () => null,
  getErrorMessage: (err: unknown) => String(err),
  apiGet: vi.fn().mockResolvedValue([]),
  apiPost: vi.fn().mockResolvedValue({}),
  apiPatch: vi.fn().mockResolvedValue({}),
  apiPut: vi.fn().mockResolvedValue({}),
  apiDelete: vi.fn().mockResolvedValue(undefined),
  triggerDownload: vi.fn(),
  ApiError: class ApiError extends Error {},
}));

const CASE_ID = "turn-a-document-into-a-tracked-action";

beforeEach(() => {
  localStorage.clear();
  useCasesStore.getState().reset(CASE_ID);
  useCasesStore.getState().setSelectedProject(CASE_ID, "");
  useCasesStore.getState().setRegion("all");
  Element.prototype.scrollIntoView = vi.fn();
});

describe("a universal case page in Bulgarian", () => {
  it("shows its steps in Bulgarian, not English", () => {
    const { container } = render(
      <MemoryRouter initialEntries={[`/cases/${CASE_ID}`]}>
        <Routes>
          <Route path="/cases/:playbookId" element={<CasesPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getAllByText("Превърнете документ в проследено действие").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Намерете документа, който изисква действие").length).toBeGreaterThan(0);
    const text = container.textContent ?? "";
    expect(text).toContain("Създайте задачата от източника");
    for (const english of [
      "Find the one that needs doing",
      "Create the task from the source",
      "Work it and keep the source attached",
      "Letters, RFIs and captures",
    ]) {
      expect(text).not.toContain(english);
    }
  });
});
