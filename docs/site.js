// 字幕產生器網站的動畫。所有動畫都由同一個 rAF 迴圈畫，看不到的區塊不會執行。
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

// ================= 功能：每一格跟著捲動演 =================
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
  // 三段畫面、兩個剪接點：字幕本來晚一點點才換，滑下來就對齊了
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
      const {g, w, h} = cv; if (!w) return; const t = lerp(.02, .99, part(p, .08, .95)); g.clearRect(0, 0, w, h);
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
      txt.innerHTML = fixed ? '小心後面有<mark style="background:none;color:var(--accent)">苦力怕</mark>' : p > .24 ? '小心後面有<span style="border-right:2px solid var(--accent)"></span>' : "小心後面有苦利怕";
      toast.style.transform = `translateY(${((1 - up) * 60).toFixed(1)}px)`; show(toast, up);
      ok.textContent = p > .8 ? "已記住" : "記住"; ok.style.scale = p > .74 && p < .8 ? .93 : 1;
      const k = ease(part(p, .5, .74)); place(cur, lerp(w * .45, w - 62, k), lerp(74, h - 50, k)); show(cur, part(p, .08, .18));
    };
  },
  sty(el){
    const cap = $(".cap", el), sws = $(".sws", el), size = $("input", el); let mine = false, on = -1;
    const cols = ["#2b7de9", "#f47b20", "#e5383b", "#8b5cf6", "#26a547"], names = ["藍色", "橘色", "紅色", "紫色", "綠色"];
    const pick = i => { if (i === on) return; on = i; cap.style.setProperty("--c", cols[i]); $$("button", sws).forEach((b, k) => b.setAttribute("aria-pressed", k === i)); };
    cols.forEach((c, i) => { const b = document.createElement("button"); b.type = "button"; b.style.setProperty("--k", c); b.setAttribute("aria-label", names[i]); b.onclick = () => { mine = true; pick(i); }; sws.append(b); });
    size.oninput = () => { mine = true; cap.style.fontSize = size.value + "rem"; }; pick(0);
    return p => { if (mine) return;  // 訪客自己調過之後，捲動就不再改它
      pick(Math.min(4, Math.floor(part(p, .2, .95) * 5))); const s = 1.7 + 1.0 * Math.sin(part(p, .1, .95) * Math.PI * .8); size.value = s; cap.style.fontSize = s + "rem"; };
  },
  out(el){
    const cards = $$(".out", el), order = [-1, 1, 0];
    return p => { const w = el.clientWidth, cw = cards[0].offsetWidth, k = ease(part(p, .2, .7)), gap = Math.min(cw + 18, (w - cw) / 2 - 8);
      cards.forEach((c, i) => c.style.transform = `translate(${(order[i] * gap * k).toFixed(1)}px,0) rotate(${(order[i] * 4 * (1 - k)).toFixed(2)}deg)`); };
  },
};
const feats = $$("[data-f]").filter(card => FEATURES[card.dataset.f]).map(card => {
  const el = $(".demo", card), run = FEATURES[card.dataset.f](el); let p = 0, last = -1;
  return {root: el, step(dt){
    const r = el.getBoundingClientRect(), vh = innerHeight, to = still ? .95 : part(r.top + r.height * .4, vh * .92, vh * .4);
    p += (to - p) * (still ? 1 : 1 - Math.exp(-dt * 7)); if (Math.abs(to - p) < .0005) p = to;
    if (p !== last || el.dataset.w !== String(el.clientWidth)){ last = p; el.dataset.w = el.clientWidth; run(p); requestAnimationFrame(() => run(p)); }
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
const live = new Set(), parts = [hero, how, ...feats], near = new IntersectionObserver(es => es.forEach(e => { const p = parts.find(x => x.root === e.target); e.isIntersecting ? live.add(p) : live.delete(p); }), {rootMargin: "120px"});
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
  $("[data-count]").textContent = `已下載 ${list.reduce((n, r) => n + exe(r).download_count, 0).toLocaleString("zh-TW")} 次`;
  $$("[data-dl]").forEach(a => a.href = f.browser_download_url);
  $("[data-ver]").textContent = `目前版本 ${d.tag_name.replace(/^v/, "")}，安裝檔 ${Math.round(f.size / 1048576)} MB。`;
}).catch(() => {});
