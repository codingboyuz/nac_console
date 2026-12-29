"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Ticket, Trash2, UserRound } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Alert, Badge, Button, Card, Empty, ErrorBox, Field, Input, Loading, Modal, PageHeader, Table, Td, Th } from "@/components/ui";
import { useDeviceNames } from "@/hooks/use-devices";
import { useCan } from "@/hooks/use-me";
import { api, errorMessage } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { shortPort } from "@/lib/nac-text";
import { P } from "@/lib/perms";
import type { Guest, GuestCode, GuestCodeCreated } from "@/lib/types";

const REFRESH = 15_000;

export default function GuestsPage() {
  const can = useCan();
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader
        title="Mehmonlar"
        subtitle="Mehmonga kod bering: u kodni /guest sahifasida yozadi va vaqtincha tarmoqqa kiradi"
        actions={can(P.NAC_WRITE) && <Button onClick={() => setCreating(true)}><Plus className="h-4 w-4" /> Kod yaratish</Button>}
      />
      <Guests />
      <Codes />
      {creating && <CodeForm onClose={() => setCreating(false)} />}
    </>
  );
}

function Guests() {
  const qc = useQueryClient();
  const can = useCan();
  const name = useDeviceNames();
  const { data, error, isPending } = useQuery({ queryKey: ["nac-guests"], queryFn: () => api.get<Guest[]>("/nac/guests"), refetchInterval: REFRESH });
  const end = useMutation({
    mutationFn: (mac: string) => api.del(`/nac/devices/${mac}`),
    onSuccess: () => {
      toast.success("Mehmonning kirishi tugatildi");
      qc.invalidateQueries({ queryKey: ["nac-guests"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Card title="Hozir kirganlar" bodyClassName="p-0">
      {error ? <div className="p-4"><ErrorBox error={error} /></div> : isPending ? <Loading /> : !data.length ? (
        <Empty title="Mehmon yo'q" icon={<UserRound />}>Kod bilan kirgan qurilmalar shu yerda ko&apos;rinadi.</Empty>
      ) : (
        <Table>
          <thead><tr><Th>Mehmon</Th><Th>Qurilma</Th><Th>Joyi</Th><Th>VLAN</Th><Th>Tugaydi</Th><Th /></tr></thead>
          <tbody>
            {data.map((g) => (
              <tr key={g.mac}>
                <Td className="font-medium">{g.description ?? "—"}</Td>
                <Td><span className="font-mono text-xs">{g.mac}</span> <span className="text-xs text-slate-500">{g.hostname ?? g.ip}</span></Td>
                <Td>{g.connected && g.switch_id ? `${name(g.switch_id)} ${g.interface ? shortPort(g.interface) : ""}` : <Badge>uzilgan</Badge>}</Td>
                <Td>{g.assigned_vlan}</Td>
                <Td className="whitespace-nowrap text-xs">{fmtDate(g.guest_until)}</Td>
                <Td>{can(P.NAC_WRITE) && <Button size="sm" variant="ghost" loading={end.isPending && end.variables === g.mac} onClick={() => end.mutate(g.mac)}>Tugatish</Button>}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Card>
  );
}

function Codes() {
  const qc = useQueryClient();
  const can = useCan();
  const [now] = useState(() => Date.now());
  const { data, error, isPending } = useQuery({ queryKey: ["nac-guest-codes"], queryFn: () => api.get<GuestCode[]>("/nac/guests/codes"), refetchInterval: REFRESH });
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/nac/guests/codes/${id}`),
    onSuccess: () => {
      toast.success("Kod o'chirildi. Kirib bo'lgan mehmonlar vaqti tugaguncha qoladi");
      qc.invalidateQueries({ queryKey: ["nac-guest-codes"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Card title="Kodlar" className="mt-5" bodyClassName="p-0">
      {error ? <div className="p-4"><ErrorBox error={error} /></div> : isPending ? <Loading /> : !data.length ? (
        <Empty title="Kod yo'q" icon={<Ticket />}>&quot;Kod yaratish&quot; ni bosing va kodni mehmonga ayting.</Empty>
      ) : (
        <Table>
          <thead><tr><Th>Kod</Th><Th>Izoh</Th><Th>VLAN</Th><Th>Muddat</Th><Th>Qurilmalar</Th><Th>Kod amal qiladi</Th><Th>Kim yaratgan</Th><Th /></tr></thead>
          <tbody>
            {data.map((c) => {
              const dead = c.used >= c.max_devices ? "ishlatilgan" : new Date(c.valid_until).getTime() < now ? "muddati o'tgan" : null;
              return (
                <tr key={c.id}>
                  <Td className="whitespace-nowrap font-mono">•••••{c.hint} {dead && <Badge>{dead}</Badge>}</Td>
                  <Td>{c.note ?? "—"}</Td>
                  <Td>{c.vlan}</Td>
                  <Td className="whitespace-nowrap">{c.hours} soat</Td>
                  <Td>{c.used} / {c.max_devices}</Td>
                  <Td className="whitespace-nowrap text-xs">{fmtDate(c.valid_until)} gacha</Td>
                  <Td>{c.created_by ?? "—"}</Td>
                  <Td>{can(P.NAC_WRITE) && <Button size="sm" variant="ghost" aria-label="Kodni o'chirish" onClick={() => del.mutate(c.id)}><Trash2 className="h-3.5 w-3.5 text-red-600" /></Button>}</Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
    </Card>
  );
}

function CodeForm({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ vlan: "", hours: "8", max_devices: "1", valid_days: "7", note: "" });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const mut = useMutation({
    mutationFn: () => api.post<GuestCodeCreated>("/nac/guests/codes", { vlan: Number(form.vlan), hours: Number(form.hours), max_devices: Number(form.max_devices), valid_days: Number(form.valid_days), note: form.note || null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["nac-guest-codes"] }),
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (mut.data) {
    const url = `${window.location.origin}/guest`;
    return (
      <Modal open onClose={onClose} title="Mehmon kodi" footer={<Button onClick={onClose}>Yopish</Button>}>
        <p data-testid="guest-code" className="rounded border border-slate-200 bg-slate-50 py-4 text-center font-mono text-3xl text-slate-900">{mut.data.code}</p>
        <p className="mt-4 text-sm text-slate-600">Mehmon tarmoqqa ulanib, brauzerda <span className="font-mono">{url}</span> ni ochadi va kodni yozadi.</p>
        <div className="mt-4"><Alert tone="warn">Kod faqat hozir ko&apos;rsatiladi. Yozib oling.</Alert></div>
      </Modal>
    );
  }
  return (
    <Modal open onClose={onClose} title="Mehmon kodi yaratish" footer={<Button type="submit" form="guest-code" loading={mut.isPending}>Yaratish</Button>}>
      <form id="guest-code" className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); mut.mutate(); }}>
        <Field label="Mehmon VLAN'i"><Input type="number" min={1} max={4094} required autoFocus value={form.vlan} onChange={set("vlan")} /></Field>
        <Field label="Necha soat ishlaydi"><Input type="number" min={1} max={744} required value={form.hours} onChange={set("hours")} /></Field>
        <Field label="Nechta qurilma"><Input type="number" min={1} max={500} required value={form.max_devices} onChange={set("max_devices")} /></Field>
        <Field label="Kod necha kun amal qiladi"><Input type="number" min={1} max={365} required value={form.valid_days} onChange={set("valid_days")} /></Field>
        <div className="sm:col-span-2"><Field label="Izoh" hint="Masalan: yig'ilish, 2-qavat"><Input maxLength={128} value={form.note} onChange={set("note")} /></Field></div>
      </form>
    </Modal>
  );
}
