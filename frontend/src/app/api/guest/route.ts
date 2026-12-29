import { BACKEND_URL, forwardHeaders, problem } from "@/lib/server/backend";

/** Public: the backend recognises the guest by the address the request came from. */
async function handle(req: Request) {
  const body = req.method === "POST" ? await req.text() : undefined;
  if (body && body.length > 1000) return problem(413, "Too Large", "request is too large");
  try {
    const r = await fetch(`${BACKEND_URL}/api/v1/guest`, { method: req.method, headers: forwardHeaders(req), body, cache: "no-store" });
    const headers = new Headers({ "content-type": r.headers.get("content-type") ?? "application/json" });
    const retry = r.headers.get("retry-after");
    if (retry) headers.set("retry-after", retry);
    return new Response(r.body, { status: r.status, headers });
  } catch {
    return problem(503, "Backend Unavailable", "backend is not reachable");
  }
}

export { handle as GET, handle as POST };
