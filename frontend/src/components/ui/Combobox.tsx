import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

export interface ComboboxProps {
  id: string;
  label: ReactNode;
  value: string;
  onChange: (value: string) => void;
  onSelectOption?: (value: string) => void;
  options: string[];
  placeholder?: string;
  required?: boolean;
  disabled?: boolean;
  error?: string;
  emptyMessage?: string;
}

export function Combobox({
  id,
  label,
  value,
  onChange,
  onSelectOption,
  options,
  placeholder,
  required,
  disabled,
  error,
  emptyMessage = "No matching options — keep typing to use custom value",
}: ComboboxProps) {
  const [open, setOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const wrapRef = useRef<HTMLDivElement>(null);

  const visibleOptions = useMemo(() => {
    if (showAll) return options;
    const query = value.trim().toLowerCase();
    if (!query) return options;
    return options.filter((opt) => opt.toLowerCase().includes(query));
  }, [options, showAll, value]);

  useEffect(() => {
    function handleOutsideClick(ev: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(ev.target as Node)) {
        setOpen(false);
        setShowAll(false);
        setActiveIndex(-1);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  function selectOption(opt: string) {
    onChange(opt);
    onSelectOption?.(opt);
    setOpen(false);
    setShowAll(false);
    setActiveIndex(-1);
  }

  function handleKeyDown(ev: KeyboardEvent<HTMLInputElement>) {
    if (ev.key === "Escape") {
      setOpen(false);
      setShowAll(false);
      setActiveIndex(-1);
      return;
    }
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (!open) {
        setOpen(true);
        setShowAll(false);
        setActiveIndex(0);
      } else if (visibleOptions.length > 0) {
        setActiveIndex((prev) => (prev + 1) % visibleOptions.length);
      }
      return;
    }
    if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (open && visibleOptions.length > 0) {
        setActiveIndex((prev) => (prev <= 0 ? visibleOptions.length - 1 : prev - 1));
      }
      return;
    }
    if (ev.key === "Enter" && open && activeIndex >= 0 && activeIndex < visibleOptions.length) {
      ev.preventDefault();
      const chosen = visibleOptions[activeIndex];
      if (chosen !== undefined) selectOption(chosen);
    }
  }

  const labelText = typeof label === "string" ? label : id;

  return (
    <div className={`field ${error ? "has-error" : ""}`} ref={wrapRef}>
      <label htmlFor={id}>
        {label}
        {required && (
          <>
            {" "}
            <span className="req">*</span>
          </>
        )}
      </label>
      <div className="combobox-wrap">
        <input
          id={id}
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={`${id}-listbox`}
          aria-autocomplete="list"
          value={value}
          placeholder={placeholder}
          required={required}
          disabled={disabled}
          autoComplete="off"
          onChange={(e) => {
            onChange(e.target.value);
            setShowAll(false);
            setOpen(true);
            setActiveIndex(-1);
          }}
          onFocus={() => {
            if (options.length > 0) {
              setShowAll(false);
              setOpen(true);
            }
          }}
          onKeyDown={handleKeyDown}
        />
        <button
          type="button"
          className="combobox-toggle"
          aria-label="Toggle dropdown"
          title={`Select ${labelText}`}
          data-testid={`${id}-toggle`}
          tabIndex={-1}
          disabled={disabled}
          onClick={() => {
            setOpen((prev) => {
              const next = !prev;
              if (next) setShowAll(true);
              return next;
            });
            setActiveIndex(-1);
          }}
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <polyline points="6 9 12 15 18 9" />
          </svg>
        </button>

        {open && (
          <ul id={`${id}-listbox`} role="listbox" className="combobox-menu">
            {visibleOptions.length > 0 ? (
              visibleOptions.map((opt, idx) => (
                <li
                  key={opt}
                  role="option"
                  aria-selected={opt.toLowerCase() === value.trim().toLowerCase()}
                  className={`combobox-option${idx === activeIndex ? " is-active" : ""}${
                    opt.toLowerCase() === value.trim().toLowerCase() ? " is-selected" : ""
                  }`}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    selectOption(opt);
                  }}
                >
                  {opt}
                </li>
              ))
            ) : (
              <li className="combobox-empty">{emptyMessage}</li>
            )}
          </ul>
        )}
      </div>
      {error && <span className="field-error">{error}</span>}
    </div>
  );
}
