"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { DeviceIcon } from "@/components/device-icon";
import { Alert, Button, Checkbox, Empty, ErrorBox, Field, Input, Loading, Modal, SearchInput } from "@/components/ui";
import { useDebounced } from "@/hooks/use-debounced";
import { useDeviceNames } from "@/hooks/use-devices";
import { useCan } from "@/hooks/use-me";
import { api, errorMessage } from "@/lib/api";
import { cn, fmtRelative } from "@/lib/format";
import { shortPort } from "@/lib/nac-text";
import { P } from "@/lib/perms";
import type { Candidate, NacAdd, NacRule, Page } from "@/lib/types";

const MAX = 500;
const bare = (text: string) => text.toLowerCase().replace(/[:.\-\s]/g, "");
const isFullMac = (text: string) => /^[0-9a-f]{12}$/.test(bare(text));
/** A pattern a rule can keep: MAC digits and wildcards, two digits at least. */
const isPattern = (text: string) => /^[0-9a-f*?]+$/.test(bare(text)) && bare(text).replace(/[*?]/g, "").length >= 2;

/** Add to NAC: find the new devices of every switch by part of their MAC, pick, choose a VLAN. */
export function NacAddModal({ initial = "", onClose }: { initial?: string; onClose: () => void }) {
  const qc = useQueryClient();
  const can = useCan();
  const name = useDeviceNames();
  const [text, setText] = useState(initial);
  const q = useDebounced(text.trim());
  // What a search found is selected, the untouched full list is not; clicks override that.
  const [clicked, setClicked] = useState<Readonly<Record<string, boolean>>>({});
  const chosen = (mac: string) => clicked[mac] ?? q !== "";
  const [vlan, setVlan] = useState("");
  const [group, setGroup] = useState("");
  const [description, setDescription] = useState("");
  const [future, setFuture] = useState(false);

  const { data, error, isPending } = useQuery({
    queryKey: ["nac-devices", "candidates", "add", q],
    queryFn: () => api.get<Page<Candidate>>("/nac/candidates", { q, limit: MAX }),
    placeholderData: keepPreviousData,
  });
  const found = data?.items ?? [];
  const manual = isFullMac(q) && !error && !isPending && found.length === 0;
  const macs = manual ? [q] : found.filter((c) => chosen(c.mac)).map((c) => c.mac);
  const settled = q === text.trim();
  const vlanId = Number(vlan);
  const vlanOk = Number.isInteger(vlanId) && vlanId >= 1 && vlanId <= 4094;
  const rule = future && isPattern(q);

  const add = useMutation({
    mutationFn: async () => {
      const result = macs.length
        ? await api.post<NacAdd>("/nac/devices", { macs, vlan: vlanId, endpoint_group: group || null, description: description || null })
        : { added: [], blocked: [] };
      if (rule) await api.post<NacRule>("/nac/rules", { name: `MAC ${q}`, mac_pattern: q, vlan: vlanId, endpoint_group: group || null });
      return result;
    },
    onSuccess: (r) => {
      toast.success(`${r.added.length} ta qurilma NAC'ga qo'shildi${rule ? ", qoida yaratildi" : ""}`);
      if (r.blocked.length) toast.warning(`Bloklangan, qo'shilmadi: ${r.blocked.join(", ")}`);
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["nac-devices"] }),
  });

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="NAC'ga qo'shish"
      footer={
        <>
          <span className="mr-auto self-center text-sm text-slate-600" aria-live="polite">Tanlangan: {macs.length}</span>
          <Button variant="secondary" onClick={onClose}>Bekor qilish</Button>
          <Button disabled={!settled || !vlanOk || (!macs.length && !rule)} loading={add.isPending} onClick={() => add.mutate()}>
            NAC&apos;ga qo&apos;shish
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="MAC manzil yoki uning bir qismi" hint={<>Oxirgi 4 belgi: <code>3a7f</code>. Boshi bir xil bo&apos;lganlarning hammasi: <code>5000*</code>. Nom yoki IP bo&apos;yicha ham topiladi.</>}>
          <SearchInput className="max-w-none font-mono" autoFocus value={text} maxLength={64} onChange={(e) => { setText(e.target.value); setClicked({}); }} />
        </Field>

        {error ? (
          <ErrorBox error={error} />
        ) : isPending ? (
          <Loading />
        ) : manual ? (
          <Alert>Bu qurilma hozir hech bir switchda ko&apos;rinmayapti. Baribir qo&apos;shish mumkin: ulangan zahoti VLAN&apos;ini oladi.</Alert>
        ) : !found.length ? (
          <Empty title="Mos qurilma topilmadi" icon={<SearchX />}>
            Bu yerda NAC&apos;ga hali qo&apos;shilmagan, hozir ulangan qurilmalar chiqadi. Ulanmagan qurilmani qo&apos;shish uchun MAC manzilini to&apos;liq yozing.
          </Empty>
        ) : (
          <div className="rounded-md border border-slate-200">
            <div className="flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-3 py-2">
              <Checkbox label={`Hammasi (${found.length})`} checked={found.every((c) => chosen(c.mac))} onChange={(on) => setClicked(Object.fromEntries(found.map((c) => [c.mac, on])))} />
              {data!.total > MAX && <span className="text-xs text-slate-500">Topildi: {data!.total}. Bir martada {MAX} tagacha qo&apos;shiladi.</span>}
            </div>
            <ul className="max-h-72 divide-y divide-slate-100 overflow-y-auto">
              {found.map((c) => {
                const on = chosen(c.mac);
                return (
                  <li key={c.id}>
                    <label className={cn("flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-slate-50", !on && "opacity-60")}>
                      <input type="checkbox" className="h-4 w-4 accent-blue-600" aria-label={c.mac} checked={on} onChange={(e) => setClicked({ ...clicked, [c.mac]: e.target.checked })} />
                      <DeviceIcon device={c} />
                      <span className="min-w-0 flex-1">
                        <span className="block font-mono text-sm text-slate-900">{c.mac}</span>
                        <span className="block truncate text-xs text-slate-500">{[c.hostname, c.ip, c.vendor].filter(Boolean).join(" · ") || "ma'lumot yo'q"}</span>
                      </span>
                      <span className="shrink-0 text-right text-xs text-slate-600">
                        {name(c.device_id)} <span className="font-mono">{shortPort(c.interface)}</span>
                        <span className="block text-slate-500">{fmtRelative(c.first_seen)}</span>
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="VLAN">
            <Input type="number" min={1} max={4094} required value={vlan} onChange={(e) => setVlan(e.target.value)} />
          </Field>
          <Field label="Guruh (ixtiyoriy)">
            <Input value={group} maxLength={64} pattern="[A-Za-z0-9_.\-]*" onChange={(e) => setGroup(e.target.value.replace(/[^A-Za-z0-9_.-]/g, "-"))} />
          </Field>
          <Field label="Izoh (ixtiyoriy)">
            <Input value={description} maxLength={255} onChange={(e) => setDescription(e.target.value)} />
          </Field>
        </div>
        {can(P.NAC_POLICY_WRITE) && isPattern(q) && !isFullMac(q) && (
          <Checkbox label={<>Keyin ulanadigan <span className="font-mono">{q}</span> qurilmalar ham o&apos;zi qo&apos;shilsin</>} checked={future} onChange={setFuture} />
        )}
      </div>
    </Modal>
  );
}
