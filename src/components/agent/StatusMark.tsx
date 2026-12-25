import type { RunStatus } from "../../lib/agent";

export const statusName: Record<RunStatus, string> = {
  queued: "In line", running: "Working", waiting: "Needs your OK", done: "Done",
  failed: "Didn't finish", stopped: "Stopped", interrupted: "Interrupted",
};

export function StatusMark({ status }: { status: RunStatus }) {
  if (status === "running") return <span className="orbiter"><i /></span>;
  if (status === "waiting") return <span className="beacon mx-1" />;
  const look = status === "done" ? "bg-ink border-ink" : status === "queued" ? "border-ink-3 border-dashed" : "border-red";
  return <span className={`mx-1 h-2 w-2 shrink-0 rounded-full border-[1.5px] ${look}`} />;
}
