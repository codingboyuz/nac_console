"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { History } from "lucide-react";
import { useState } from "react";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Pagination, Select, Table, Td, Th, Toolbar } from "@/components/ui";
import { useDeviceNames } from "@/hooks/use-devices";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { Audit, Page } from "@/lib/types";

const LIMIT = 100;
const KINDS: Record<string, { label: string; prefixes: string[] }> = {
  devices: { label: "Qo'shish va olib tashlash", prefixes: ["nac.device.", "nac.endpoint."] },
  ports: { label: "Port VLAN'i o'zgarishi", prefixes: ["change:nac."] },
  radius: { label: "RADIUS qarorlari", prefixes: ["nac.decision"] },
  settings: { label: "Sozlama va qoidalar", prefixes: ["nac.switch.", "nac.rule.", "nac.policy."] },
};
const OPERATIONS: Record<string, string> = {
  "nac.device.add": "NAC'ga qo'shildi",
  "nac.device.auto_add": "Qoida bo'yicha qo'shildi",
  "nac.device.remove": "NAC'dan olib tashlandi",
  "nac.endpoint.update": "Qurilma o'zgartirildi",
  "change:nac.port_vlan": "Port ko'chirildi",
  "nac.decision": "RADIUS qarori",
  "nac.switch.configure": "Switch sozlandi",
  "nac.rule.save": "Qoida saqlandi",
  "nac.rule.delete": "Qoida o'chirildi",
  "nac.policy.create": "Siyosat yaratildi",
  "nac.policy.update": "Siyosat o'zgartirildi",
  "nac.policy.delete": "Siyosat o'chirildi",
};

export default function NacJournalPage() {
  const name = useDeviceNames();
  const [kind, setKind] = useState("");
  const [success, setSuccess] = useState("");
  const [offset, setOffset] = useState(0);
  const prefixes = kind ? KINDS[kind].prefixes : Object.values(KINDS).flatMap((k) => k.prefixes);
  const { data, error, isPending } = useQuery({
    queryKey: ["audit", "nac", { kind, success, offset }],
    queryFn: () => api.get<Page<Audit>>(`/logs/audit?${new URLSearchParams([...prefixes.map((p) => ["prefix", p]), ["limit", String(LIMIT)], ["offset", String(offset)], ...(success ? [["success", success]] : [])])}`),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
  return (
    <>
      <PageHeader title="NAC jurnali" subtitle="Kim qachon qo'shildi, qaysi port qaysi VLAN'ga ko'chirildi, RADIUS nima javob berdi" />
      <Card bodyClassName="p-0">
        <Toolbar>
          <Select aria-label="Yozuv turi" className="w-60" value={kind} onChange={(e) => { setKind(e.target.value); setOffset(0); }}>
            <option value="">Hammasi</option>
            {Object.entries(KINDS).map(([id, k]) => <option key={id} value={id}>{k.label}</option>)}
          </Select>
          <Select aria-label="Natija" className="w-44" value={success} onChange={(e) => { setSuccess(e.target.value); setOffset(0); }}>
            <option value="">Barcha natijalar</option>
            <option value="true">Muvaffaqiyatli</option>
            <option value="false">Rad etilgan yoki xato</option>
          </Select>
        </Toolbar>
        {error ? (
          <div className="p-4"><ErrorBox error={error} /></div>
        ) : isPending ? (
          <Loading />
        ) : !data.items.length ? (
          <Empty title="Yozuv yo'q" icon={<History />}>Qurilma qo&apos;shilganda yoki port ko&apos;chirilganda shu yerda yoziladi.</Empty>
        ) : (
          <>
            <Table>
              <thead><tr><Th>Vaqt</Th><Th>Amal</Th><Th>Tafsilot</Th><Th>Switch</Th><Th>Kim</Th><Th>Natija</Th></tr></thead>
              <tbody>
                {data.items.map((a) => (
                  <tr key={a.id}>
                    <Td className="whitespace-nowrap text-xs">{fmtDate(a.timestamp)}</Td>
                    <Td>{OPERATIONS[a.operation] ?? a.operation}</Td>
                    <Td className="max-w-md break-words text-xs">{a.result_summary}{a.reason && <span className="block text-slate-500">{a.reason}</span>}</Td>
                    <Td className="text-xs">{a.device_id ? name(a.device_id) : "—"}</Td>
                    <Td className="text-xs">{!a.username || a.username === "svc-scheduler" ? "Dastur" : a.username}</Td>
                    <Td><Badge tone={a.success ? "green" : "red"} dot>{a.success ? "Bajarildi" : "Rad etildi"}</Badge></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  );
}
