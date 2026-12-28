"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo } from "react";
import { PortLegend, PortPanel } from "@/components/port-panel";
import { Badge, Card, CardLink, Empty, Meter, PageHeader, StatusBadge, Table, Td, Th } from "@/components/ui";
import { useCan } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { cn, fmtRelative } from "@/lib/format";
import { P } from "@/lib/perms";
import type { Alert, Audit, Device, Job, NacSession, Page } from "@/lib/types";

const count = (path: string, query: Record<string, string>) => () =>
  api.get<Page<unknown>>(path, { ...query, limit: 1 }).then((p) => p.total);

function Count({ href, label, value, note, tone }: { href: string; label: string; value?: number; note?: string; tone?: "bad" | "warn" }) {
  return (
    <Link href={href} className="min-w-max flex-1 snap-start px-4 py-3 hover:bg-slate-50">
      <div className="whitespace-nowrap text-sm text-slate-500">{label}</div>
      <div className={cn("text-2xl font-semibold tabular-nums", tone === "bad" ? "text-red-700" : tone === "warn" ? "text-amber-700" : "text-slate-900")}>{value ?? "—"}</div>
      <div className="min-h-4 whitespace-nowrap text-xs text-slate-500">{note}</div>
    </Link>
  );
}

export default function DashboardPage() {
  const can = useCan();
  const canDev = can(P.DEVICES_READ);
  const canAlerts = can(P.ALERTS_READ);
  const canJobs = can(P.JOBS_READ);
  const canNac = can(P.NAC_READ);
  const canMon = can(P.MONITORING_READ);
  const canAudit = can(P.AUDIT_READ);

  const devices = useQuery({
    queryKey: ["dash", "devices"],
    queryFn: () => api.get<Page<Device>>("/devices", { limit: 500, sort: "hostname" }),
    enabled: canDev,
    refetchInterval: 60_000,
  });
  const alerts = useQuery({
    queryKey: ["dash", "alerts"],
    queryFn: () => api.get<Page<Alert>>("/alerts", { state: "FIRING", limit: 200, sort: "-last_seen" }),
    enabled: canAlerts,
    refetchInterval: 30_000,
  });
  const jobs = useQuery({
    queryKey: ["dash", "jobs"],
    queryFn: () => api.get<Page<Job>>("/jobs", { limit: 6, sort: "-created_at", routine: "false" }),
    enabled: canJobs,
    refetchInterval: 15_000,
  });
  const running = useQuery({ queryKey: ["dash", "jobs-run"], queryFn: count("/jobs", { status: "RUNNING", routine: "false" }), enabled: canJobs, refetchInterval: 15_000 });
  const endpoints = useQuery({ queryKey: ["dash", "ep"], queryFn: count("/nac/endpoints", {}), enabled: canNac });
  const quarantined = useQuery({ queryKey: ["dash", "ep-q"], queryFn: count("/nac/endpoints", { status: "QUARANTINED" }), enabled: canNac });
  const sessions = useQuery({
    queryKey: ["dash", "sessions"],
    queryFn: () => api.get<NacSession[]>("/nac/sessions", { active: "true" }),
    enabled: canNac,
    refetchInterval: 30_000,
  });
  const audit = useQuery({
    queryKey: ["dash", "audit"],
    queryFn: () => api.get<Page<Audit>>("/logs/audit", { limit: 7 }),
    enabled: canAudit,
    refetchInterval: 30_000,
  });

  const items = useMemo(() => devices.data?.items ?? [], [devices.data]);
  const online = items.filter((d) => d.status === "ONLINE");
  const down = items.filter((d) => d.status === "UNREACHABLE" || d.status === "OFFLINE");
  const total = devices.data?.total ?? 0;
  const availability = items.length ? Math.round((online.length / items.length) * 1000) / 10 : null;

  // Live CPU / memory of the first online devices (latest poll sample).
  const sampled = online.slice(0, 8);
  const latest = useQueries({
    queries: sampled.map((d) => ({
      queryKey: ["dash", "latest", d.id],
      queryFn: () => api.get<Record<string, number | null>>(`/devices/${d.id}/metrics/latest`),
      enabled: canMon,
      refetchInterval: 60_000,
    })),
  });
  const load = sampled
    .map((d, i) => ({ device: d, cpu: latest[i]?.data?.cpu ?? null, memory: latest[i]?.data?.memory ?? null }))
    .sort((a, b) => (b.cpu ?? -1) - (a.cpu ?? -1));

  const firing = alerts.data?.items ?? [];
  const sevCount = (s: string) => firing.filter((a) => a.severity.toLowerCase() === s).length;
  const critical = sevCount("critical");
  // Silence is only good news once the answer has arrived.
  const alertsPending = alerts.isError ? "Ogohlantirishlarni olib bo'lmadi" : "Ogohlantirishlar yuklanmoqda...";
  const deviceName = (id?: string | null) => items.find((d) => d.id === id)?.hostname ?? (id ? id.slice(0, 8) : "—");

  const headline = !devices.data
    ? "Tarmoq holati"
    : !total
      ? "Hali switch qo'shilmagan"
      : down.length
        ? `${down.length} ta switch bilan aloqa yo'q`
        : online.length === items.length
          ? "Barcha switch'lar ishlayapti"
          : `${items.length} tadan ${online.length} ta switch ishlayapti`;
  // Faults first, then the busiest names; the rest is one click away.
  const rack = [...down, ...items.filter((d) => !down.includes(d))].slice(0, 6);

  return (
    <>
      <PageHeader icon={null} title={headline} subtitle={!canAlerts ? undefined : !alerts.data ? alertsPending : critical ? `${critical} ta kritik ogohlantirish ochiq` : firing.length ? `${firing.length} ta ogohlantirish ochiq` : "Ochiq ogohlantirish yo'q"} />

      <div className="mb-5 flex snap-x overflow-x-auto rounded-lg border border-slate-200 bg-white divide-x divide-slate-200">
        {canDev && <Count href="/devices" label="Switch'lar" value={devices.data && total} note={availability !== null ? `${availability}% ishlayapti` : undefined} />}
        {canAlerts && <Count href="/alerts" label="Ogohlantirishlar" value={alerts.data?.total} note={critical ? `${critical} ta kritik` : undefined} tone={critical ? "bad" : undefined} />}
        {canNac && <Count href="/nac/sessions" label="Tarmoqqa ulanganlar" value={sessions.data?.length} note={endpoints.data !== undefined ? `${endpoints.data} ta ma'lum qurilma` : undefined} />}
        {canNac && <Count href="/nac/endpoints" label="Karantinda" value={quarantined.data} tone={quarantined.data ? "warn" : undefined} />}
        {canJobs && <Count href="/jobs" label="Bajarilayotgan vazifalar" value={running.data} />}
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        {canDev && (
          <Card className="xl:col-span-2" title="Switch'lar" actions={<PortLegend />} bodyClassName="p-0">
            {rack.length ? (
              <ul className="divide-y divide-slate-100">
                {rack.map((d) => (
                  <li key={d.id} className="px-4 py-3">
                    <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                      <Link href={`/devices/${d.id}`} className="font-semibold text-slate-900 underline-offset-4 hover:text-blue-600 hover:underline">
                        {d.hostname}
                      </Link>
                      <StatusBadge value={d.status} />
                      <span className="text-sm text-slate-500">
                        {d.vendor} {d.model ?? ""}
                      </span>
                      <span className="font-mono text-xs text-slate-500 sm:ml-auto">{d.mgmt_ip}</span>
                    </div>
                    <PortPanel device={d} />
                  </li>
                ))}
              </ul>
            ) : devices.isPending ? (
              <Empty>Yuklanmoqda...</Empty>
            ) : (
              <Empty>
                Birinchi switch&apos;ni qo&apos;shing, portlari shu yerda ko&apos;rinadi. <CardLink href="/devices">Switch qo&apos;shish</CardLink>
              </Empty>
            )}
            {total > rack.length && (
              <div className="border-t border-slate-200 px-4 py-2.5">
                <CardLink href="/devices">Barcha {total} ta switch</CardLink>
              </div>
            )}
          </Card>
        )}

        {canAlerts && (
          <Card title="Ochiq ogohlantirishlar" actions={<CardLink href="/alerts" />} bodyClassName="p-0">
            {firing.length ? (
              <ul className="divide-y divide-slate-100">
                {firing.slice(0, 8).map((a) => (
                  <li key={a.id} className="px-4 py-3">
                    <div className="flex items-center justify-between gap-3">
                      <StatusBadge value={a.severity} />
                      <span className="text-xs text-slate-500">{fmtRelative(a.last_seen)}</span>
                    </div>
                    <div className="mt-1.5 text-sm text-slate-800 [overflow-wrap:anywhere]">{a.message}</div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="px-4 py-6 text-sm text-slate-500">{alerts.data ? "Hozir hammasi joyida." : alertsPending}</p>
            )}
          </Card>
        )}

        {/* Resource load */}
        {canDev && canMon && (
          <Card title="Resurs yuklamasi" subtitle="Oxirgi so'rov natijasi" bodyClassName="p-0">
            {load.length ? (
              <Table>
                <thead>
                  <tr>
                    <Th>Qurilma</Th>
                    <Th>CPU</Th>
                    <Th>Xotira</Th>
                  </tr>
                </thead>
                <tbody>
                  {load.map(({ device, cpu, memory }) => (
                    <tr key={device.id}>
                      <Td>
                        <Link href={`/devices/${device.id}`} className="font-medium text-slate-900 hover:text-blue-600">
                          {device.hostname}
                        </Link>
                        <div className="font-mono text-[11px] text-slate-500">{device.mgmt_ip}</div>
                      </Td>
                      <Td><Meter value={cpu} /></Td>
                      <Td><Meter value={memory} warn={80} crit={92} /></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <Empty>Onlayn qurilmalar uchun metrikalar yo&apos;q</Empty>
            )}
          </Card>
        )}

        {/* Jobs */}
        {canJobs && (
          <Card
            title="So'nggi vazifalar"
            subtitle={running.data ? `${running.data} ta bajarilmoqda` : "Ommaviy o'zgarishlar va backuplar"}
            actions={<CardLink href="/jobs" />}
            bodyClassName="p-0"
          >
            {jobs.data?.items.length ? (
              <Table>
                <tbody>
                  {jobs.data.items.map((j) => (
                    <tr key={j.id}>
                      <Td>
                        <Link href={`/jobs/${j.id}`} className="font-medium text-slate-900 hover:text-blue-600">
                          {j.name}
                        </Link>
                        <div className="text-xs text-slate-500">{fmtRelative(j.created_at)}</div>
                      </Td>
                      <Td><StatusBadge value={j.status} /></Td>
                      <Td className="w-28">
                        <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
                          <div className="h-full rounded-full bg-blue-600" style={{ width: `${j.progress}%` }} />
                        </div>
                        <div className="mt-0.5 text-right text-xs tabular-nums text-slate-500">{j.progress}%</div>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <Empty>Vazifalar yo&apos;q</Empty>
            )}
          </Card>
        )}

        {/* Audit trail */}
        {canAudit && (
          <Card className="xl:col-span-2" title="Oxirgi amallar" subtitle="Kim, qachon, nima qildi" actions={<CardLink href="/audit" />} bodyClassName="p-0">
            {audit.data?.items.length ? (
              <Table>
                <thead>
                  <tr>
                    <Th>Vaqt</Th>
                    <Th>Foydalanuvchi</Th>
                    <Th>Amal</Th>
                    <Th>Qurilma</Th>
                    <Th>Toifa</Th>
                    <Th>Natija</Th>
                  </tr>
                </thead>
                <tbody>
                  {audit.data.items.map((a) => (
                    <tr key={a.id}>
                      <Td className="whitespace-nowrap text-xs text-slate-500">{fmtRelative(a.timestamp)}</Td>
                      <Td className="font-medium text-slate-900">{a.username ?? "tizim"}</Td>
                      <Td className="max-w-md truncate font-mono text-xs">{a.operation}</Td>
                      <Td>{a.device_id ? deviceName(a.device_id) : "—"}</Td>
                      <Td>{a.command_category ? <StatusBadge value={a.command_category} /> : "—"}</Td>
                      <Td>
                        <Badge tone={a.success ? "green" : "red"} dot>
                          {a.success ? "Muvaffaqiyatli" : "Xato"}
                        </Badge>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <Empty>Audit yozuvlari yo&apos;q</Empty>
            )}
          </Card>
        )}
      </div>
    </>
  );
}
