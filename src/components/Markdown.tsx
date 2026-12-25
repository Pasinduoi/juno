import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Model text. Pictures become links: loading one could send private text to a website. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown select-text">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          img: ({ src, alt }) => <span>[{alt || "Picture"}: {String(src ?? "")}]</span>,
          a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer noopener" title={href}>{children}</a>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
