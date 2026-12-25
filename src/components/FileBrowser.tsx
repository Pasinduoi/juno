import React, { useCallback, useEffect, useState } from "react";
import { listDirectory, type FsListing } from "../lib/inference";

interface FileBrowserProps {
  open: boolean;
  onClose: () => void;
  onSelect: (path: string) => void;
  /** Current model path, used to open near the existing file. */
  initialPath?: string;
}

function formatSize(bytes?: number | null): string {
  if (bytes === undefined || bytes === null) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let n = bytes;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${n.toFixed(i > 0 && n < 10 ? 1 : 0)} ${units[i]}`;
}

function directoryOf(p?: string): string | undefined {
  if (!p) return undefined;
  const idx = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  return idx > 0 ? p.slice(0, idx) : undefined;
}

const FolderIcon = (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
  </svg>
);

const FileIcon = (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <polyline points="14 2 14 8 20 8" />
  </svg>
);

export const FileBrowser: React.FC<FileBrowserProps> = ({
  open,
  onClose,
  onSelect,
  initialPath,
}) => {
  const [listing, setListing] = useState<FsListing | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const navigate = useCallback(async (path?: string) => {
    setLoading(true);
    setError(null);
    try {
      setListing(await listDirectory(path));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not open folder");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    (async () => {
      let start = directoryOf(initialPath);
      if (!start) {
        try {
          const roots = await listDirectory();
          start = roots.home;
        } catch {
          start = undefined;
        }
      }
      if (!cancelled) await navigate(start);
    })();
    return () => {
      cancelled = true;
    };
  }, [open, initialPath, navigate]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <div
      className={`fixed inset-0 z-50 flex items-center justify-center p-4 transition-opacity duration-300 ease-in-out ${
        open ? "opacity-100" : "pointer-events-none opacity-0"
      }`}
      role="dialog"
      aria-modal="true"
      aria-label="Choose model file"
    >
      <div onClick={onClose} className="absolute inset-0 bg-scrim" />

      <div
        className={`relative flex h-[70vh] max-h-[560px] w-full max-w-lg flex-col overflow-hidden  border border-rule bg-sheet transition-all duration-300 ease-in-out ${
          open ? "scale-100 translate-y-0" : "scale-95 translate-y-2"
        }`}
      >
        {/* Header: title + navigation */}
        <div className="border-b border-rule bg-transparent px-4 py-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ink">Choose a model file</h3>
            <button
              onClick={onClose}
              aria-label="Close"
              className=" p-1 text-ink-2 transition-colors hover:bg-shade hover:text-ink"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" />
              </svg>
            </button>
          </div>

          <div className="mt-3 flex items-center gap-2">
            <button
              onClick={() => navigate(listing?.parent ?? undefined)}
              disabled={loading}
              title="Up one level"
              className="shrink-0  border border-rule bg-transparent p-1.5 text-ink-2 transition-colors hover:bg-shade disabled:opacity-40"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="12" y1="19" x2="12" y2="5" /><polyline points="5 12 12 5 19 12" />
              </svg>
            </button>
            <button
              onClick={() => navigate(listing?.home)}
              disabled={loading || !listing?.home}
              title="Home folder"
              className="shrink-0  border border-rule bg-transparent p-1.5 text-ink-2 transition-colors hover:bg-shade disabled:opacity-40"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M3 9.5 12 3l9 6.5" /><path d="M5 10v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V10" />
              </svg>
            </button>
            <div className="min-w-0 flex-1 truncate  border border-rule bg-paper px-3 py-1.5 font-mono text-xs text-ink-2">
              {listing?.path || "This PC"}
            </div>
          </div>
        </div>

        {/* Listing */}
        <div className="flex-1 overflow-y-auto p-2">
          {loading && (
            <p className="px-3 py-4 text-sm text-ink-3">Loading…</p>
          )}
          {error && !loading && (
            <p className="px-3 py-4 text-sm text-red">{error}</p>
          )}
          {!loading && !error && listing?.entries.length === 0 && (
            <p className="px-3 py-4 text-sm text-ink-3">
              No folders or <code className="text-red">.gguf</code> files here.
            </p>
          )}
          {!loading &&
            !error &&
            listing?.entries.map((entry) => (
              <button
                key={entry.path}
                onClick={() =>
                  entry.is_dir ? navigate(entry.path) : onSelect(entry.path)
                }
                className="group flex w-full items-center gap-3  px-3 py-2 text-left transition-colors hover:bg-shade"
              >
                <span
                  className={entry.is_dir ? "text-ink-2" : "text-red"}
                >
                  {entry.is_dir ? FolderIcon : FileIcon}
                </span>
                <span className="min-w-0 flex-1 truncate text-sm text-ink">
                  {entry.name}
                </span>
                {!entry.is_dir && (
                  <span className="shrink-0 font-mono text-[11px] text-ink-3">
                    {formatSize(entry.size)}
                  </span>
                )}
                {entry.is_dir && (
                  <svg className="shrink-0 text-ink-3" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="9 18 15 12 9 6" />
                  </svg>
                )}
              </button>
            ))}
        </div>

        <div className="border-t border-rule bg-sheet px-4 py-2.5 text-center text-[11px] text-ink-3">
          Pick a <code className="text-red">.gguf</code> file to load it.
        </div>
      </div>
    </div>
  );
};
