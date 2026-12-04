// Sovraimpressione disegnata su canvas (sfondo trasparente): tabellino con cronometro + watermark.
const BONUS_AT = 4;  // falli di squadra nel periodo da cui si mostra BONUS
const Overlay = {
  ver: 0, img: null,
  draw(c, W, H, s, time) {
    const k = W / 1920, h = H / k, o = s.overlay, wm = o.wm;  // coordinate logiche: larghezza 1920
    if (wm.ver !== this.ver) {
      this.ver = wm.ver; this.img = null;
      if (wm.ver) { const i = new Image(); i.onload = () => { if (this.ver === wm.ver) this.img = i; }; i.src = "/wm?v=" + wm.ver; }
    }
    c.save(); c.setTransform(k, 0, 0, k, 0, 0);
    const box = (x, y, w, hh, f) => { c.fillStyle = f; c.fillRect(x, y, w, hh); };
    const txt = (t, x, y, font, col, al = "center") => { c.font = font; c.fillStyle = col; c.textAlign = al; c.textBaseline = "middle"; c.fillText(t, x, y); };
    if (o.bug) {
      const F = "Barlow,system-ui,-apple-system,Segoe UI,Roboto,sans-serif";  // stesso font usato dal PC per il video in diretta
      c.font = `800 34px ${F}`;
      const nw = Math.max(150, ...s.names.map(n => c.measureText(n).width)) + 44, sw = 84, cw = 196, rh = 76;
      const tot = 2 * nw + 2 * sw + cw, x0 = o.bugpos === "tc" ? (1920 - tot) / 2 : 40, y0 = 40, cy = y0 + rh / 2;
      const xs = [x0, x0 + nw, x0 + nw + sw, x0 + nw + sw + cw, x0 + nw + 2 * sw + cw];
      [[0, xs[0], xs[1]], [1, xs[4], xs[3]]].forEach(([i, nx, sx]) => {
        box(nx, y0, nw, rh, "rgba(12,12,12,.9)"); txt(s.names[i], nx + nw / 2, cy + 1, `800 34px ${F}`, "#fff");
        box(sx, y0, sw, rh, "#fff"); txt(s.score[i], sx + sw / 2, cy + 2, `800 50px ${F}`, "#111");
        if (s.poss === i) {  // freccia possesso, rivolta verso il punteggio
          const e = i ? nx + 6 : nx + nw - 6, d = i ? 1 : -1;
          c.fillStyle = "#ffb000"; c.beginPath(); c.moveTo(e + d * 12, cy - 10); c.lineTo(e, cy); c.lineTo(e + d * 12, cy + 10); c.fill();
        }
        const rx = i ? sx : nx, ry = y0 + rh;
        box(rx, ry, nw + sw, 30, "rgba(0,0,0,.72)");
        txt(`FALLI ${s.fouls[i]}    TO ${s.timeouts[i]}`, rx + 14, ry + 16, `700 20px ${F}`, "#ffb000", "left");
        if (s.fouls[i] >= BONUS_AT) { box(rx + nw + sw - 96, ry + 4, 88, 22, "#d92d20"); txt("BONUS", rx + nw + sw - 52, ry + 16, `800 16px ${F}`, "#fff"); }
      });
      box(xs[2], y0, cw, rh, "rgba(28,28,28,.95)");
      txt(Conn.PERIODS[s.period], xs[2] + cw / 2, y0 + 19, `700 20px ${F}`, "#ffb000");
      c.font = `800 40px ${F}`; c.textAlign = "center";  // cronometro a celle fisse, come sul PC
      const cell = Math.max(...[..."0123456789"].map(d => c.measureText(d).width)), adv = ch => /\d/.test(ch) ? cell : c.measureText(ch).width;
      let x = xs[2] + cw / 2 - [...time].reduce((a, ch) => a + adv(ch), 0) / 2;
      for (const ch of time) { txt(ch, x + adv(ch) / 2, y0 + 51, `800 40px ${F}`, "#fff"); x += adv(ch); }
    }
    if (wm.show && (this.img || wm.text)) {
      const m = 36, hh = wm.size / 100 * h, right = wm.pos.endsWith("r"), top = wm.pos[0] === "t";
      c.globalAlpha = wm.opacity / 100;
      if (this.img) { const w = hh * this.img.width / this.img.height; c.drawImage(this.img, right ? 1920 - m - w : m, top ? m : h - m - hh, w, hh); }
      else { c.shadowColor = "rgba(0,0,0,.6)"; c.shadowBlur = 8; txt(wm.text, right ? 1920 - m : m, top ? m + hh / 2 : h - m - hh / 2, `800 ${hh * .6}px Barlow,system-ui,sans-serif`, "#fff", right ? "right" : "left"); }
    }
    c.restore();
  },
};
