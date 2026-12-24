import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ApiError } from "./api";

export const fieldErrors = (error: unknown) => (error instanceof ApiError ? error.fields : {});

export function ErrorNote({ error, known = [] }: { error: unknown; known?: string[] }) {
  if (!error) return null;
  if (error instanceof ApiError && !error.fields.detail && Object.keys(error.fields).every((k) => known.includes(k)))
    return null; // Already shown beside the field.
  const text = error instanceof ApiError ? error.message : "Could not reach the server. Check your connection.";
  return (
    <p className="note error" role="alert">
      {text}
    </p>
  );
}

type FieldProps = {
  label: string;
  error?: string;
  hint?: string;
  children: (props: { id: string; "aria-invalid": boolean; "aria-describedby"?: string }) => ReactNode;
};

export function Field({ label, error, hint, children }: FieldProps) {
  const id = useId();
  const message = error ?? hint;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({ id, "aria-invalid": !!error, "aria-describedby": message ? `${id}-note` : undefined })}
      {message && (
        <small id={`${id}-note`} className={error ? "bad" : undefined}>
          {message}
        </small>
      )}
    </div>
  );
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    dialog?.querySelector<HTMLElement>("input, select, textarea")?.focus(); // Not the close button.
    return () => dialog?.close();
  }, []);
  return (
    <dialog ref={ref} aria-labelledby={titleId} onCancel={(e) => (e.preventDefault(), onClose())}>
      <header>
        <h2 id={titleId}>{title}</h2>
        <button type="button" className="icon" onClick={onClose} aria-label="Close">
          ×
        </button>
      </header>
      {children}
    </dialog>
  );
}

export function CopyButton({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<"" | "Copied" | "Could not copy">("");
  const copy = () =>
    navigator.clipboard.writeText(text).then(
      () => setState("Copied"),
      () => setState("Could not copy"),
    );
  return (
    <button type="button" onClick={copy} aria-live="polite">
      {state || label}
    </button>
  );
}

export function StatusTabs<T extends string>(props: { value: T; options: readonly T[]; onChange: (value: T) => void }) {
  return (
    <div className="tabs" role="group" aria-label="Show">
      {props.options.map((option) => (
        <button key={option} type="button" aria-pressed={option === props.value} onClick={() => props.onChange(option)}>
          {option[0]!.toUpperCase() + option.slice(1)}
        </button>
      ))}
    </div>
  );
}

export const PAGE_SIZE = 20;

type PagerProps = { page: number; total: number; noun: string; onChange: (page: number) => void };

export function Pager({ page, total, noun, onChange }: PagerProps) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (pages === 1 && page === 1) return null;
  return (
    <nav className="pager" aria-label="Pages">
      <button disabled={page === 1} onClick={() => onChange(page - 1)}>
        Previous
      </button>
      <span>
        Page {page} of {pages}, {total} {noun}
      </span>
      <button disabled={page >= pages} onClick={() => onChange(page + 1)}>
        Next
      </button>
    </nav>
  );
}
