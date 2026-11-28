// Apakah komputer ini mengantar respons besar lewat localhost? Tidak memakai kode aplikasi.
//   node loopback_check.mjs
// Lihat OPS-12 di ../../BACKLOG.md.
import http from "node:http";

const SIZES = [32_000, 300_000];
const ATTEMPTS = 30;

const server = http.createServer((req, res) => {
  const size = Number(req.url.slice(1));
  res.writeHead(200, { "Content-Length": size });
  res.end("x".repeat(size));
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));

function fetchOnce(size) {
  return new Promise((resolve) => {
    const options = { host: "127.0.0.1", port: server.address().port, path: `/${size}`, agent: false };
    const request = http.get(options, (res) => {
      let received = 0;
      res.on("data", (chunk) => (received += chunk.length));
      res.on("end", () => resolve(received === size));
      res.on("error", () => resolve(false));
    });
    request.setTimeout(3000, () => request.destroy(new Error("timeout")));
    request.on("error", () => resolve(false));
  });
}

let stalled = 0;
for (const size of SIZES) {
  let failed = 0;
  for (let i = 0; i < ATTEMPTS; i++) if (!(await fetchOnce(size))) failed++;
  console.log(`respons ${size / 1000} KB: ${failed} dari ${ATTEMPTS} gagal`);
  stalled += failed;
}
server.closeAllConnections();
server.close();
console.log(stalled ? "BERMASALAH: ada respons yang tidak sampai." : "Baik: semua respons sampai.");
process.exit(stalled ? 1 : 0);
