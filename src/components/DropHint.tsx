/** Covers the page while files are held over it. */
export const DropHint = ({ text }: { text: string }) => (
  <div className="pointer-events-none absolute inset-0 z-40 flex items-center justify-center bg-paper/85 p-4" role="status">
    <div className="absolute inset-4 border border-dashed border-ink" />
    <p className="font-serif text-[28px] italic leading-tight">{text}</p>
  </div>
);
