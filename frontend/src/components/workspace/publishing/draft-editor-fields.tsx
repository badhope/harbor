"use client";

import { Switch } from "@/components/ui/switch";

export const INPUT_CLASS =
  "h-12 rounded-[14px] border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[16px] shadow-none md:text-[16px]";

export const SELECT_CLASS =
  "h-12 w-full rounded-[14px] border border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-4 text-[16px] text-[var(--harbor-ink)]";

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block min-w-0 space-y-2.5">
      <span className="block text-[16px] font-medium text-[var(--harbor-ink)]">
        {label}
      </span>
      {children}
      {hint ? (
        <span className="block text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
          {hint}
        </span>
      ) : null}
    </label>
  );
}

export function ToggleRow({
  label,
  checked,
  onCheckedChange,
  disabled,
}: {
  label: string;
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex min-h-[52px] items-center justify-between gap-4 py-2">
      <span className="text-[16px] leading-7 text-[var(--harbor-text-soft)]">
        {label}
      </span>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-label={label}
      />
    </div>
  );
}

export function ToggleOption({
  label,
  hint,
  checked,
  onCheckedChange,
  disabled,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4 rounded-[18px] border border-[var(--harbor-border-soft)] bg-[var(--harbor-panel)] p-4">
      <div className="min-w-0">
        <p className="text-[16px] font-medium leading-7 text-[var(--harbor-ink)]">
          {label}
        </p>
        {hint ? (
          <p className="mt-1 text-[14px] leading-6 text-[var(--harbor-muted-fg)]">
            {hint}
          </p>
        ) : null}
      </div>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-label={label}
        className="mt-1 shrink-0"
      />
    </div>
  );
}
