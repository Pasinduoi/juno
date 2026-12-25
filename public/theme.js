// Runs before the page is drawn, so dark mode never flashes light. src/lib/theme.ts does the rest.
var theme = localStorage.getItem("theme");
if (theme === "dark" || (theme !== "light" && matchMedia("(prefers-color-scheme: dark)").matches))
  document.documentElement.dataset.theme = "dark";
