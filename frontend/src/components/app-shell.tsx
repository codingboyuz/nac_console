"use client";

import { useQuery } from "@tanstack/react-query";
import { BellRing, ChevronRight, LogOut, Menu, Search, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useState, type FormEvent, type ReactNode } from "react";
import { MeProvider, useMeQuery } from "@/hooks/use-me";
import { useLiveUpdates } from "@/hooks/use-live-updates";
import { api } from "@/lib/api";
import { cn } from "@/lib/format";
import { isActive, NAV, navFor } from "@/lib/nav";
import { P } from "@/lib/perms";
import type { Me, Page } from "@/lib/types";
import { BrandMark } from "./brand-mark";
import { Button, ErrorBox, Loading, ROLE_TEXT } from "./ui";

async function logout() {
  await fetch("/api/auth/logout", { method: "POST" });
  window.location.assign("/login"); // full reload drops cached client state
}

function Brand() {
  return (
    <Link href="/" className="flex items-center gap-2.5 px-4 text-white">
      <BrandMark />
      <span className="wide text-base font-semibold">NAC Console</span>
    </Link>
  );
}

function Sidebar({ me, pathname, onNavigate }: { me: Me; pathname: string; onNavigate?: () => void }) {
  return (
    <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
      {NAV.map((group) => {
        const items = group.items.filter((i) => !i.perm || me.permissions.includes(i.perm));
        if (!items.length) return null;
        return (
          <div key={group.section}>
            <div className="px-2 pb-1.5 text-xs text-petrol-200">{group.section}</div>
            <div className="space-y-0.5">
              {items.map((item) => {
                const active = isActive(pathname, item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onNavigate}
                    className={cn(
                      "group flex items-center gap-2.5 rounded-md px-2 py-2 text-sm font-medium transition-colors lg:py-1.5",
                      active ? "bg-petrol-600 text-white" : "text-petrol-100 hover:bg-petrol-700 hover:text-white",
                    )}
                  >
                    <item.icon className={cn("h-4 w-4 shrink-0", active ? "text-white" : "text-petrol-200 group-hover:text-white")} />
                    {item.label}
                  </Link>
                );
              })}
            </div>
          </div>
        );
      })}
    </nav>
  );
}

function Breadcrumbs({ pathname }: { pathname: string }) {
  const current = navFor(pathname);
  const deeper = current && current.href !== "/" && pathname.length > current.href.length + 1;
  return (
    <div className="flex min-w-0 items-center gap-1.5 text-sm">
      <span className="hidden text-slate-400 sm:inline">{current?.section ?? "Umumiy"}</span>
      <ChevronRight className="hidden h-3.5 w-3.5 text-slate-300 sm:inline" />
      {deeper ? (
        <>
          <Link href={current.href} className="text-slate-500 hover:text-slate-900">
            {current.label}
          </Link>
          <ChevronRight className="h-3.5 w-3.5 text-slate-300" />
          <span className="truncate font-medium text-slate-900">Tafsilotlar</span>
        </>
      ) : (
        <span className="truncate font-medium text-slate-900">{current?.label ?? "Boshqaruv paneli"}</span>
      )}
    </div>
  );
}

/** Thumb-reachable navigation for phones and tablets; everything else is under "Menyu". */
function BottomBar({ me, pathname, onMenu }: { me: Me; pathname: string; onMenu: () => void }) {
  const wanted = ["/", "/devices", "/alerts", "/nac/sessions"];
  const items = NAV.flatMap((g) => g.items).filter((i) => wanted.includes(i.href) && (!i.perm || me.permissions.includes(i.perm)));
  const short: Record<string, string> = { "/": "Panel", "/alerts": "Ogohlantirish" };
  const cls = "flex min-w-0 flex-1 flex-col items-center gap-0.5 px-1 py-2 text-xs";
  return (
    <nav aria-label="Asosiy bo'limlar" className="fixed inset-x-0 bottom-0 z-30 flex border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)] lg:hidden">
      {items.map((i) => {
        const active = isActive(pathname, i.href);
        return (
          <Link key={i.href} href={i.href} aria-current={active ? "page" : undefined} className={cn(cls, active ? "font-medium text-blue-700" : "text-slate-500")}>
            <i.icon className="h-5 w-5" />
            <span className="narrow max-w-full truncate">{short[i.href] ?? i.label}</span>
          </Link>
        );
      })}
      <button type="button" onClick={onMenu} className={cn(cls, "text-slate-500")}>
        <Menu className="h-5 w-5" />
        <span className="narrow">Menyu</span>
      </button>
    </nav>
  );
}

function GlobalSearch() {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false); // phones: the field takes the header while in use
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const value = q.trim();
    if (!value) return;
    // MAC-like input goes to the MAC/ARP locator, everything else to the device inventory.
    const mac = /^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$|^([0-9a-f]{4}\.){2}[0-9a-f]{4}$/i.test(value);
    router.push(mac ? `/mac?q=${encodeURIComponent(value)}` : `/devices?q=${encodeURIComponent(value)}`);
    setQ("");
    setOpen(false);
  };
  return (
    <>
    <button type="button" onClick={() => setOpen(true)} className="rounded-md p-2 text-slate-500 hover:bg-slate-100 md:hidden" aria-label="Qidirish">
      <Search className="h-5 w-5" />
    </button>
    <form
      onSubmit={submit}
      role="search"
      className={cn("md:relative md:block md:w-full md:max-w-sm", open ? "absolute inset-x-0 top-0 z-10 flex h-14 items-center bg-white px-3" : "hidden")}
    >
      <Search className="pointer-events-none absolute left-5.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 md:left-2.5" />
      <input
        key={open ? "open" : "idle"}
        autoFocus={open}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Qurilma, IP yoki MAC qidirish..."
        className="h-9 w-full rounded-md border-0 bg-slate-100 pl-8 pr-3 text-sm text-slate-900 placeholder:text-slate-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-600"
      />
      <button type="button" onClick={() => setOpen(false)} className="ml-1 p-2 text-slate-500 md:hidden" aria-label="Qidiruvni yopish">
        <X className="h-5 w-5" />
      </button>
    </form>
    </>
  );
}

function AlertBell({ me }: { me: Me }) {
  const allowed = me.permissions.includes(P.ALERTS_READ);
  const firing = useQuery({
    queryKey: ["shell", "firing"],
    queryFn: () => api.get<Page<unknown>>("/alerts", { state: "FIRING", limit: 1 }).then((p) => p.total),
    enabled: allowed,
    refetchInterval: 30_000,
  });
  if (!allowed) return null;
  const n = firing.data ?? 0;
  return (
    <Link
      href="/alerts"
      className="relative rounded-md p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
      aria-label={`Ogohlantirishlar: ${n} ta ochiq`}
      title={`${n} ta ochiq ogohlantirish`}
    >
      <BellRing className="h-4.5 w-4.5" />
      {n > 0 && (
        <span className="absolute right-0.5 top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[11px] font-semibold text-white">
          {n > 99 ? "99+" : n}
        </span>
      )}
    </Link>
  );
}

function LiveIndicator() {
  const connected = useLiveUpdates();
  return (
    <span
      className={cn("inline-flex items-center gap-1.5 px-1 text-xs", connected ? "text-emerald-700" : "text-slate-500")}
      title={connected ? "O'zgarishlar darhol ko'rinadi" : "Jonli aloqa tiklanmoqda, sahifa har 15 soniyada yangilanadi"}
    >
      <span className={cn("h-2 w-2 rounded-full", connected ? "bg-emerald-500" : "bg-slate-300")} />
      <span className="hidden sm:inline">{connected ? "Jonli" : "Ulanmoqda"}</span>
    </span>
  );
}

function UserMenu({ me }: { me: Me }) {
  const [open, setOpen] = useState(false);
  const name = me.full_name || me.username;
  const initials = name
    .split(/\s+/)
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  return (
    <div className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        aria-expanded={open}
        aria-label="Hisob menyusi"
        className="flex items-center gap-2 rounded-md py-1 pl-1 pr-2 hover:bg-slate-100"
      >
        <span className="grid h-7 w-7 place-items-center rounded-full bg-petrol-800 text-xs font-semibold text-white">{initials}</span>
        <span className="hidden text-left leading-tight lg:block">
          <span className="block text-sm font-medium text-slate-900">{name}</span>
          <span className="block text-xs text-slate-500">{ROLE_TEXT[me.role] ?? me.role}</span>
        </span>
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-1 w-56 rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
          <div className="border-b border-slate-100 px-3 py-2">
            <div className="truncate text-sm font-medium text-slate-900">{name}</div>
            <div className="truncate text-xs text-slate-500">{me.username}</div>
          </div>
          <button
            onMouseDown={logout}
            className="mt-1 flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm text-red-600 hover:bg-red-50"
          >
            <LogOut className="h-4 w-4" /> Tizimdan chiqish
          </button>
        </div>
      )}
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { data: me, error, isPending } = useMeQuery();
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);


  if (isPending) return <Loading label="Sessiya tekshirilmoqda..." />;
  if (error || !me)
    return (
      <div className="mx-auto max-w-md p-10">
        <ErrorBox error={error ?? "Sessiya topilmadi"} />
        <Button className="mt-4" onClick={logout}>
          Qayta kirish
        </Button>
      </div>
    );

  return (
    <MeProvider me={me}>
      <div className="min-h-screen">
        {/* Desktop sidebar */}
        <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col bg-petrol-800 lg:flex">
          <div className="flex h-14 items-center">
            <Brand />
          </div>
          <Sidebar me={me} pathname={pathname} />
        </aside>

        {/* Mobile drawer */}
        {mobileOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <div className="absolute inset-0 bg-slate-900/50" onClick={() => setMobileOpen(false)} />
            <aside className="absolute inset-y-0 left-0 flex w-[min(20rem,85vw)] flex-col bg-petrol-800 shadow-xl">
              <div className="flex h-14 items-center justify-between pr-2">
                <Brand />
                <button onClick={() => setMobileOpen(false)} className="rounded-md p-2 text-petrol-100 hover:bg-petrol-700" aria-label="Yopish">
                  <X className="h-4 w-4" />
                </button>
              </div>
              <Sidebar me={me} pathname={pathname} onNavigate={() => setMobileOpen(false)} />
            </aside>
          </div>
        )}

        <div className="lg:pl-64">
          <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-slate-200 bg-white px-3 sm:px-6">
            <Breadcrumbs pathname={pathname} />
            <div className="ml-auto flex flex-1 items-center justify-end gap-2">
              <GlobalSearch />
              <LiveIndicator />
              <AlertBell me={me} />
              <div className="mx-1 h-6 w-px bg-slate-200" />
              <UserMenu me={me} />
            </div>
          </header>
          <main className="mx-auto min-w-0 max-w-[1600px] p-4 pb-24 sm:p-6 sm:pb-24 lg:pb-8">
            <Suspense fallback={<Loading />}>{children}</Suspense>
          </main>
        </div>
        <BottomBar me={me} pathname={pathname} onMenu={() => setMobileOpen(true)} />
      </div>
    </MeProvider>
  );
}
