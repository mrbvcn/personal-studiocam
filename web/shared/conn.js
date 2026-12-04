// Connessione al server + calcolo del tempo dai timestamp (nessuna deriva)
const Conn = {
  offset: 0, state: null, stream: null, ws: null, oncmd: null, onbin: null,
  connect(role, onState, onStatus) {
    const go = () => {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?role=${role}`);
      ws.onopen = () => onStatus && onStatus(true);
      ws.onmessage = e => {
        if (typeof e.data !== "string") return Conn.onbin && Conn.onbin(e.data);  // anteprima (JPEG) dal server
        const m = JSON.parse(e.data);
        if (m.cmd) return Conn.oncmd && Conn.oncmd(m.cmd);  // comandi dalla regia (start/stop diretta)
        Conn.offset = m.now - Date.now(); Conn.state = m.state; Conn.stream = m.stream || null; onState(m.state, m);
      };
      ws.onclose = () => { onStatus && onStatus(false); setTimeout(go, 1000); };
      Conn.ws = ws;
    };
    go();
  },
  send(ev) { if (Conn.ws && Conn.ws.readyState === 1) Conn.ws.send(JSON.stringify(ev)); },
  left() {
    const s = Conn.state; if (!s) return 0;
    return s.running ? Math.max(0, s.remaining - (Date.now() + Conn.offset - s.started)) : s.remaining;
  },
  fmt(ms) {  // sotto il minuto: secondi e decimi
    if (ms < 60000) { const t = Math.floor(ms / 100); return `${Math.floor(t / 10)}.${t % 10}`; }
    const s = Math.ceil(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  },
  PERIODS: ["1QT", "2QT", "3QT", "4QT", ...[..."123456789"].map(n => n + "OT")],
};
