"use client";

import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Alert, Button, Field, Input } from "@/components/ui";

function safeNext(v: string | null): string {
  // Only same-origin relative paths: blocks open redirects like //evil.test.
  // Parsed instead of prefix-checked, because browsers drop tabs and newlines ("/\t/evil.test").
  if (!v?.startsWith("/")) return "/";
  try {
    const url = new URL(v, window.location.origin);
    return url.origin === window.location.origin ? url.href : "/";
  } catch {
    return "/";
  }
}

export function LoginForm() {
  const params = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState<string | null>(null); // null until the server asks for it
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ username, password, ...(code ? { code } : {}) }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        if (data.code === "mfa_required") {
          setCode("");
          setLoading(false);
          return;
        }
        if (data.code === "mfa_invalid") throw new Error("Kod noto'g'ri yoki ishlatib bo'lingan. Ilovadagi yangi kodni yozing");
        const msgs: Record<number, string> = {
          401: "Login yoki parol noto'g'ri",
          423: "Hisob vaqtincha bloklangan (ko'p muvaffaqiyatsiz urinish)",
          429: `Juda ko'p urinish. ${res.headers.get("retry-after") ?? ""} soniyadan keyin qayta urining`,
          503: "Server yoki LDAP katalogi javob bermayapti",
        };
        throw new Error(msgs[res.status] ?? data.message ?? data.detail ?? `Xato: HTTP ${res.status}`);
      }
      window.location.assign(safeNext(params.get("next"))); // full reload drops cached client state
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setLoading(false);
    }
  };

  return (
    <form data-quiet onSubmit={onSubmit} className="w-full max-w-sm space-y-5">
      <div className="mb-8">
        <h1 className="wide text-2xl font-semibold text-slate-900">Tizimga kirish</h1>
      </div>
      {error && <Alert tone="danger">{error}</Alert>}
      {code !== null ? (
        <Field label="Ilovadagi kod" hint="Telefon yo'q bo'lsa, zaxira kodlardan birini yozing">
          <Input autoFocus autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} className="font-mono" required />
        </Field>
      ) : (
      <>
      <Field label="Foydalanuvchi nomi">
        <Input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
      </Field>
      <Field label="Parol">
        <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
      </Field>
      </>
      )}
      <Button type="submit" className="h-10 w-full" loading={loading}>
        Kirish
      </Button>
      {code !== null && <Button variant="ghost" className="w-full" onClick={() => { setCode(null); setError(null); }}>Boshqa hisob bilan kirish</Button>}
      <p className="pt-2 text-center text-sm text-slate-500">Parolni unutdingizmi? Tizim administratoriga murojaat qiling.</p>
    </form>
  );
}
