/**
 * Juno's extension for the Pi agent.
 *
 * Pi runs tools without asking. This extension sends every tool call to the sidecar
 * first (over Pi's RPC dialog channel) and blocks it unless the sidecar says "allow".
 * The rules live in agent_policy.py. Anything unexpected here blocks the call.
 */
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

/** Asks the sidecar and waits, for as long as the user needs to answer. */
async function ask(ctx: any, method: string, payload: unknown, signal?: AbortSignal) {
  const reply = await ctx.ui.input(`juno:${method}`, JSON.stringify(payload), { signal });
  if (typeof reply !== "string") throw new Error("No answer from Juno");
  return JSON.parse(reply);
}

export default function (pi: ExtensionAPI) {
  pi.on("session_start", async (_event, ctx) => {
    // The sidecar won't send a task until it has seen this.
    ctx.ui.notify("juno:ready", "info");
  });

  pi.on("tool_call", async (event, ctx) => {
    try {
      const answer = await ask(ctx, "gate", {
        id: event.toolCallId,
        tool: event.toolName,
        input: event.input,
      }, ctx.signal);
      if (answer.decision !== "allow") {
        return { block: true, reason: String(answer.reason ?? "Not allowed.") };
      }
      // Use the exact paths that were checked, so both sides mean the same file.
      Object.assign(event.input as object, answer.input ?? {});
    } catch (error) {
      return { block: true, reason: `Safety check failed: ${error}` };
    }
  });

  // How long it may think before the next step. The full limit counts for a new request, after
  // anything that went wrong, and for reading and working things out; a routine step needs little.
  // It has to be this limit: the effort is written at the start of the prompt, so changing that
  // would make the engine read the whole conversation again.
  const ROUTINE = new Set(["open_app", "see_window", "click", "type_text", "fill_form", "press_keys", "scroll",
    "list_files", "find_files", "move_file", "trash_file", "lights", "remind"]);
  const SHORT = Number(process.env.JUNO_SHORT_THINKING ?? 700);
  let routine = false;
  let gettingReady = false;
  pi.on("before_agent_start", async (event) => {
    routine = false;
    gettingReady = String((event as any).prompt ?? "").startsWith("(Juno is getting ready.");
  });
  pi.on("tool_result", async (event) => { routine = !event.isError && ROUTINE.has(event.toolName); });
  pi.on("before_provider_request", (event) => {
    const payload = event.payload as any;
    if (gettingReady && payload?.thinking_budget_tokens) return { ...payload, thinking_budget_tokens: 20 };
    if (routine && SHORT && payload?.thinking_budget_tokens > SHORT) return { ...payload, thinking_budget_tokens: SHORT };
  });

  const tool = (name: string, description: string, parameters: any) =>
    pi.registerTool({
      name,
      label: name,
      description,
      promptSnippet: description,
      parameters,
      async execute(_id, params, signal, _onUpdate, ctx) {
        const answer = await ask(ctx, "tool", { tool: name, input: params }, signal);
        if (answer.error) throw new Error(answer.error);
        const content: any[] = [{ type: "text", text: String(answer.text) }];
        for (const data of answer.images ?? (answer.image ? [answer.image] : [])) content.push({ type: "image", data, mimeType: "image/jpeg" });
        return { content, details: {} };
      },
    });

  tool("web_search", "Search the web. Returns titles, snippets and links.",
    Type.Object({ query: Type.String({ description: "Short, specific search query" }) }));
  tool("web_fetch", "Read a web page or a PDF on the web as text. Prefer links returned by web_search. Long pages come in parts: use find to go straight to what you need, or part to read on.",
    Type.Object({
      url: Type.String({ description: "Full http(s) address" }),
      find: Type.Optional(Type.String({ description: "Show only the places in the whole page with these words" })),
      part: Type.Optional(Type.Number({ description: "Which part of a long page; default is 1" })),
    }));
  tool("list_files", "List what is in a folder, with sizes and dates.",
    Type.Object({ path: Type.Optional(Type.String({ description: "Folder; default is the working folder" })) }));
  tool("find_files", "Find files under a folder by name and/or by text inside them.",
    Type.Object({
      path: Type.Optional(Type.String({ description: "Folder to search; default is the working folder" })),
      name: Type.Optional(Type.String({ description: "File name pattern, such as *.pdf" })),
      text: Type.Optional(Type.String({ description: "Text the file must contain" })),
    }));
  tool("move_file", "Move or rename a file or folder. Creates missing folders and never overwrites.",
    Type.Object({ from: Type.String(), to: Type.String({ description: "Full new path, including the name" }) }));
  tool("trash_file", "Send a file or folder to the Recycle Bin.",
    Type.Object({ path: Type.String() }));

  const element = (what: string) => Type.Optional(Type.Number({ description: what }));
  tool("open_app", "Open an installed app, or bring it to the front, and see its window.",
    Type.Object({ name: Type.String({ description: "The app's name, such as Discord" }) }));
  tool("see_window", "See an app window: its text and numbered controls. Without a window, shows the current one or lists all open windows.",
    Type.Object({
      window: Type.Optional(Type.String({ description: "App name or part of the title" })),
      find: Type.Optional(Type.String({ description: "Show only lines that contain this text. On a web page it searches the whole page, not just the visible part" })),
      picture: Type.Optional(Type.Boolean({ description: "Also attach a picture. Slow, so only when the text isn't enough" })),
    }));
  tool("click", "Click a numbered control in the current window, or a spot in its last picture.",
    Type.Object({
      element: element("Number from the latest look at the window"),
      x: element("0 to 1000 across the picture, if there is no number"),
      y: element("0 to 1000 down the picture"),
      how: Type.Optional(Type.String({ description: "left (default), right or double" })),
    }));
  tool("type_text", "Type into a text box of the current window. This never sends a message.",
    Type.Object({
      text: Type.String(),
      element: element("Number of the text box; default is the selected one"),
      replace: Type.Optional(Type.Boolean({ description: "Clear the box first" })),
      enter: Type.Optional(Type.Boolean({ description: "Press enter afterwards. Only for search and address boxes" })),
    }));
  tool("fill_form", "Fill in several boxes of a form in one step, replacing what is in them. Shows what each box contains afterwards. Never saves or sends the form.",
    Type.Object({
      boxes: Type.Array(Type.Object({ element: Type.Number({ description: "Number of the box" }), text: Type.String() })),
    }));
  tool("press_keys", "Press one key or shortcut in the current window, such as enter, esc, tab or ctrl+k.",
    Type.Object({ keys: Type.String(), times: Type.Optional(Type.Number()) }));
  tool("see_screen", "See a picture of each of the user's monitors. For 'look at this' or 'what's on my screen'.", Type.Object({}));
  tool("remind", "Remind the user out loud later, or set a timer. Without text it lists the reminders.",
    Type.Object({
      text: Type.Optional(Type.String({ description: "What to say then, such as: call mum" })),
      minutes: Type.Optional(Type.Number({ description: "Minutes from now; use this for 'in 20 minutes'" })),
      at: Type.Optional(Type.String({ description: "Or a time: HH:MM, or YYYY-MM-DD HH:MM" })),
      remove: Type.Optional(Type.String({ description: "Id of a reminder to remove" })),
    }));
  tool("lights", "See or change the user's Philips Hue lamp, over Bluetooth. Juno already knows the lamp, so one call is enough. With nothing, says how it is now.",
    Type.Object({
      on: Type.Optional(Type.Boolean()),
      brightness: Type.Optional(Type.Number({ description: "0 to 100" })),
      change: Type.Optional(Type.String({ description: "brighter, dimmer, warmer or cooler; or two, such as: warmer, brighter" })),
      white: Type.Optional(Type.String({ description: "candle, warm, soft white, neutral, cool or daylight. It has no colours" })),
      name: Type.Optional(Type.String({ description: "Only when there are several lamps" })),
      search: Type.Optional(Type.Boolean({ description: "Look for a new lamp; only when the user asks for that" })),
    }));
  tool("memory", "Remember or forget something, when the user asks for that or teaches you something for later, such as 'when I say X, do Y'. Or open a memory file from your list.",
    Type.Object({
      do: Type.String({ description: "remember, forget or open" }),
      text: Type.Optional(Type.String({ description: "remember: the fact in the user's own words, or a skill's steps. forget: what to forget" })),
      about: Type.Optional(Type.String({ description: "Topic in 1 to 4 words, or when to use the skill" })),
      words: Type.Optional(Type.String({ description: "2 to 6 words, with commas, that would come up when this matters" })),
      always: Type.Optional(Type.Boolean({ description: "True only for their name, language, units, or how they like answers. Leave it out for everything else" })),
      replaces: Type.Optional(Type.String({ description: "The old fact, if this changes it" })),
      skill: Type.Optional(Type.Boolean({ description: "True for steps that just worked" })),
      name: Type.Optional(Type.String({ description: "open: the file" })),
    }));
  tool("scroll", "Scroll the current window.",
    Type.Object({ direction: Type.String({ description: "up or down" }), element: element("Scroll the part with this control") }));
}
