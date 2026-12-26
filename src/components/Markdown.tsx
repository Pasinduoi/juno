import { memo, useRef, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { CopyButton } from "./CopyButton";

function CodeBlock({ children }: { children?: ReactNode }) {
  const box = useRef<HTMLPreElement>(null);
  return (
    <div className="group/code relative">
      <pre ref={box}>{children}</pre>
      <CopyButton label="Copy code" text={() => (box.current?.textContent ?? "").replace(/\n$/, "")}
        className="absolute right-1.5 top-1.5 flex h-7 w-7 items-center justify-center bg-slab text-on-slab opacity-60 transition-opacity hover:opacity-100 focus-visible:opacity-100" />
    </div>
  );
}

/** Model text. Pictures become links: loading one could send private text to a website. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown select-text">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          img: ({ src, alt }) => <span>[{alt || "Picture"}: {String(src ?? "")}]</span>,
          pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
          a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer noopener" title={href}>{children}</a>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
