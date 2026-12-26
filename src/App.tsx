import { invoke } from "@tauri-apps/api/core";
import { useCallback, useEffect, useRef, useState } from "react";
import { ChatInput } from "./components/ChatInput";
import { ChatMessage } from "./components/ChatMessage";
import { AgentView } from "./components/agent/AgentView";
import { VoiceView } from "./components/VoiceView";
import { LatestButton } from "./components/LatestButton";
import { useStickToBottom } from "./hooks/useStickToBottom";
import { ChatGlyph, GearGlyph, MicGlyph, OrbitGlyph, PanelGlyph } from "./components/Glyphs";
import { MemoryNote } from "./components/MemoryNote";
import { HistoryPanel } from "./components/HistoryPanel";
import { OrbitChart } from "./components/OrbitChart";
import { WindowControls } from "./components/WindowControls";
import { Wordmark } from "./components/Wordmark";
import {
  addPdf,
  cancelGeneration,
  fetchHealth,
  getSavedModelPath,
  pickModelFile,
  reloadModel,
  removePdf,
  streamChat,
} from "./lib/inference";
import type { HealthResponse, Message, Chat, ChatFile } from "./lib/types";
import { isTauri } from "./lib/types";
import { CHAT_INSTRUCTIONS, MAX_TOKENS, TEMPERATURE } from "./lib/instructions";
import { SettingsModal } from "./components/SettingsModal";
import { FileBrowser } from "./components/FileBrowser";
import { useAgent } from "./lib/agent";
import { useCalmMotion } from "./hooks/useCalmMotion";
import { useStill } from "./hooks/useStill";
import { getLocalTimeContext } from "./lib/time";
import { playChime } from "./lib/sound";
import { useTheme } from "./lib/theme";
import { useVoice } from "./lib/voice";

function uid() {
  return crypto.randomUUID();
}

function parseStoredChats(raw: string | null): Chat[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (c): c is Chat =>
          typeof c === "object" &&
          c !== null &&
          typeof (c as Chat).id === "string" &&
          typeof (c as Chat).title === "string" &&
          Array.isArray((c as Chat).messages) &&
          typeof (c as Chat).createdAt === "number",
      )
      .map((c) => ({
        ...c,
        favorite: Boolean((c as Chat).favorite),
        messages: c.messages
          .filter(
            (m): m is Message =>
              typeof m === "object" &&
              m !== null &&
              typeof m.id === "string" &&
              (m.role === "user" || m.role === "assistant") &&
              typeof m.content === "string",
          )
          .map((m) => ({
            ...m,
            createdAt:
              typeof m.createdAt === "number" ? m.createdAt : undefined,
          })),
      }));
  } catch {
    return [];
  }
}

export default function App() {
  const [chats, setChats] = useState<Chat[]>(() => parseStoredChats(localStorage.getItem("terminal_chats")));
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [modelPath, setModelPath] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const [showFileBrowser, setShowFileBrowser] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Starting");
  const [switchingModel, setSwitchingModel] = useState(false);
  const [showSidebar, setShowSidebar] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    const saved = Number(localStorage.getItem("sidebarWidth"));
    return saved >= 200 && saved <= 480 ? saved : 380;
  });
  const [hereticActive, setHereticActive] = useState(false);
  const [pendingImage, setPendingImage] = useState<string | null>(null);
  const [pendingFile, setPendingFile] = useState<Partial<ChatFile> | null>(null);
  const [fileError, setFileError] = useState("");
  const [internetEnabled, setInternetEnabled] = useState<boolean>(
    () => localStorage.getItem("internetEnabled") === "true",
  );
  // On unless switched off: without it the model works problems out in the answer itself, and gets more wrong.
  const [think, setThink] = useState<boolean>(() => localStorage.getItem("thinkFirst") !== "false");
  const [searchingQuery, setSearchingQuery] = useState<string | null>(null);
  const [view, setView] = useState<"chat" | "voice" | "agent">("chat");
  const [openRun, setOpenRun] = useState<string | null>(null);
  const [theme, setTheme] = useTheme();
  const still = useStill();
  // Behind the open sidebar nothing moves, so the graphics card blurs it once and not on every frame.
  const resting = still || (showSidebar && view === "chat");
  useCalmMotion(resting);

  // Spoken words wait in the message box, and the answer to them is read aloud.
  const spokenRef = useRef(false);
  const voice = useVoice((text) => {
    spokenRef.current = true;
    setInput((prev) => (prev.trim() ? `${prev.trimEnd()} ${text}` : text));
  });
  const openVoice = voice.open;
  useEffect(() => (health?.voice ? openVoice() : undefined), [health?.voice, openVoice]);
  const { state: voiceState, cancel: cancelVoice, talk, converse } = voice;
  const talking = talk.phase !== "off";
  const { state: agent, run, refresh: refreshAgent } = useAgent(view === "voice" ? talk.run || null : openRun, view !== "chat", still);

  // Chime when the agent starts waiting for an answer.
  const waiting = agent?.runs.filter((r) => r.status === "waiting") ?? [];
  const questions = waiting.reduce((n, r) => n + r.approvals.length, 0);
  const lastQuestions = useRef(0);
  useEffect(() => {
    if (questions > lastQuestions.current) playChime();
    lastQuestions.current = questions;
  }, [questions]);

  useEffect(() => {
    // The chat's mic belongs to the chat, so it never stays on out of sight.
    if (view !== "chat" && !talking && (voiceState === "starting" || voiceState === "listening")) cancelVoice();
  }, [view, voiceState, cancelVoice, talking]);

  // A conversation goes on in other tabs and apps. Then a small Juno on top shows that the mic is on.
  const reminding = agent?.reminders.some((r) => r.rang) ?? false;
  const showOrb = reminding || (talking && (still || view !== "voice"));
  useEffect(() => { if (isTauri()) void invoke("show_orb", { show: showOrb }).catch(() => {}); }, [showOrb]);
  const changeInput = (text: string) => {
    if (!text.trim()) spokenRef.current = false;
    setInput(text);
  };

  // Only the newest choice counts: another file, or a click on the cross, may come before it is read.
  const readingRef = useRef(0);
  const attachFile = async (file: File | null) => {
    const turn = ++readingRef.current;
    if (pendingFile?.id) removePdf(pendingFile.id);
    setFileError("");
    setPendingFile(file && { name: file.name });
    if (!file) return;
    try {
      const held = await addPdf(file);
      if (turn === readingRef.current) setPendingFile(held);
      else removePdf(held.id);
    } catch (e) {
      if (turn !== readingRef.current) return;
      setPendingFile(null);
      setFileError(e instanceof Error ? e.message : "Couldn't read this PDF. Try again.");
    }
  };

  const handleInternetToggle = () => {
    setInternetEnabled((prev) => {
      const next = !prev;
      localStorage.setItem("internetEnabled", String(next));
      return next;
    });
  };

  const handleThinkToggle = () => {
    localStorage.setItem("thinkFirst", String(!think));
    setThink(!think);
  };

  const abortRef = useRef<AbortController | null>(null);
  const autoLoadRef = useRef(false);
  const { box: chatBox, content: chatContent, away: scrolledUp, jump: jumpToLatest } =
    useStickToBottom<HTMLElement>(`${view}/${activeChatId}`);

  const activeChat = chats.find((c) => c.id === activeChatId) || null;
  const messages = activeChat?.messages || [];

  // Save chats to localStorage.
  // Strip image data URLs — they're display-only and would blow up storage.
  // Waits for a pause, because a reply changes the chats with every word. The key keeps
  // the app's old name so that existing chats still load.
  const unsavedRef = useRef<Chat[] | null>(null);
  const saveChats = useCallback(() => {
    if (!unsavedRef.current) return;
    localStorage.setItem(
      "terminal_chats",
      JSON.stringify(unsavedRef.current, (key, value) => (key === "image" || key === "thoughts" ? undefined : value)),
    );
    unsavedRef.current = null;
  }, []);
  const lastSaveRef = useRef(0);
  useEffect(() => {
    unsavedRef.current = chats;
    // At least every two seconds, so a crash can't lose a long reply.
    const wait = Math.max(0, Math.min(400, 2000 - (Date.now() - lastSaveRef.current)));
    const id = window.setTimeout(() => { lastSaveRef.current = Date.now(); saveChats(); }, wait);
    return () => clearTimeout(id);
  }, [chats, saveChats]);
  useEffect(() => {
    window.addEventListener("pagehide", saveChats);
    window.addEventListener("beforeunload", saveChats);
    return () => {
      window.removeEventListener("pagehide", saveChats);
      window.removeEventListener("beforeunload", saveChats);
    };
  }, [saveChats]);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      return h;
    } catch {
      setHealth(null);
      return null;
    }
  }, []);

  // Once the sidecar is reachable, automatically reload the last-used model.
  const maybeAutoLoadModel = useCallback(async (h: HealthResponse | null) => {
    if (autoLoadRef.current || !h) return;
    if (h.status === "ready" || h.status === "loading") {
      autoLoadRef.current = true;
      return;
    }
    const saved = await getSavedModelPath();
    if (!saved) return;
    autoLoadRef.current = true;
    setSwitchingModel(true);
    setStatusMessage("Loading the model");
    try {
      const reloaded = await reloadModel(saved);
      setHealth(reloaded);
    } catch {
      // Sidecar may still be warming up; the poll will retry status.
      autoLoadRef.current = false;
    } finally {
      setSwitchingModel(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;

    const updateStatus = (h: HealthResponse | null) => {
      if (cancelled) return;
      if (h?.status === "loading") {
        setStatusMessage("Loading the model");
      } else if (h?.status === "ready") {
        setStatusMessage("Ready");
      } else if (h?.status === "error") {
        setStatusMessage(h.error ?? "Model error");
      } else if (!h) {
        setStatusMessage(
          isTauri() ? "Starting" : "Engine not running. Open Launch Juno.bat",
        );
      } else {
        setStatusMessage("Choose a model in Settings");
      }
    };

    (async () => {
      const saved = await getSavedModelPath();
      if (!cancelled && saved) setModelPath(saved);
      const h = await refreshHealth();
      await maybeAutoLoadModel(h);
      updateStatus(h);
    })();

    const id = setInterval(async () => {
      const h = await refreshHealth();
      await maybeAutoLoadModel(h);
      updateStatus(h);
    }, 2000);

    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [refreshHealth, maybeAutoLoadModel]);

  // Load a chosen model path and report status.
  const applyModelPath = async (path: string) => {
    localStorage.setItem("modelPath", path);
    setModelPath(path);
    setShowFileBrowser(false);
    setShowSettings(false);
    setStatusMessage("Loading the model");
    setSwitchingModel(true);

    try {
      const h = await reloadModel(path);
      setHealth(h);
      if (h.status === "ready") {
        setStatusMessage("Ready");
      } else {
        setStatusMessage(h.error ?? "Failed to load model");
      }
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Failed to load model");
    } finally {
      setSwitchingModel(false);
    }
  };

  const handlePickModel = async () => {
    // Desktop: use the OS-native Finder/Explorer dialog.
    if (isTauri()) {
      const picked = await pickModelFile();
      if (!picked) return;
      await applyModelPath(picked);
      return;
    }
    // Browser: browsers can't read absolute paths, so use the sidecar-backed
    // file browser to pick a .gguf without typing a path.
    setShowFileBrowser(true);
  };

  const handleNewChat = () => {
    const empty = chats.find((c) => c.messages.length === 0);
    if (empty) {
      setActiveChatId(empty.id);
      return;
    }
    const newChat: Chat = {
      id: uid(),
      title: "New Chat",
      messages: [],
      createdAt: Date.now(),
    };
    setChats((prev) => [newChat, ...prev]);
    setActiveChatId(newChat.id);
  };

  const openChat = (id: string, message?: string) => {
    setActiveChatId(id);
    // A chat opens at its end, so go to the message after that.
    if (message) requestAnimationFrame(() => requestAnimationFrame(() => {
      const found = document.getElementById(`message-${message}`);
      found?.scrollIntoView({ block: "center" });
      found?.animate({ opacity: [0.25, 1] }, 900);
    }));
  };

  const handleDeleteChat = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    chats.find((c) => c.id === id)?.messages.forEach((m) => m.file && removePdf(m.file.id));
    setChats((prev) => prev.filter((c) => c.id !== id));
    if (activeChatId === id) {
      setActiveChatId(null);
    }
  };

  const handleToggleFavorite = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setChats((prev) =>
      prev.map((c) => (c.id === id ? { ...c, favorite: !c.favorite } : c)),
    );
  };

  // Drag handle to resize the sidebar; persists chosen width.
  const handleSidebarResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = sidebarWidth;
    const onMove = (ev: MouseEvent) => {
      const next = Math.min(480, Math.max(200, startWidth + (ev.clientX - startX)));
      setSidebarWidth(next);
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      setSidebarWidth((w) => {
        localStorage.setItem("sidebarWidth", String(w));
        return w;
      });
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  // Favorites first, then most-recent.
  const sortedChats = [...chats].sort((a, b) => {
    if (Boolean(a.favorite) !== Boolean(b.favorite)) {
      return a.favorite ? -1 : 1;
    }
    return b.createdAt - a.createdAt;
  });

  const handleSend = async () => {
    const text = input.trim();
    if ((!text && !pendingImage && !pendingFile) || (pendingFile && !pendingFile.id) || streaming || health?.status !== "ready") return;

    const sentAt = Date.now();
    const name = text || pendingFile?.name || "Picture";
    const title = name.slice(0, 30) + (name.length > 30 ? "..." : "");

    // Resolve the chat we're sending into. If there's no active chat — or the
    // active id is stale (points at a chat that no longer exists) — start a
    // fresh one so the landing page always becomes a real, saved conversation
    // that shows up in the history sidebar.
    const existing = chats.find((c) => c.id === activeChatId);
    const currentChatId = existing ? existing.id : uid();
    const history = existing?.messages ?? [];

    const userMsg: Message = {
      id: uid(),
      role: "user",
      content: text,
      image: pendingImage ?? undefined,
      file: (pendingFile as ChatFile | null) ?? undefined,
      createdAt: sentAt,
    };
    const assistantMsg: Message = {
      id: uid(),
      role: "assistant",
      content: "",
    };

    if (existing) {
      setChats((prev) =>
        prev.map((c) =>
          c.id === currentChatId
            ? {
                ...c,
                title: c.messages.length === 0 ? title : c.title,
                messages: [...c.messages, userMsg, assistantMsg],
              }
            : c
        )
      );
    } else {
      const newChat: Chat = {
        id: currentChatId,
        title,
        messages: [userMsg, assistantMsg],
        createdAt: Date.now(),
      };
      setChats((prev) => [newChat, ...prev]);
      setActiveChatId(currentChatId);
    }

    const aloud = spokenRef.current;
    spokenRef.current = false;
    if (voice.state === "speaking") voice.hush();
    else if (voice.state !== "off") voice.cancel();
    setInput("");
    setPendingImage(null);
    setPendingFile(null);
    setFileError("");
    setStreaming(true);
    jumpToLatest();

    const controller = new AbortController();
    abortRef.current = controller;

    const systemPrompt = `${CHAT_INSTRUCTIONS}\n\n${getLocalTimeContext()}`;

    let assistantSoFar = "";
    let thoughts = "";
    const updateReply = (change: (m: Message) => Partial<Message>) =>
      setChats((prev) => prev.map((c) => c.id !== currentChatId ? c : {
        ...c, messages: c.messages.map((m) => (m.id === assistantMsg.id ? { ...m, ...change(m) } : m)),
      }));
    let thinkingSince = 0;
    try {
      await streamChat(
        [...history, userMsg],
        (token) => {
          if (thinkingSince) {
            const thoughtFor = Math.max(1, Math.round((Date.now() - thinkingSince) / 1000));
            thinkingSince = 0;
            updateReply(() => ({ thoughtFor }));
          }
          assistantSoFar += token;
          if (aloud) voice.say(token);
          setChats((prev) =>
            prev.map((c) =>
              c.id === currentChatId
                ? {
                    ...c,
                    messages: c.messages.map((m) =>
                      m.id === assistantMsg.id
                        ? { ...m, content: m.content + token }
                        : m
                    ),
                  }
                : c
            )
          );
        },
        controller.signal,
        {
          system: systemPrompt,
          temperature: TEMPERATURE,
          maxTokens: MAX_TOKENS,
          internetEnabled,
          think,
        },
        (query) => setSearchingQuery(query),
        (text) => {
          thinkingSince ||= Date.now();
          thoughts += text;
          updateReply(() => ({ thoughts }));
        },
      );
    } catch (err) {
      if (!(err instanceof DOMException && err.name === "AbortError")) {
        setChats((prev) =>
          prev.map((c) =>
            c.id === currentChatId
              ? {
                  ...c,
                  messages: c.messages.map((m) =>
                    m.id === assistantMsg.id
                      ? {
                          ...m,
                          content:
                            m.content ||
                            (err instanceof Error ? err.message : "Request failed"),
                        }
                      : m
                  ),
                }
              : c
          )
        );
      }
    } finally {
      if (aloud) voice.sayEnd();
      setSearchingQuery(null);
      const completedAt = Date.now();
      setChats((prev) =>
        prev.map((c) =>
          c.id === currentChatId
            ? {
                ...c,
                messages: c.messages.map((m) =>
                  m.id === assistantMsg.id && !m.createdAt
                    ? { ...m, createdAt: completedAt }
                    : m
                ),
              }
            : c
        )
      );
      setStreaming(false);
      abortRef.current = null;
    }
  };

  const handleStop = async () => {
    if (voice.state === "speaking") voice.hush();
    abortRef.current?.abort();
    await cancelGeneration();
    setStreaming(false);
  };

  const ready = health?.status === "ready" && !switchingModel;
  const canChat = ready && !streaming;
  const lastAssistantId = messages.filter((m) => m.role === "assistant").at(-1)?.id;
  const modelName = (health?.model ?? "").replace(/(-\d+-of-\d+)?\.gguf$/i, "");
  const unseen = agent?.runs.some((r) => !r.seen && r.status !== "waiting") ?? false;

  const goAgent = (id: string | null) => {
    setView("agent");
    if (id) setOpenRun(id);
  };

  const goTo = (id: "chat" | "voice" | "agent") => {
    setView(id);
    // Chat opens on its first page. Only a reply that is still being written stays in sight.
    if (id === "chat" && !streaming) setActiveChatId(null);
  };

  const railButton = (id: "chat" | "voice" | "agent", label: string, icon: React.ReactNode, badge?: React.ReactNode) => (
    <button type="button" onClick={() => goTo(id)} aria-current={view === id ? "page" : undefined}
      className={`relative flex h-14 w-full flex-col items-center justify-center gap-1 text-[11px] font-semibold transition-colors ${
        view === id ? "bg-ink text-paper" : "text-ink-2 hover:bg-shade hover:text-ink"}`}>
      {icon}{label}{badge}
    </button>
  );

  return (
    <div className="paper flex h-screen flex-col overflow-hidden text-ink" data-still={resting || undefined}>
      {/* Also the window's title bar: drag it to move Juno, double-click to maximise. The
          text lets clicks through, because only the marked element itself can be dragged. */}
      <header data-tauri-drag-region className={`relative z-10 flex h-14 shrink-0 select-none items-center border-b border-rule ${isTauri() ? "pr-[154px]" : "pr-4"}`}>
        <div className="pointer-events-none flex w-16 shrink-0 justify-center">
          {view === "chat" && (
            <button type="button" onClick={() => setShowSidebar((s) => !s)} aria-expanded={showSidebar} aria-label="Chat history" title="Chat history" className="icon-btn pointer-events-auto"><PanelGlyph /></button>
          )}
        </div>
        <h1 className="wide pointer-events-none min-w-0 flex-1 truncate px-4 text-[15px]">
          {view === "agent" ? "Agent" : view === "voice" ? "Voice" : messages.length ? activeChat?.title : ""}
        </h1>
        <p className="pointer-events-none flex min-w-0 items-center gap-2 text-[13px] text-ink-2" role="status">
          {ready ? <span className="h-2 w-2 shrink-0 rounded-full bg-ink" /> : health?.status === "error" ? <span className="h-2 w-2 shrink-0 rounded-full bg-red" /> : <span className="orbiter"><i /></span>}
          <span className="truncate">{statusMessage}</span>
        </p>
      </header>
      <div className="flex min-h-0 flex-1">
      <nav aria-label="Main" className="relative z-20 flex w-16 shrink-0 flex-col border-r border-ink">
        {railButton("chat", "Chat", <ChatGlyph />)}
        {railButton("voice", "Voice", <MicGlyph />)}
        {railButton("agent", "Agent", <OrbitGlyph />,
          questions > 0
            ? <span className="stamp absolute right-1.5 top-1.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red px-1 text-[11px] font-bold text-sheet" aria-label={`${questions} waiting for you`}>{questions}</span>
            : unseen ? <span className="absolute right-3 top-2.5 h-2 w-2 rounded-full bg-red" aria-label="New results" /> : null)}
        <p aria-hidden className="note m-auto max-h-[50vh] overflow-hidden whitespace-nowrap [writing-mode:vertical-rl] rotate-180">{ready ? modelName : ""}</p>
        <button type="button" onClick={() => setShowSettings(true)}
          className="flex h-14 w-full flex-col items-center justify-center gap-1 text-[11px] font-semibold text-ink-2 transition-colors hover:bg-shade hover:text-ink">
          <GearGlyph />Settings
        </button>
      </nav>

      <div className="relative flex min-w-0 flex-1 flex-col">
        {view === "chat" && waiting.length > 0 && (
          <button type="button" onClick={() => goAgent(waiting[0].id)} className="rise relative z-10 flex items-center gap-3 bg-red px-5 py-2 text-left text-[14px] text-sheet hover:bg-red-deep">
            <span className="min-w-0 flex-1 truncate"><b>The agent needs your OK</b> for: {waiting[0].task}</span><span className="font-semibold underline underline-offset-4">Review</span>
          </button>
        )}
        {view === "chat" && health && health.status !== "ready" && health.status !== "loading" && !switchingModel && (
          <p className="relative z-10 border-b border-red px-5 py-2 text-[14px] text-red-deep">
            {health.error && modelPath ? health.error : "Choose a model file in Settings to start."}
          </p>
        )}

        {view === "voice" ? (
          <VoiceView talk={talk} converse={converse} run={run} agent={agent} ready={ready} installed={health?.voice} onSteps={goAgent} refresh={refreshAgent} />
        ) : view === "agent" ? (
          <AgentView state={agent} run={run} openRun={openRun} onOpen={setOpenRun} refresh={refreshAgent} />
        ) : (
          <div className="relative flex min-h-0 flex-1 overflow-hidden">
            <HistoryPanel
              open={showSidebar}
              width={sidebarWidth}
              chats={sortedChats}
              activeId={activeChatId}
              onResize={handleSidebarResize}
              onClose={() => setShowSidebar(false)}
              onNew={handleNewChat}
              onSelect={openChat}
              onFavorite={handleToggleFavorite}
              onDelete={handleDeleteChat}
            />
            <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
              {messages.length === 0 && (
                <div className="absolute inset-0 overflow-hidden">
                  <div className="absolute left-[64%] top-[36%] max-md:left-[60%] max-md:top-[30%] max-md:scale-75"><OrbitChart /></div>
                  <div className={`absolute left-[max(1.5rem,5%)] w-[min(500px,72%)] ${pendingFile ? "bottom-40" : "bottom-28"}`}>
                    <Wordmark onHereticChange={setHereticActive} />
                    <p className="rise mt-4 font-serif text-[22px] italic leading-tight" style={{ animationDelay: ".3s" }}>A closed loop, a digital ghost.</p>
                  </div>
                  <div className="grain" />
                </div>
              )}
              <div className={`relative flex min-h-0 flex-1 flex-col ${messages.length ? "" : "pointer-events-none"}`}>
              <main ref={chatBox} className={`min-h-0 flex-1 px-6 py-8 max-md:px-4 ${messages.length ? "overflow-y-auto" : ""}`}>
                <div ref={chatContent} className="mx-auto flex max-w-3xl flex-col gap-5">
                  {messages.map((msg) => (
                    <ChatMessage
                      key={msg.id}
                      message={msg}
                      generationStatus={
                        msg.role === "assistant" && msg.id === lastAssistantId
                          ? streaming ? "generating" : msg.content ? "complete" : undefined
                          : undefined
                      }
                    />
                  ))}
                </div>
              </main>
              <LatestButton shown={scrolledUp && messages.length > 0} onClick={jumpToLatest} />
              </div>
              <ChatInput
                value={input}
                onChange={changeInput}
                voice={health?.voice ? voice : undefined}
                onSend={handleSend}
                onStop={handleStop}
                disabled={!canChat}
                streaming={streaming}
                demonic={hereticActive}
                pendingImage={pendingImage}
                onImageAttach={setPendingImage}
                pendingFile={pendingFile}
                fileError={fileError}
                onFileAttach={(file) => void attachFile(file)}
                multimodal={health?.multimodal ?? false}
                internetEnabled={internetEnabled}
                onInternetToggle={handleInternetToggle}
                think={think}
                onThinkToggle={handleThinkToggle}
                searching={searchingQuery}
              />
            </div>
          </div>
        )}
      </div>
      </div>

      {isTauri() && <WindowControls />}
      <SettingsModal
        open={showSettings}
        onClose={() => setShowSettings(false)}
        modelPath={modelPath}
        switchingModel={switchingModel}
        engine={ready ? health?.engine : null}
        streaming={streaming}
        onPickModel={handlePickModel}
        theme={theme}
        onTheme={setTheme}
        agent={agent}
        onAgentChanged={refreshAgent}
        voice={voice}
      />
      <MemoryNote last={agent?.memory.last ?? null} onChanged={refreshAgent} />
      <FileBrowser open={showFileBrowser} onClose={() => setShowFileBrowser(false)} onSelect={applyModelPath} initialPath={modelPath} />
    </div>
  );
}
