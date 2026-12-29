"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Minus, Plus, RefreshCw, RotateCcw, Waypoints } from "lucide-react";
import Link from "next/link";
import { useMemo, useRef, useState, type PointerEvent } from "react";
import { toast } from "sonner";
import { Button, Card, Checkbox, Empty, ErrorBox, KV, Loading, Modal, PageHeader, StatusBadge, Table, Td, Th } from "@/components/ui";
import { useCan } from "@/hooks/use-me";
import { api, errorMessage } from "@/lib/api";
import { cn, fmtRelative } from "@/lib/format";
import { layout, NODE, type Point } from "@/lib/map-layout";
import { shortPort } from "@/lib/nac-text";
import { P } from "@/lib/perms";
import type { MapLink, MapNode, Topology } from "@/lib/types";

const SAVED = "nac-map-positions";
const PAD = 40;
const BAD = ["UNREACHABLE", "OFFLINE", "AUTH_FAILED"];

function savedPositions(): Record<string, Point> {
  try {
    return JSON.parse(window.localStorage.getItem(SAVED) ?? "{}");
  } catch {
    return {};
  }
}

const pairOf = (l: MapLink) => [l.a, l.b].sort().join("|");
const lineColor = (l: MapLink) => (l.up === false ? "#dc2626" : l.up ? "#1e9e5a" : "#8a9ca3");
const PROTOCOL: Record<string, string> = { lldp: "LLDP", cdp: "CDP", mac: "MAC jadvali (taxminiy)" };

export default function TopologyPage() {
  const can = useCan();
  const [strangers, setStrangers] = useState(true);
  const { data, error, isPending } = useQuery({ queryKey: ["topology"], queryFn: () => api.get<Topology>("/topology"), refetchInterval: 15_000 });
  const refresh = useMutation({
    mutationFn: () => api.post("/topology/refresh"),
    onSuccess: () => toast.success("Switchlardan qayta so'ralmoqda, xarita bir daqiqa ichida yangilanadi"),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const shown = useMemo(() => {
    if (!data) return null;
    const nodes = data.nodes.filter((n) => n.managed || strangers);
    const ids = new Set(nodes.map((n) => n.id));
    return { nodes, links: data.links.filter((l) => ids.has(l.a) && ids.has(l.b)) };
  }, [data, strangers]);

  return (
    <>
      <PageHeader
        title="Tarmoq xaritasi"
        subtitle="Switchlar bir-biriga qaysi port orqali ulangan. LLDP va CDP ma'lumotidan o'zi chiziladi."
        actions={can(P.DEVICE_SHOW) && <Button variant="secondary" loading={refresh.isPending} onClick={() => refresh.mutate()}><RefreshCw className="h-4 w-4" /> Yangilash</Button>}
      />
      {error ? (
        <ErrorBox error={error} />
      ) : isPending || !shown ? (
        <Loading />
      ) : !shown.nodes.length ? (
        <Card><Empty title="Hali switch yo'q" icon={<Waypoints />}>Avval Qurilmalar bo&apos;limida switch qo&apos;shing.</Empty></Card>
      ) : (
        <>
          <MapCanvas
            nodes={shown.nodes}
            links={shown.links}
            controls={<Checkbox label="Begona qurilmalar (router, AP)" checked={strangers} onChange={setStrangers} />}
          />
          <p className="mt-3 text-xs text-slate-500">
            {shown.links.length
              ? `Qo'shnilar oxirgi marta o'qilgan: ${fmtRelative(data.updated_at)}. Qurilmani sichqoncha bilan surish mumkin, joyi shu brauzerda saqlanadi.`
              : "Bog'lanish topilmadi. Switchlarda LLDP yoki CDP yoqilganini tekshiring (Cisco: \"lldp run\", Huawei: \"lldp enable\")."}
          </p>
          {shown.links.length > 0 && <LinkTable nodes={shown.nodes} links={shown.links} />}
        </>
      )}
    </>
  );
}

function MapCanvas({ nodes, links, controls }: { nodes: MapNode[]; links: MapLink[]; controls: React.ReactNode }) {
  const [moved, setMoved] = useState<Record<string, Point>>(savedPositions);
  const [zoom, setZoom] = useState(1);
  const [open, setOpen] = useState<MapNode | null>(null);
  const drag = useRef<{ id: string; from: Point; at: Point; far: boolean } | null>(null);
  const auto = useMemo(() => layout(nodes, links), [nodes, links]);
  const at = (id: string): Point => moved[id] ?? auto.get(id) ?? { x: 0, y: 0 };
  const points = nodes.map((n) => at(n.id));
  const width = Math.max(...points.map((p) => p.x)) + NODE.w + 2 * PAD;
  const height = Math.max(...points.map((p) => p.y)) + NODE.h + 2 * PAD;
  const groups = new Map<string, MapLink[]>();
  for (const l of links) groups.set(pairOf(l), [...(groups.get(pairOf(l)) ?? []), l]);

  const store = (next: Record<string, Point>) => {
    setMoved(next);
    try {
      window.localStorage.setItem(SAVED, JSON.stringify(next));
    } catch {
      /* private window: positions last until the page is closed */
    }
  };
  const down = (e: PointerEvent<SVGGElement>, id: string) => {
    if (e.pointerType === "touch") return; // a finger scrolls the map
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { id, from: { x: e.clientX, y: e.clientY }, at: at(id), far: false };
  };
  const move = (e: PointerEvent<SVGGElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = (e.clientX - d.from.x) / zoom;
    const dy = (e.clientY - d.from.y) / zoom;
    d.far ||= Math.abs(dx) + Math.abs(dy) > 4;
    if (d.far) setMoved((m) => ({ ...m, [d.id]: { x: Math.max(0, d.at.x + dx), y: Math.max(0, d.at.y + dy) } }));
  };
  const up = (node: MapNode) => {
    const d = drag.current;
    drag.current = null;
    if (d?.far) store(moved);
    else setOpen(node);
  };

  return (
    <Card bodyClassName="p-0">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2.5">
        {controls}
        <span className="ml-auto flex gap-1">
          <Button size="sm" variant="secondary" aria-label="Kichraytirish" disabled={zoom <= 0.4} onClick={() => setZoom((z) => Math.max(0.4, z - 0.2))}><Minus className="h-3.5 w-3.5" /></Button>
          <Button size="sm" variant="secondary" aria-label="Kattalashtirish" disabled={zoom >= 2} onClick={() => setZoom((z) => Math.min(2, z + 0.2))}><Plus className="h-3.5 w-3.5" /></Button>
          <Button size="sm" variant="secondary" onClick={() => { store({}); setZoom(1); }}><RotateCcw className="h-3.5 w-3.5" /> Avtomatik joylash</Button>
        </span>
      </div>
      <div className="max-h-[70vh] overflow-auto">
        <svg width={width * zoom} height={height * zoom} viewBox={`${-PAD} ${-PAD} ${width} ${height}`} className="mx-auto block select-none" role="group" aria-label="Tarmoq xaritasi">
          {[...groups.values()].flatMap((cables) => cables.map((l, i) => <Cable key={`${l.a}${l.a_port}${l.b}${l.b_port}`} link={l} a={at(l.a)} b={at(l.b)} shift={(i - (cables.length - 1) / 2) * 34} />))}
          {nodes.map((n) => {
            const p = at(n.id);
            const bad = BAD.includes(n.status ?? "");
            return (
              <g
                key={n.id}
                transform={`translate(${p.x} ${p.y})`}
                role="button"
                tabIndex={0}
                aria-label={n.name}
                className="cursor-pointer outline-none [&:focus-visible>rect:first-child]:stroke-blue-600 [&:hover>rect:first-child]:stroke-blue-600"
                onPointerDown={(e) => down(e, n.id)}
                onPointerMove={move}
                onPointerUp={() => up(n)}
                onPointerCancel={() => { drag.current = null; }}
                onClick={(e) => e.detail === 0 && setOpen(n)}
                onKeyDown={(e) => e.key === "Enter" && setOpen(n)}
              >
                <rect width={NODE.w} height={NODE.h} rx={6} fill={n.managed ? "#ffffff" : "#f5f8f8"} stroke={n.managed ? "#8a9ca3" : "#b9c7cc"} strokeWidth={1.5} strokeDasharray={n.managed ? undefined : "5 4"} />
                {n.managed && <rect x={10} y={13} width={10} height={6} rx={1} fill={bad ? "#dc2626" : n.status === "ONLINE" ? "#1e9e5a" : "#b9c7cc"} />}
                <text x={n.managed ? 27 : 10} y={21} fontSize={13} fontWeight={600} fill="#15262d">{cut(n.name, n.managed ? 17 : 19)}</text>
                <text x={10} y={37} fontSize={11} fill="#5b6e76" className="font-mono">{n.ip ?? ""}</text>
                <text x={10} y={51} fontSize={10.5} fill="#5b6e76">{n.managed ? `${n.endpoints} ta qurilma` : cut(n.model ?? "ro'yxatda yo'q", 27)}</text>
              </g>
            );
          })}
        </svg>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-200 px-3 py-2 text-xs text-slate-500">
        <Key color="#1e9e5a">Ulangan</Key>
        <Key color="#dc2626">Uzilgan</Key>
        <Key color="#8a9ca3">Holati noma&apos;lum</Key>
        <Key color="#8a9ca3" dashed>Taxminiy (MAC jadvalidan)</Key>
      </div>
      {open && <NodeModal node={open} links={links.filter((l) => l.a === open.id || l.b === open.id)} nodes={nodes} onClose={() => setOpen(null)} />}
    </Card>
  );
}

const cut = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

function Key({ color, dashed, children }: { color: string; dashed?: boolean; children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width={22} height={4} aria-hidden><line x1={0} x2={22} y1={2} y2={2} stroke={color} strokeWidth={2} strokeDasharray={dashed ? "5 4" : undefined} /></svg>
      {children}
    </span>
  );
}

/** The point where the line from the centre of a box leaves the box. */
function edge(from: Point, to: Point): Point {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const k = Math.min(dx ? NODE.w / 2 / Math.abs(dx) : Infinity, dy ? NODE.h / 2 / Math.abs(dy) : Infinity, 1);
  return { x: from.x + dx * k, y: from.y + dy * k };
}

function Cable({ link: l, a, b, shift }: { link: MapLink; a: Point; b: Point; shift: number }) {
  const sideways = Math.abs(a.x - b.x) > Math.abs(a.y - b.y) * 2;
  const move = (p: Point): Point => ({ x: p.x + NODE.w / 2 + (sideways ? 0 : shift), y: p.y + NODE.h / 2 + (sideways ? shift / 2 : 0) });
  const from = edge(move(a), move(b));
  const to = edge(move(b), move(a));
  const near = (p: Point, q: Point): Point => {
    const length = Math.hypot(q.x - p.x, q.y - p.y) || 1;
    const step = Math.min(18, length / 3);
    return { x: p.x + ((q.x - p.x) / length) * step, y: p.y + ((q.y - p.y) / length) * step + 3 };
  };
  const label = (p: Point, text: string | null) => text && (
    <text x={p.x} y={p.y} fontSize={10} textAnchor="middle" fill="#33474f" stroke="#ffffff" strokeWidth={3} paintOrder="stroke" className="font-mono">{shortPort(text)}</text>
  );
  return (
    <g>
      <line x1={from.x} y1={from.y} x2={to.x} y2={to.y} stroke={lineColor(l)} strokeWidth={2} strokeDasharray={l.protocols.includes("mac") ? "5 4" : undefined} />
      {label(near(from, to), l.a_port)}
      {label(near(to, from), l.b_port)}
    </g>
  );
}

function NodeModal({ node, links, nodes, onClose }: { node: MapNode; links: MapLink[]; nodes: MapNode[]; onClose: () => void }) {
  return (
    <Modal open onClose={onClose} title={node.name} footer={node.device_id && <Link className="text-sm font-medium text-blue-600 hover:underline" href={`/devices/${node.device_id}`}>Switch sahifasini ochish</Link>}>
      <KV items={[["IP", node.ip], ["Holat", node.managed ? <StatusBadge key="s" value={node.status} /> : "Ro'yxatda yo'q"], ["Model", [node.vendor, node.model].filter(Boolean).join(" ")], ...(node.managed ? [["Ulangan qurilmalar", node.endpoints] as [string, number]] : [])]} />
      {!node.managed && <p className="mt-3 text-sm text-slate-600">Bu qurilma dasturga qo&apos;shilmagan. Uni qo&apos;shni switch LLDP yoki CDP orqali ko&apos;rgan.</p>}
      {links.length > 0 && <LinkTable nodes={nodes} links={links} bare />}
    </Modal>
  );
}

function LinkTable({ nodes, links, bare }: { nodes: MapNode[]; links: MapLink[]; bare?: boolean }) {
  const name = new Map(nodes.map((n) => [n.id, n.name]));
  const table = (
    <Table>
      <thead><tr><Th>Bir uchi</Th><Th>Ikkinchi uchi</Th><Th>Holat</Th><Th>Manba</Th></tr></thead>
      <tbody>
        {links.map((l) => (
          <tr key={`${l.a}${l.a_port}${l.b}${l.b_port}`}>
            <Td>{name.get(l.a)} <span className="font-mono text-xs text-slate-500">{l.a_port ? shortPort(l.a_port) : ""}</span></Td>
            <Td>{name.get(l.b)} <span className="font-mono text-xs text-slate-500">{l.b_port ? shortPort(l.b_port) : ""}</span></Td>
            <Td><span className={cn(l.up === false ? "text-red-700" : l.up ? "text-emerald-700" : "text-slate-500")}>{l.up === false ? "Uzilgan" : l.up ? "Ulangan" : "Noma'lum"}</span></Td>
            <Td className="text-xs">{l.protocols.map((p) => PROTOCOL[p] ?? p).join(", ")}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
  return bare ? <div className="mt-4">{table}</div> : <Card title="Bog'lanishlar" className="mt-5" bodyClassName="p-0">{table}</Card>;
}
