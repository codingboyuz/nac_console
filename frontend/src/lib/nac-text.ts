type Tone = "green" | "amber" | "red" | "slate";

/** Outcome codes of backend/app/services/nac_enforcer.py and domain/nac/port_policy.py. */
const STATES: Record<string, { label: string; tone: Tone; help: string }> = {
  ok: { label: "VLAN'da", tone: "green", help: "Port kerakli VLAN'da." },
  error: { label: "Xato", tone: "red", help: "Switch buyruqni bajarmadi. Dastur keyinroq o'zi qayta urinadi; hozir urinish uchun Switchlar bo'limida \"Hozir tekshirish\" ni bosing." },
  trunk_port: { label: "Trunk port", tone: "amber", help: "Port trunk rejimida. NAC trunk portlarga tegmaydi." },
  radius_port: { label: "RADIUS port", tone: "slate", help: "Portda 802.1X yoki MAB yoqilgan: VLAN'ni RADIUS javobi beradi." },
  controller_port: { label: "Server porti", tone: "slate", help: "Bu portda NAC Console serverining o'zi. Aloqa uzilmasligi uchun tegilmaydi." },
  excluded_port: { label: "Istisno port", tone: "slate", help: "Port switch sozlamalarida istisno qilingan yoki boshqaruv porti." },
  too_many_moves: { label: "Tez-tez o'zgardi", tone: "amber", help: "Port 10 daqiqada 6 marta ko'chirildi. Dastur biroz kutadi." },
  vlan_missing: { label: "VLAN yo'q", tone: "red", help: "Bu VLAN switchda yo'q va uni yaratishga ruxsat berilmagan (Switchlar bo'limi)." },
  was_connected_before: { label: "Oldindan ulangan", tone: "slate", help: "Izolyatsiya yoqilishidan oldin ulangan: ishlab turgan qurilma uzib qo'yilmaydi." },
  several_devices: { label: "Portda bir nechta", tone: "amber", help: "Portda bir nechta qurilma bor va ularga turli VLAN kerak. Port bitta VLAN'da bo'ladi, shuning uchun tegilmaydi." },
  no_isolation_vlan: { label: "Izolyatsiya VLAN yo'q", tone: "amber", help: "Bloklangan qurilmani ko'chirish uchun switch sozlamasida izolyatsiya VLAN'ini tanlang." },
};

export const enforceState = (state?: string | null) => (state ? STATES[state] : undefined);

/** Reasons of the profiler (backend/app/domain/nac/profiling.py) in the language of the console. */
export function reasonText(reason: string): string {
  return reason
    .replace(/^OUI (\S+) -> /, "MAC boshi $1: ")
    .replace(/^open port (.*)$/, "ochiq port: $1")
    .replace(/^SSH banner/, "SSH javobi")
    .replace(/^randomized \(locally administered\) MAC$/, "tasodifiy MAC (telefon yoki virtual qurilma)")
    .replace(/^DHCP option 55 matches/, "DHCP so'rovi (option 55):")
    .replace(/^vendor class/, "DHCP vendor class")
    .replace(/^LLDP system/, "LLDP nomi");
}

/** GigabitEthernet0/1 -> Gi0/1, as printed on the front of a switch. */
export const shortPort = (name: string) =>
  name
    .replace(/^GigabitEthernet/, "Gi")
    .replace(/^XGigabitEthernet/, "XGE")
    .replace(/^TenGigabitEthernet/, "Te")
    .replace(/^TwentyFiveGigE/, "Twe")
    .replace(/^HundredGigE/, "Hu")
    .replace(/^FastEthernet/, "Fa")
    .replace(/^Ethernet/, "Eth");

/** A cell for a spreadsheet: names come from the network, so they must not turn into formulas. */
const cell = (value: unknown) => {
  const text = String(value ?? "");
  return `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replaceAll('"', '""')}"`;
};

export function downloadCsv(filename: string, header: string[], rows: unknown[][]) {
  const text = [header, ...rows].map((r) => r.map(cell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
