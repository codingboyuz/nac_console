import { Apple, Box, Cctv, CircleHelp, Cpu, Monitor, Network, Phone, Printer, Smartphone, Wifi } from "lucide-react";
import { createElement } from "react";
import { cn } from "@/lib/format";

type Known = { os?: string | null; device_type?: string | null };

const Windows = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden className={className}>
    <path d="M3 3h8.4v8.4H3zM12.6 3H21v8.4h-8.4zM3 12.6h8.4V21H3zM12.6 12.6H21V21h-8.4z" />
  </svg>
);

const Linux = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden className={className}>
    <path d="M8.5 7.5a3.5 3.5 0 0 1 7 0c0 3 3.5 5.2 3.5 9.2 0 2.6-3 4.3-7 4.3s-7-1.7-7-4.3c0-4 3.5-6.2 3.5-9.2z" />
    <path d="M10.6 7.6v.01M13.4 7.6v.01M10.8 10.4l1.2.9 1.2-.9" />
  </svg>
);

const Android = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden className={className}>
    <path d="M4 17a8 8 0 0 1 16 0zM7.5 6l1.7 3M16.5 6l-1.7 3M9 13.6v.01M15 13.6v.01" />
  </svg>
);

const TYPE_TEXT: Record<string, string> = {
  workstation: "Kompyuter",
  mobile: "Telefon yoki planshet",
  phone: "IP telefon",
  "voip-phone": "IP telefon",
  printer: "Printer",
  camera: "Kamera",
  switch: "Switch",
  network: "Tarmoq qurilmasi",
  "access-point": "Wi-Fi nuqtasi",
  iot: "Aqlli qurilma",
  "virtual-machine": "Virtual mashina",
};

function iconOf({ os, device_type: type }: Known) {
  const system = (os ?? "").toLowerCase();
  if (type === "printer") return Printer;
  if (type === "camera") return Cctv;
  if (type === "phone" || type === "voip-phone") return Phone;
  if (type === "access-point") return Wifi;
  if (type === "switch" || type === "network") return Network;
  if (system.includes("windows")) return Windows;
  if (system.includes("android")) return Android;
  if (/ios|mac|apple/.test(system) && !system.includes("cisco")) return Apple;
  if (/linux|ubuntu|debian/.test(system)) return Linux;
  if (type === "mobile") return Smartphone;
  if (type === "iot") return Cpu;
  if (type === "workstation") return Monitor;
  if (type === "virtual-machine") return Box;
  return CircleHelp;
}

/** What the device is, in words: "Windows, Kompyuter". */
export function deviceText(d: Known): string {
  const parts = [d.os, d.device_type && (TYPE_TEXT[d.device_type] ?? d.device_type)].filter(Boolean);
  return parts.length ? parts.join(", ") : "Noma'lum qurilma";
}

export const DEVICE_TYPES = Object.entries(TYPE_TEXT).filter(([id]) => id !== "voip-phone");

export function DeviceIcon({ device, className }: { device: Known; className?: string }) {
  const icon = iconOf(device);
  const text = deviceText(device);
  return (
    <span role="img" aria-label={text} title={text} className="inline-flex shrink-0">
      {createElement(icon, { className: cn("h-5 w-5", icon === CircleHelp && "text-slate-400", className) })}
    </span>
  );
}
