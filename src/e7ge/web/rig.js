// Plays the idle animation of a hero's rig (the game's Spine skeletons, as E7 Codex converts them to JSON) with WebGL.
// Our own player, written from the JSON format: Spine's needs a license from everyone who uses it. It knows what the
// heroes use: bones, transform constraints, regions, (weighted) meshes, deforms, clipping, colors and blending.
// shortcut: path constraints (a glow gliding along a curve, 2 of 16 heroes looked at) stay still, add them if missed.
"use strict";

// `images`: the texture of the rig and of each of `data.layers`, the rigs some heroes have on top (Psyche's front, sparks).
function playRig(canvas, data, images) {
  const gl = canvas.getContext("webgl", { premultipliedAlpha: true, stencil: true, antialias: true });
  if (!gl) throw new Error("no WebGL");
  const layers = [data, ...(data.layers || [])].map((d, i) => playLayer(gl, d, images[i]));
  const face = layers.find((l) => l.face)?.face; // in Psyche's it's the front that has it
  if (!(face?.[1] > 0)) throw new Error("no face");

  // One picture at `t` seconds: the face `head` of the way down, the feet at `feet`, and `middle` of the way across.
  function draw(t, { head = 0.2, feet = 0.95, middle = 0.5 } = {}) {
    const W = canvas.width, H = canvas.height, scale = (feet - head) * H / (1.28 * face[1]), ground = -0.28 * face[1]; // the feet, everywhere in the game
    gl.viewport(0, 0, W, H);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    for (const l of layers) l.draw(t, [face[0] + (0.5 - middle) * W / scale, ground + (feet - 0.5) * H / scale, 2 * scale / W, 2 * scale / H]);
  }
  return { draw, length: layers[0].length };
}

function playLayer(gl, data, image) {
  const RAD = Math.PI / 180;

  // ---- the skeleton ----
  const at = Object.fromEntries(data.bones.map((b, i) => [b.name, i]));
  const bones = data.bones.map((b) => ({ x: 0, y: 0, rotation: 0, scaleX: 1, scaleY: 1, shearX: 0, shearY: 0, transform: "normal", ...b, up: b.parent == null ? -1 : at[b.parent], moves: data.idle.bones?.[b.name] || {} }));
  const world = bones.map(() => new Float64Array(6)); // a b c d x y
  const ties = (data.transform || []).map((t) => ({ rotateMix: 1, translateMix: 1, x: 0, y: 0, rotation: 0, ...t })).filter((t) => !t.relative && !t.local).sort((a, b) => (a.order || 0) - (b.order || 0));
  const deforms = data.idle.deform || {};
  const slots = data.slots.map((s) => ({ bone: at[s.bone], attachment: s.attachment, blend: s.blend || "normal", name: s.name, color: rgba(s.color || "ffffffff"),
    moves: data.idle.slots?.[s.name] || {}, shapes: Object.fromEntries(Object.entries(data.shapes[s.name] || {}).map(([n, a]) => [n, shape(a, a.path || a.name || n)])), bends: deforms[s.name] || {} }));
  const length = Math.max(1, ...[...bones, ...slots].flatMap((o) => Object.values(o.moves)).map((keys) => keys.at(-1).time || 0));

  function rgba(hex) { return [0, 2, 4, 6].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255); }

  // Every picture becomes a mesh: corners, places in the texture and triangles.
  function shape(a, picture) {
    const type = a.type || "region";
    if (type === "clipping") return { clip: true, end: a.end, points: a.vertices, weighted: a.vertices.length > a.vertexCount * 2 };
    const r = data.regions[picture];
    if (!r || (type !== "region" && type !== "mesh")) return null;
    const [px, py, w, h, ow, oh, ox, oy, turned] = r, [tw, th] = data.size;
    const place = (u, v) => { // from the untrimmed picture to the texture
      const x = u * ow - ox, y = v * oh - (oh - oy - h);
      return turned ? [(px + y) / tw, (py + w - x) / th] : [(px + x) / tw, (py + y) / th];
    };
    if (type === "mesh") {
      const uv = [];
      for (let i = 0; i < a.uvs.length; i += 2) uv.push(...place(a.uvs[i], a.uvs[i + 1]));
      return { points: a.vertices, weighted: a.vertices.length !== a.uvs.length, uv, triangles: a.triangles, color: rgba(a.color || "ffffffff") };
    }
    const { x = 0, y = 0, rotation = 0, scaleX = 1, scaleY = 1, width, height } = a, cos = Math.cos(rotation * RAD), sin = Math.sin(rotation * RAD);
    const left = ox / ow, right = (ox + w) / ow, low = oy / oh, high = (oy + h) / oh, points = [], uv = [];
    for (const [u, v] of [[left, low], [left, high], [right, high], [right, low]]) {
      const cx = (u - 0.5) * width * scaleX, cy = (v - 0.5) * height * scaleY;
      points.push(x + cx * cos - cy * sin, y + cx * sin + cy * cos);
      uv.push(...place(u, 1 - v));
    }
    return { points, uv, triangles: [0, 1, 2, 2, 3, 0], color: rgba(a.color || "ffffffff") };
  }

  // ---- the animation ----
  // Where `t` lies between two keys: [key, next key, how far (0 to 1, eased)].
  function between(keys, t) {
    if (t < (keys[0].time || 0)) return null;
    let lo = 0, hi = keys.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if ((keys[mid].time || 0) <= t) lo = mid; else hi = mid - 1; }
    const k = keys[lo], n = keys[lo + 1];
    if (!n || k.curve === "stepped") return [k, k, 0];
    let f = (t - (k.time || 0)) / (n.time - (k.time || 0));
    if (k.curve != null) {
      const [x1, y1, x2, y2] = Array.isArray(k.curve) ? k.curve : [k.curve, k.c2 ?? 0, k.c3 ?? 1, k.c4 ?? 1];
      const bend = (a, b, s) => 3 * a * s * (1 - s) ** 2 + 3 * b * s * s * (1 - s) + s ** 3;
      let a = 0, b = 1, s = f;
      for (let i = 0; i < 12; i++) { if (bend(x1, x2, s) < f) a = s; else b = s; s = (a + b) / 2; }
      f = bend(y1, y2, s);
    }
    return [k, n, f];
  }
  const mix = (a, b, f) => a + (b - a) * f;

  function place(i, t) {
    const b = bones[i], m = b.moves, w = world[i];
    let { x, y, rotation, scaleX, scaleY, shearX, shearY } = b, k;
    if (m.rotate && (k = between(m.rotate, t))) {
      const from = k[0].angle || 0, turn = (k[1].angle || 0) - from;
      rotation += from + (turn - 360 * Math.round(turn / 360)) * k[2]; // the short way round
    }
    if (m.translate && (k = between(m.translate, t))) { x += mix(k[0].x || 0, k[1].x || 0, k[2]); y += mix(k[0].y || 0, k[1].y || 0, k[2]); }
    if (m.scale && (k = between(m.scale, t))) { scaleX *= mix(k[0].x ?? 1, k[1].x ?? 1, k[2]); scaleY *= mix(k[0].y ?? 1, k[1].y ?? 1, k[2]); }
    if (m.shear && (k = between(m.shear, t))) { shearX += mix(k[0].x || 0, k[1].x || 0, k[2]); shearY += mix(k[0].y || 0, k[1].y || 0, k[2]); }
    const p = b.up < 0 ? [1, 0, 0, 1, 0, 0] : world[b.up];
    w[4] = p[0] * x + p[1] * y + p[4]; w[5] = p[2] * x + p[3] * y + p[5];
    // What of the parent's turn and size counts: `q`, and the angle to take off.
    let q = p, off = 0;
    if (b.transform === "onlyTranslation") q = [1, 0, 0, 1];
    else if (b.transform === "noRotationOrReflection") {
      const size = p[0] ** 2 + p[2] ** 2;
      if (size > 1e-8) { const s = Math.abs(p[0] * p[3] - p[1] * p[2]) / size; q = [p[0], -p[2] * s, p[2], p[0] * s]; off = Math.atan2(p[2], p[0]) / RAD; }
      else { q = [0, p[1], 0, p[3]]; off = 90 - Math.atan2(p[3], p[1]) / RAD; }
    } else if (b.transform !== "normal") { // noScale, noScaleOrReflection: only the direction the bone points in
      const c = Math.cos(rotation * RAD), s = Math.sin(rotation * RAD), dx = p[0] * c + p[1] * s, dy = p[2] * c + p[3] * s, n = Math.hypot(dx, dy) || 1;
      const flip = b.transform === "noScale" && p[0] * p[3] - p[1] * p[2] < 0 ? -1 : 1;
      q = [dx / n, -dy / n * flip, dy / n, dx / n * flip]; off = rotation;
    }
    const ax = (rotation - off + shearX) * RAD, ay = (rotation - off + 90 + shearY) * RAD;
    const la = Math.cos(ax) * scaleX, lb = Math.cos(ay) * scaleY, lc = Math.sin(ax) * scaleX, ld = Math.sin(ay) * scaleY;
    w[0] = q[0] * la + q[1] * lc; w[1] = q[0] * lb + q[1] * ld; w[2] = q[2] * la + q[3] * lc; w[3] = q[2] * lb + q[3] * ld;
  }

  function pose(t) {
    for (let i = 0; i < bones.length; i++) place(i, t);
    for (const tie of ties) {
      const g = world[at[tie.target]], moved = new Set();
      for (const name of tie.bones) {
        const i = at[name], w = world[i];
        if (tie.rotateMix) {
          let turn = Math.atan2(g[2], g[0]) - Math.atan2(w[2], w[0]) + tie.rotation * RAD;
          turn = (turn - 2 * Math.PI * Math.round(turn / 2 / Math.PI)) * tie.rotateMix;
          const c = Math.cos(turn), s = Math.sin(turn), [a, b, cc, d] = w;
          w[0] = c * a - s * cc; w[1] = c * b - s * d; w[2] = s * a + c * cc; w[3] = s * b + c * d;
        }
        w[4] += (g[0] * tie.x + g[1] * tie.y + g[4] - w[4]) * tie.translateMix;
        w[5] += (g[2] * tie.x + g[3] * tie.y + g[5] - w[5]) * tie.translateMix;
        moved.add(i);
      }
      for (let i = 0; i < bones.length; i++) if (!moved.has(i) && moved.has(bones[i].up)) { place(i, t); moved.add(i); } // parents come first in the list
    }
  }

  // The corners of `s` in the world, as [x, y, x, y, …].
  function corners(slot, s, keys, t) {
    const out = [], v = s.points, k = keys && between(keys, t);
    const push = !k ? null : (i) => {
      const read = (key) => (key.vertices && i >= (key.offset || 0) ? key.vertices[i - (key.offset || 0)] || 0 : 0);
      return mix(read(k[0]), read(k[1]), k[2]);
    };
    if (!s.weighted) {
      const w = world[slot.bone];
      for (let i = 0; i < v.length; i += 2) {
        const x = v[i] + (push ? push(i) : 0), y = v[i + 1] + (push ? push(i + 1) : 0);
        out.push(w[0] * x + w[1] * y + w[4], w[2] * x + w[3] * y + w[5]);
      }
      return out;
    }
    for (let i = 0, d = 0; i < v.length;) {
      let n = v[i++], sx = 0, sy = 0;
      for (; n > 0; n--, i += 4, d += 2) {
        const w = world[v[i]], x = v[i + 1] + (push ? push(d) : 0), y = v[i + 2] + (push ? push(d + 1) : 0), f = v[i + 3];
        sx += (w[0] * x + w[1] * y + w[4]) * f; sy += (w[2] * x + w[3] * y + w[5]) * f;
      }
      out.push(sx, sy);
    }
    return out;
  }

  // ---- drawing ----
  const program = gl.createProgram();
  for (const [type, code] of [[gl.VERTEX_SHADER, "attribute vec2 p, u; attribute vec4 c; uniform vec4 view; varying vec2 vu; varying vec4 vc; void main() { vu = u; vc = c; gl_Position = vec4((p - view.xy) * view.zw, 0, 1); }"],
    [gl.FRAGMENT_SHADER, "precision mediump float; uniform sampler2D t; varying vec2 vu; varying vec4 vc; void main() { gl_FragColor = texture2D(t, vu) * vec4(vc.rgb * vc.a, vc.a); }"]]) {
    const sh = gl.createShader(type); gl.shaderSource(sh, code); gl.compileShader(sh); gl.attachShader(program, sh);
  }
  gl.linkProgram(program);
  const buffer = gl.createBuffer(), texture = gl.createTexture(), view = gl.getUniformLocation(program, "view");
  const places = ["p", "u", "c"].map((n) => gl.getAttribLocation(program, n));
  gl.bindTexture(gl.TEXTURE_2D, texture);
  // the textures already hold colors times alpha: sent on as they are
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  for (const [k, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
  gl.enable(gl.BLEND);
  const BLEND = { normal: [gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA], additive: [gl.ONE, gl.ONE, gl.ZERO, gl.ONE],
    multiply: [gl.DST_COLOR, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE], screen: [gl.ONE, gl.ONE_MINUS_SRC_COLOR, gl.ZERO, gl.ONE] };
  let batch = [], blend = "normal";
  function flush() {
    if (!batch.length) return;
    gl.blendFuncSeparate(...(BLEND[blend] || BLEND.normal));
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(batch), gl.STREAM_DRAW);
    gl.drawArrays(gl.TRIANGLES, 0, batch.length / 8);
    batch = [];
  }

  pose(0);
  const head = world[at.ui_face], face = head && [head[4], head[5]];

  function draw(t, seen) {
    t %= length;
    pose(t);
    gl.useProgram(program); gl.bindTexture(gl.TEXTURE_2D, texture); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); // the layers share the canvas
    places.forEach((l, i) => { gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, i < 2 ? 2 : 4, gl.FLOAT, false, 32, i * 8); });
    gl.uniform4f(view, ...seen);
    let clipEnd = null;
    for (const slot of slots) {
      let name = slot.attachment, color = slot.color, k;
      if (slot.moves.attachment && (k = between(slot.moves.attachment, t))) name = k[0].name;
      if (slot.moves.color && (k = between(slot.moves.color, t))) { const a = rgba(k[0].color || "ffffffff"), b = rgba(k[1].color || "ffffffff"), f = k[2]; color = a.map((v, i) => mix(v, b[i], f)); }
      const s = slot.shapes[name];
      if (s && s.clip) { // draw only inside this outline, up to and with the slot `end`
        flush();
        const p = corners(slot, s, slot.bends[name], t);
        for (let i = 2; i + 3 < p.length; i += 2) for (const j of [0, i, i + 2]) batch.push(p[j], p[j + 1], 0, 0, 0, 0, 0, 0);
        gl.enable(gl.STENCIL_TEST); gl.colorMask(false, false, false, false);
        gl.stencilFunc(gl.ALWAYS, 0, 1); gl.stencilOp(gl.INVERT, gl.INVERT, gl.INVERT);
        flush();
        gl.colorMask(true, true, true, true); gl.stencilFunc(gl.EQUAL, 1, 1); gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
        clipEnd = s.end;
      } else if (s && color[3] > 0) {
        if (slot.blend !== blend) { flush(); blend = slot.blend; }
        const p = corners(slot, s, slot.bends[name], t), c = s.color.map((v, i) => v * color[i]);
        for (const i of s.triangles) batch.push(p[i * 2], p[i * 2 + 1], s.uv[i * 2], s.uv[i * 2 + 1], c[0], c[1], c[2], c[3]);
      }
      if (clipEnd && slot.name === clipEnd) { flush(); gl.disable(gl.STENCIL_TEST); clipEnd = null; }
    }
    flush();
    gl.disable(gl.STENCIL_TEST);
  }
  return { draw, length, face };
}
