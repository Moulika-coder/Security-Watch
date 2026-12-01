import { useCallback, useState } from "react";

export type Theme = "dark" | "light";

const KEY = "sw.theme";

/** Current theme and a toggle. index.html applies the saved choice before the app loads. */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() =>
    document.documentElement.dataset.theme === "light" ? "light" : "dark",
  );
  const toggle = useCallback(() => {
    setTheme((current) => {
      const next: Theme = current === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try {
        localStorage.setItem(KEY, next);
      } catch {
        /* storage unavailable: the choice just will not survive a reload */
      }
      return next;
    });
  }, []);
  return { theme, toggle };
}
