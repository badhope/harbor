"use client";

import { Check, ChevronDown, Languages } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { setLocaleInCookie } from "@/core/i18n/cookies";
import {
  getLandingDocsLang,
  type LandingLocale,
  useOptionalLandingLocale,
} from "@/core/i18n/landing";
import { cn } from "@/lib/utils";

const LANGUAGE_OPTIONS: ReadonlyArray<{
  locale: LandingLocale;
  label: string;
  shortLabel: string;
}> = [
  { locale: "en-US", label: "English", shortLabel: "EN" },
  { locale: "zh-CN", label: "简体中文", shortLabel: "中文" },
];

const DOCS_PATH_PATTERN = /^\/(en|zh)(\/docs(?:\/.*)?)$/;
const BLOG_PATH_PATTERN = /^\/blog(?:\/|$)/;

export type LanguageSwitchProps = {
  className?: string;
  locale?: LandingLocale;
};

export function LanguageSwitch({ className, locale }: LanguageSwitchProps) {
  const { locale: activeLocale, setLocale } = useOptionalLandingLocale(locale);
  const pathname = usePathname();
  const router = useRouter();

  const currentShortLabel = activeLocale === "zh-CN" ? "中文" : "EN";
  const triggerAriaLabel =
    activeLocale === "zh-CN" ? "切换语言" : "Switch language";

  const handleSelect = (nextLocale: LandingLocale) => {
    setLocaleInCookie(nextLocale);

    const docsMatch = pathname ? DOCS_PATH_PATTERN.exec(pathname) : null;
    if (docsMatch) {
      const nextDocsLang = getLandingDocsLang(nextLocale);
      const restPath = docsMatch[2] ?? "/docs";
      if (docsMatch[1] !== nextDocsLang) {
        const search =
          typeof window !== "undefined" ? window.location.search : "";
        const hash = typeof window !== "undefined" ? window.location.hash : "";
        router.push(`/${nextDocsLang}${restPath}${search}${hash}`);
        return;
      }
    }

    if (pathname && BLOG_PATH_PATTERN.test(pathname)) {
      const nextBlogLang = getLandingDocsLang(nextLocale);
      const search =
        typeof window !== "undefined" ? window.location.search : "";
      const hash = typeof window !== "undefined" ? window.location.hash : "";
      const params = new URLSearchParams(search);
      const currentUrlLang = params.get("lang");
      const hasUrlLangMismatch =
        currentUrlLang !== null && currentUrlLang !== nextBlogLang;

      if (hasUrlLangMismatch || nextLocale !== activeLocale) {
        if (currentUrlLang !== nextBlogLang) {
          params.set("lang", nextBlogLang);
          const nextSearch = params.toString();
          router.push(
            `${pathname}${nextSearch ? `?${nextSearch}` : ""}${hash}`,
          );
        }
        if (nextLocale !== activeLocale) {
          router.refresh();
        }
      }
      return;
    }

    if (setLocale) {
      setLocale(nextLocale);
      return;
    }

    if (nextLocale !== activeLocale) {
      router.refresh();
    }
  };

  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={triggerAriaLabel}
          className={cn(
            "focus-visible:ring-ring/50 inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium text-[var(--harbor-muted-fg)] transition-colors duration-150 hover:bg-[var(--harbor-muted)] hover:text-[var(--harbor-ink)] focus-visible:ring-2 focus-visible:outline-none data-[state=open]:bg-[var(--harbor-muted)] data-[state=open]:text-[var(--harbor-ink)]",
            className,
          )}
        >
          <Languages className="size-3.5" aria-hidden="true" />
          <span>{currentShortLabel}</span>
          <ChevronDown className="size-3 opacity-70" aria-hidden="true" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        sideOffset={8}
        lang={activeLocale}
        className="w-44 rounded-xl border border-[var(--harbor-border)] bg-[var(--harbor-panel)] p-1.5 text-[var(--harbor-ink)] shadow-[0_14px_38px_var(--harbor-shadow)]"
      >
        {LANGUAGE_OPTIONS.map((option) => {
          const isActive = option.locale === activeLocale;
          return (
            <DropdownMenuItem
              key={option.locale}
              onSelect={() => handleSelect(option.locale)}
              className={cn(
                "flex items-center justify-between rounded-lg px-2.5 py-2 text-sm text-[var(--harbor-ink)] transition-colors focus:bg-[var(--harbor-muted)] focus:text-[var(--harbor-ink)]",
                isActive && "bg-[var(--harbor-accent-soft)] font-medium",
              )}
            >
              <span className="flex items-center gap-2">
                <span lang={option.locale}>{option.label}</span>
                <span className="font-mono text-[10px] text-[var(--harbor-muted-fg)]">
                  {option.shortLabel}
                </span>
              </span>
              {isActive && (
                <Check
                  className="size-3.5 text-[var(--harbor-accent)]"
                  aria-hidden="true"
                />
              )}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
