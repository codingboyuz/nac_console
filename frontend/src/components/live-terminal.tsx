"use client";

import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { Maximize2, Minimize2, Minus, Plus, Power, RotateCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Alert, Badge, Button } from "@/components/ui";
import { wsUrl } from "@/hooks/use-ws";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/format";
import type { Device } from "@/lib/types";

type State = "connecting" | "open" | "closed";
type Control = { type: "ready" | "end" | "error"; reason?: string; message?: string };

const STATE = {
  connecting: { text: "Ulanmoqda...", tone: "amber" },
  open: { text: "Ulangan", tone: "green" },
  closed: { text: "Uzilgan", tone: "slate" },
} as const;

const END: Record<string, string> = {
  closed: "Switch sessiyani yopdi.",
  idle: "Uzoq vaqt hech narsa yozilmagani uchun sessiya yopildi.",
  revoked: "Hisobingiz huquqlari o'zgargani uchun sessiya yopildi.",
};
const REFUSED: Record<number, string> = {
  4401: "Panelga qayta kiring.",
  4403: "Jonli terminal uchun ruxsatingiz yo'q.",
};
const FONT_KEY = "nac-terminal-font";

function storedFont(): number {
  try {
    const size = Number(localStorage.getItem(FONT_KEY));
    return size >= 9 && size <= 24 ? size : 14;
  } catch {
    return 14;
  }
}

/** An SSH session with the switch: every key goes there and its screen comes back, as in PuTTY. */
export default function LiveTerminal({ device }: { device: Device }) {
  const box = useRef<HTMLDivElement>(null);
  const term = useRef<Terminal | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const refit = useRef<() => void>(() => {});
  const [state, setState] = useState<State>("connecting");
  const [session, setSession] = useState(0);
  const [wide, setWide] = useState(false);
  const [font, setFont] = useState(storedFont);

  useEffect(() => {
    const t = new Terminal({
      cursorBlink: true,
      fontFamily: "Consolas, 'Cascadia Mono', 'DejaVu Sans Mono', monospace",
      fontSize: storedFont(),
      scrollback: 10_000,
      theme: { background: "#0d1117", foreground: "#e2e8f0", cursor: "#38bdf8", selectionBackground: "#33507a" },
    });
    const fit = new FitAddon();
    t.loadAddon(fit);
    t.open(box.current!);
    // Ctrl+C copies while something is selected and interrupts otherwise; Ctrl+V pastes.
    t.attachCustomKeyEventHandler((e) => {
      const key = e.key.toLowerCase();
      if (!e.ctrlKey || e.altKey) return true;
      return !(key === "v" || (key === "c" && t.hasSelection()));
    });
    refit.current = () => {
      if (box.current?.clientWidth) fit.fit();
    };
    refit.current();
    const observer = new ResizeObserver(() => refit.current());
    observer.observe(box.current!);
    term.current = t;
    return () => {
      observer.disconnect();
      t.dispose();
      term.current = null;
    };
  }, []);

  useEffect(() => {
    const t = term.current!;
    let stopped = false;
    let ws: WebSocket | null = null;
    let explained = false;
    const say = (text: string) => t.write(`\r\n\x1b[33m${text}\x1b[0m\r\n`);
    const send = (message: object) => {
      if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message));
    };
    const input = t.onData((data) => {
      // A long paste goes in parts; the server refuses larger ones.
      for (let i = 0; i < data.length; i += 16_000) send({ type: "input", data: data.slice(i, i + 16_000) });
    });
    const resize = t.onResize(({ cols, rows }) => send({ type: "resize", cols, rows }));

    async function connect() {
      try {
        const { ticket } = await api.post<{ ticket: string }>("/auth/ws-ticket");
        if (stopped) return;
        ws = new WebSocket(wsUrl(`/api/v1/ws/devices/${device.id}/terminal`));
        ws.binaryType = "arraybuffer";
        socket.current = ws;
        ws.onopen = () => {
          send({ type: "auth", ticket });
          send({ type: "open", cols: t.cols, rows: t.rows });
        };
        ws.onmessage = (e) => {
          if (stopped) return;
          if (e.data instanceof ArrayBuffer) return t.write(new Uint8Array(e.data));
          const message = JSON.parse(e.data as string) as Control;
          if (message.type === "ready") {
            setState("open");
            send({ type: "resize", cols: t.cols, rows: t.rows });
            t.focus();
          } else {
            explained = true;
            say(message.message ?? END[message.reason ?? ""] ?? "Sessiya tugadi.");
          }
        };
        ws.onclose = (e) => {
          if (stopped) return;
          if (!explained) say(REFUSED[e.code] ?? "Sessiya uzildi.");
          setState("closed");
        };
      } catch (e) {
        if (stopped) return;
        say(errorMessage(e));
        setState("closed");
      }
    }
    connect();
    return () => {
      stopped = true;
      input.dispose();
      resize.dispose();
      ws?.close();
    };
  }, [device.id, session]);

  useEffect(() => {
    if (!wide) return;
    const { overflow } = document.body.style;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = overflow;
    };
  }, [wide]);

  const zoom = (step: number) => {
    const size = Math.max(9, Math.min(24, font + step));
    setFont(size);
    term.current!.options.fontSize = size;
    refit.current();
    try {
      localStorage.setItem(FONT_KEY, String(size));
    } catch {
      /* the size is only not remembered */
    }
  };
  const reconnect = () => {
    term.current?.reset();
    setState("connecting");
    setSession((n) => n + 1);
  };

  return (
    <div className="space-y-3">
      <Alert tone="warn">
        Buyruqlar switchga to&apos;g&apos;ridan-to&apos;g&apos;ri boradi: panel xavfli buyruqni to&apos;xtatmaydi va tasdiq so&apos;ramaydi. Sessiya
        va buyruqlar auditga yoziladi.
      </Alert>
      <div className={cn("flex flex-col overflow-hidden bg-[#0d1117]", wide ? "fixed inset-0 z-50" : "h-[65vh] rounded-lg border border-slate-200")}>
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white px-3 py-2">
          <span className="font-mono text-sm text-slate-700">{device.hostname}</span>
          <Badge tone={STATE[state].tone} dot>
            {STATE[state].text}
          </Badge>
          <div className="ml-auto flex gap-1.5">
            <Button size="sm" variant="secondary" aria-label="Shriftni kichraytirish" onClick={() => zoom(-1)}>
              <Minus className="h-3.5 w-3.5" />
            </Button>
            <Button size="sm" variant="secondary" aria-label="Shriftni kattalashtirish" onClick={() => zoom(1)}>
              <Plus className="h-3.5 w-3.5" />
            </Button>
            <Button size="sm" variant="secondary" aria-label={wide ? "Kichraytirish" : "To'liq ekran"} onClick={() => setWide(!wide)}>
              {wide ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            </Button>
            {state === "closed" ? (
              <Button size="sm" onClick={reconnect}>
                <RotateCw className="h-3.5 w-3.5" /> Qayta ulanish
              </Button>
            ) : (
              <Button size="sm" variant="secondary" onClick={() => socket.current?.close()}>
                <Power className="h-3.5 w-3.5" /> Uzish
              </Button>
            )}
          </div>
        </div>
        <div className="min-h-0 flex-1 p-2">
          <div ref={box} className="h-full w-full" data-testid="live-terminal" />
        </div>
      </div>
    </div>
  );
}
