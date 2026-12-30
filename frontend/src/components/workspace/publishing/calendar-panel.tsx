"use client";

import { useQuery } from "@tanstack/react-query";
import { CalendarDays, ChevronLeft, ChevronRight, Loader2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/core/i18n/hooks";
import { fetchPublishingCalendar } from "@/core/publishing/api";
import type { PublishingCalendarEvent } from "@/core/publishing/types";

function shiftMonth(month: string, delta: number): string {
  const now = new Date();
  const [year = now.getFullYear(), value = now.getMonth() + 1] = month.split("-").map(Number);
  const date = new Date(year, value - 1 + delta, 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

function eventTone(event: PublishingCalendarEvent): string {
  if (event.kind === "automation") return "bg-sky-500/15 text-sky-900";
  if (event.kind === "draft") return "bg-amber-500/15 text-amber-900";
  if (event.status === "verified" || event.status === "published") return "bg-emerald-500/15 text-emerald-900";
  return "bg-destructive/10 text-destructive";
}

export function PublishingCalendarPanel() {
  const { t } = useI18n();
  const pt = t.publishing;
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const query = useQuery({
    queryKey: ["publishing", "calendar", month],
    queryFn: () => fetchPublishingCalendar(month),
  });
  const events = query.data?.events ?? [];
  const byDate = new Map<string, PublishingCalendarEvent[]>();
  for (const event of events) {
    const list = byDate.get(event.date) ?? [];
    list.push(event);
    byDate.set(event.date, list);
  }
  const current = new Date();
  const [year = current.getFullYear(), monthNumber = current.getMonth() + 1] = month.split("-").map(Number);
  const firstDay = new Date(year, monthNumber - 1, 1);
  const offset = (firstDay.getDay() + 6) % 7;
  const daysInMonth = new Date(year, monthNumber, 0).getDate();
  const cells: Array<number | null> = [
    ...Array.from({ length: offset }, () => null),
    ...Array.from({ length: daysInMonth }, (_, index) => index + 1),
  ];
  const weekdayLabels = Array.from({ length: 7 }, (_, index) =>
    new Intl.DateTimeFormat(undefined, { weekday: "short" }).format(new Date(2024, 0, 1 + index)),
  );

  return (
    <section className="rounded-[26px] border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-5 shadow-[0_22px_54px_-48px_var(--harbor-shadow)] md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="flex size-10 items-center justify-center rounded-full bg-[var(--harbor-accent-soft)] text-[var(--harbor-accent-strong)]">
            <CalendarDays className="size-4" />
          </span>
          <h3 className="font-landing-serif text-[22px] font-medium text-[var(--harbor-ink)]">
            {pt.operationsCalendarTitle}
          </h3>
          <span className="text-[14px] text-[var(--harbor-muted-fg)]">{month}</span>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => setMonth((value) => shiftMonth(value, -1))}
            className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[13px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
          >
            <ChevronLeft className="size-4" />
            {pt.operationsCalendarPrev}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => setMonth((value) => shiftMonth(value, 1))}
            className="h-9 rounded-full border-[var(--harbor-border-strong)] bg-[var(--harbor-panel)] px-3 text-[13px] text-[var(--harbor-ink)] shadow-none hover:bg-[var(--harbor-accent-soft)]"
          >
            {pt.operationsCalendarNext}
            <ChevronRight className="size-4" />
          </Button>
        </div>
      </div>

      {query.isLoading ? (
        <p className="flex items-center justify-center gap-2 py-10 text-[14px] text-[var(--harbor-muted-fg)]">
          <Loader2 className="size-4 animate-spin" />
          {pt.operationsLoading}
        </p>
      ) : query.isError ? (
        <p className="py-8 text-center text-[14px] text-destructive">
          {query.error instanceof Error ? query.error.message : pt.operationsCalendarLoadFailed}
        </p>
      ) : (
        <>
          <div className="mt-4 grid grid-cols-7 gap-1 text-center text-[12px] text-[var(--harbor-muted-fg)]">
            {weekdayLabels.map((label) => (
              <div key={label} className="py-1 font-medium">{label}</div>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1">
            {cells.map((day, index) => {
              if (day === null) return <div key={`empty-${index}`} className="min-h-20 rounded-xl bg-[var(--harbor-bg-soft)]/40" />;
              const dateKey = `${month}-${String(day).padStart(2, "0")}`;
              const dayEvents = byDate.get(dateKey) ?? [];
              return (
                <div key={dateKey} className="min-h-20 rounded-xl border border-[var(--harbor-border)] bg-[var(--harbor-bg-soft)]/45 p-1.5">
                  <div className="mb-1 text-[12px] font-medium text-[var(--harbor-muted-fg)]">{day}</div>
                  <div className="space-y-1">
                    {dayEvents.slice(0, 2).map((event) => (
                      <div
                        key={`${event.kind}-${event.id}`}
                        className={`truncate rounded-md px-1.5 py-0.5 text-[11px] leading-4 ${eventTone(event)}`}
                        title={`${event.platform_label} · ${event.title} · ${event.status}`}
                      >
                        {event.title || event.platform_label}
                      </div>
                    ))}
                    {dayEvents.length > 2 ? (
                      <div className="px-1 text-[11px] text-[var(--harbor-muted-fg)]">+{dayEvents.length - 2}</div>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
          {events.length === 0 ? (
            <p className="mt-4 rounded-2xl bg-[var(--harbor-bg-soft)]/50 px-4 py-3 text-center text-[14px] text-[var(--harbor-muted-fg)]">
              {pt.operationsCalendarEmpty}
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}
