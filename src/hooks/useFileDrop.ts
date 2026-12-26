import { invoke } from "@tauri-apps/api/core";
import { useEffect, useRef, useState } from "react";
import { isTauri } from "../lib/types";

export interface DroppedItem {
  name: string;
  folder: boolean;
  /** Where it is on the PC. Only the desktop app knows. */
  path?: string;
  open: () => Promise<File>;
}

/** These go to the engine as they are, so they need their type. */
const TYPES: Record<string, string> = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg" };

/** Files and folders dropped anywhere on the window. Returns whether some are held over it now. */
export function useFileDrop(on: boolean, onDrop: (items: DroppedItem[]) => void): boolean {
  const [over, setOver] = useState(false);
  const drop = useRef(onDrop);
  drop.current = onDrop;

  useEffect(() => {
    if (!on) return;
    let gone = false;
    let stop = () => {};
    if (isTauri()) {
      void import("@tauri-apps/api/webview").then(({ getCurrentWebview }) => getCurrentWebview().onDragDropEvent(async ({ payload }) => {
        if (payload.type === "enter") setOver(payload.paths.length > 0);
        if (payload.type === "leave") setOver(false);
        if (payload.type !== "drop") return;
        setOver(false);
        if (!payload.paths.length) return;
        const items = await invoke<{ path: string; name: string; folder: boolean }[]>("dropped");
        drop.current(items.map((item) => ({
          ...item, open: async () => {
            try { return new File([await invoke<ArrayBuffer>("read_dropped", { path: item.path })], item.name, { type: TYPES[item.name.split(".").pop()!.toLowerCase()] ?? "" }); } catch (e) { throw new Error(String(e)); }
          },
        })));
      })).then((off) => { if (gone) off(); else stop = off; });
    } else {
      const files = (e: DragEvent) => e.dataTransfer?.types.includes("Files");
      const drag = (e: DragEvent) => { if (files(e)) { e.preventDefault(); setOver(true); } };
      const leave = (e: DragEvent) => { if (!e.relatedTarget) setOver(false); };
      const let_go = (e: DragEvent) => {
        if (!files(e)) return;
        e.preventDefault();
        setOver(false);
        drop.current([...e.dataTransfer!.items].filter((i) => i.kind === "file").map((i) => {
          const file = i.getAsFile()!;
          return { name: file.name, folder: Boolean(i.webkitGetAsEntry()?.isDirectory), open: async () => file };
        }));
      };
      window.addEventListener("dragover", drag);
      window.addEventListener("dragleave", leave);
      window.addEventListener("drop", let_go);
      stop = () => { window.removeEventListener("dragover", drag); window.removeEventListener("dragleave", leave); window.removeEventListener("drop", let_go); };
    }
    return () => { gone = true; stop(); setOver(false); };
  }, [on]);
  return over;
}
