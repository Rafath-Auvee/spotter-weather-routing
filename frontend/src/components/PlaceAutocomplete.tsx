import { useEffect, useRef, useState } from "react";
import { Loader2, MapPin } from "lucide-react";
import { geocodePlaces } from "../api/client";
import type { PlacePoint, PlaceSuggestion } from "../types/routing";

interface PlaceAutocompleteProps {
  id: string;
  label: string;
  placeholder: string;
  dotColor: string;
  value: PlacePoint | null;
  text: string;
  onTextChange: (text: string) => void;
  onSelect: (place: PlacePoint) => void;
}

export function PlaceAutocomplete({
  id,
  label,
  placeholder,
  dotColor,
  value,
  text,
  onTextChange,
  onSelect,
}: PlaceAutocompleteProps) {
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIdx, setActiveIdx] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const trimmed = text.trim();
    if (trimmed.length < 2 || (value && value.label === text)) {
      setSuggestions([]);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const res = await geocodePlaces(trimmed, controller.signal);
        setSuggestions(res);
        setActiveIdx(res.length > 0 ? 0 : -1);
      } catch {
        if (!controller.signal.aborted) {
          setSuggestions([]);
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }, 300);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [text, value]);

  useEffect(() => {
    function handleOutsideClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  function pick(item: PlaceSuggestion) {
    onSelect({ lat: item.lat, lng: item.lng, label: item.label });
    onTextChange(item.label);
    setSuggestions([]);
    setOpen(false);
  }

  return (
    <div ref={containerRef} className="relative">
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-slate-300">
        {label}
      </label>
      <div className="relative flex items-center">
        <span
          className="pointer-events-none absolute left-3 h-2.5 w-2.5 rounded-full ring-2 ring-slate-900"
          style={{ backgroundColor: dotColor }}
          aria-hidden="true"
        />
        <input
          id={id}
          type="text"
          value={text}
          placeholder={placeholder}
          autoComplete="off"
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            onTextChange(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (!open || suggestions.length === 0) return;
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActiveIdx((i) => (i + 1) % suggestions.length);
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActiveIdx((i) => (i <= 0 ? suggestions.length - 1 : i - 1));
            } else if (e.key === "Enter" && activeIdx >= 0) {
              e.preventDefault();
              pick(suggestions[activeIdx]);
            } else if (e.key === "Escape") {
              setOpen(false);
            }
          }}
          className="w-full rounded-lg border border-slate-700/90 bg-slate-900/90 py-2 pl-8 pr-8 text-sm text-slate-100 placeholder-slate-500 transition focus:border-sky-400 focus:outline-none focus:ring-1 focus:ring-sky-400"
        />
        {loading && (
          <Loader2
            className="pointer-events-none absolute right-2.5 h-4 w-4 animate-spin text-slate-400"
            aria-hidden="true"
          />
        )}
      </div>

      {open && suggestions.length > 0 && (
        <ul
          role="listbox"
          className="absolute z-40 mt-1 max-h-56 w-full overflow-y-auto rounded-lg border border-slate-700 bg-slate-900 shadow-2xl"
        >
          {suggestions.map((item, idx) => (
            <li key={`${item.label}-${item.lat}-${item.lng}`}>
              <button
                type="button"
                role="option"
                aria-selected={idx === activeIdx}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(item);
                }}
                className={`flex w-full items-start gap-2 px-3 py-2 text-left text-sm transition ${
                  idx === activeIdx
                    ? "bg-sky-500/20 text-white"
                    : "text-slate-200 hover:bg-slate-800"
                }`}
              >
                <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
                <div className="min-w-0">
                  <div className="truncate font-medium">{item.label}</div>
                  {item.subtitle && (
                    <div className="truncate text-xs text-slate-400">{item.subtitle}</div>
                  )}
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
