"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Alert, Button, Field, Input, Modal } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";

/** Two-step login of the signed-in user: turning it on (password, QR, code) or off. */
export function MfaModal({ enabled, onClose }: { enabled: boolean; onClose: () => void }) {
  // Which way it goes is settled when the window opens: turning it on changes "enabled" while the
  // recovery codes are still to be shown.
  const [turnOff] = useState(enabled);
  return turnOff ? <TurnOff onClose={onClose} /> : <TurnOn onClose={onClose} />;
}

function CodeField({ value, onChange, label = "Ilovadagi 6 xonali kod" }: { value: string; onChange: (v: string) => void; label?: string }) {
  return (
    <Field label={label}>
      <Input required autoFocus autoComplete="one-time-code" value={value} onChange={(e) => onChange(e.target.value)} className="font-mono" maxLength={16} />
    </Field>
  );
}

function TurnOn({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const onError = (e: unknown) => toast.error(errorMessage(e));
  const setup = useMutation({ mutationFn: () => api.post<{ secret: string; uri: string }>("/auth/mfa/setup", { password }), onError });
  const enable = useMutation({
    mutationFn: () => api.post<{ recovery_codes: string[] }>("/auth/mfa/enable", { code }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["me"] });
      qc.invalidateQueries({ queryKey: ["users"] });
    },
    onError,
  });
  const codes = enable.data?.recovery_codes;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (setup.data) enable.mutate();
    else setup.mutate();
  };
  if (codes) {
    return (
      <Modal open onClose={onClose} title="Zaxira kodlar" footer={<Button onClick={onClose}>Saqlab oldim</Button>}>
        <Alert tone="warn">Bu kodlar faqat hozir ko&apos;rsatiladi. Telefon yo&apos;qolsa, ilova kodi o&apos;rniga bittasini yozasiz. Har biri bir marta ishlaydi.</Alert>
        <ul className="mt-4 grid grid-cols-2 gap-2 font-mono text-sm" aria-label="Zaxira kodlar">
          {codes.map((c) => <li key={c} className="rounded border border-slate-200 bg-slate-50 px-3 py-1.5 text-center">{c}</li>)}
        </ul>
        <Button className="mt-4" variant="secondary" onClick={() => navigator.clipboard?.writeText(codes.join("\n")).then(() => toast.success("Nusxa olindi"), onError)}>Nusxa olish</Button>
      </Modal>
    );
  }
  return (
    <Modal open onClose={onClose} title="Ikki bosqichli kirishni yoqish" footer={<Button type="submit" form="mfa-on" loading={setup.isPending || enable.isPending} disabled={setup.data ? !code : !password}>{setup.data ? "Yoqish" : "Davom etish"}</Button>}>
      <form id="mfa-on" onSubmit={submit} className="space-y-4">
        {!setup.data ? (
          <>
            <p className="text-sm text-slate-600">Kirishda paroldan keyin telefoningizdagi ilova (Google Authenticator, Microsoft Authenticator, Aegis) ko&apos;rsatgan kod ham so&apos;raladi.</p>
            <Field label="Joriy parol"><Input autoFocus type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          </>
        ) : (
          <>
            <p className="text-sm text-slate-600">Ilovada &quot;QR kodni skanerlash&quot; ni tanlang va kodni skanerlang.</p>
            <div className="w-fit rounded border border-slate-200 bg-white p-3"><QRCodeSVG value={setup.data.uri} size={176} title="Ilova uchun QR kod" /></div>
            <p className="text-xs text-slate-500">Skanerlab bo&apos;lmasa, kalitni qo&apos;lda yozing: <span data-testid="mfa-secret" className="break-all font-mono text-slate-800">{setup.data.secret}</span></p>
            <CodeField value={code} onChange={setCode} />
          </>
        )}
      </form>
    </Modal>
  );
}

function TurnOff({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const off = useMutation({
    mutationFn: () => api.post("/auth/mfa/disable", { password, code }),
    onSuccess: () => {
      toast.success("Ikki bosqichli kirish o'chirildi");
      qc.invalidateQueries({ queryKey: ["me"] });
      qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onClose={onClose} title="Ikki bosqichli kirishni o'chirish" footer={<Button variant="danger" loading={off.isPending} disabled={!password || !code} onClick={() => off.mutate()}>O&apos;chirish</Button>}>
      <div className="space-y-3">
        <Field label="Joriy parol"><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <CodeField value={code} onChange={setCode} label="Ilovadagi kod yoki zaxira kod" />
      </div>
    </Modal>
  );
}
