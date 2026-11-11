// A list of short phrases shown as removable chips. Type a phrase and press Enter (or a comma) to add it;
// pasting "a, b, c" adds three. Phrases are stored lowercase, like the backend does.
import { useId, useState, type KeyboardEvent } from "react";

type Props = {
  label: string;
  hint?: string;
  placeholder?: string;
  value: string[];
  onChange: (phrases: string[]) => void;
};

export default function PhraseInput({ label, hint, placeholder, value, onChange }: Props) {
  const [draft, setDraft] = useState("");
  const id = useId();

  function add(text: string) {
    const fresh = text.split(",").map((p) => p.trim().toLowerCase()).filter((p) => p && p.length <= 80);
    const next = [...value];
    for (const phrase of fresh) if (!next.includes(phrase)) next.push(phrase);
    onChange(next);
    setDraft("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if ((e.key === "Enter" || e.key === ",") && draft.trim()) {
      e.preventDefault(); // Enter would otherwise submit the whole form
      add(draft);
    } else if (e.key === "Enter") {
      e.preventDefault();
    } else if (e.key === "Backspace" && !draft && value.length) {
      onChange(value.slice(0, -1)); // Backspace in an empty box removes the last chip
    }
  }

  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">{label}</label>
      <div className="flex flex-wrap gap-1.5 rounded-lg border border-slate-300 bg-white p-2 shadow-sm focus-within:border-blue-600 focus-within:ring-2 focus-within:ring-blue-600/20">
        {value.map((phrase) => (
          <span key={phrase} className="inline-flex items-center gap-1 rounded-md bg-slate-100 py-0.5 pr-1 pl-2 text-sm text-slate-800">
            {phrase}
            <button type="button" onClick={() => onChange(value.filter((p) => p !== phrase))}
                    aria-label={`Remove ${phrase}`} className="rounded px-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900">×</button>
          </span>
        ))}
        <input id={id} value={draft} placeholder={value.length ? "" : placeholder}
               onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setDraft(e.target.value))}
               onKeyDown={onKeyDown} onBlur={() => draft.trim() && add(draft)}
               className="min-w-32 flex-1 px-1 py-0.5 text-sm placeholder:text-slate-400 focus:outline-none" />
      </div>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}
