"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cable, FolderPlus, Network, Pencil } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { DeviceIcon, deviceText } from "@/components/device-icon";
import { byPortNumber, isPhysical } from "@/components/port-panel";
import { Badge, Button, Card, Checkbox, Empty, ErrorBox, Field, Input, KV, Loading, Modal, PageHeader, SearchInput, StatusBadge } from "@/components/ui";
import { useAllDevices } from "@/hooks/use-devices";
import { useCan } from "@/hooks/use-me";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/format";
import { shortPort } from "@/lib/nac-text";
import { P } from "@/lib/perms";
import type { SwitchGroup, SwitchPort, SwitchPorts } from "@/lib/types";

const GONE = ["UNREACHABLE", "OFFLINE"];
const isTrunk = (p: SwitchPort) => p.is_uplink || p.link_type === "trunk";

export default function SwitchPortsPage() {
  const can = useCan();
  const [groupId, setGroupId] = useState("");
  const [text, setText] = useState("");
  const [editing, setEditing] = useState<SwitchGroup | "new" | null>(null);
  const [open, setOpen] = useState<{ device: string; port: string } | null>(null);
  const groups = useQuery({ queryKey: ["switch-ports", "groups"], queryFn: () => api.get<SwitchGroup[]>("/switch-groups") });
  const { data, error, isPending } = useQuery({
    queryKey: ["switch-ports", "view", groupId],
    queryFn: () => api.get<SwitchPorts[]>("/switch-ports", { group_id: groupId }),
    refetchInterval: 15_000,
  });
  const group = groups.data?.find((g) => g.id === groupId);
  const write = can(P.DEVICES_WRITE);
  const needle = text.trim().toLowerCase();
  const shown = open && data?.find((s) => s.device_id === open.device);
  const port = shown && shown.ports.find((p) => p.name === open.port);

  return (
    <>
      <PageHeader
        title="Switch portlar"
        subtitle="Har bir portda qaysi qurilma turgani. Switchlarni guruhlarga ajratish mumkin."
        actions={write && <Button onClick={() => setEditing("new")}><FolderPlus className="h-4 w-4" /> Guruh yaratish</Button>}
      />
      <div className="mb-5 flex flex-wrap items-center gap-2">
        {[{ id: "", name: "Barcha switchlar" }, ...(groups.data ?? [])].map((g) => (
          <Button key={g.id} size="sm" variant={g.id === groupId ? "primary" : "secondary"} aria-pressed={g.id === groupId} onClick={() => setGroupId(g.id)}>{g.name}</Button>
        ))}
        {group && write && <Button size="sm" variant="ghost" onClick={() => setEditing(group)}><Pencil className="h-3.5 w-3.5" /> Guruhni tahrirlash</Button>}
        <SearchInput aria-label="Portdagi qurilmani qidirish" placeholder="MAC, IP yoki nom" className="sm:ml-auto sm:w-64" value={text} onChange={(e) => setText(e.target.value)} />
      </div>

      {error ? (
        <ErrorBox error={error} />
      ) : isPending ? (
        <Loading />
      ) : !data.length ? (
        <Card><Empty title={group ? "Guruhda switch yo'q" : "Hali switch yo'q"} icon={<Cable />}>{group ? "\"Guruhni tahrirlash\" tugmasi orqali switch qo'shing." : "Avval Qurilmalar bo'limida switch qo'shing."}</Empty></Card>
      ) : (
        <div className="space-y-5">
          {data.map((s) => <SwitchCard key={s.device_id} view={s} needle={needle} onOpen={(p) => setOpen({ device: s.device_id, port: p })} />)}
          <p className="text-xs text-slate-500">&quot;?&quot; belgisi: qurilma ulangan, lekin turi hali aniqlanmagan.</p>
        </div>
      )}
      {editing && <GroupModal group={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={setGroupId} />}
      {shown && port && <PortModal view={shown} port={port} onClose={() => setOpen(null)} />}
    </>
  );
}

const matches = (p: SwitchPort, needle: string) => {
  const digits = needle.replace(/[:.\-]/g, "");
  return p.devices.some((d) => [d.hostname, d.ip, d.vendor, d.os].some((v) => v?.toLowerCase().includes(needle)) || (/^[0-9a-f]+$/.test(digits) && d.mac.replaceAll(":", "").includes(digits)));
};

function SwitchCard({ view, needle, onOpen }: { view: SwitchPorts; needle: string; onOpen: (port: string) => void }) {
  const ports = view.ports.filter((p) => isPhysical(p.name)).sort(byPortNumber);
  const gone = GONE.includes(view.status);
  if (needle && !ports.some((p) => matches(p, needle))) return null;
  return (
    <Card
      title={<Link href={`/devices/${view.device_id}`} className="hover:underline">{view.hostname}</Link>}
      subtitle={[view.mgmt_ip, view.vendor, view.model, gone ? null : `${ports.filter((p) => p.oper_up).length}/${ports.length} port ulangan`].filter(Boolean).join(" · ")}
      actions={<>{view.nac_enabled && <Badge tone="sky">NAC</Badge>}<StatusBadge value={view.status} /></>}
    >
      {!ports.length ? (
        <Empty title="Portlar hali o'qilmagan" icon={<Cable />}>Switch birinchi marta o&apos;qilgach chiqadi.</Empty>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(5.25rem,1fr))] gap-2" aria-label={`${view.hostname} portlari`}>
          {ports.map((p) => <li key={p.name}><PortTile port={p} gone={gone} dim={!!needle && !matches(p, needle)} onOpen={() => onOpen(p.name)} /></li>)}
        </ul>
      )}
    </Card>
  );
}

function PortTile({ port: p, gone, dim, onOpen }: { port: SwitchPort; gone: boolean; dim: boolean; onOpen: () => void }) {
  const up = !!p.oper_up && !gone;
  const off = p.admin_up === false;
  const [first] = p.devices;
  const status = gone ? "aloqa yo'q" : off ? "o'chirilgan" : up ? "ulangan" : "bo'sh";
  const what = first ? `${first.hostname ?? deviceText(first)}${p.devices.length > 1 ? ` va yana ${p.devices.length - 1} ta` : ""}` : isTrunk(p) && up ? "trunk" : status;
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`${p.name}: ${status}${first ? `, ${what}` : ""}`}
      className={cn("flex h-24 w-full flex-col items-center justify-between rounded-md border px-1.5 py-2 text-center transition-colors hover:border-blue-600", up ? "border-slate-300 bg-white" : "border-slate-200 bg-slate-50", dim && "opacity-30")}
    >
      <span className="flex items-center gap-1.5 font-mono text-xs text-slate-700">
        <span className={cn("h-1.5 w-2.5 rounded-[1px]", gone ? "bg-slate-300" : off ? "bg-[#e0a100]" : up ? "bg-[#1e9e5a]" : "bg-slate-300")} />
        {shortPort(p.name)}
      </span>
      <span className="relative text-slate-700">
        {first ? <DeviceIcon device={first} className="h-6 w-6" /> : isTrunk(p) && up ? <Network className="h-6 w-6" aria-hidden /> : up ? <DeviceIcon device={{}} className="h-6 w-6" /> : <span className="block h-6" />}
        {p.devices.length > 1 && <span className="absolute -right-3 -top-1.5 rounded bg-slate-700 px-1 text-[10px] font-medium leading-4 text-white">{p.devices.length}</span>}
      </span>
      <span className="w-full truncate text-[11px] leading-tight text-slate-500">
        {first?.hostname ?? (isTrunk(p) ? "trunk" : p.vlan ? `VLAN ${p.vlan}` : "—")}
      </span>
    </button>
  );
}

function PortModal({ view, port: p, onClose }: { view: SwitchPorts; port: SwitchPort; onClose: () => void }) {
  const can = useCan();
  const more = p.mac_count - p.devices.length;
  return (
    <Modal open onClose={onClose} title={`${view.hostname}, ${p.name}`}>
      <KV
        items={[
          ["Holat", p.admin_up === false ? "O'chirib qo'yilgan" : p.oper_up ? "Ulangan" : "Ulanmagan"],
          ["VLAN", isTrunk(p) ? "trunk" : p.vlan],
          ["Izoh", p.description],
          ["MAC soni", p.mac_count],
        ]}
      />
      {p.devices.length ? (
        <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-200">
          {p.devices.map((d) => (
            <li key={d.mac} className="flex items-center gap-3 py-3">
              <DeviceIcon device={d} className="h-7 w-7" />
              <div className="min-w-0 flex-1 text-sm">
                <div className="font-medium text-slate-900">{d.hostname ?? deviceText(d)}</div>
                <div className="font-mono text-xs text-slate-600">{d.mac}{d.ip && `, ${d.ip}`}</div>
                <div className="text-xs text-slate-500">{[d.hostname && deviceText(d), d.vendor].filter(Boolean).join(" · ")}</div>
              </div>
              {d.blocked ? (
                <Badge tone="red" dot>Bloklangan</Badge>
              ) : d.in_nac ? (
                <Badge tone="green" dot>{d.assigned_vlan ? `NAC, VLAN ${d.assigned_vlan}` : "NAC'da"}</Badge>
              ) : can(P.NAC_WRITE) ? (
                <Link href={`/nac/devices?add=${encodeURIComponent(d.mac)}`} className="text-sm font-medium text-blue-600 hover:underline">NAC&apos;ga qo&apos;shish</Link>
              ) : (
                <Badge>NAC&apos;da yo&apos;q</Badge>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-4 text-sm text-slate-600">
          {isTrunk(p) ? "Bu port boshqa switch yoki routerga ulangan. Orqasidagi qurilmalar o'z switchida ko'rsatiladi." : p.oper_up ? "Port ulangan, lekin qurilma hali o'zini ko'rsatmadi. U tarmoqqa birinchi paket yuborgach aniqlanadi." : "Bu portda qurilma yo'q."}
        </p>
      )}
      {!isTrunk(p) && more > 0 && <p className="mt-2 text-xs text-slate-500">Portda yana {more} ta MAC ko&apos;rilgan.</p>}
    </Modal>
  );
}

function GroupModal({ group, onClose, onSaved }: { group: SwitchGroup | null; onClose: () => void; onSaved: (id: string) => void }) {
  const qc = useQueryClient();
  const devices = useAllDevices();
  const [name, setName] = useState(group?.name ?? "");
  const [description, setDescription] = useState(group?.description ?? "");
  const [ids, setIds] = useState<string[]>(group?.device_ids ?? []);
  const [removing, setRemoving] = useState(false);
  const done = (message: string, id: string) => {
    toast.success(message);
    qc.invalidateQueries({ queryKey: ["switch-ports"] });
    onSaved(id);
    onClose();
  };
  const body = { name: name.trim(), description: description || null, device_ids: ids };
  const save = useMutation({
    mutationFn: () => (group ? api.put<SwitchGroup>(`/switch-groups/${group.id}`, body) : api.post<SwitchGroup>("/switch-groups", body)),
    onSuccess: (g) => done("Guruh saqlandi", g.id),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api.del(`/switch-groups/${group!.id}`),
    onSuccess: () => done("Guruh o'chirildi", ""),
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      title={group ? "Guruhni tahrirlash" : "Guruh yaratish"}
      footer={
        <>
          {group && <Button variant={removing ? "danger" : "ghost"} className="mr-auto" loading={remove.isPending} onClick={() => (removing ? remove.mutate() : setRemoving(true))}>{removing ? "Ha, guruh o'chirilsin" : "Guruhni o'chirish"}</Button>}
          <Button disabled={!body.name} loading={save.isPending} onClick={() => save.mutate()}>Saqlash</Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="Guruh nomi"><Input required autoFocus maxLength={128} placeholder="Masalan: 1-qavat" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Izoh (ixtiyoriy)"><Input maxLength={255} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <fieldset>
          <legend className="mb-2 text-xs font-medium text-slate-700">Switchlar</legend>
          {devices.isPending ? <Loading /> : (
            <div className="flex max-h-64 flex-col gap-2 overflow-y-auto">
              {devices.data?.items.map((d) => (
                <Checkbox key={d.id} label={<>{d.hostname} <span className="font-mono text-xs text-slate-500">{d.mgmt_ip}</span></>} checked={ids.includes(d.id)} onChange={(on) => setIds(on ? [...ids, d.id] : ids.filter((i) => i !== d.id))} />
              ))}
            </div>
          )}
        </fieldset>
      </div>
    </Modal>
  );
}
