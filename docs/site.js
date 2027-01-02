// 「你說啥？」網站的動畫。所有動畫都由同一個 rAF 迴圈畫，看不到的區塊不會執行。
const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v)), lerp = (a, b, k) => a + (b - a) * k;
const part = (p, a, b) => clamp((p - a) / (b - a));                         // p 在 a~b 之間走了多少
const ease = k => k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2, out = k => 1 - Math.pow(1 - k, 3);
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const C = {accent: "#5cc8ff", on: "#032539", clip: "#36383d", text: "#e4e5e8", dim: "#8b8d94", tick: "#3a3c41", track: "#232428",
  wave: "#7d7f86", orange: "#f47b20", blue: "#2b7de9"};
const BODY = getComputedStyle(document.body).fontFamily;
const hash = n => { const x = Math.sin(n * 127.1 + 11.7) * 43758.5453; return x - Math.floor(x); };

// canvas 跟著版面大小調整
function canvas(el){
  const c = {el, g: el.getContext("2d"), w: 0, h: 0, dirty: true};
  new ResizeObserver(() => {
    const d = Math.min(2, devicePixelRatio || 1); c.w = el.clientWidth; c.h = el.clientHeight;
    el.width = Math.round(c.w * d); el.height = Math.round(c.h * d); c.g.setTransform(d, 0, 0, d, 0, 0); c.dirty = true;
  }).observe(el);
  return c;
}
// 聲音的大小：每個字是一個小鼓起。words：[[開始, 結束, 幾個字], …]
function voice(words){
  const syl = [];
  for (const [a, b, n] of words) for (let k = 0; k < n; k++) syl.push([a + (b - a) * (k + .5) / n, (b - a) / n * .34, .45 + .55 * hash(syl.length + a)]);
  return t => { let v = .02; for (const [c, w, h] of syl){ const d = (t - c) / w; if (d > -3 && d < 3) v = Math.max(v, h * Math.exp(-d * d)); } return v * (.72 + .28 * hash(Math.round(t * 90))); };
}
// 和軟體裡一樣的波形：每 3 像素一根。第 k 根固定代表同一段時間，捲動時整片一起移動
function wave(g, x0, x1, pps, view, amp, mid, h, color, left = 0){
  g.fillStyle = color; g.beginPath();
  for (let k = Math.floor((x0 - left + view * pps) / 3), x; (x = left + k * 3 - view * pps) < x1; k++){
    if (x < x0) continue;
    const hh = Math.max(.5, amp(k * 3 / pps) * h / 2); g.roundRect(x, mid - hh, 2, hh * 2, 1);
  }
  g.fill();
}
function box(g, x, y, w, h, r, color){ g.fillStyle = color; g.beginPath(); g.roundRect(x, y, w, h, r); g.fill(); }
function mix(a, b, k){
  const p = h => { const n = parseInt(h.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; }, A = p(a), B = p(b);
  return `rgb(${A.map((v, i) => Math.round(lerp(v, B[i], k))).join()})`;
}
const place = (el, x, y, s = 1) => el.style.transform = `translate(${x.toFixed(2)}px,${y.toFixed(2)}px) scale(${s.toFixed(4)})`;
const show = (el, k) => el.style.opacity = k.toFixed(3);

// ================= 開頭：示範視窗 =================
const hero = (() => {
  const root = $("#app"), LINES = [[.6, 2, "哈囉大家好"], [2.2, 4.4, "今天要來蓋一棟新的房子"], [4.7, 6.6, "先去森林砍一點木頭"], [6.8, 8.5, "等一下，天快黑了"],
    [8.7, 10.6, "我們是不是還沒做床？"], [10.9, 12.4, "完蛋了快跑！"], [12.7, 15, "好險前面剛好有一個山洞"], [15.3, 17.2, "那今天就先住這裡吧"]];
  const DUR = 18, PLAY = 6.2, END = PLAY + DUR, amp = voice(LINES.map(([a, b, s]) => [a, b, s.replace(/[，？！]/g, "").length]));
  const ol = $("ol", root), cap = $(".cap", root), job = $(".job", root), scene = $(".sc", root), drop = $(".drop", root), dusk = $(".dusk", root), pane = $(".view", root), file = $(".file", root), cur = $(".cur", root), cv = canvas($("canvas", root));
  const t2 = t => `0:${String(Math.floor(t)).padStart(2, "0")}`, ROW = 36;  // ROW：清單一列的高度
  ol.innerHTML = LINES.map(([a, , s]) => `<li><b>${t2(a)}</b>${s}</li>`).join("");
  const rows = [...ol.children], lit = LINES.map(() => 0);
  let c = still ? PLAY + 9.4 : 0, view = 0, scroll = 0, capText = null;
  return {root, step(dt){
    if (!still) c += dt;
    if (c > END + .7){ c = 0; view = scroll = 0; lit.fill(0); }
    const W = root.clientWidth, H = root.clientHeight, t = clamp(c - PLAY, 0, DUR), playing = c >= PLAY, fade = 1 - part(c, END, END + .6);
    // 拖進來
    const m = ease(part(c, .5, 1.7)), gone = part(c, 1.9, 2.2), fx = lerp(W * .86, pane.offsetLeft + (pane.offsetWidth - file.offsetWidth) / 2 - 10, m), fy = lerp(H * .95, H * .3, m);
    place(file, fx + 10, fy + 14, 1 - .25 * gone); show(file, part(c, .3, .6) * (1 - gone));
    place(cur, fx, fy); show(cur, part(c, .3, .6) * (1 - part(c, 2.3, 2.7)));
    show(drop, 1 - part(c, 1.7, 1.9)); show(scene, out(part(c, 1.9, 2.7)) * fade); scene.style.transform = `scale(1.16) translateX(${(6 - t * .66).toFixed(3)}%)`; show(job, part(c, 2.4, 2.7) * (1 - part(c, 5.7, 6)));
    job.style.setProperty("--p", part(c, 2.7, 5.6)); show(dusk, ease(part(t, 6.4, 11)) * .92 * fade);  // 講到「天快黑了」，天就慢慢變暗
    // 字幕一句一句出現
    const born = LINES.map((_, i) => out(part(c, 2.9 + i * .33, 3.4 + i * .33))), made = born.filter(k => k > 0).length;
    const sel = playing ? LINES.findIndex(([a, b]) => t >= a && t < b) : -1, near = playing ? Math.max(0, LINES.findLastIndex(([a]) => t >= a)) : made - 1;
    rows.forEach((r, i) => { r.style.opacity = (born[i] * fade).toFixed(3); r.classList.toggle("on", i === sel); });
    const lh = ol.parentElement.clientHeight, max = Math.max(0, rows.length * ROW - lh), aim = playing ? clamp((near - 2) * ROW, 0, max) : clamp(made * ROW - lh, 0, max);
    scroll += (aim - scroll) * (1 - Math.exp(-dt * 6)); ol.style.transform = `translateY(${-scroll.toFixed(2)}px)`;
    const txt = sel >= 0 ? LINES[sel][2] : ""; if (txt !== capText) cap.textContent = capText = txt; show(cap, fade);
    // 時間軸
    const {g, w, h} = cv; if (!w) return;
    const span = w > 700 ? 9 : w > 450 ? 6.5 : 5, pps = w / span; g.clearRect(0, 0, w, h);
    const page = view > .01 || t > span * .9 ? Math.max(0, Math.floor((t - span * .9) / (span * .8)) + 1) * span * .8 : 0;
    view += (Math.min(page, DUR - span * .95) - view) * (1 - Math.exp(-dt * 5)); if (!playing) view = 0; if (still) view = 5;
    const x = s => (s - view) * pps, up = out(part(c, 2, 3)) * fade;
    g.font = "11px Consolas,monospace"; g.textBaseline = "top"; g.fillStyle = C.dim;
    for (let s = Math.ceil(view); s < view + span; s++){ g.fillRect(Math.round(x(s)), 14, 1, 7); g.fillText(`0:${String(s).padStart(2, "0")}`, x(s) + 4, 6); }
    const mid = 76 + (h - 76) / 2; box(g, 0, 76, w, h - 76, 8, C.track);
    if (up > 0){ g.globalAlpha = up; wave(g, 0, w, pps, view, s => amp(s) * up, mid, h - 92, C.wave); g.globalAlpha = 1; }
    g.font = `13px ${BODY}`; g.textBaseline = "middle";
    LINES.forEach(([a, b, s], i) => {
      lit[i] += ((i === sel ? 1 : 0) - lit[i]) * (1 - Math.exp(-dt * 11)); const k = born[i] * fade; if (k <= 0 || b < view || a > view + span) return;
      const X = x(a) + 1, w2 = (b - a) * pps - 2; g.globalAlpha = k;
      box(g, X, 28 + (1 - k) * 10, w2, 40, 7, mix(C.clip, C.accent, lit[i]));
      if (lit[i] > .02){ g.globalAlpha = lit[i] * k; wave(g, Math.max(0, X), Math.min(w, X + w2), pps, view, amp, mid, h - 92, C.accent); g.globalAlpha = k; }
      g.save(); g.beginPath(); g.rect(X + 8, 28, w2 - 14, 40); g.clip(); g.fillStyle = mix(C.text, C.on, lit[i]); g.fillText(s, X + 9, 49 + (1 - k) * 10); g.restore(); g.globalAlpha = 1;
    });
    if (playing){ g.globalAlpha = fade; g.fillStyle = C.accent; const X = x(t); g.fillRect(X - 1, 18, 2, h - 26); g.beginPath(); g.moveTo(X - 6, 12); g.lineTo(X + 6, 12); g.lineTo(X, 20); g.fill(); g.globalAlpha = 1; }
  }};
})();

// ================= 運作原理：捲動多少就演到哪裡 =================
const how = (() => {
  const root = $("#how"), stage = $(".stage", root), cv = canvas($("canvas", stage)), chip = $(".lexchip", stage), says = $$(".says p", root), rail = $$(".rail button", root);
  const few = stage.clientWidth < 560, len = few ? 13 : 22, CUT = few ? [0, 5, 13] : [0, 5, 13, 22], R = CUT.length - 1;  // 手機螢幕窄，少放一句，字才看得清楚
  const RAW = "哈啰大家好今天要去打终界王先去森林砍一点木头".slice(0, len), FIN = "哈囉大家好今天要去打終界龍先去森林砍一點木頭".slice(0, len);
  const STOP = 10, times = []; let T = .25;  // STOP：講到一半停頓的地方
  [...RAW].forEach((_, i) => { if (i === STOP) T += .62; if (i === 5) T += .03; if (i === 13) T += .1; times.push(T); T += .19; });
  const TOTAL = T + .25, amp = voice(times.map(t => [t, t + .19, 1]));
  const boxes = CUT.slice(1).map((_, r) => { const b = document.createElement("div"); b.className = "rowbox"; b.textContent = `00:0${(times[CUT[r]] + 1).toFixed(1)}`; stage.append(b); return b; });
  const chars = [...RAW].map((ch, i) => { const s = document.createElement("span"); s.className = "ch"; s.textContent = ch; stage.append(s); return {s, a: ch, b: [...FIN][i], cur: ch, row: i < CUT[1] ? 0 : i < CUT[2] ? 1 : 2}; });
  const STEP = [0, .27, .5, .77, 1];
  rail.forEach((b, i) => b.onclick = () => {
    const top = root.getBoundingClientRect().top + scrollY, run = root.offsetHeight - innerHeight;
    scrollTo({top: top + run * [.2, .46, .73, .97][i], behavior: still ? "auto" : "smooth"});
  });
  let p = 0, last = -1;
  return {root, step(dt){
    const r = root.getBoundingClientRect(), to = clamp(-r.top / (r.height - innerHeight));
    p += (to - p) * (still ? 1 : 1 - Math.exp(-dt * 9)); if (Math.abs(to - p) < .0004) p = to;
    if (p === last && !cv.dirty) return; last = p; cv.dirty = false;
    const now = p < STEP[1] ? 0 : p < STEP[2] ? 1 : p < STEP[3] ? 2 : 3;
    says.forEach((s, i) => s.classList.toggle("on", i === now));
    rail.forEach((b, i) => { b.classList.toggle("on", i === now); b.style.setProperty("--p", part(p, STEP[i], STEP[i + 1]).toFixed(3)); });
    const {g, w: W, h: H} = cv; if (!W) return;
    const pad = W > 600 ? 28 : 10, iw = W - pad * 2, xt = t => pad + t / TOTAL * iw, N = chars.length;
    const small = Math.min(34, .19 / TOTAL * iw * .94), big = few ? 25 : clamp(W * .036, 21, 33), k = small / big;
    const scan = part(p, .02, .23), fix = part(p, .3, .45), marks = part(p, .53, .61), cut = part(p, .64, .75), flip = part(p, .8, .93);
    const ym = H * .66, yt = H * .22, label = W > 600 ? 96 : 74, rh = Math.min(big * 2.1, (H - 60) / R), x0 = (W - label - Math.max(...CUT.slice(1).map((c, r) => c - CUT[r])) * big - 18) / 2, y0 = (H - rh * R) / 2 - 12;
    g.clearRect(0, 0, W, H);
    // 波形，掃過的地方會亮起來
    const back = 1 - .86 * ease(cut); g.globalAlpha = back;
    wave(g, pad, W - pad, iw / TOTAL, 0, amp, ym, H * .5, C.tick, pad);
    const sx = pad + scan * iw; if (scan > 0) wave(g, pad, sx, iw / TOTAL, 0, amp, ym, H * .5, C.wave, pad);
    if (scan > 0 && scan < 1){ g.fillStyle = C.accent; g.fillRect(sx - 1, 14, 2, H - 28); }
    const even = i => pad + iw * (i + .5) / N, real = i => xt(times[i] + .095);
    // 對時間：字和聲音之間的線
    const lines = Math.min(part(p, .25, .3), 1 - part(p, .47, .52));
    if (lines > 0){ g.strokeStyle = C.accent; g.lineWidth = 1.5; g.globalAlpha = lines * .75; g.beginPath();
      chars.forEach((_, i) => { const x = lerp(even(i), real(i), ease(part(fix, i / N * .5, i / N * .5 + .5))); g.moveTo(x, yt + small * 1.25); g.lineTo(real(i), ym - H * .13); }); g.stroke(); }
    // 斷句：停頓的地方不切，講完的地方才切
    if (marks > 0 && cut < 1){
      const a = 1 - ease(part(cut, 0, .4)), fs = W > 600 ? 15 : 12; g.font = `700 ${fs}px ${BODY}`; g.textAlign = "center"; g.textBaseline = "alphabetic";
      const gap = xt(times[STOP] - .31), m0 = part(marks, 0, .4), y1 = yt - small * .5, y2 = lerp(y1, ym + H * .25, 1);
      g.globalAlpha = a * m0; g.strokeStyle = g.fillStyle = C.dim; g.lineWidth = 2; g.setLineDash([5, 5]); g.beginPath(); g.moveTo(gap, y1); g.lineTo(gap, lerp(y1, y2, out(m0))); g.stroke(); g.setLineDash([]);
      g.fillText("只是停頓", gap, H - 12);
      CUT.slice(1, -1).forEach((i, j) => { const m = part(marks, .35 + j * .25, .75 + j * .25), x = xt(times[i] - (i === 13 ? .05 : .015));
        g.globalAlpha = a * m; g.strokeStyle = g.fillStyle = C.accent; g.lineWidth = 3; g.beginPath(); g.moveTo(x, y1); g.lineTo(x, lerp(y1, y2, out(m))); g.stroke(); g.fillText("講完了", x, H - 12); });
      g.textAlign = "left";
    }
    g.globalAlpha = 1;
    boxes.forEach((b, r) => { const n = CUT[r + 1] - CUT[r], a = ease(part(cut, .4 + (R - 1 - r) * .2, .6 + (R - 1 - r) * .2)); show(b, a);
      b.style.width = label + n * big + 18 + "px"; b.style.height = rh - 8 + "px"; place(b, x0, y0 + r * rh + 4); });
    chars.forEach((c, i) => {
      const x1 = even(i), born = out(part(scan * iw * 1.08, x1 - pad - 4, x1 - pad + iw * .06)), f = ease(part(fix, i / N * .5, i / N * .5 + .5)), q = ease(part(cut, (R - 1 - c.row) * .2, (R - 1 - c.row) * .2 + .6));
      const cx = lerp(x1, real(i), f), n = i - CUT[c.row], s = lerp(k, 1, q);
      const x = lerp(cx - small / 2, x0 + label + n * big, q), y = lerp(yt - small / 2 + (1 - born) * H * .3, y0 + c.row * rh + (rh - big) / 2, q);
      const diff = c.a !== c.b, z = diff ? part(flip, i / N * .6, i / N * .6 + .4) : 0, ch = z >= .5 ? c.b : c.a;
      if (ch !== c.cur) c.s.textContent = c.cur = ch;
      c.s.style.fontSize = big + "px"; show(c.s, born);
      c.s.style.transform = `translate(${x.toFixed(2)}px,${(y + big * s * (1 - Math.abs(1 - 2 * z)) / 2).toFixed(2)}px) scale(${s.toFixed(4)},${(s * Math.max(.02, Math.abs(1 - 2 * z))).toFixed(4)})`;
      c.s.style.color = z >= .5 ? C.accent : "";
    });
    show(chip, part(flip, .5, .75));
  }};
})();

// ================= 畫字幕：和軟體用一樣的比例（外框、立體厚度、陰影都以字高為單位）=================
const ROUND = `"Caption Round","Microsoft JhengHei",sans-serif`, SQUARE = `"Microsoft JhengHei","PingFang TC","Noto Sans TC",sans-serif`;
const BASE = {font: ROUND, color: "#2b7de9", tint: "line", fillC: "#ffffff", fill2: "", stroke: 1, lineC: "#000000", stroke2: 0, solid: null, solidC: "", shadow: 0, glow: 0, bar: 0};
const LOOKS = [
  {name: "白字黑邊", font: SQUARE, color: "#000000", stroke: .95, solid: 0}, {name: "黃字黑邊", font: SQUARE, color: "#000000", stroke: .95, solid: 0, fillC: "#ffe14a"},
  {name: "半透明黑底", font: SQUARE, color: "#000000", tint: "bar", stroke: 0, solid: 0, bar: .6}, {name: "柔和陰影", font: SQUARE, color: "#000000", tint: "shadow", stroke: 0, solid: 0, shadow: .95},
  {name: "雙層外框", color: "#e5383b", stroke: 1.2, solid: 0, stroke2: .95}, {name: "彩色字白邊", color: "#ff4f94", tint: "fill", stroke: 1.3, solid: 0, lineC: "#ffffff", shadow: .6},
  {name: "綜藝漸層字", color: "#5a1d00", stroke: 1.3, solid: .85, solidC: "#2a0d00", fillC: "#fff27a", fill2: "#ff9a1f", stroke2: .7}, {name: "霓虹發光", color: "#19c8ff", tint: "glow", stroke: .45, solid: 0, lineC: "#0b7fd0", glow: 1},
].map(s => ({...BASE, ...s}));
// x 是中心、y 是字的基線；太寬就縮小
function caption(g, text, x, y, fs, st, scale = 1, maxW = Infinity){
  const pick = (p, c) => st.tint === p ? st.color : c, font = () => g.font = `700 ${fs}px ${st.font}`;
  g.save(); font(); const wide = g.measureText(text).width + fs * .5; if (wide > maxW){ fs *= maxW / wide; font(); }
  const line = fs * .07 * st.stroke, outer = line + fs * .07 * st.stroke2, off = fs * .06 * (st.solid ?? st.stroke), px = g.getTransform().a, mid = y - fs * .4;
  g.translate(x, mid); g.scale(scale, scale); g.translate(-x, -mid); g.textAlign = "center"; g.textBaseline = "alphabetic"; g.lineJoin = g.lineCap = "round";
  const ring = (w, c, d = 0) => { g.strokeStyle = g.fillStyle = c; g.lineWidth = w * 2 || 1; if (w > 0) g.strokeText(text, x + d, y + d); g.fillText(text, x + d, y + d); };
  const soft = (c, blur, dy, n) => { g.shadowColor = c; g.shadowBlur = blur * px; g.shadowOffsetY = dy * px; for (let i = 0; i < n; i++) ring(outer, c.slice(0, 7)); g.shadowColor = "transparent"; g.shadowBlur = g.shadowOffsetY = 0; };
  if (st.bar){ const w = g.measureText(text).width + fs * .6; g.globalAlpha = st.bar; box(g, x - w / 2, y - fs * 1.02, w, fs * 1.25, fs * .15, pick("bar", "#000000")); g.globalAlpha = 1; }
  if (st.glow) soft(pick("glow", "#19c8ff"), fs * .44 * st.glow, 0, 3);
  if (st.shadow) soft(pick("shadow", "#000000") + Math.round(st.shadow * 255).toString(16).padStart(2, "0"), fs * .2, fs * .065, 1);
  if (off > 0){ const n = Math.max(2, Math.ceil(off / 1.5)), c = st.solidC || mix(st.stroke2 ? "#ffffff" : pick("line", st.lineC), "#000000", .2); for (let s = n; s; s--) ring(outer, c, off * s / n); }
  if (st.stroke2) ring(outer, "#ffffff"); if (st.stroke) ring(line, pick("line", st.lineC));
  g.fillStyle = pick("fill", st.fillC); if (st.fill2){ const f = g.createLinearGradient(0, y - fs * .85, 0, y + fs * .08); f.addColorStop(0, st.fillC); f.addColorStop(1, st.fill2); g.fillStyle = f; }
  g.fillText(text, x, y); g.restore();
}
const popScale = t => t < 0 || t >= .1 ? 1 : t < .05 ? .9 + 4 * t : 1.1 - 2 * (t - .05);  // 軟體裡的「彈跳」：0.1 秒
let fontsReady = false; document.fonts.load('700 20px "Caption Round"', "字幕").catch(() => {}).then(() => fontsReady = true);

// ================= 產生字幕的進度視窗 =================
const gen = (() => {
  const root = $(".gen"); if (!root) return null;
  const cw = canvas($(".gs canvas", root)), cc = canvas($(".gs .cut", root)), head = $(".gh b", root), meta = $(".gm", root), big = $(".big", root), at = $(".at", root), lis = $$("li", root), tip = $(".ga span", root), go = $(".ga b", root);
  const SAY = ["哈囉大家好", "今天要來蓋一棟新的房子", "先去森林砍一點木頭", "等一下天快黑了", "我們是不是還沒做床", "完蛋了快跑", "好險前面剛好有一個山洞", "那今天就先住這裡吧"];
  const SPENT = ["4 秒", "10 秒", "2 分 16 秒", "1 分 20 秒"];  // 加起來是 3 分 50 秒
  const HEAR = 7.6, CUT = 8.4, DONE = 2.6, END = HEAR + CUT + DONE, LONG = 1204, set = (el, s) => { if (el.textContent !== s) el.textContent = s; };
  const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`, left = s => s < 60 ? "剩不到 1 分鐘" : `大約還要 ${Math.round(s / 60)} 分鐘`;
  let t = still ? 4.4 : 0, pics = null, size = 0;
  // 先把每一句畫好，動的時候只要搬位置
  const make = (fs, h) => SAY.map(s => { const el = document.createElement("canvas"), g = el.getContext("2d"), d = Math.min(2, devicePixelRatio || 1); g.font = `700 ${fs}px ${ROUND}`;
    const w = g.measureText(s).width, fw = Math.ceil(w + fs); el.width = fw * d; el.height = h * d; g.scale(d, d); caption(g, s, fw / 2, h / 2 + fs * .38, fs, BASE); return {el, w, fw}; });
  const bar = i => { let v = 0; for (let k = 6; k >= 0; k--) v = v * .55 + (hash(i - k + 400) - .5) * 1.5; return clamp(.52 + v * .5, .06, 1); };  // 和真的影片一樣，平均音量起伏不大
  return {root, step(dt){
    const w = cw.w, h = cw.h; if (!w || !cc.w) return; if (!still) t += dt; if (t > END) t = 0;
    const narrow = w < 480, pad = narrow ? 12 : 24, fs = narrow ? 24 : 32, step = t < HEAR ? 2 : t < HEAR + CUT ? 3 : 4, heard = step > 2 ? 1 : part(t, .2, HEAR - .1), u = t - HEAR, top = h - 104, iw = w - pad * 2;
    if (fontsReady && size !== fs){ size = fs; pics = make(fs, 96); }
    set(head, ["正在辨識聲音", "正在重新斷句", "字幕完成"][step - 2]);
    set(meta, step === 2 ? heard < .03 ? "正在估計還要多久" : left(lerp(218, 82, heard)) : step === 3 ? `246 句都聽完了，正在決定要切在哪裡，${left(lerp(80, 30, u / CUT))}` : "20:04 的影片，一共花了 3 分 50 秒");
    set(tip, step > 3 ? "" : "可以先去做別的事，做好會響一聲"); set(go, step > 3 ? "辨識完成" : "停止"); go.classList.toggle("ok", step > 3);
    lis.forEach((li, i) => { li.className = i < step ? "done" : i === step ? "on" : ""; set(li.lastChild, step > 3 ? SPENT[i] : ""); li.firstChild.style.setProperty("--p", i < step ? 1 : i > step ? 0 : step === 2 ? heard : part(u, 0, CUT)); });
    // 波形：聽過的是亮的
    const g = cw.g, n = Math.floor(iw / 4); g.clearRect(0, 0, w, h);
    for (let i = 0; i < n; i++){ const b = Math.max(4, bar(i) * 60); box(g, pad + i * 4, top + 32 - b / 2, 2, b, 1, i < heard * n ? "#c9cbd1" : "#4a4c52"); }
    g.font = "12px Consolas,monospace"; g.textBaseline = "alphabetic"; g.textAlign = "right"; g.fillStyle = C.dim; if (step > 2 || heard < .86) g.fillText(clock(LONG), w - pad, h - 16);
    if (step === 2){ g.textAlign = "center"; g.fillStyle = C.text; g.fillText(clock(heard * LONG), clamp(pad + heard * iw, 24, w - 24), h - 16); }
    g.textAlign = "left";
    // 剛聽到的那句、或是一句一句切開
    const k = cc.g, edge = Math.round(w * .607), y0 = 8; k.clearRect(0, 0, w, h);
    if (pics && step === 2){
      const q = (t - .7) / .86, i = Math.floor(q), age = (q - i) * .86, put = (j, a, dy) => { const p = pics[j]; if (!p || a <= 0) return; const s = Math.min(1, (w - 8) / p.fw); k.globalAlpha = a; k.drawImage(p.el, (w - p.fw * s) / 2, y0 + dy + 48 * (1 - s), p.fw * s, 96 * s); k.globalAlpha = 1; };
      const e = out(part(age, 0, .18)); if (q >= 0) put(i, e * (1 - part(age, .76, .86)) * (1 - part(t, HEAR - .15, HEAR)), (1 - e) * 8);  // 上一句淡掉才換下一句
    } else if (pics && step === 3){
      let s = u - .1, i = 0, go = 0, cut = 0; const L = 28, R = 10;  // 走到藍線 → 切開 → 停一下，換下一句
      for (;; i++){ const a = .5 + pics[i % pics.length].w / 640, all = a + .4 + .25; if (s < all){ go = out(clamp(s / a)); cut = out(part(s, a, a + .4)); break; } s -= all; }
      const shown = ease(part(u, 0, .3)) * (1 - part(u, CUT - .25, CUT)), wOf = j => pics[j % pics.length].w, xs = [];
      let x = edge + R - go * (R + wOf(i)); for (let j = i; x < w + 20; j++){ xs.push([j, x + (j === i ? -L : R) * cut]); x += wOf(j); }
      let r = edge - L - go * (R + wOf(i)) - L * cut; for (let j = i - 1; j >= 0 && r > -20; j--){ xs.push([j, r - wOf(j)]); r -= wOf(j) + R + L; }
      for (const [x0, x1, a] of [[0, edge, 1], [edge, w, .35]]){ k.save(); k.beginPath(); k.rect(x0, 0, x1 - x0, h); k.clip(); k.globalAlpha = a * shown; for (const [j, px] of xs){ const p = pics[j % pics.length]; k.drawImage(p.el, px - (p.fw - p.w) / 2, y0, p.fw, 96); } k.restore(); }
    }
    at.style.height = step === 3 ? "76px" : "84px"; place(at, step === 3 ? edge : pad + heard * iw, step === 3 ? 18 : top - 12); show(at, step === 2 ? 1 : step === 3 ? 1 - part(u, CUT - .25, CUT) : 0);
    show(big, step === 4 ? part(u - CUT, 0, .25) : 0);
  }};
})();

// ================= 功能：每一格自己播放，p 從 0 演到 1 =================
const FEATURES = {
  drag(el){
    const cv = canvas($("canvas", el)), [A, B, D] = $$(".cl", el), ph = $(".ph", el), cur = $(".cur", el), amp = voice([[.03, .27, 9], [.4, .66, 7], [.685, .96, 9]]);
    return p => {
      const {g, w, h} = cv; if (!w) return;
      const mv = ease(part(p, .3, .6)), ex = ease(part(p, .74, .92)), b0 = lerp(.3, .4, mv), b1 = b0 + .26, d0 = Math.max(.58, b1), d1 = lerp(.88, .965, ex);
      g.clearRect(0, 0, w, h); wave(g, 0, w, w, 0, amp, h - 72, 104, C.wave); wave(g, b0 * w, b1 * w, w, 0, amp, h - 72, 104, C.accent);
      [[A, .025, .275], [B, b0, b1], [D, d0, d1]].forEach(([c, a, b]) => { c.style.cssText = `left:${a * w + 1}px;width:${(b - a) * w - 2}px;top:54px`; });
      ph.style.left = .4 * w - 1 + "px";
      const to1 = ease(part(p, .08, .28)), to2 = ease(part(p, .62, .74)), x1 = lerp(.7, .43, to1) + (mv * .1);
      place(cur, lerp(x1, .88, to2) * w + ex * .085 * w - 4, lerp(lerp(h * .85, 78, to1), 74, to2)); show(cur, part(p, .04, .12));
    };
  },
  // 三段畫面、兩個剪接點：字幕本來晚一點點才換，接著就對齊了
  cut(el){
    const cv = canvas($("canvas", el)), shots = $$(".shot", el), subs = $$(".cl", el), CUT = [.35, .69];
    const amp = voice([[.03, .3, 9], [.39, .64, 7], [.73, .92, 5]]);
    return p => {
      const {g, w, h} = cv; if (!w) return;
      const k = [ease(part(p, .34, .56)), ease(part(p, .52, .74))], at = CUT.map((c, i) => c + .035 * (1 - k[i])), pad = 16, X = t => pad + t * (w - pad * 2);
      const edges = (a, b) => `left:${X(a) + 1}px;width:${X(b) - X(a) - 2}px`, top = 130, wh = Math.min(52, h - 182), mid = 176 + wh / 2;
      g.clearRect(0, 0, w, h); wave(g, pad, w - pad, w - pad * 2, 0, amp, mid, wh, C.wave, pad); wave(g, X(at[0]), X(at[1]), w - pad * 2, 0, amp, mid, wh, C.accent, pad);
      [[0, CUT[0]], CUT, [CUT[1], 1]].forEach(([a, b], i) => shots[i].style.cssText = edges(a, b));
      [[0, at[0]], at, [at[1], 1]].forEach(([a, b], i) => subs[i].style.cssText = `${edges(a, b)};top:${top}px`);
      // 剪接點：和軟體裡一樣的細線，由上往下畫出來
      const y = out(part(p, .12, .34)); g.fillStyle = "rgba(228,229,232,.6)"; CUT.forEach(c => g.fillRect(Math.round(X(c)) - .5, 12, 1, y * (h - 24)));
    };
  },
  duo(el){
    const cv = canvas($("canvas", el)), ph = $(".ph", el), duo = $(".duo", el);
    const V = [[.05, .34, "你那邊有沒有鐵", 0], [.27, .5, "有，等我一下", 1], [.55, .82, "快點過來幫忙", 0], [.73, .96, "來了來了", 1]], col = [C.blue, C.orange];
    const amps = [0, 1].map(k => voice(V.filter(v => v[3] === k).map(([a, b, s]) => [a, b, s.replace("，", "").length])));
    const caps = V.map(([, , s, k]) => { const d = document.createElement("div"); d.className = "cap"; d.textContent = s; d.style.setProperty("--c", col[k]); duo.append(d); return d; });
    return p => {
      const {g, w, h} = cv; if (!w) return; const t = lerp(.02, .99, p); g.clearRect(0, 0, w, h);
      [0, 1].forEach(k => { const y = 122 + k * 48; box(g, 16, y, w - 32, 42, 8, C.track);
        g.globalAlpha = .55; wave(g, 16, w - 16, w, 0, amps[k], y + 21, 38, col[k]); g.globalAlpha = 1; wave(g, 16, Math.min(w - 16, t * w), w, 0, amps[k], y + 21, 38, k ? "#ffb27a" : "#8fbcf7"); });
      ph.style.left = t * w - 1 + "px";
      V.forEach(([a, b], i) => caps[i].style.display = t >= a && t < b ? "" : "none");
    };
  },
  lex(el){
    const txt = $(".lexrow span", el), toast = $(".toast", el), ok = $(".toast span", el), cur = $(".cur", el);
    return p => {
      const w = el.clientWidth, h = el.clientHeight, fixed = p > .34, up = out(part(p, .42, .56));
      const html = fixed ? '小心後面有<mark style="background:none;color:var(--accent)">苦力怕</mark>' : p > .24 ? '小心後面有<span style="border-right:2px solid var(--accent)"></span>' : "小心後面有苦利怕"; if (html !== el.now) txt.innerHTML = el.now = html;
      toast.style.transform = `translateY(${((1 - up) * 60).toFixed(1)}px)`; show(toast, up);
      ok.textContent = p > .8 ? "已記住" : "記住"; ok.style.scale = p > .74 && p < .8 ? .93 : 1;
      const k = ease(part(p, .5, .74)); place(cur, lerp(w * .45, w - 62, k), lerp(74, h - 50, k)); show(cur, part(p, .08, .18));
    };
  },
  // 兩種斷句方式：同一段話，切法不一樣
  spl(el){
    const rows = $(".rows", el), btns = $$(".seg button", el), SAY = [["哇", "這棟房子好大", "0:02", "0:03"], ["欸", "那我們先去砍木頭", "0:05", "0:06"], ["OK", "天快黑了", "0:09", "0:10"]], H = 38; let mine = false, on = -1;
    const mk = (tag, s) => { const e = document.createElement(tag); e.textContent = s; rows.append(e); return e; }, lines = [1, 2, 3, 4, 5].map(i => { const u = mk("u", ""); u.style.transform = `translateY(${i * H - 1}px)`; return u; });
    const items = SAY.map(([a, b, t0, t1]) => ({a: mk("span", a), b: mk("span", b), t0: mk("b", t0), t1: mk("b", t1)}));
    const go = k => { on = k; btns.forEach((b, i) => b.setAttribute("aria-pressed", i === k)); lines.forEach((l, i) => l.style.opacity = k || i < 2 ? 1 : 0);
      items.forEach((m, i) => { const y = (k ? i * 2 : i) * H; place(m.t0, 0, y); place(m.a, 48, y); place(m.t1, 0, y + (k ? H : 0)); show(m.t1, k); place(m.b, k ? 48 : 48 + m.a.offsetWidth + 6, y + (k ? H : 0)); }); };
    btns.forEach((b, i) => b.onclick = () => { mine = true; go(i); });
    return p => { const k = mine ? on : p > .5 ? 1 : 0; if (k !== on || !el.dataset.in){ el.dataset.in = 1; go(k); } };
  },
  // 播放位置在「木頭」中間，會切在「木頭」後面
  split(el){
    const cv = canvas($("canvas", el)), [A, B] = $$(".cl", el), ph = $(".ph", el), W = [["先去", .05, .15], ["森林", .16, .27], ["砍", .28, .33], ["一點", .34, .44], ["木頭", .45, .57], ["天", .68, .73], ["快", .74, .8], ["黑了", .81, .94]];
    const amp = voice(W.map(([s, a, b]) => [a, b, s.length])), HEAD = .535, AT = .625;
    return p => {
      const {g, w, h} = cv; if (!w) return; const pad = 16, X = t => pad + t * (w - pad * 2), k = ease(part(p, .56, .78)), m = out(part(p, .3, .5)), on = k > 0;
      g.clearRect(0, 0, w, h); wave(g, X(0), X(1), w - pad * 2, 0, amp, 152, 88, C.wave, pad); wave(g, X(.03), X(on ? AT : .97), w - pad * 2, 0, amp, 152, 88, C.accent, pad);
      g.font = `${w < 400 ? 12 : 13}px ${BODY}`; g.textAlign = "center"; g.textBaseline = "middle";
      W.forEach(([s, a, b]) => { g.globalAlpha = m; g.fillStyle = C.dim; g.fillRect(X(a), 208, X(b) - X(a) - 1, 2); g.fillStyle = C.text; g.fillText(s, (X(a) + X(b)) / 2, 224); });
      g.globalAlpha = 1; g.textAlign = "left"; const q = ease(part(p, .46, .6));
      if (q > 0){ g.fillStyle = C.text; g.fillRect(X(AT) - 1, 40, 2, 160 * q); }
      const gap = k * 4; A.textContent = on ? "先去森林砍一點木頭" : "先去森林砍一點木頭 天快黑了"; A.style.cssText = `left:${X(.03)}px;width:${X(on ? AT : .97) - X(.03) - gap}px;top:48px`;
      B.textContent = "天快黑了"; B.style.cssText = `left:${X(AT) + gap}px;width:${X(.97) - X(AT) - gap}px;top:48px;opacity:${on ? 1 : 0}`; ph.style.left = X(HEAD) - 1 + "px";
    };
  },
  imp(el){
    const ol = $("ol", el), toast = $(".toast", el), ok = $(".toast span:last-child", el), file = $(".file", el), cur = $(".cur", el);
    const OLD = [["0:00", "哈囉大家好"], ["0:02", "今天要來改一棟房子"], ["0:04", "先去森林看一點木頭"]], NEW = [["0:00", "哈囉大家好"], ["0:02", "今天要來蓋一棟新的房子"], ["0:04", "先去森林砍一點木頭"]]; let now = null;
    const fill = L => { if (now === L) return; now = L; ol.replaceChildren(...L.map(([a, b]) => { const li = document.createElement("li"), t = document.createElement("b"); t.textContent = a; li.append(t, b); return li; })); };
    return p => {
      const w = el.clientWidth, h = el.clientHeight, m = ease(part(p, .06, .3)), gone = part(p, .32, .4), up = out(part(p, .4, .52)), k = ease(part(p, .54, .72)), sw = part(p, .78, .92), fx = lerp(w * .78, w * .4, m), fy = lerp(h * .8, 64, m);
      fill(sw > .5 ? NEW : OLD); ol.style.opacity = (1 - .7 * Math.sin(sw * Math.PI)).toFixed(3);
      place(file, fx + 10, fy + 14, 1 - .2 * gone); show(file, part(p, .02, .08) * (1 - gone));
      toast.style.transform = `translateY(${((1 - up) * 60).toFixed(1)}px)`; show(toast, up); ok.style.scale = p > .73 && p < .79 ? .95 : 1;
      place(cur, lerp(fx, w - 64, k), lerp(fy, h - 46, k)); show(cur, part(p, .02, .08));
    };
  },
  keys(el){
    const k = $$(".kbd", el)[1], cur = $(".cur", el);
    return p => {
      const a = ease(part(p, .15, .42)), rec = p > .46 && p < .74, done = p >= .74, s = rec ? "請按新的按鍵…" : done ? "Ctrl+K" : "S"; if (k.textContent !== s) k.textContent = s;
      k.classList.toggle("rec", rec); const r = k.getBoundingClientRect(), o = el.getBoundingClientRect(); place(cur, lerp(o.width * .55, r.right - o.left - 8, a), lerp(o.height * .9, r.top - o.top + 18, a)); show(cur, part(p, .08, .16));
    };
  },
  // 8 種常見樣式，和軟體裡的參數一樣
  sty(el){
    const cv = canvas($(".pv canvas", el)), pk = $(".pk", el), sws = $(".sws", el), size = $("input", el), sw = $(".sw button", el); let mine = false, on = 0, tint = -1, pop = true, since = -1, last = "";
    const cols = ["#2b7de9", "#f47b20", "#e5383b", "#8b5cf6", "#26a547"], names = ["藍色", "橘色", "紅色", "紫色", "綠色"];
    const draw = (s = 1) => { const {g, w, h} = cv; if (!w) return; g.clearRect(0, 0, w, h); caption(g, "完蛋了快跑！", w / 2, h * .88, h * size.value / 100, tint < 0 ? LOOKS[on] : {...LOOKS[on], color: cols[tint]}, s, w * .96); };
    const hop = () => { if (!pop || still) return draw(); since = performance.now(); (function f(){ const t = (performance.now() - since) / 1000; draw(popScale(t)); if (t < .1) requestAnimationFrame(f); })(); };
    const mark = () => { $$("button", pk).forEach((b, i) => b.setAttribute("aria-pressed", i === on)); $$("button", sws).forEach((b, i) => b.setAttribute("aria-pressed", i === tint)); };
    const pick = i => { if (i === on && tint < 0) return hop(); on = i; tint = -1; mark(); hop(); };
    const thumbs = LOOKS.map((st, i) => { const b = document.createElement("button"), box = document.createElement("i"), c = document.createElement("canvas"); b.type = "button"; box.append(c); b.append(box, st.name); b.onclick = () => { mine = true; pick(i); }; pk.append(b); return canvas(c); });
    cols.forEach((c, i) => { const b = document.createElement("button"); b.type = "button"; b.style.setProperty("--k", c); b.setAttribute("aria-label", names[i]); b.onclick = () => { mine = true; tint = i; mark(); draw(); }; sws.append(b); });
    size.oninput = () => { mine = true; draw(); }; sw.onclick = () => { mine = true; pop = !pop; sw.setAttribute("aria-checked", pop); if (pop) hop(); }; mark();
    return p => {
      const key = `${cv.w}|${thumbs[0].w}|${fontsReady}`; if (key !== last){ last = key; draw(); thumbs.forEach((c, i) => { if (c.w){ c.g.clearRect(0, 0, c.w, c.h); caption(c.g, "字幕", c.w / 2, c.h * .5 + 9, 24, LOOKS[i]); } }); }
      if (mine) return; const i = [6, 7, 0, 1, 2, 3, 5, 4][Math.min(7, Math.floor(part(p, .1, .95) * 8))]; if (i !== on) pick(i);  // 訪客自己按過之後，就不再自動換
    };
  },
  pr(el){
    const cv = canvas($("canvas", el)), file = $(".file", el), cur = $(".cur", el), A = LOOKS[0], B = {...BASE, color: "#f47b20", stroke: 1.15, solid: .9, solidC: "#7a3200", stroke2: 0, fillC: "#fff6d8"};
    return p => {
      const {g, w, h} = cv; if (!w) return; const m = ease(part(p, .1, .46)), gone = part(p, .5, .6), on = p > .56, x = lerp(w * .62, w * .28, m), y = lerp(h * .8, h * .52, m);
      g.clearRect(0, 0, w, h); caption(g, "完蛋了快跑！", w / 2, h / 2 + 15, w < 400 ? 40 : 44, on ? B : A, 1 + .1 * Math.sin(part(p, .56, .68) * Math.PI), w - 32);
      place(file, x + 10, y + 14, 1 - .2 * gone); show(file, part(p, .03, .1) * (1 - gone)); place(cur, x, y); show(cur, part(p, .03, .1) * (1 - part(p, .7, .8)));
    };
  },
  fonts(el){
    const list = $$("[data-n]", el), pct = document.createElement("small"), ORDER = [0, 4, 5]; let asked = false;
    return p => {
      if (!asked){ asked = true; fetch("fonts/names.json?v=58713c85").then(r => r.ok ? r.json() : {}).then(d => list.forEach(x => { const f = d[x.dataset.n]; if (f) $("span", x).outerHTML = `<svg viewBox="0 0 ${f.w} 112" fill="currentColor" role="img" aria-label="${$("span", x).textContent}"><path d="${f.d}"/></svg>`; })).catch(() => {}); }
      const q = part(p, .1, .95) * ORDER.length, i = Math.min(ORDER.length - 1, Math.floor(q)), on = list[ORDER[i]], k = part(q - i, .1, .75); list.forEach(x => x.classList.toggle("on", x === on)); on.append(pct); pct.textContent = k < 1 ? `${Math.round(k * 100)}%` : "已下載";
    };
  },
  out(el){
    const cards = $$(".out", el), order = [-1, 1, 0];
    return p => { const w = el.clientWidth, cw = cards[0].offsetWidth, k = ease(part(p, .2, .7)), gap = Math.min(cw + 18, (w - cw) / 2 - 8);
      cards.forEach((c, i) => c.style.transform = `translate(${(order[i] * gap * k).toFixed(1)}px,0) rotate(${(order[i] * 4 * (1 - k)).toFixed(2)}deg)`); };
  },
};
// 每一格：[演幾秒, 演完停幾秒, 重來時要不要淡出, 關掉動畫的人看到哪裡]
const PLAYS = {drag: [5, 1.8, 1], cut: [5, 1.8, 1], duo: [8, .2, 1, .77], lex: [6, 1.8, 1], spl: [7.5, 0, 0], split: [5, 2, 1], imp: [7, 1.8, 1], keys: [5, 1.8, 1], sty: [14, 0, 0], pr: [5, 1.8, 1], fonts: [9, .8, 0], out: [3, 2.6, 1]};
const feats = $$("[data-f]").filter(card => FEATURES[card.dataset.f]).map((card, n) => {
  const el = $(".demo", card), run = FEATURES[card.dataset.f](el), [LEN, HOLD, FADE, REST = .95] = PLAYS[card.dataset.f], F = FADE ? .3 : 0, LAG = n % 2 * .7;
  let c = -LAG, last = -1, go = false, hold = false, again = false; const veil = document.createElement("i"); veil.className = "veil"; if (F) el.append(veil);
  // 看得到三分之一才開始演，整格離開畫面就回到開頭
  new IntersectionObserver(es => { const e = es.at(-1); if (!e.isIntersecting){ go = again = false; c = -LAG; } else if (e.intersectionRatio >= .33) go = true; }, {threshold: [0, .33], rootMargin: "0px 0px -52px 0px"}).observe(el);
  if ($("button", el)){ for (const [k, v] of [["pointerenter", true], ["pointerleave", false], ["focusin", true], ["focusout", false]]) el.addEventListener(k, () => hold = v); }  // 可以按的：滑鼠在上面時先停著
  return {root: el, step(dt){
    if (go && !hold && !still) c += dt; if (c >= LEN + HOLD + F){ c = 0; again = true; }
    const p = still ? REST : clamp(c / LEN); if (F) show(veil, still ? 0 : Math.max(part(c, LEN + HOLD, LEN + HOLD + F), again ? 1 - part(c, 0, F) : 0));
    if (el.dataset.w !== String(el.clientWidth)){ el.dataset.w = el.clientWidth; last = p; run(p); requestAnimationFrame(() => run(p)); } else if (p !== last){ last = p; run(p); }
  }};
});

// ================= 最下面的時間軸：捲動 = 播放 =================
const nav = (() => {
  const links = $$(".tl a"), ph = $(".tl .ph"), secs = links.map(a => $(a.getAttribute("href"))); let x = null, on = -1;
  return {step(dt){
    const y = scrollY, mark = Math.min(innerHeight * .4, 260), tops = secs.map((s, i) => i ? s.getBoundingClientRect().top + y - mark : 0), end = document.documentElement.scrollHeight - innerHeight;
    tops.push(Math.max(end, tops[4] + 1));
    let i = 0; while (i < 4 && y >= tops[i + 1]) i++;
    if (y >= end - 2) i = 4;
    const a = links[i], k = y >= end - 2 ? 1 : part(y, tops[i], tops[i + 1]), to = a.offsetLeft - links[0].offsetLeft + a.offsetWidth * k;
    x = x === null || still ? to : x + (to - x) * (1 - Math.exp(-dt * 12)); ph.style.transform = `translateX(${x.toFixed(2)}px)`;
    if (i !== on){ on = i; links.forEach((l, j) => { l.classList.toggle("on", j === i); j === i ? l.setAttribute("aria-current", "true") : l.removeAttribute("aria-current"); }); }
  }};
})();

// ================= 進場、主迴圈 =================
const seen = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting){ e.target.classList.add("in"); seen.unobserve(e.target); } }), {rootMargin: "0px 0px -8% 0px"});
$$(".rise").forEach(el => seen.observe(el));
const live = new Set(), parts = [hero, how, gen, ...feats].filter(Boolean), near = new IntersectionObserver(es => es.forEach(e => { const p = parts.find(x => x.root === e.target); e.isIntersecting ? live.add(p) : live.delete(p); }), {rootMargin: "120px"});
parts.forEach(p => near.observe(p.root));
let before = 0;
requestAnimationFrame(function loop(ts){
  const dt = clamp((ts - before) / 1000, 0, .05); before = ts;
  for (const p of live) p.step(dt);
  nav.step(dt); requestAnimationFrame(loop);
});

// 下載按鈕直接指到最新的安裝檔，並顯示下載次數（GitHub 算的，所有版本加起來）；查不到的話就維持連到 GitHub 的下載頁
fetch("https://api.github.com/repos/ItsFauzh/subtitle-tool/releases?per_page=100").then(r => r.ok ? r.json() : null).then(all => {
  const exe = r => r.assets.find(a => a.name.endsWith(".exe")), list = (all || []).filter(r => !r.draft && !r.prerelease && exe(r));
  const d = list[0], f = d && exe(d); if (!f) return;
  const box = $("[data-count]"), num = $("b", box), sum = list.reduce((n, r) => n + exe(r).download_count, 0), show = n => num.textContent = Math.round(n).toLocaleString("zh-TW");
  show(sum); num.style.minWidth = num.offsetWidth + "px"; box.classList.add("in");
  if (!still){ let t0; requestAnimationFrame(function up(t){ t0 ??= t; const k = part(t - t0, 0, 900); show(sum * out(k)); if (k < 1) requestAnimationFrame(up); }); }
  $$("[data-dl]").forEach(a => a.href = f.browser_download_url);
  $$("[data-v]").forEach(e => e.textContent = d.tag_name.replace(/^v/, ""));
}).catch(() => {});
