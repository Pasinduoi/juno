export function Switch({ title, about, on, onChange }: { title: string; about: string; on: boolean; onChange: (next: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-3 text-[14px]">
      <input type="checkbox" role="switch" checked={on} onChange={(e) => onChange(e.target.checked)} className="switch" />
      <span><b>{title}</b><br /><span className="text-ink-2">{about}</span></span>
    </label>
  );
}
