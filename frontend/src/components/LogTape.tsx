import { useEffect, useRef, useState } from "react";

function tone(line: string): string {
  if (line.startsWith("$ ")) return "cmd";
  if (line.startsWith("error:") || line.startsWith("Error:")) return "err";
  if (line.startsWith("api:")) return "api";
  if (line.startsWith("Apply complete") || line === "done" || line.startsWith("Success!")) return "good";
  return "";
}

/** Collapsed, one line: what is happening right now. Open, the whole log. */
export default function LogTape({ lines, live, label }: { lines: string[]; live: boolean; label: string }) {
  const [open, setOpen] = useState(true);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) end.current?.scrollIntoView?.({ block: "end" });
  }, [lines.length, open]);

  const last = lines[lines.length - 1] ?? "No output yet";

  return (
    <section className="tape" aria-label="Run log">
      <div className="tape-head">
        <span className={`lamp ${live ? "busy" : ""}`} />
        <span className="tape-label">{label}</span>
        <span className="tape-now">{open ? "" : last}</span>
        <button className="btn small" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "Hide log" : "Show log"}
        </button>
      </div>
      {open && (
        <div className="tape-body" role="log">
          {lines.map((line, i) => (
            <div key={i} className={tone(line)}>
              {line || " "}
            </div>
          ))}
          <div ref={end} />
        </div>
      )}
    </section>
  );
}
