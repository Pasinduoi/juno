import type { ReactNode, SVGProps } from "react";

const line = (children: ReactNode) =>
  function Glyph({ size = 18, ...rest }: { size?: number } & SVGProps<SVGSVGElement>) {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"
        strokeLinecap="square" strokeLinejoin="miter" aria-hidden {...rest}>
        {children}
      </svg>
    );
  };

export const ChatGlyph = line(<><path d="M4 5h16v11H11l-4 4v-4H4z" /><path d="M8 9h8M8 12h5" /></>);
export const OrbitGlyph = line(<><circle cx="12" cy="12" r="3.2" fill="currentColor" stroke="none" /><ellipse cx="12" cy="12" rx="10" ry="4.4" transform="rotate(-38 12 12)" /></>);
export const GearGlyph = line(<><path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></>);
export const PanelGlyph = line(<><rect x="3.5" y="4.5" width="17" height="15" /><path d="M9.5 4.5v15" /></>);
export const CloseGlyph = line(<path d="M6 6l12 12M18 6L6 18" />);
export const DownGlyph = line(<path d="M12 5v14M6 13l6 6 6-6" />);
export const PlusGlyph = line(<path d="M12 5v14M5 12h14" />);
export const ImageGlyph = line(<><rect x="3.5" y="4.5" width="17" height="15" /><circle cx="8.5" cy="9.5" r="1.4" /><path d="M4 18l5.5-5 3.5 3 3-3 4.5 4.5" /></>);
export const ClipGlyph = line(<path d="M19.5 11.5l-7.800 7.800a4.600 4.600 0 01-6.500-6.500l8.300-8.300a3 3 0 014.300 4.300l-8.200 8.200a1.400 1.400 0 01-2-2l7.300-7.300" />);
export const FileGlyph = line(<><path d="M6 3.500h8l4 4v13H6z" /><path d="M14 3.500v4h4M9 12.500h6M9 16h6" /></>);
export const SearchGlyph = line(<><circle cx="10.500" cy="10.500" r="6" /><path d="M15 15l5 5" /></>);
export const GlobeGlyph = line(<><circle cx="12" cy="12" r="8.8" /><ellipse cx="12" cy="12" rx="4" ry="8.8" /><path d="M3.2 12h17.6" /></>);
export const ThinkGlyph = line(<><path d="M8.5 16.5a6.5 6.5 0 117 0v2h-7z" /><path d="M10 21.5h4M12 14.5V11M9.8 9.8L12 11l2.2-1.2" /></>);
export const MicGlyph = line(<><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11.500a6.500 6.500 0 0013 0M12 18v3M8.500 21h7" /></>);
export const ClockGlyph = line(<><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3.5 2" /></>);
export const FolderGlyph = line(<path d="M3.5 6.5h6l2 2.5h9v10h-17z" />);
export const CopyGlyph = line(<><path d="M8.5 8.5h11v11h-11z" /><path d="M15.5 8.5v-4h-11v11h4" /></>);
export const CheckGlyph = line(<path d="M5 12.5l4.5 4.5L19 7.500" />);
export const PencilGlyph = line(<><path d="M4.500 19.500l1-4.500L16 4.500l3.500 3.500L9 18.500z" /><path d="M13.500 7l3.500 3.500" /></>);
export const AgainGlyph = line(<><path d="M18.900 9A7.500 7.500 0 1019.500 12" /><path d="M19.500 4.500V9H15" /></>);
export const TrashGlyph = line(<path d="M5 7h14M9.5 7V4.5h5V7M7 7l.8 12.5h8.4L17 7" />);

/** Four- or eight-point star, used as a marker. */
export function Star({ size = 12, points = 4, className = "" }: { size?: number; points?: 4 | 8; className?: string }) {
  const four = "M12 0c.9 7.6 3.5 11.1 12 12-8.5.9-11.1 4.4-12 12-.9-7.6-3.5-11.1-12-12C8.500 11.100 11.100 7.600 12 0z";
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" className={`shrink-0 ${className}`} aria-hidden>
      <path d={four} />
      {points === 8 && <path d={four} transform="rotate(45 12 12) translate(4.200 4.200) scale(.65)" />}
    </svg>
  );
}

/** Ruler ticks, like the edge of a chart. */
export function Ruler({ className = "" }: { className?: string }) {
  return (
    <svg className={className} height="10" width="241" aria-hidden>
      <path stroke="currentColor" d={Array.from({ length: 41 }, (_, i) => `M${i * 6 + 0.5} 10V${i % 10 === 0 ? 0 : i % 5 === 0 ? 3 : 6}`).join("")} />
    </svg>
  );
}
