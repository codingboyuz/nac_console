"use client";

import { useQuery } from "@tanstack/react-query";
import { Download, FileText, Printer } from "lucide-react";
import { useState } from "react";
import { Alert, Button, Card, Empty, ErrorBox, Field, Input, Loading, PageHeader, Select, StatusBadge, Table, Td, Th } from "@/components/ui";
import { useCan } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { downloadCsv } from "@/lib/nac-text";
import { P } from "@/lib/perms";
import type { Report } from "@/lib/types";

const REPORTS = [
  { kind: "outages", label: "Uzilishlar va ishlash vaqti", about: "Har switch necha marta va necha daqiqa javob bermagan. Yopilmagan uzilish davr oxirigacha hisoblanadi.", perm: P.ALERTS_READ, period: true },
  { kind: "changes", label: "O'zgarishlar", about: "Switch sozlamalari va NAC'da kim, qachon, nimani o'zgartirgan.", perm: P.AUDIT_READ, period: true },
  { kind: "inventory", label: "Switchlar ro'yxati", about: "Hozirgi holat: model, versiya, oxirgi ko'ringan vaqt.", perm: P.DEVICES_READ, period: false },
  { kind: "ports", label: "Portlar bandligi", about: "Har switchda nechta port band, bo'sh va o'chirilgan.", perm: P.DEVICES_READ, period: false },
  { kind: "endpoints", label: "NAC qurilmalari", about: "NAC'dagi qurilmalar qaysi switch va portda.", perm: P.NAC_READ, period: false },
  { kind: "backups", label: "Backuplar holati", about: "Qaysi switchning oxirgi nusxasi qachon olingan.", perm: P.BACKUPS_READ, period: false },
];

const COLUMN: Record<string, string> = {
  switch: "Switch", ip: "IP", vendor: "Ishlab chiqaruvchi", model: "Model", version: "Versiya", status: "Holat", last_seen: "Oxirgi ko'ringan",
  ports: "Portlar", ports_up: "Band", ports_down: "Bo'sh", ports_disabled: "O'chirilgan", used_percent: "Bandlik, %",
  mac: "MAC", name: "Nomi", type: "Turi", os: "Tizim", port: "Port", vlan: "VLAN",
  outages: "Uzilishlar", down_minutes: "Uzilgan vaqt, daqiqa", availability_percent: "Ishlagan, %",
  time: "Vaqt", user: "Kim", operation: "Amal", success: "Bajarildi", result: "Natija",
  last_backup: "Oxirgi backup", last_result: "Oxirgi urinish", versions: "Nusxalar", known_good: "Tasdiqlangani bor",
};
const TIMES = ["time", "last_seen", "last_backup"];
const NUMBERS = ["ports", "ports_up", "ports_down", "ports_disabled", "used_percent", "outages", "down_minutes", "availability_percent", "versions", "vlan"];

const day = (shift: number) => new Date(Date.now() + shift * 86_400_000).toLocaleDateString("sv-SE"); // YYYY-MM-DD

function text(column: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "ha" : "yo'q";
  return TIMES.includes(column) ? fmtDate(String(value)) : String(value);
}

export default function ReportsPage() {
  const can = useCan();
  const allowed = REPORTS.filter((r) => can(r.perm));
  const [kind, setKind] = useState(allowed[0]?.kind ?? "");
  const [from, setFrom] = useState(() => day(-30));
  const [to, setTo] = useState(() => day(0));
  const report = allowed.find((r) => r.kind === kind);
  const valid = !!from && !!to && from <= to;
  const { data, error, isPending } = useQuery({
    queryKey: ["reports", kind, report?.period ? [from, to] : null],
    queryFn: () => {
      const end = new Date(`${to}T23:59:59.999`);
      const period = { start: new Date(`${from}T00:00:00`).toISOString(), end: new Date(Math.min(end.getTime(), Date.now())).toISOString() };
      return api.get<Report>(`/reports/${kind}`, report?.period ? period : {});
    },
    enabled: !!report && (valid || !report.period),
  });

  return (
    <>
      <PageHeader
        title="Hisobotlar"
        subtitle={report?.about}
        actions={
          <>
            <Button variant="secondary" disabled={!data?.rows.length} onClick={() => window.print()}><Printer className="h-4 w-4" /> Chop etish / PDF</Button>
            <Button variant="secondary" disabled={!data?.rows.length} onClick={() => data && downloadCsv(`${kind}-${day(0)}.csv`, data.columns.map((c) => COLUMN[c] ?? c), data.rows.map((r) => r.map((v, i) => (v === null ? "" : text(data.columns[i], v)))))}>
              <Download className="h-4 w-4" /> CSV
            </Button>
          </>
        }
      />
      <Card bodyClassName="p-0">
        <div className="flex flex-wrap items-end gap-3 border-b border-slate-200 bg-slate-50 p-3">
          <Field label="Hisobot">
            <Select value={kind} onChange={(e) => setKind(e.target.value)}>
              {allowed.map((r) => <option key={r.kind} value={r.kind}>{r.label}</option>)}
            </Select>
          </Field>
          {report?.period && (
            <>
              <Field label="Boshlanishi"><Input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></Field>
              <Field label="Tugashi"><Input type="date" value={to} min={from} max={day(0)} onChange={(e) => setTo(e.target.value)} /></Field>
            </>
          )}
        </div>
        {error ? (
          <div className="p-4"><ErrorBox error={error} /></div>
        ) : !valid && report?.period ? (
          <div className="p-4"><Alert tone="warn">Boshlanish sanasi tugash sanasidan keyin.</Alert></div>
        ) : isPending ? (
          <Loading />
        ) : !data.rows.length ? (
          <Empty title="Ma'lumot yo'q" icon={<FileText />}>Bu davrda yozuv topilmadi.</Empty>
        ) : (
          <>
            {data.truncated && <div className="p-3"><Alert tone="warn">Yozuvlar ko&apos;p: birinchi {data.rows.length} tasi ko&apos;rsatildi. Davrni qisqartiring.</Alert></div>}
            <Table>
              <thead><tr>{data.columns.map((c) => <Th key={c}>{COLUMN[c] ?? c}</Th>)}</tr></thead>
              <tbody>
                {data.rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((value, j) => {
                      const column = data.columns[j];
                      return <Td key={column} className={NUMBERS.includes(column) ? "tabular-nums" : undefined}>{column === "status" ? <StatusBadge value={String(value)} /> : text(column, value)}</Td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </Table>
          </>
        )}
      </Card>
    </>
  );
}
