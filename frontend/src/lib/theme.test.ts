import { beforeEach, describe, expect, it, vi } from "vitest";
import { currentTheme, initTheme, setTheme } from "./theme";

/** A storage of its own: from Node 25 on, Node's built-in localStorage
 * shadows jsdom's and is undefined without --localstorage-file. */
function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (k) => data.get(k) ?? null,
    key: (i) => [...data.keys()][i] ?? null,
    removeItem: (k) => void data.delete(k),
    setItem: (k, v) => void data.set(k, String(v)),
  };
}

describe("theme", () => {
  beforeEach(() => {
    vi.stubGlobal("localStorage", memoryStorage());
    delete document.documentElement.dataset.theme;
  });

  it("follows the system when nothing has been picked", () => {
    initTheme();
    // jsdom has no matchMedia, which reads as a light system.
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("keeps a picked theme across reloads", () => {
    setTheme("dark");
    expect(currentTheme()).toBe("dark");
    delete document.documentElement.dataset.theme;
    initTheme();
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
});
