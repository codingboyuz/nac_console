"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Laptop, Plus, Radar, Settings2, Workflow } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { DEVICE_TYPES, DeviceIcon, deviceText } from "@/components/device-icon";
import { NacAddModal } from "@/components/nac-add";
import { isPhysical, byPortNumber, useInterfaces } from "@/components/port-panel";
import { Alert, Badge, Button, Card, Checkbox, Empty, ErrorBox, Field, Input, KV, Loading, Modal, PageHeader, Pagination, SearchInput, Select, StatusBadge, Table, Tabs, Td, Th, Toolbar } from "@/components/ui";
import { useDebounced } from "@/hooks/use-debounced";
import { useDeviceNames } from "@/hooks/use-devices";
import { useCan } from "@/hooks/use-me";
import { api, errorMessage } from "@/lib/api";
import { fmtDate, fmtRelative } from "@/lib/format";
import { downloadCsv, enforceState, reasonText, shortPort } from "@/lib/nac-text";
import { P } from "@/lib/perms";
import type { Candidate, Endpoint, EndpointUpdate, NacRule, NacRuleIn, NacSwitch, NacSwitchIn, Page } from "@/lib/types";

const LIMIT = 50;
const REFRESH = 15_000; // live updates come first, this is the fallback
const SEARCH_HINT = "3a7f, 5000*, nom yoki IP";
type Tab = "members" | "waiting" | "switches" | "rules";

export default function NacDevicesPage() {
  // ?add=<mac> comes from the port view.
  const wanted = useSearchParams().get("add");
  return <NacDevices key={wanted ?? ""} wanted={wanted} />;
}

function NacDevices({ wanted }: { wanted: string | null }) {
  const can = useCan();
  const [tab, setTab] = useState<Tab>("members");
  const [adding, setAdding] = useState<string | null>(can(P.NAC_WRITE) ? wanted : null);
  const waiting = useQuery({
    queryKey: ["nac-devices", "candidates", "count"],
    queryFn: () => api.get<Page<Candidate>>("/nac/candidates", { limit: 1 }).then((p) => p.total),
    refetchInterval: REFRESH,
  });
  return (
    <>
      <PageHeader
        title="NAC qurilmalari"
        subtitle="Qurilma qaysi switchda bo'lmasin, shu yerdan topiladi va o'z VLAN'iga qo'yiladi"
        actions={can(P.NAC_WRITE) && <Button onClick={() => setAdding("")}><Plus className="h-4 w-4" /> Qo&apos;shish</Button>}
      />
      <Tabs<Tab>
        tabs={[
          { id: "members", label: "NAC'dagilar" },
          { id: "waiting", label: `Yangi ulanganlar${waiting.data ? ` (${waiting.data})` : ""}` },
          { id: "switches", label: "Switchlar" },
          { id: "rules", label: "Avtomatik qoidalar" },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "members" && <Members onAdd={() => setAdding("")} />}
      {tab === "waiting" && <Waiting onAdd={setAdding} />}
      {tab === "switches" && <Switches />}
      {tab === "rules" && <Rules />}
      {adding !== null && <NacAddModal initial={adding} onClose={() => setAdding(null)} />}
    </>
  );
}

function State({ row }: { row: Pick<Endpoint, "enforce_state" | "enforce_message"> }) {
  const state = enforceState(row.enforce_state);
  if (!state) return null;
  return <span title={[state.help, row.enforce_message].filter(Boolean).join("\n")}><Badge tone={state.tone}>{state.label}</Badge></span>;
}

function Place({ device, port }: { device?: string | null; port?: string | null }) {
  const name = useDeviceNames();
  if (!device) return <span className="text-slate-400">—</span>;
  return <>{name(device)}{port && <span className="block font-mono text-slate-500">{shortPort(port)}</span>}</>;
}

function What({ row }: { row: Endpoint | Candidate }) {
  return (
    <span className="flex items-center gap-2.5">
      <DeviceIcon device={row} />
      <span className="min-w-0">
        <span className="block text-slate-900">{row.hostname ?? deviceText(row)}</span>
        <span className="block text-xs text-slate-500">{[row.hostname && deviceText(row), row.vendor].filter(Boolean).join(" · ")}</span>
      </span>
    </span>
  );
}

/* ---------- Devices in NAC ---------- */
function Members({ onAdd }: { onAdd: () => void }) {
  const name = useDeviceNames();
  const can = useCan();
  const [text, setText] = useState("");
  const q = useDebounced(text.trim());
  const [connected, setConnected] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Endpoint | null>(null);
  const query = { q, connected };
  const { data, error, isPending } = useQuery({
    queryKey: ["nac-devices", "members", { ...query, offset }],
    queryFn: () => api.get<Page<Endpoint>>("/nac/devices", { ...query, limit: LIMIT, offset }),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH,
  });
  const save = useMutation({
    mutationFn: async () => {
      const rows: Endpoint[] = [];
      for (let from = 0; ; from += 500) {
        const page = await api.get<Page<Endpoint>>("/nac/devices", { ...query, limit: 500, offset: from, sort: "mac" });
        rows.push(...page.items);
        if (!page.items.length || rows.length >= page.total) return rows;
      }
    },
    onSuccess: (rows) =>
      downloadCsv(
        "nac-qurilmalar.csv",
        ["MAC", "Nom", "IP", "VLAN", "Holat", "Ulangan", "Switch", "Port", "OS", "Tur", "Ishlab chiqaruvchi", "Guruh", "Izoh", "Oxirgi ko'rilgan"],
        rows.map((e) => [e.mac, e.hostname, e.ip, e.assigned_vlan, e.status, e.connected ? "ha" : "yo'q", e.switch_id ? name(e.switch_id) : "", e.interface, e.os, e.device_type, e.vendor, e.endpoint_group, e.description, fmtDate(e.last_seen)]),
      ),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const filtered = !!(q || connected);

  return (
    <Card bodyClassName="p-0">
      <Toolbar>
        <SearchInput aria-label="Qidirish" placeholder={SEARCH_HINT} value={text} maxLength={64} onChange={(e) => { setText(e.target.value); setOffset(0); }} />
        <Select aria-label="Ulanish holati" className="w-44" value={connected} onChange={(e) => { setConnected(e.target.value); setOffset(0); }}>
          <option value="">Hammasi</option>
          <option value="true">Hozir ulangan</option>
          <option value="false">Ulanmagan</option>
        </Select>
        <Button variant="secondary" className="sm:ml-auto" disabled={!data?.total} loading={save.isPending} onClick={() => save.mutate()}>
          <Download className="h-4 w-4" /> CSV
        </Button>
      </Toolbar>
      {error ? (
        <div className="p-4"><ErrorBox error={error} /></div>
      ) : isPending ? (
        <Loading />
      ) : !data.items.length ? (
        <Empty title={filtered ? "Mos qurilma topilmadi" : "NAC'da hali qurilma yo'q"} icon={<Laptop />}>
          {filtered ? "Qidiruvni o'zgartirib ko'ring." : can(P.NAC_WRITE) ? <Button size="sm" onClick={onAdd}>Birinchi qurilmani qo&apos;shish</Button> : null}
        </Empty>
      ) : (
        <>
          <Table>
            <thead>
              <tr><Th>Qurilma</Th><Th>MAC</Th><Th>IP</Th><Th>VLAN</Th><Th>Holat</Th><Th>Switch / port</Th><Th>Guruh</Th><Th>Oxirgi</Th></tr>
            </thead>
            <tbody>
              {data.items.map((e) => (
                <tr key={e.id} className="cursor-pointer hover:bg-slate-50" onClick={() => setSelected(e)}>
                  <Td><What row={e} /></Td>
                  <Td><button type="button" className="font-mono text-xs text-blue-600" onClick={() => setSelected(e)}>{e.mac}</button></Td>
                  <Td className="font-mono text-xs">{e.ip ?? "—"}</Td>
                  <Td>{e.assigned_vlan ?? "—"}</Td>
                  <Td>
                    <span className="flex flex-wrap gap-1">
                      {e.status === "BLOCKED" ? <StatusBadge value={e.status} /> : <Badge tone={e.connected ? "green" : "slate"} dot>{e.connected ? "Ulangan" : "Ulanmagan"}</Badge>}
                      {e.connected && <State row={e} />}
                    </span>
                  </Td>
                  <Td className="text-xs"><Place device={e.switch_id} port={e.interface} /></Td>
                  <Td className="text-xs">{e.endpoint_group ?? "—"}</Td>
                  <Td className="whitespace-nowrap text-xs">{fmtRelative(e.last_seen)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      )}
      {selected && <MemberModal endpoint={selected} onClose={() => setSelected(null)} />}
    </Card>
  );
}

const SYSTEMS = ["Windows", "Linux", "macOS", "iOS", "Android"];

function MemberModal({ endpoint: e, onClose }: { endpoint: Endpoint; onClose: () => void }) {
  const qc = useQueryClient();
  const can = useCan();
  const name = useDeviceNames();
  const [form, setForm] = useState<EndpointUpdate>({
    assigned_vlan: e.assigned_vlan, hostname: e.hostname, os: e.os, device_type: e.device_type, endpoint_group: e.endpoint_group, description: e.description,
  });
  const [removing, setRemoving] = useState(false);
  const path = encodeURIComponent(e.mac);
  const act = useMutation({
    mutationFn: ({ run }: { run: () => Promise<unknown>; done: string }) => run(),
    onSuccess: (_, { done }) => {
      toast.success(done);
      for (const key of ["nac-devices", "endpoints", "switch-ports"]) qc.invalidateQueries({ queryKey: [key] });
      onClose();
    },
    onError: (err) => toast.error(errorMessage(err)),
  });
  const write = can(P.NAC_WRITE);
  const state = enforceState(e.enforce_state);
  const set = (values: EndpointUpdate) => setForm({ ...form, ...values });
  const systems = e.os && !SYSTEMS.includes(e.os) ? [e.os, ...SYSTEMS] : SYSTEMS;
  const types = e.device_type && !DEVICE_TYPES.some(([id]) => id === e.device_type) ? [[e.device_type, e.device_type], ...DEVICE_TYPES] : DEVICE_TYPES;

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={<span className="font-mono">{e.mac}</span>}
      footer={write && (
        <>
          <Button variant="ghost" className="mr-auto" loading={act.isPending} onClick={() => (removing ? act.mutate({ run: () => api.del(`/nac/devices/${path}`), done: "NAC'dan olib tashlandi" }) : setRemoving(true))}>
            {removing ? "Ha, NAC'dan olib tashlansin" : "NAC'dan olib tashlash"}
          </Button>
          {e.status === "BLOCKED" ? (
            <Button variant="secondary" loading={act.isPending} onClick={() => act.mutate({ run: () => api.post(`/nac/endpoints/${path}/unblock`), done: "Blokdan chiqarildi" })}>Blokdan chiqarish</Button>
          ) : (
            <Button variant="danger" loading={act.isPending} onClick={() => act.mutate({ run: () => api.post(`/nac/endpoints/${path}/block`), done: "Bloklandi" })}>Bloklash</Button>
          )}
          <Button loading={act.isPending} onClick={() => act.mutate({ run: () => api.put(`/nac/endpoints/${path}`, form), done: "Saqlandi" })}>Saqlash</Button>
        </>
      )}
    >
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-4">
          <KV
            items={[
              ["Qurilma", <span key="d" className="inline-flex items-center gap-2"><DeviceIcon device={e} /> {deviceText(e)}</span>],
              ["Holat", <StatusBadge key="s" value={e.status} />],
              ["IP", e.ip],
              ["Ishlab chiqaruvchi", e.vendor],
              ["Switch", name(e.switch_id)],
              ["Port", e.interface],
              ["Portdagi VLAN", e.vlan],
              ["Birinchi", fmtDate(e.first_seen)],
              ["Oxirgi", fmtDate(e.last_seen)],
            ]}
          />
          {state && <Alert tone={state.tone === "red" ? "danger" : state.tone === "amber" ? "warn" : "info"}>{state.help}{e.enforce_message && <span className="mt-1 block font-mono text-xs">{e.enforce_message}</span>}</Alert>}
          <Reasons items={e.profile_reasons} manual={e.identity_manual} />
        </div>
        <div className="space-y-3">
          <Field label="VLAN" hint="O'zgarsa, port shu VLAN'ga ko'chiriladi">
            <Input type="number" min={1} max={4094} disabled={!write} value={form.assigned_vlan ?? ""} onChange={(ev) => set({ assigned_vlan: ev.target.value ? Number(ev.target.value) : null })} />
          </Field>
          <Field label="Nom"><Input disabled={!write} maxLength={128} value={form.hostname ?? ""} onChange={(ev) => set({ hostname: ev.target.value || null })} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Tizim">
              <Select disabled={!write} value={form.os ?? ""} onChange={(ev) => set({ os: ev.target.value || null })}>
                {!e.os && <option value="">Noma&apos;lum</option>}
                {systems.map((s) => <option key={s}>{s}</option>)}
              </Select>
            </Field>
            <Field label="Turi">
              <Select disabled={!write} value={form.device_type ?? ""} onChange={(ev) => set({ device_type: ev.target.value || null })}>
                {!e.device_type && <option value="">Noma&apos;lum</option>}
                {types.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </Select>
            </Field>
          </div>
          <Field label="Guruh"><Input disabled={!write} maxLength={64} value={form.endpoint_group ?? ""} onChange={(ev) => set({ endpoint_group: ev.target.value.replace(/[^A-Za-z0-9_.-]/g, "-") || null })} /></Field>
          <Field label="Izoh"><Input disabled={!write} maxLength={255} value={form.description ?? ""} onChange={(ev) => set({ description: ev.target.value || null })} /></Field>
        </div>
      </div>
    </Modal>
  );
}

function Reasons({ items, manual }: { items: string[]; manual?: boolean }) {
  if (manual) return <p className="text-sm text-slate-600">Tizim va tur qo&apos;lda belgilangan, dastur ularni o&apos;zgartirmaydi.</p>;
  if (!items.length) return null;
  return (
    <div className="text-sm">
      <div className="text-xs font-medium text-slate-700">Nimaga qarab aniqlandi</div>
      <ul className="mt-1 list-disc pl-5 text-slate-600">{items.map((r) => <li key={r}>{reasonText(r)}</li>)}</ul>
    </div>
  );
}

/* ---------- Temporary list ---------- */
function Waiting({ onAdd }: { onAdd: (mac: string) => void }) {
  const can = useCan();
  const [text, setText] = useState("");
  const q = useDebounced(text.trim());
  const [offset, setOffset] = useState(0);
  const { data, error, isPending } = useQuery({
    queryKey: ["nac-devices", "candidates", { q, offset }],
    queryFn: () => api.get<Page<Candidate>>("/nac/candidates", { q, limit: LIMIT, offset }),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH,
  });
  return (
    <Card bodyClassName="p-0">
      <Toolbar>
        <SearchInput aria-label="Qidirish" placeholder={SEARCH_HINT} value={text} maxLength={64} onChange={(e) => { setText(e.target.value); setOffset(0); }} />
        <p className="text-xs text-slate-500">Vaqtinchalik ro&apos;yxat: NAC&apos;ga qo&apos;shilsa yoki switchdan uzilsa, qurilma bu yerdan o&apos;chadi.</p>
      </Toolbar>
      {error ? (
        <div className="p-4"><ErrorBox error={error} /></div>
      ) : isPending ? (
        <Loading />
      ) : !data.items.length ? (
        <Empty title={q ? "Mos qurilma topilmadi" : "Yangi qurilma yo'q"} icon={<Radar />}>
          {q ? "Qidiruvni o'zgartirib ko'ring." : "Switchga yangi qurilma ulansa, bir daqiqa ichida shu yerda chiqadi."}
        </Empty>
      ) : (
        <>
          <Table>
            <thead>
              <tr><Th>Qurilma</Th><Th>MAC</Th><Th>IP</Th><Th>Switch / port</Th><Th>VLAN</Th><Th>Holat</Th><Th>Ulandi</Th><Th /></tr>
            </thead>
            <tbody>
              {data.items.map((c) => (
                <tr key={c.id} className="hover:bg-slate-50">
                  <Td><span title={c.profile_reasons.map(reasonText).join("\n")}><What row={c} /></span></Td>
                  <Td className="font-mono text-xs">{c.mac}</Td>
                  <Td className="font-mono text-xs">{c.ip ?? "—"}</Td>
                  <Td className="text-xs"><Place device={c.device_id} port={c.interface} /></Td>
                  <Td>{c.vlan ?? "—"}</Td>
                  <Td>{c.enforce_state === "ok" ? <Badge tone="amber">Izolyatsiyada</Badge> : <State row={c} />}</Td>
                  <Td className="whitespace-nowrap text-xs">{fmtRelative(c.first_seen)}</Td>
                  <Td className="text-right">{can(P.NAC_WRITE) && <Button size="sm" variant="secondary" onClick={() => onAdd(c.mac)}>NAC&apos;ga qo&apos;shish</Button>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      )}
    </Card>
  );
}

/* ---------- Settings per switch ---------- */
function Switches() {
  const qc = useQueryClient();
  const can = useCan();
  const [editing, setEditing] = useState<NacSwitch | null>(null);
  const { data, error, isPending } = useQuery({
    queryKey: ["nac-devices", "switches"],
    queryFn: () => api.get<NacSwitch[]>("/nac/switches"),
    refetchInterval: REFRESH,
  });
  const sync = useMutation({
    mutationFn: (id: string) => api.post(`/nac/switches/${id}/sync`),
    onSuccess: () => {
      toast.success("Switch hozir o'qiladi");
      qc.invalidateQueries({ queryKey: ["nac-devices"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Card title="NAC qaysi switchlarda ishlaydi" subtitle="Yoqilgan switchda dastur NAC'dagi qurilma portini o'zi kerakli VLAN'ga o'tkazadi. Yangi qurilmalar yoqilmagan switchlarda ham ko'rinadi." bodyClassName="p-0">
      {error ? (
        <div className="p-4"><ErrorBox error={error} /></div>
      ) : isPending ? (
        <Loading />
      ) : !data.length ? (
        <Empty title="Hali switch yo'q" icon={<Settings2 />}>Avval Qurilmalar bo&apos;limida switch qo&apos;shing.</Empty>
      ) : (
        <Table>
          <thead>
            <tr><Th>Switch</Th><Th>NAC</Th><Th>Izolyatsiya VLAN</Th><Th>NAC&apos;dagilar</Th><Th>Yangilar</Th><Th>Oxirgi o&apos;qish</Th><Th /></tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <tr key={s.device_id}>
                <Td><span className="font-medium text-slate-900">{s.hostname}</span><span className="block font-mono text-xs text-slate-500">{s.mgmt_ip}</span></Td>
                <Td><Badge tone={s.enabled ? "green" : "slate"} dot>{s.enabled ? "Yoqilgan" : "O'chirilgan"}</Badge></Td>
                <Td>{s.isolation_vlan ?? "—"}</Td>
                <Td>{s.members}</Td>
                <Td>{s.candidates}</Td>
                <Td className="text-xs">{fmtRelative(s.last_sync)}{s.last_error && <span className="block max-w-xs break-words text-red-700">{s.last_error}</span>}</Td>
                <Td>
                  <span className="flex flex-wrap justify-end gap-1">
                    {can(P.NAC_WRITE) && <Button size="sm" variant="secondary" loading={sync.isPending && sync.variables === s.device_id} onClick={() => sync.mutate(s.device_id)}>Hozir tekshirish</Button>}
                    {can(P.NAC_POLICY_WRITE) && <Button size="sm" onClick={() => setEditing(s)}>Sozlash</Button>}
                  </span>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {editing && <SwitchModal row={editing} onClose={() => setEditing(null)} />}
    </Card>
  );
}

function SwitchModal({ row, onClose }: { row: NacSwitch; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<NacSwitchIn>({
    enabled: row.enabled, isolation_vlan: row.isolation_vlan, excluded_ports: row.excluded_ports, bounce_port: row.bounce_port, create_vlans: row.create_vlans, identify: row.identify,
  });
  const interfaces = useInterfaces({ id: row.device_id });
  const ports = (interfaces.data ?? []).filter((i) => isPhysical(i.name)).sort(byPortNumber);
  const excluded = form.excluded_ports ?? [];
  const save = useMutation({
    mutationFn: () => api.put(`/nac/switches/${row.device_id}`, form),
    onSuccess: () => {
      toast.success("Saqlandi");
      qc.invalidateQueries({ queryKey: ["nac-devices"] });
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open wide onClose={onClose} title={`NAC sozlamasi: ${row.hostname}`} footer={<><Button variant="secondary" onClick={onClose}>Bekor qilish</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Saqlash</Button></>}>
      <div className="space-y-5">
        <Checkbox label="Bu switchda NAC ishlasin" checked={form.enabled} onChange={(enabled) => setForm({ ...form, enabled })} />
        <Field label="Izolyatsiya VLAN (ixtiyoriy)" hint="Bloklangan va NAC'da yo'q yangi qurilmalar shu VLAN'ga tushadi. Bo'sh bo'lsa, notanish qurilmalarga tegilmaydi.">
          <Input type="number" min={1} max={4094} className="max-w-40" value={form.isolation_vlan ?? ""} onChange={(e) => setForm({ ...form, isolation_vlan: e.target.value ? Number(e.target.value) : null })} />
        </Field>
        {form.isolation_vlan != null && (
          <Alert tone="warn">
            Router, server, access point va boshqa muhim qurilmalarni NAC&apos;ga qo&apos;shing yoki portini pastda istisno qiling. Hozir ulanganlarga tegilmaydi, lekin ular uzilib qayta ulansa yangi qurilma hisoblanadi va izolyatsiyaga tushadi.
          </Alert>
        )}
        <div className="flex flex-col items-start gap-2.5">
          <Checkbox label="VLAN almashganda portni o'chirib yoqish (kompyuter yangi IP oladi)" checked={form.bounce_port ?? true} onChange={(bounce_port) => setForm({ ...form, bounce_port })} />
          <Checkbox label="Switchda yo'q VLAN'ni o'zi yaratsin" checked={form.create_vlans ?? true} onChange={(create_vlans) => setForm({ ...form, create_vlans })} />
          <Checkbox label="Qurilma turini aniqlash uchun bir necha portini tekshirib ko'rsin" checked={form.identify ?? true} onChange={(identify) => setForm({ ...form, identify })} />
        </div>
        <fieldset>
          <legend className="text-xs font-medium text-slate-700">NAC tegmaydigan portlar</legend>
          <p className="mb-2 mt-0.5 text-xs text-slate-500">Trunk, uplink va boshqaruv portlariga baribir tegilmaydi.</p>
          {interfaces.isPending ? (
            <Loading />
          ) : ports.length ? (
            <div className="grid grid-cols-3 gap-x-3 gap-y-1.5 sm:grid-cols-6">
              {ports.map((p) => (
                <Checkbox key={p.name} label={<span className="font-mono text-xs">{shortPort(p.name)}</span>} checked={excluded.includes(p.name)} onChange={(on) => setForm({ ...form, excluded_ports: on ? [...excluded, p.name] : excluded.filter((n) => n !== p.name) })} />
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-500">Portlar hali o&apos;qilmagan. &quot;Hozir tekshirish&quot; ni bosing.</p>
          )}
        </fieldset>
      </div>
    </Modal>
  );
}

/* ---------- Automatic rules ---------- */
const EMPTY_RULE: NacRuleIn = { name: "", enabled: true, mac_pattern: null, vendor: null, os: null, vlan: 1, endpoint_group: null };

function Rules() {
  const can = useCan();
  const [editing, setEditing] = useState<{ id?: string; values: NacRuleIn } | null>(null);
  const { data, error, isPending } = useQuery({ queryKey: ["nac-devices", "rules"], queryFn: () => api.get<NacRule[]>("/nac/rules") });
  const write = can(P.NAC_POLICY_WRITE);
  const add = write && <Button size="sm" onClick={() => setEditing({ values: EMPTY_RULE })}><Plus className="h-4 w-4" /> Yangi qoida</Button>;
  return (
    <Card title="Avtomatik qoidalar" subtitle="Yangi ulangan qurilma qoidaga mos kelsa, NAC'ga o'zi qo'shiladi" actions={add} bodyClassName="p-0">
      {error ? (
        <div className="p-4"><ErrorBox error={error} /></div>
      ) : isPending ? (
        <Loading />
      ) : !data.length ? (
        <Empty title="Qoida yo'q" icon={<Workflow />}>Masalan: MAC boshi 5000* bo&apos;lgan hamma qurilma VLAN 10 ga tushsin.</Empty>
      ) : (
        <Table>
          <thead><tr><Th>Nom</Th><Th>Shart</Th><Th>VLAN</Th><Th>Guruh</Th><Th>Holat</Th><Th /></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.id}>
                <Td className="font-medium text-slate-900">{r.name}</Td>
                <Td className="text-xs">{[r.mac_pattern && `MAC ${r.mac_pattern}`, r.vendor && `ishlab chiqaruvchi: ${r.vendor}`, r.os && `tizim: ${r.os}`].filter(Boolean).join(", ")}</Td>
                <Td>{r.vlan}</Td>
                <Td>{r.endpoint_group ?? "—"}</Td>
                <Td><Badge tone={r.enabled ? "green" : "slate"} dot>{r.enabled ? "Yoqilgan" : "O'chirilgan"}</Badge></Td>
                <Td className="text-right">{write && <Button size="sm" variant="secondary" onClick={() => { const { id, ...values } = r; setEditing({ id, values }); }}>Tahrirlash</Button>}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {editing && <RuleModal {...editing} onClose={() => setEditing(null)} />}
    </Card>
  );
}

function RuleModal({ id, values, onClose }: { id?: string; values: NacRuleIn; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState(values);
  const act = useMutation({
    mutationFn: (remove: boolean) => (remove ? api.del(`/nac/rules/${id}`) : id ? api.put(`/nac/rules/${id}`, form) : api.post("/nac/rules", form)),
    onSuccess: (_, remove) => {
      toast.success(remove ? "Qoida o'chirildi" : "Qoida saqlandi");
      qc.invalidateQueries({ queryKey: ["nac-devices"] });
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const condition = form.mac_pattern || form.vendor || form.os;
  const ready = form.name.trim() && form.vlan >= 1 && form.vlan <= 4094 && condition;
  return (
    <Modal
      open
      onClose={onClose}
      title={id ? "Qoidani tahrirlash" : "Yangi qoida"}
      footer={<>{id && <Button variant="danger" className="mr-auto" loading={act.isPending} onClick={() => act.mutate(true)}>O&apos;chirish</Button>}<Button disabled={!ready} loading={act.isPending} onClick={() => act.mutate(false)}>Saqlash</Button></>}
    >
      <div className="space-y-3">
        <Field label="Nom"><Input required autoFocus maxLength={64} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <p className="text-xs text-slate-500">Kamida bitta shart kerak. Bir nechta bo&apos;lsa, hammasi to&apos;g&apos;ri kelishi shart.</p>
        <Field label="MAC qismi" hint="Masalan: 5000* yoki *3a7f"><Input required={!condition} className="font-mono" maxLength={32} value={form.mac_pattern ?? ""} onChange={(e) => setForm({ ...form, mac_pattern: e.target.value || null })} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Ishlab chiqaruvchi"><Input required={!condition} maxLength={64} value={form.vendor ?? ""} onChange={(e) => setForm({ ...form, vendor: e.target.value || null })} /></Field>
          <Field label="Tizim"><Input required={!condition} maxLength={64} list="nac-systems" value={form.os ?? ""} onChange={(e) => setForm({ ...form, os: e.target.value || null })} /></Field>
          <datalist id="nac-systems">{SYSTEMS.map((s) => <option key={s} value={s} />)}</datalist>
          <Field label="VLAN"><Input required type="number" min={1} max={4094} value={form.vlan || ""} onChange={(e) => setForm({ ...form, vlan: Number(e.target.value) })} /></Field>
          <Field label="Guruh (ixtiyoriy)"><Input maxLength={64} value={form.endpoint_group ?? ""} onChange={(e) => setForm({ ...form, endpoint_group: e.target.value.replace(/[^A-Za-z0-9_.-]/g, "-") || null })} /></Field>
        </div>
        <Checkbox label="Qoida yoqilgan" checked={form.enabled ?? true} onChange={(enabled) => setForm({ ...form, enabled })} />
      </div>
    </Modal>
  );
}
