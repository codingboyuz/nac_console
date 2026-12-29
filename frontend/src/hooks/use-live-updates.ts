"use client";

import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";
import { toast } from "sonner";
import { useBackendSocket } from "./use-ws";

type LiveMessage = {
  type: string;
  device_id?: string | null;
  severity?: string;
  state?: string;
  message?: string;
  alert_id?: string;
  suppressed?: boolean;
};

const DEVICE: QueryKey[] = [["topology"], ["devices"], ["dash", "devices"], ["counts", "/devices"]];
const ALERTS: QueryKey[] = [["alerts"], ["dash", "alerts"], ["counts", "/alerts"], ["shell", "firing"]];
const NAC_DEVICES: QueryKey[] = [["nac-devices"], ["switch-ports"], ["endpoints"]];
const NAC: QueryKey[] = [["sessions"], ["endpoints"], ["dash", "sessions"], ["dash", "ep"], ["dash", "ep-q"]];

function staleKeys(m: LiveMessage): QueryKey[] {
  switch (m.type) {
    case "device_online":
    case "device_offline":
      return DEVICE;
    case "alert":
      return ALERTS;
    case "interfaces_changed":
      return [["interfaces", m.device_id], ["switch-ports"], ["topology"]];
    case "nac_devices_changed":
      return [...NAC_DEVICES, ["nac-guests"], ["nac-guest-codes"]];
    case "config_changed":
      return [["interfaces", m.device_id], ["vlans", m.device_id]];
    case "endpoint_authorized":
      return NAC;
    default:
      return [];
  }
}

/**
 * One WebSocket per tab that tells which data went stale, so pages show a change at once instead
 * of at their next refetch (which stays as the fallback). Returns whether the socket is up.
 */
export function useLiveUpdates(): boolean {
  const qc = useQueryClient();
  const pending = useRef(new Map<string, QueryKey>());
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const lastFlush = useRef(0);

  // The first change is shown immediately; a burst is merged into one refetch per second, which
  // keeps a morning rush of logins below the API rate limit.
  const invalidate = useCallback(
    (keys: QueryKey[], gap = 1000) => {
      for (const key of keys) pending.current.set(JSON.stringify(key), key);
      if (timer.current !== undefined || !pending.current.size) return;
      const wait = Math.max(50, lastFlush.current + gap - Date.now());
      timer.current = setTimeout(() => {
        timer.current = undefined;
        lastFlush.current = Date.now();
        const batch = [...pending.current.values()];
        pending.current.clear();
        for (const queryKey of batch) qc.invalidateQueries({ queryKey });
      }, wait);
    },
    [qc],
  );
  useEffect(() => () => clearTimeout(timer.current), []);

  const connected = useBackendSocket<LiveMessage>("/ws/live", (m) => {
    invalidate(staleKeys(m), m.type === "endpoint_authorized" ? 5000 : 1000);
    if (m.type !== "alert" || m.suppressed || m.severity === "info") return;
    if (m.state === "FIRING") toast.error(m.message, { id: m.alert_id, duration: 10_000 });
    else if (m.state === "RESOLVED") toast.success(`Tiklandi: ${m.message}`, { id: m.alert_id });
  });

  // Whatever happened while the socket was down was missed.
  useEffect(() => {
    if (connected) invalidate([...DEVICE, ...ALERTS, ...NAC_DEVICES, ["interfaces"]]);
  }, [connected, invalidate]);

  return connected;
}
