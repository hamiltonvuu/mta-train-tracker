"""A local web page with the emulated board on top and a separate debug pane below it."""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_PAGE = """<!doctype html>
<meta charset="utf-8"><title>MTA sign BOARD_NAME</title>
<style>
  body { background: #111; color: #ddd; font: 14px ui-monospace, monospace; margin: 20px; }
  iframe { width: BOARD_Wpx; height: 660px; border: 0; background: #000; display: block; }
  #debug { box-sizing: border-box; width: BOARD_Wpx; margin-top: 20px; padding: 16px 20px; background: #1c1c1c; border: 1px solid #333; }
  h2 { font-size: 13px; color: #888; margin: 0 0 10px; }
  h3 { font-size: 14px; margin: 18px 0 0; }
  table { border-collapse: collapse; margin-top: 4px; width: 100%; }
  th, td { text-align: left; padding: 5px 12px 5px 0; border-top: 1px solid #333; }
  th { color: #888; font-weight: normal; border: 0; }
  .ok { color: #4c6; } .bad { color: #f55; }
</style>
<iframe src="EMULATOR_URL"></iframe>
<div id="debug"><h2>DEBUG (not part of the board)</h2><div id="top"></div><div id="tables"></div></div>
<script>
function row(tag, values, cls) {
  const tr = document.createElement("tr");
  tr.className = cls || "";
  for (const v of values) tr.appendChild(document.createElement(tag)).textContent = v;
  return tr;
}
function table({title, columns, rows}) {
  const box = document.createElement("div"), h = document.createElement("h3"), t = document.createElement("table");
  h.textContent = title;
  t.append(row("th", columns), ...rows.map(r => row("td", r.cells, r.ok ? "ok" : "bad")));
  box.append(h, t);
  return box;
}
async function update() {
  const top = document.getElementById("top");
  try {
    const d = await (await fetch("/stats")).json();
    top.className = "";
    top.textContent = d.summary;
    document.getElementById("tables").replaceChildren(...d.tables.map(table));
  } catch { top.className = "bad"; top.textContent = "sign.py is not running"; }
}
update(); setInterval(update, 500);
</script>
"""


def serve(
    stats: Callable[[], dict], port: int, board_url: str, board_name: str, board_px: int
) -> ThreadingHTTPServer:
    """Serve the page in the background, on this computer only."""
    page = (
        _PAGE.replace("EMULATOR_URL", board_url)
        .replace("BOARD_NAME", board_name)
        .replace("BOARD_W", str(board_px + 20))
        .encode()
    )

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/":
                body, kind = page, "text/html; charset=utf-8"
            elif self.path == "/stats":
                body, kind = json.dumps(stats()).encode(), "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass  # polled twice a second

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
