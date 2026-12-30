"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Alert, Button, Field, Input, Loading } from "@/components/ui";
import { fmtDate } from "@/lib/format";

type Status = { recognised: boolean; until: string | null };

export function GuestForm() {
  const [status, setStatus] = useState<Status | null>(null);
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let stopped = false;
    const ask = () =>
      fetch("/api/guest", { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error())))
        .then((s: Status) => !stopped && setStatus((old) => (old?.until && !s.until ? old : s)))
        .catch(() => !stopped && setStatus((old) => old ?? { recognised: false, until: null }));
    ask();
    const timer = setInterval(ask, 15_000); // a device that has just connected is found within a minute
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/guest", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, name }) });
      if (r.ok) {
        setStatus({ recognised: true, until: (await r.json()).until });
        return;
      }
      const text: Record<number, string> = {
        404: "Qurilmangiz hali aniqlanmadi. Bir daqiqadan keyin qayta urining.",
        422: "Kod noto'g'ri, ishlatib bo'lingan yoki muddati tugagan. Ismni ham tekshiring.",
        429: `Juda ko'p urinish. ${r.headers.get("retry-after") ?? "60"} soniyadan keyin qayta urining.`,
      };
      setError(text[r.status] ?? "Xizmat vaqtincha ishlamayapti. Xodimga ayting.");
    } catch {
      setError("Aloqa yo'q. Tarmoqqa ulanganingizni tekshiring.");
    } finally {
      setBusy(false);
    }
  };

  if (!status) return <Loading />;
  if (status.until) {
    return (
      <div className="space-y-4">
        <h1 className="wide text-2xl font-semibold text-slate-900">Internet ochildi</h1>
        <p className="text-slate-600">{fmtDate(status.until)} gacha foydalanishingiz mumkin.</p>
        <p className="text-sm text-slate-500">Sahifalar bir daqiqada ham ochilmasa, kabelni uzib qayta ulang.</p>
      </div>
    );
  }
  return (
    <form data-quiet onSubmit={submit} className="space-y-5">
      <h1 className="wide text-2xl font-semibold text-slate-900">Tarmoqqa kirish</h1>
      <p className="text-slate-600">Xodim bergan kodni yozing.</p>
      {!status.recognised && <Alert tone="warn">Qurilmangiz hali aniqlanmadi, odatda bir daqiqa ketadi. Sahifani yopmang.</Alert>}
      {error && <Alert tone="danger">{error}</Alert>}
      <Field label="Ismingiz"><Input autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} minLength={2} maxLength={80} required /></Field>
      <Field label="Kod"><Input autoComplete="off" autoCapitalize="characters" className="font-mono uppercase" placeholder="ABCD-2345" value={code} onChange={(e) => setCode(e.target.value)} minLength={4} maxLength={32} required /></Field>
      <Button type="submit" className="h-11 w-full" loading={busy}>Internetni ochish</Button>
    </form>
  );
}
