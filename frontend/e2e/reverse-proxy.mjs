// What nginx does on a server: one address for the console and the backend's WebSockets.
import http from "node:http";

const { PROXY_PORT, NEXT_PORT, API_PORT } = process.env;
const forward = (req, port) => http.request({ host: "127.0.0.1", port, method: req.method, path: req.url, headers: req.headers });

const server = http.createServer((req, res) => {
  const upstream = forward(req, NEXT_PORT);
  upstream.on("response", (r) => {
    res.writeHead(r.statusCode, r.headers);
    r.pipe(res);
  });
  upstream.on("error", () => (res.headersSent ? res.destroy() : res.writeHead(502).end()));
  res.on("close", () => upstream.destroy());
  req.pipe(upstream);
});

server.on("upgrade", (req, socket, head) => {
  if (!req.url.startsWith("/api/v1/ws/")) return socket.destroy();
  const upstream = forward(req, API_PORT);
  upstream.on("upgrade", (r, backend, rest) => {
    const headers = r.rawHeaders.reduce((all, v, i) => all + (i % 2 ? `: ${v}\r\n` : v), "");
    socket.write(`HTTP/1.1 101 Switching Protocols\r\n${headers}\r\n`);
    if (rest.length) socket.write(rest);
    if (head.length) backend.write(head);
    backend.on("error", () => socket.destroy());
    backend.pipe(socket).pipe(backend);
  });
  upstream.on("response", () => socket.destroy());
  upstream.on("error", () => socket.destroy());
  socket.on("error", () => upstream.destroy());
  upstream.end();
});

server.listen(Number(PROXY_PORT), "127.0.0.1");
