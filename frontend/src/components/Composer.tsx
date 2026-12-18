import { useEffect, useRef } from "react";

/** Question composer (Phase 11A). Auto-growing textarea, Enter to send, Shift+Enter for a newline,
 * Stop while an answer is being prepared. Only working controls are shown: there is no microphone,
 * image or attachment button until Phase 10 adds those workflows — `extraActions` is the slot they
 * will plug into without redesigning the composer. */
export function Composer({ value, onChange, onSubmit, onStop, busy, size = "large", extraActions, autoFocus }: {
  value: string; onChange: (v: string) => void; onSubmit: () => void; onStop: () => void; busy: boolean;
  size?: "large" | "compact"; extraActions?: React.ReactNode; autoFocus?: boolean;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (autoFocus) ref.current?.focus(); }, [autoFocus]);
  useEffect(() => { // grow with content up to a cap; long questions scroll inside
    const el = ref.current; if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [value]);
  const large = size === "large";
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(); }}
      className={`group relative w-full rounded-[20px] border border-line-strong bg-raised shadow-[0_1px_0_rgba(255,255,255,0.04)_inset,0_12px_40px_-12px_rgba(0,0,0,0.7)] transition-[border-color,box-shadow] duration-200 hover:border-[#45454f] focus-within:border-accent/60 focus-within:shadow-[0_0_0_4px_rgba(92,200,232,0.08),0_12px_40px_-12px_rgba(0,0,0,0.7)]`}>
      <label htmlFor="question" className="sr-only">Your question</label>
      <textarea id="question" ref={ref} rows={large ? 2 : 1} maxLength={1000} value={value} disabled={busy}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); onSubmit(); } }}
        placeholder={busy ? "Preparing a verified answer…" : "Ask about policies, people or business data"}
        aria-describedby="composer-hint"
        className={`block w-full resize-none bg-transparent px-5 text-fg placeholder:text-fg-subtle focus:outline-none focus-visible:outline-none disabled:opacity-60 ${large ? "pt-4 pb-1 text-[15px] min-h-[64px]" : "pt-3.5 pb-1 text-[15px]"}`} />
      <div className="flex items-center justify-between gap-2 px-3 pb-3">
        <div className="flex items-center gap-1">{extraActions}
          <span id="composer-hint" className="hidden pl-2 text-[11px] text-fg-subtle sm:inline">Enter to send · Shift+Enter for a new line</span>
        </div>
        <div className="flex items-center gap-2">
          {value.length > 800 && <span className="text-[11px] tabular-nums text-fg-subtle">{value.length}/1000</span>}
          {busy ? (
            <button type="button" onClick={onStop} className="btn h-9 rounded-full px-3.5" aria-label="Stop">
              <span aria-hidden="true" className="h-2.5 w-2.5 rounded-[2px] bg-fg" /> Stop
            </button>
          ) : (
            <button type="submit" disabled={!value.trim()} aria-label="Ask"
              className="btn btn-primary h-9 w-9 rounded-full p-0">
              <svg aria-hidden="true" viewBox="0 0 20 20" className="h-4 w-4"><path d="M10 16V4m0 0-5 5m5-5 5 5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
