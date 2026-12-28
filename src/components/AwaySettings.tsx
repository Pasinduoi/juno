import { useCallback, useEffect, useState } from "react";
import { formatWhen } from "../lib/agent";
import { api } from "../lib/api";
import { Switch } from "./Switch";

interface Away {
  on: boolean; screen: boolean; error: string; installed: boolean; url: string; connected: string;
  devices: { id: string; name: string; added: number; last: number }[];
  log: { at: number; what: string; device: string }[];
}
interface Code { code: string; seconds: number; url: string; qr: string[] }

/** Black on white in both modes, because cameras need that. */
function Picture({ rows }: { rows: string[] }) {
  const n = rows.length + 8;
  const path = rows.flatMap((row, y) => [...row].map((c, x) => (c === "1" ? `M${x + 4} ${y + 4}h1v1h-1z` : ""))).join("");
  return <svg viewBox={`0 0 ${n} ${n}`} className="size-44 shrink-0" role="img" aria-label="Code to scan with your phone"><path fill="#fff" d={`M0 0h${n}v${n}H0z`} /><path fill="#000" d={path} /></svg>;
}

/** Juno's page for the owner's other devices, see sidecar/remote.py. */
export function AwaySettings() {
  const [now, setNow] = useState<Away | null>(null);
  const [code, setCode] = useState<Code | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => void api<Away>("/remote").then(setNow, () => {}), []);
  useEffect(() => { load(); const id = window.setInterval(load, 3000); return () => clearInterval(id); }, [load]);
  const paired = now?.devices.length ?? 0;
  useEffect(() => { setCode(null); }, [paired]);
  useEffect(() => {
    if (!code) return;
    const id = window.setTimeout(() => setCode(null), code.seconds * 1000);
    return () => clearTimeout(id);
  }, [code]);
  if (!now) return null;

  const act = async (path: string, method: string, body?: unknown) => {
    setBusy(true); setError("");
    try { setNow(await api<Away>(path, method, body)); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
    setBusy(false);
  };
  const add = async () => { setError(""); try { setCode(await api<Code>("/remote/pair", "POST")); } catch (e) { setError(e instanceof Error ? e.message : "That didn't work. Try again."); } };

  return (
    <div className="flex flex-col gap-6">
      <Switch title="Reach Juno from my other devices" on={now.on} onChange={(on) => { if (!busy) void act("/remote", "PUT", { on }); }}
        about={busy ? "One moment." : now.on ? "Each visit needs Face ID, a fingerprint or a PIN on a paired device." : "Off. Nothing outside this PC can reach Juno."} />
      <Switch title="Live screen" on={now.screen} onChange={(screen) => void act("/remote", "PUT", { screen })}
        about="Shows your screen on those devices while Juno works on a task. Only to look at. Password managers and sign-in windows stay black." />
      {(error || now.error) && <p role="alert" className="text-[14px] text-red-deep">{error || now.error}</p>}

      {now.on && !now.error && (
        <section>
          <h4 className="mb-1 text-[14px] font-bold">Devices</h4>
          {now.connected && <p className="mb-2 text-[13px]">Connected now: <b>{now.connected}</b></p>}
          <ul className="border-t border-rule">
            {now.devices.map((d) => (
              <li key={d.id} className="flex items-center gap-3 border-b border-rule py-2 text-[14px]">
                <span className="flex-1">{d.name}<span className="block text-[12px] text-ink-3">Last used {formatWhen(d.last)}</span></span>
                <button type="button" className="btn btn-line" onClick={() => void act(`/remote/devices/${d.id}`, "DELETE")}>Remove</button>
              </li>
            ))}
          </ul>
          {code ? (
            <div className="rise mt-4 flex flex-wrap items-center gap-5 border border-ink p-4">
              <Picture rows={code.qr} />
              <div className="min-w-52 flex-1 text-[14px]">
                <p>Connect the device to Tailscale with your own account, then scan this. Or open</p>
                <p className="mt-1 break-all font-mono text-[12px] select-text">{code.url}</p>
                <p className="mt-3">and type this code:</p>
                <p className="mt-1 font-mono text-[26px] tracking-wider select-text">{code.code}</p>
                <p className="mt-1 text-[13px] text-ink-2">It works once, for 3 minutes.</p>
              </div>
            </div>
          ) : (
            <div className="mt-4 flex gap-2">
              <button type="button" className="btn" onClick={() => void add()}>Add a device</button>
              {now.devices.length > 0 && <button type="button" className="btn btn-line" onClick={() => void act("/remote/lock", "POST")}>Lock every device now</button>}
            </div>
          )}
        </section>
      )}

      {now.log.length > 0 && (
        <details className="text-[13px]">
          <summary className="cursor-pointer py-1 text-ink-2 hover:text-red">Recent activity</summary>
          <ul className="mt-1">{now.log.map((l, i) => <li key={i} className="flex gap-3 py-0.5"><span className="w-32 text-ink-3">{formatWhen(l.at)}</span><span>{l.what}{l.device && `: ${l.device}`}</span></li>)}</ul>
        </details>
      )}
      <p className="max-w-[62ch] border-t border-rule pt-4 text-[13px] text-ink-2">
        Tasks you start from another device follow the permission in Settings, Agent. This PC has to be on and awake.
      </p>
    </div>
  );
}
