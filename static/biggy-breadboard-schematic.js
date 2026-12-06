// Connected endpoints share a net label across symbols. The engine supplies
// internal strip/rail aliases, including hidden breadboard seating connections.
export function electricalDrawing({ project, aliases }) {
  const parts = [
    ...project.boards.map((b) => ({
      id: b.id,
      type: b.boardKind,
      name: b.name || b.boardKind,
      board: true,
    })),
    ...project.components.map((c) => ({
      id: c.id,
      type: c.metadataId,
      name: c.id,
      properties: c.properties,
    })),
  ];
  const byId = new Map(parts.map((p) => [p.id, p]));
  const parent = new Map(),
    terminals = new Map();
  const key = (id, pin) => JSON.stringify([id, pin]);
  function root(k) {
    let r = k;
    while (parent.has(r)) r = parent.get(r);
    while (parent.has(k)) {
      const next = parent.get(k);
      parent.set(k, r);
      k = next;
    }
    return r;
  }
  function join(a, b) {
    const left = root(a),
      right = root(b);
    if (left !== right) parent.set(left, right);
  }
  function record(id, pin) {
    const k = key(id, pin);
    terminals.set(k, { id, pin });
    return k;
  }
  for (const w of project.wires)
    join(
      record(w.start.componentId, w.start.pinName),
      record(w.end.componentId, w.end.pinName),
    );
  for (const a of aliases) {
    const k = key(a.componentId, a.pinName);
    if (terminals.has(k))
      join(k, JSON.stringify([a.componentId, "internal", a.group]));
  }
  const groups = new Map();
  for (const [k, p] of terminals) {
    const r = root(k);
    if (!groups.has(r)) groups.set(r, []);
    groups.get(r).push(p);
  }
  const pins = new Map(),
    nets = [],
    used = new Set();
  for (const nodes of groups.values()) {
    const board = nodes.find((n) => byId.get(n.id)?.board);
    let label = board
      ? /^GND(?:\.|$)/.test(board.pin)
        ? "GND"
        : /^\d+$/.test(board.pin)
          ? "D" + board.pin
          : board.pin
      : "N" + (nets.length + 1);
    const base = label;
    let suffix = 2;
    while (used.has(label)) label = base + "·" + suffix++;
    used.add(label);
    nets.push({ label, nodes });
    for (const n of nodes) {
      if (!pins.has(n.id)) pins.set(n.id, []);
      pins.get(n.id).push({ pin: n.pin, label });
    }
  }
  return { parts, nets, pins, wireCount: project.wires.length };
}
const ns = "http://www.w3.org/2000/svg";
function svg(tag, attrs, parent, value) {
  const node = document.createElementNS(ns, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (value !== undefined) node.textContent = value;
  parent?.append(node);
  return node;
}
const html = (tag, value = "") => {
  const e = document.createElement(tag);
  e.textContent = value;
  return e;
};
const pinOrder = {
  resistor: ["1", "2"],
  led: ["A", "C"],
  diode: ["A", "C"],
  capacitor: ["1", "2"],
  potentiometer: ["GND", "SIG", "VCC"],
};
const ink = "#273e39";
function line(parent, d, stroke = ink, width = 2) {
  return svg(
    "path",
    {
      d,
      fill: "none",
      stroke,
      "stroke-width": width,
      "stroke-linejoin": "round",
    },
    parent,
  );
}
function label(parent, x, y, value, options = {}) {
  return svg(
    "text",
    {
      x,
      y,
      fill: ink,
      "text-anchor": "middle",
      "font-family": "system-ui, sans-serif",
      "font-size": 13,
      ...options,
    },
    parent,
    value,
  );
}
import Elk from "./breadboard-layout/elk-api.js";

let engine;
const railType = (name) =>
  /^GND(?:\.|$)/i.test(name)
    ? "ground"
    : /^(?:5V|3V3|3\.3V|VCC|VDD)(?:\.\d+)?$/i.test(name)
      ? "power"
      : "";
const displayPin = (p, n) => (p.board && /^\d+$/.test(n) ? "D" + n : n);
const boardName = (p) =>
  ({
    "arduino-uno": "Arduino Uno",
    "arduino-mega": "Arduino Mega",
    "arduino-nano": "Arduino Nano",
  })[p.type] || p.name;
const colors = ["#155f89", "#65448e", "#386634", "#88551e", "#116e69"];
function shape(part, connections, rank, id) {
  const named = pinOrder[part.type] || [];
  const names = [...new Set([...named, ...connections.keys()])];
  const ports = [];
  function port(name, x, y, side) {
    ports.push({
      id: id + ":" + ports.length,
      name,
      x,
      y,
      width: 0,
      height: 0,
      layoutOptions: { "elk.port.side": side },
    });
  }
  let width, height;
  if (named.length === 2) {
    width = 110;
    height = 78;
    const reverse =
      (rank.get(names[0]) ?? Infinity) > (rank.get(names[1]) ?? Infinity);
    port(names[reverse ? 1 : 0], 0, 45, "WEST");
    port(names[reverse ? 0 : 1], width, 45, "EAST");
  } else if (part.type === "potentiometer") {
    width = 126;
    height = 116;
    port("SIG", 0, 59, "WEST");
    port("VCC", 74, 0, "NORTH");
    port("GND", 74, height, "SOUTH");
  } else if (part.socket) {
    width = 105;
    height = 42;
    port(names[0], 0, 22, "WEST");
  } else {
    const top = names.filter((n) => part.board && railType(n) === "power"),
      bottom = names.filter((n) => part.board && railType(n) === "ground");
    const sides = names.filter((n) => !top.includes(n) && !bottom.includes(n));
    const left = part.board ? [] : sides.filter((n) => (rank.get(n) ?? 0) <= 0);
    const right = sides.filter((n) => !left.includes(n));
    width = Math.max(
      part.board ? 184 : 152,
      Math.max(top.length, bottom.length) * 52 + 40,
    );
    height = Math.max(
      part.board ? 172 : 95,
      80 + Math.max(left.length, right.length) * 26,
    );
    top.forEach((n, i) =>
      port(n, (width * (i + 1)) / (top.length + 1), 0, "NORTH"),
    );
    bottom.forEach((n, i) =>
      port(n, (width * (i + 1)) / (bottom.length + 1), height, "SOUTH"),
    );
    left.forEach((n, i) => port(n, 0, 64 + i * 26, "WEST"));
    right.forEach((n, i) => port(n, width, 64 + i * 26, "EAST"));
  }
  return {
    id,
    width,
    height,
    ports,
    part,
    layoutOptions: { "elk.portConstraints": "FIXED_POS" },
  };
}
function plan(devices, pins, nets) {
  const visible = new Map(devices.map((p) => [p.id, p])),
    components = [...devices];
  const rank = new Map(),
    fanout = new Map();
  const connections = new Map(
    devices.map((p) => [
      p.id,
      new Map((pins.get(p.id) || []).map((v) => [v.pin, v.label])),
    ]),
  );
  for (const n of nets) {
    n.ends = n.nodes.filter((x) => visible.has(x.id));
    n.rail =
      n.ends
        .map((x) => visible.get(x.id).board && railType(x.pin))
        .find(Boolean) || "";
    if (n.ends.length < 2) {
      const sockets = n.nodes
        .filter((x) => !visible.has(x.id))
        .slice(0, 2 - n.ends.length);
      for (const x of sockets) {
        const id = Symbol(x.id + "/" + x.pin);
        const p = { id, type: "socket", name: x.id, socket: true };
        components.push(p);
        connections.set(id, new Map([[x.pin, n.label]]));
        n.ends.push({ id, pin: x.pin });
      }
    }
    if (!n.rail)
      for (const x of n.ends) {
        if (!fanout.has(x.id)) fanout.set(x.id, []);
        fanout.get(x.id).push(n);
      }
  }
  const queue = devices.filter((p) => p.board).map((p) => p.id);
  queue.forEach((k) => rank.set(k, 0));
  const visited = new Set();
  for (let i = 0; i < queue.length; i++) {
    const k = queue[i];
    for (const n of fanout.get(k) || []) {
      if (visited.has(n)) continue;
      visited.add(n);
      for (const x of n.ends)
        if (!rank.has(x.id)) {
          rank.set(x.id, rank.get(k) + 1);
          queue.push(x.id);
        }
    }
  }
  const byLabel = new Map(nets.map((n) => [n.label, n]));
  const models = components.map((p, i) => {
    const c = connections.get(p.id),
      order = new Map();
    for (const [pin, name] of c) {
      const n = byLabel.get(name);
      const others = n.ends.filter((v) => v.id !== p.id);
      order.set(
        pin,
        n.rail === "ground"
          ? 9999
          : n.rail === "power"
            ? -9999
            : Math.min(
                ...others.map(
                  (v) => (rank.get(v.id) ?? 100) - (rank.get(p.id) ?? 100),
                ),
              ),
      );
    }
    return shape(p, c, order, "c" + i);
  });
  const ref = new Map(models.map((m) => [m.part.id, m])),
    edges = [],
    edgeNets = new Map();
  for (const n of nets) {
    const es = [...n.ends].sort(
      (a, b) => (rank.get(a.id) ?? 999) - (rank.get(b.id) ?? 999),
    );
    for (const other of es.slice(1)) {
      const [a, b] = n.rail === "ground" ? [other, es[0]] : [es[0], other];
      const lookup = (x) =>
        ref.get(x.id).ports.find((p) => p.name === x.pin).id;
      const id = "w" + edges.length;
      edges.push({
        id,
        sources: [lookup(a)],
        targets: [lookup(b)],
        layoutOptions: {
          "elk.layered.priority.direction": n.rail ? "0" : "10",
        },
      });
      edgeNets.set(id, n.label);
    }
  }
  const children = models.map(({ part, ...m }, i) => ({
    ...m,
    layoutOptions: {
      ...m.layoutOptions,
      ...(i === 0 && part.board
        ? { "elk.layered.layering.layerConstraint": "FIRST" }
        : {}),
    },
  }));
  return {
    models,
    edgeNets,
    graph: {
      id: "circuit",
      children,
      edges,
      layoutOptions: {
        "elk.algorithm": "layered",
        "elk.direction": "RIGHT",
        "elk.edgeRouting": "ORTHOGONAL",
        "elk.padding": "[top=30,left=30,bottom=30,right=30]",
        "elk.spacing.nodeNode": "48",
        "elk.layered.spacing.nodeNodeBetweenLayers": "74",
        "elk.layered.spacing.edgeNodeBetweenLayers": "24",
        "elk.spacing.edgeNode": "24",
        "elk.layered.mergeEdges": "true",
        "elk.layered.feedbackEdges": "true",
      },
    },
  };
}
function paintPart(g, m, netFor, pick) {
  const { width: w, height: h, part: p, ports } = m;
  function txt(x, y, t, opts = {}) {
    const text = label(g, x, y, t, opts);
    const terminal = ports.find((v) => displayPin(p, v.name) === t);
    const net = terminal && netFor?.get(terminal.name);
    if (net) {
      text.style.cursor = "pointer";
      text.onclick = () => pick(net);
    }
    return text;
  }
  const path = (d) => line(g, d);
  const name = p.board
    ? boardName(p)
    : String(p.socket ? p.name + " / " + ports[0].name : p.name);
  if (p.socket) {
    path("M0 22 H10");
    txt(13, 26, name, { "text-anchor": "start", "font-size": 11 });
  } else if (pinOrder[p.type]?.length === 2) {
    const x = w / 2,
      y = 45;
    txt(x, 14, name, { "font-weight": 700 });
    if (p.type === "resistor")
      txt(x, 31, (p.properties?.value ?? "?") + " Ω", { "font-size": 12 });
    path("M0 45 H32 M78 45 H110");
    if (p.type === "resistor")
      path("M32 45 l4 -7 7 14 7 -14 7 14 7 -14 7 14 7 -7");
    else if (p.type === "capacitor")
      path("M32 45 h18 m0 -12 v24 M59 33 v24 m0 -12 h19");
    else {
      const glyph = svg(
        "g",
        {
          transform:
            ports[0].name === "A" ? "" : "translate(110 0) scale(-1 1)",
        },
        g,
      );
      line(glyph, "M32 45 h12 M44 33 l20 12 -20 12 Z M65 32 v26 M65 45 h13");
      if (p.type === "led")
        line(
          glyph,
          "M55 31 l9 -9 -5 1 m5 -1 -1 5 M64 32 l9 -9 -5 1 m5 -1 -1 5",
        );
    }
    ports.forEach((v, i) =>
      txt(i ? w - 9 : 9, y + 18, v.name, { "font-size": 10 }),
    );
  } else if (p.type === "potentiometer") {
    path("M74 0 V36 l-7 4 14 7 -14 7 14 7 -14 7 14 7 -7 4 V116");
    path("M0 59 H59 l-7 -4 m7 4 -7 4");
    txt(94, 50, name, { "text-anchor": "start", "font-weight": 700 });
    txt(24, 53, "SIG", { "font-size": 10 });
    txt(79, 15, "VCC", { "text-anchor": "start", "font-size": 10 });
    txt(79, 110, "GND", { "text-anchor": "start", "font-size": 10 });
  } else {
    svg(
      "rect",
      {
        x: 10,
        y: 13,
        width: w - 20,
        height: h - 26,
        fill: p.board ? "#f1f7f9" : "#fafafa",
        stroke: ink,
        "stroke-width": 2,
        rx: 2,
      },
      g,
    );
    txt(w / 2, 43, name, { "font-weight": 700 });
    for (const v of ports) {
      const side = v.layoutOptions["elk.port.side"],
        t = displayPin(p, v.name);
      if (side === "WEST") {
        path("M0 " + v.y + " H10");
        txt(17, v.y + 4, t, { "text-anchor": "start" });
      }
      if (side === "EAST") {
        path("M" + (w - 10) + " " + v.y + " H" + w);
        txt(w - 17, v.y + 4, t, { "text-anchor": "end" });
      }
      if (side === "NORTH") {
        path("M" + v.x + " 0 V13");
        txt(v.x, 26, t, { "font-size": 10 });
      }
      if (side === "SOUTH") {
        path("M" + v.x + " " + (h - 13) + " V" + h);
        txt(v.x, h - 21, t, { "font-size": 10 });
      }
    }
  }
  for (const v of ports) {
    const net = netFor?.get(v.name);
    svg(
      "circle",
      { cx: v.x, cy: v.y, r: 2.2, fill: net ? ink : "white", stroke: ink },
      g,
    );
    if (net) {
      const hit = svg(
        "circle",
        { cx: v.x, cy: v.y, r: 9, fill: "transparent", cursor: "pointer" },
        g,
      );
      svg("title", {}, hit, name + " / " + displayPin(p, v.name) + " · " + net);
      hit.onclick = () => pick(net);
    }
  }
}
function junctions(paths) {
  const points = new Map(),
    segments = [];
  for (const ps of paths) {
    for (let i = 0; i < ps.length; i++) {
      const p = ps[i];
      points.set(p.x + "," + p.y, p);
      if (i) segments.push([ps[i - 1], p]);
    }
  }
  return [...points.values()].filter(({ x, y }) => {
    const dirs = new Set();
    for (const [a, b] of segments) {
      if (
        a.x === x &&
        b.x === x &&
        y >= Math.min(a.y, b.y) &&
        y <= Math.max(a.y, b.y)
      ) {
        if (Math.min(a.y, b.y) < y) dirs.add("N");
        if (Math.max(a.y, b.y) > y) dirs.add("S");
      } else if (
        a.y === y &&
        b.y === y &&
        x >= Math.min(a.x, b.x) &&
        x <= Math.max(a.x, b.x)
      ) {
        if (Math.min(a.x, b.x) < x) dirs.add("W");
        if (Math.max(a.x, b.x) > x) dirs.add("E");
      }
    }
    return dirs.size > 2;
  });
}
export async function showSchematic(parent, snapshot) {
  const { parts, pins, nets } = electricalDrawing(snapshot);
  const devices = parts.filter((p) => !p.type.startsWith("breadboard"));
  const { models, graph, edgeNets } = plan(devices, pins, nets);
  engine ??= new Elk({
    workerUrl: new URL("./breadboard-layout/elk-worker.min.js", import.meta.url)
      .href,
  });
  const positioned = await engine.layout(graph);
  const sheet = html("section");
  sheet.className = "bbx-sheet";
  const svgRoot = svg("svg", {
    role: "img",
    "aria-label": "Arduino pins and components connected by orthogonal wires",
    viewBox: "0 0 " + positioned.width + " " + positioned.height,
  });
  svgRoot.style.cssText =
    "display:block;background:white;width:100%;min-width:" +
    Math.min(2400, Math.max(460, positioned.width * 0.9)) +
    "px;max-height:70vh;";
  const groups = new Map(),
    deviceGroups = new Map(),
    paths = new Map(nets.map((n) => [n.label, []]));
  for (const e of positioned.edges || [])
    for (const s of e.sections || [])
      paths
        .get(edgeNets.get(e.id))
        .push([s.startPoint, ...(s.bendPoints || []), s.endPoint]);
  const list = html("dl"),
    focus = html(
      "p",
      "Select a wire or a labeled pin to trace its connections.",
    );
  focus.setAttribute("aria-live", "polite");
  let selected = null;
  function pick(name) {
    selected = selected === name ? null : name;
    const traced = new Set(selected ? [selected] : []),
      queue = [...traced],
      steps = [];
    const byName = new Map(nets.map((n) => [n.label, n])),
      byId = new Map(devices.map((p) => [p.id, p]));
    for (let i = 0; i < queue.length; i++) {
      const n = byName.get(queue[i]);
      if (!n || n.rail) continue;
      for (const endpoint of n.nodes) {
        const p = byId.get(endpoint.id);
        if (!p || pinOrder[p.type]?.length !== 2) continue;
        if (!steps.includes(p.name)) steps.push(p.name);
        for (const other of pins.get(p.id) || [])
          if (!traced.has(other.label)) {
            traced.add(other.label);
            queue.push(other.label);
          }
      }
    }
    for (const [k, g] of groups)
      g.setAttribute("opacity", !selected || traced.has(k) ? "1" : "0.14");
    for (const [id, g] of deviceGroups) {
      const connected = (pins.get(id) || []).some((v) => v.label === selected);
      g.setAttribute(
        "opacity",
        !selected || connected || steps.includes(byId.get(id)?.name)
          ? "1"
          : "0.35",
      );
    }
    for (const b of list.querySelectorAll("button"))
      b.setAttribute("aria-pressed", String(b.textContent === selected));
    focus.textContent = selected
      ? "Tracing " +
        selected +
        (steps.length ? " through " + steps.join(", ") : "") +
        ". Connected nets: " +
        [...traced].join(", ") +
        "."
      : "Select a wire or a labeled pin to trace its connections.";
  }
  nets.forEach((n, i) => {
    const color =
      n.rail === "ground"
        ? "#252d36"
        : n.rail === "power"
          ? "#b13c31"
          : colors[i % colors.length];
    const g = svg("g", { "data-net": n.label }, svgRoot);
    groups.set(n.label, g);
    const lines = paths.get(n.label);
    const d = lines
      .map((ps) =>
        ps.map((v, i) => (i ? "L" : "M") + v.x + " " + v.y).join(" "),
      )
      .join(" ");
    if (d) {
      line(g, d, "white", 6);
      line(g, d, color, 2.5);
      const hit = line(g, d, "transparent", 12);
      hit.style.cursor = "pointer";
      svg("title", {}, hit, n.label);
      hit.onclick = () => pick(n.label);
    }
    for (const pt of junctions(lines))
      svg("circle", { cx: pt.x, cy: pt.y, r: 3.8, fill: color }, g);
    const dt = html("dt"),
      btn = html("button", n.label);
    btn.type = "button";
    btn.setAttribute("aria-pressed", "false");
    btn.onclick = () => pick(n.label);
    dt.append(btn);
    list.append(
      dt,
      html("dd", n.nodes.map((x) => x.id + " / " + x.pin).join(" · ")),
    );
  });
  const placed = new Map(positioned.children.map((c) => [c.id, c]));
  for (const m of models) {
    const pos = placed.get(m.id),
      p = m.part;
    const g = svg(
      "g",
      {
        transform: "translate(" + pos.x + " " + pos.y + ")",
        ...(p.socket ? {} : { "data-device": p.id }),
      },
      svgRoot,
    );
    deviceGroups.set(p.id, g);
    paintPart(
      g,
      m,
      new Map((pins.get(p.id) || []).map((v) => [v.pin, v.label])),
      pick,
    );
  }
  const wrapper = html("div");
  wrapper.style.cssText =
    "overflow:auto;border:1px solid #bfd1c8;background:white;margin-bottom:16px";
  wrapper.append(svgRoot);
  sheet.append(
    html("h3", "Electrical schematic"),
    focus,
    wrapper,
    html("h3", "Connected pins"),
    list,
  );
  parent.replaceChildren(sheet);
}
