/** Names of the fields as the forms show them; a field that is not here keeps its API name. */
const FIELDS: Record<string, string> = {
  hostname: "Hostname",
  mgmt_ip: "Boshqaruv IP",
  platform: "Platforma",
  protocol: "Protokol",
  port: "Port",
  timeout: "Timeout",
  model: "Model",
  site: "Sayt",
  credential_id: "CLI credential",
  snmp_credential_id: "SNMP credential",
  snmp_port: "SNMP port",
  mgmt_interface: "Boshqaruv interfeysi",
  mgmt_vlan: "Boshqaruv VLAN",
  uplink_interfaces: "Uplink portlar",
  group_id: "Guruh",
  tags: "Teglar",
  description: "Tavsif",
  name: "Nomi",
  username: "Foydalanuvchi nomi",
  password: "Parol",
  mac: "MAC manzil",
  vlan_id: "VLAN",
};

const REASONS: [RegExp, string][] = [
  [/^Field required$/, "to'ldirilishi shart"],
  [/^String should match pattern/, "noto'g'ri belgi bor (bo'sh joy bo'lmasin, faqat lotin harflari, raqam, nuqta, _ va -)"],
  [/^String should have at least (\d+)/, "kamida $1 ta belgi bo'lishi kerak"],
  [/^String should have at most (\d+)/, "ko'pi bilan $1 ta belgi bo'lishi mumkin"],
  [/^Input should be greater than or equal to (\d+)/, "eng kami $1"],
  [/^Input should be less than or equal to (\d+)/, "eng ko'pi $1"],
  [/^value is not a valid IPv4 or IPv6 address/, "IP manzil noto'g'ri"],
  [/^Value error, invalid interface name: (.*)$/, "port nomi noto'g'ri: $1 (masalan: Gi0/1)"],
  [/^Value error, unknown interface type: (.*)$/, "port turi noma'lum: $1 (masalan: Gi0/1)"],
  [/^Value error, invalid tag: (.*)$/, "teg noto'g'ri: $1"],
];

function reason(msg: string): string {
  for (const [pattern, text] of REASONS) {
    const match = pattern.exec(msg);
    if (match) return text.replace("$1", match[1] ?? "");
  }
  return msg.replace(/^Value error, /, "");
}

/** "Boshqaruv IP: IP manzil noto'g'ri; ..." from the error list of the API, or null without one. */
export function validationText(details: unknown): string | null {
  if (!Array.isArray(details)) return null;
  const lines = details.flatMap((d: { loc?: unknown; msg?: unknown } | null) => {
    if (!d || !Array.isArray(d.loc) || typeof d.msg !== "string") return [];
    const [first, ...rest] = d.loc.slice(1).map(String); // the first item is "body", "query" or "path"
    const text = reason(d.msg);
    return [first ? `${[FIELDS[first] ?? first, ...rest].join(".")}: ${text}` : text];
  });
  return lines.length ? [...new Set(lines)].join("; ") : null;
}
