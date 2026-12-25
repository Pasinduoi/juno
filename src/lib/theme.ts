import { invoke } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { isTauri } from "./types";

export const THEMES = { system: "Match Windows", light: "Light", dark: "Dark" } as const;
export type Theme = keyof typeof THEMES;

const windowsIsDark = matchMedia("(prefers-color-scheme: dark)");

function saved(): Theme {
  const theme = localStorage.getItem("theme");
  return theme === "light" || theme === "dark" ? theme : "system";
}

/** The chosen look. public/theme.js applies it once before the first paint. */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(saved);
  useEffect(() => {
    localStorage.setItem("theme", theme);
    const apply = () => {
      const dark = theme === "dark" || (theme === "system" && windowsIsDark.matches);
      if (dark) document.documentElement.dataset.theme = "dark";
      else delete document.documentElement.dataset.theme;
      // Juno's window opens in this colour next time, before the page is there.
      if (isTauri()) void invoke("remember_theme", { dark }).catch(() => {});
    };
    apply();
    windowsIsDark.addEventListener("change", apply);
    return () => windowsIsDark.removeEventListener("change", apply);
  }, [theme]);
  return [theme, setTheme] as const;
}
