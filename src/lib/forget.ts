import { apiFetch } from "./api";

/** Attached files whose chat is gone. Kept until the engine has really deleted them, also when Juno closes first. */
const KEY = "junoFilesToRemove";

const listed = (): string[] => {
  try { const ids: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]"); return Array.isArray(ids) ? ids.filter((i) => typeof i === "string") : []; } catch { return []; }
};
const save = (ids: string[]) => localStorage.setItem(KEY, JSON.stringify(ids));

/** To be deleted later, or when Juno starts next. */
export const willForget = (ids: string[]) => { if (ids.length) save([...new Set([...listed(), ...ids])]); };
export const keepAfterAll = (ids: string[]) => { if (ids.length) save(listed().filter((i) => !ids.includes(i))); };

export async function forget(ids: string[]) {
  willForget(ids);
  for (const id of ids) {
    try {
      const res = await apiFetch(`/chat/files/${id}`, { method: "DELETE" });
      if (res.ok || res.status === 404) keepAfterAll([id]);
    } catch { /* tried again at the next start */ }
  }
}
export const forgetLeftovers = () => forget(listed());
