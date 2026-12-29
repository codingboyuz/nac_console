import type { MapLink, MapNode } from "@/lib/types";

export type Point = { x: number; y: number };
export const NODE = { w: 168, h: 60 };
const GAP = { x: 32, y: 84 };

/**
 * Rows from the core down: the managed switch with the most links on top, its neighbours below it.
 * Separate parts of the network stand side by side, switches without any known link at the end.
 */
export function layout(nodes: MapNode[], links: MapLink[]): Map<string, Point> {
  const near = new Map<string, Set<string>>(nodes.map((n) => [n.id, new Set()]));
  for (const l of links) {
    near.get(l.a)?.add(l.b);
    near.get(l.b)?.add(l.a);
  }
  const degree = (n: MapNode) => near.get(n.id)!.size;
  const order = [...nodes].sort((a, b) => Number(b.managed) - Number(a.managed) || degree(b) - degree(a) || a.name.localeCompare(b.name, "en", { numeric: true }));
  const rank = new Map(order.map((n, i) => [n.id, i]));
  const placed = new Map<string, Point>();
  let left = 0;
  for (const root of order.filter((n) => degree(n))) {
    if (placed.has(root.id)) continue;
    // A tree over the links; each subtree gets the width of its leaves, so lines rarely cross.
    const children = new Map<string, string[]>();
    const seen = new Set([root.id]);
    const queue = [root.id];
    for (const id of queue) {
      const next = [...near.get(id)!].filter((x) => near.has(x) && !seen.has(x)).sort((a, b) => rank.get(a)! - rank.get(b)!);
      next.forEach((x) => seen.add(x));
      children.set(id, next);
      queue.push(...next);
    }
    const put = (id: string, depth: number, from: number): number => {
      let at = from;
      for (const child of children.get(id)!) at = put(child, depth + 1, at);
      const to = Math.max(at, from + NODE.w + GAP.x);
      placed.set(id, { x: (from + to - GAP.x - NODE.w) / 2, y: depth * (NODE.h + GAP.y) });
      return to;
    };
    left = put(root.id, 0, left) + GAP.x;
  }
  const bottom = Math.max(-GAP.y, ...[...placed.values()].map((p) => p.y + NODE.h));
  order.filter((n) => !degree(n)).forEach((n, i) => placed.set(n.id, { x: (i % 6) * (NODE.w + GAP.x), y: bottom + GAP.y + Math.floor(i / 6) * (NODE.h + GAP.x) }));
  return placed;
}
