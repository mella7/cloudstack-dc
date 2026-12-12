/** Light or dark. The portal follows the operating system until someone
 * picks one with the switch; that choice is kept in this browser only. */

export type Theme = "light" | "dark";

const KEY = "cloudstack-dc.theme";

function saved(): Theme | null {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

function system(): Theme {
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function currentTheme(): Theme {
  return (document.documentElement.dataset.theme as Theme | undefined) ?? saved() ?? system();
}

function apply(theme: Theme) {
  document.documentElement.dataset.theme = theme;
}

/** Run once before the first render, so the page never flashes the wrong
 * theme. Follows system changes for as long as nothing has been picked. */
export function initTheme() {
  apply(saved() ?? system());
  if (typeof matchMedia !== "function") return;
  matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
    if (!saved()) apply(system());
  });
}

export function setTheme(theme: Theme) {
  apply(theme);
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // Private mode or storage off: the switch still works for this visit.
  }
}
