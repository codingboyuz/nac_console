"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { cn } from "@/lib/format";
import type { Device, Interface } from "@/lib/types";

/** Sockets on the front: physical ports only, not VLAN, loopback or aggregate interfaces. */
const PHYSICAL = /^(?:XGigabit|TenGigabit|TwentyFiveGig|FortyGig|HundredGig|GigabitE|Gigabit|FastEthernet|Ethernet|Eth|MultiGE|25GE|40GE|100GE|10GE|GE|gi|te|fa)[a-zA-Z]*\s*\d/i;

export const isPhysical = (name: string) => PHYSICAL.test(name) && !name.includes(".") && !/^(MEth|NULL)/i.test(name);

type State = "up" | "down" | "off" | "stale";
const STATE_TEXT: Record<State, string> = {
  up: "ulangan",
  down: "ulanmagan",
  off: "o'chirib qo'yilgan",
  stale: "switch bilan aloqa yo'q",
};

function stateOf(i: Interface, reachable: boolean): State {
  if (!reachable) return "stale";
  if (i.admin_up === false) return "off";
  return i.oper_up ? "up" : "down";
}

export function useInterfaces(device: Pick<Device, "id">, enabled = true) {
  return useQuery({
    queryKey: ["interfaces", device.id, "stored"],
    queryFn: () => api.get<Interface[]>(`/devices/${device.id}/interfaces`),
    enabled,
    staleTime: 60_000,
  });
}

/**
 * The switch as it looks in the rack. Ports are numbered down each column (1 above 2), and the
 * LEDs follow live updates: green link, dark no link, amber switched off by an administrator.
 */
export function PortPanel({ device, onPick, className }: { device: Device; onPick?: (name: string) => void; className?: string }) {
  const { data } = useInterfaces(device);
  const ports = (data ?? []).filter((i) => isPhysical(i.name));
  if (!ports.length) return null;
  const reachable = device.status !== "UNREACHABLE" && device.status !== "OFFLINE";
  const up = ports.filter((p) => stateOf(p, reachable) === "up").length;
  const columns: Interface[][] = [];
  for (let i = 0; i < ports.length; i += 2) columns.push(ports.slice(i, i + 2));

  return (
    <div className={cn("chassis flex items-center gap-4 rounded-md px-3 py-2.5", ports.length > 28 && "dense", className)}>
      <div className="min-w-0 flex-1 overflow-x-auto py-0.5">
        <ul className="flex w-max gap-(--port-gap)" aria-label={`${device.hostname} portlari`}>
          {columns.map((col, c) => (
            // Real panels group sockets in blocks; a gap every six columns keeps them countable.
            <li key={col[0].name} className={cn("flex flex-col gap-1", c > 0 && c % 6 === 0 && "ml-2")}>
              {col.map((p, row) => {
                const state = stateOf(p, reachable);
                const label = `${p.name}: ${STATE_TEXT[state]}${p.pvid ? `, VLAN ${p.pvid}` : ""}${p.description ? `, ${p.description}` : ""}`;
                const cls = cn("port block", row === 0 && "top");
                return onPick ? (
                  <button key={p.name} type="button" className={cls} data-state={state} title={label} aria-label={label} onClick={() => onPick(p.name)}>
                    <span className="led" />
                  </button>
                ) : (
                  <span key={p.name} className={cls} data-state={state} title={label} role="img" aria-label={label}>
                    <span className="led" />
                  </span>
                );
              })}
            </li>
          ))}
        </ul>
      </div>
      <div className="shrink-0 text-right text-xs leading-tight text-petrol-100">
        <span className="block text-base font-semibold tabular-nums text-white">
          {reachable ? up : "—"}/{ports.length}
        </span>
        ulangan
      </div>
    </div>
  );
}

export function PortLegend() {
  const items: [State, string][] = [
    ["up", "Ulangan"],
    ["down", "Ulanmagan"],
    ["off", "O'chirib qo'yilgan"],
  ];
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
      {items.map(([s, text]) => (
        <span key={s} className="inline-flex items-center gap-1.5">
          <span className={cn("h-1.5 w-2.5 rounded-[1px]", s === "up" ? "bg-[#1e9e5a]" : s === "off" ? "bg-[#e0a100]" : "bg-slate-400")} />
          {text}
        </span>
      ))}
    </div>
  );
}

