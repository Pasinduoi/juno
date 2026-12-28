import type { Step } from "../../lib/agent";

const VERBS: Record<string, string> = {
  read: "Read", write: "Wrote", edit: "Edited", powershell: "Ran command", web_search: "Searched the web",
  web_fetch: "Opened page", list_files: "Looked in", find_files: "Searched files", move_file: "Moved", trash_file: "Recycled",
  see_window: "Looked at", open_app: "Opened app", click: "Clicked", type_text: "Typed", fill_form: "Filled in", press_keys: "Pressed keys", scroll: "Scrolled", memory: "Used memory",
};
const DOING: Record<string, string> = {
  read: "Reading", write: "Writing", edit: "Editing", powershell: "Running command", web_search: "Searching the web",
  web_fetch: "Opening page", list_files: "Looking in", find_files: "Searching files", move_file: "Moving", trash_file: "Recycling",
  see_window: "Looking at", open_app: "Opening app", click: "Clicking", type_text: "Typing", fill_form: "Filling in", press_keys: "Pressing keys", scroll: "Scrolling", memory: "Using memory",
};

export function label(step: Step): string {
  const tool = step.tool ?? "";
  if (step.status === "running") return DOING[tool] ?? tool;
  if (step.status === "blocked") return `Not allowed: ${(DOING[tool] ?? tool).toLowerCase()}`;
  if (step.status === "failed") return `Failed: ${(DOING[tool] ?? tool).toLowerCase()}`;
  return VERBS[tool] ?? tool;
}

/** What a step is doing, in one line. */
export const doing = (step: Step) => [label(step), step.target?.split("\n")[0].slice(0, 80)].filter(Boolean).join(": ");
