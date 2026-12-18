// TOOLS > HEPHAESTUS > ROSPIDER (2026-12-05): operator pane for the ROSpider through the Jetson's rosbridge.
// Owner decisions P1-P4 (Build Docs/Hephaestus/ROSpider/08 - Hephaestus Integration/ROBOT-PANE-REFERENCE-20261205.md).
// All authority, limits and STOP logic live in hep_supervisor on the robot; this pane only asks through /hep/command.
import * as THREE from '/static/vendor/three/0.170.0/three.module.min.js';
import { OrbitControls } from '/static/vendor/three/0.170.0/addons/OrbitControls.js';
import { STLLoader } from '/static/vendor/three/0.170.0/addons/STLLoader.js';
import { RoomEnvironment } from '/static/vendor/three/0.170.0/addons/RoomEnvironment.js';
import { GLTFLoader } from '/static/vendor/three/0.170.0/addons/GLTFLoader.js';
import URDFLoader from '/static/vendor/urdf-loader/0.13.1/URDFLoader.js';

// Finishes after the real robot (Hiwonder product photo): brushed anodized-aluminium brackets and leg covers,
// black bus servos, black rubber feet, black gripper and lidar, silver depth camera. Each URDF mesh is one part,
// so the finish goes by mesh file name.
const FINISH = {
  alu: { color: 0x9aa1a9, metalness: 0.75, roughness: 0.4 },
  servo: { color: 0x1d1f23, metalness: 0.25, roughness: 0.55 },
  body: { color: 0x4c5158, metalness: 0.6, roughness: 0.45 },     // plates + servos + electronics in one mesh
  rubber: { color: 0x0d0d0e, metalness: 0.0, roughness: 0.92 },
  black: { color: 0x17181b, metalness: 0.35, roughness: 0.45 },
  camera: { color: 0x878d95, metalness: 0.6, roughness: 0.4 },
};
// Controllers and voice box, installed as in Hiwonder's ROSpider User Manual 1.2.1 (pp. 11-13, Jetson Orin Nano/NX;
// pp. 23-27, voice devices), owner 14:43: the Orin goes in bare, no case. Rear body bay of base_link (ROS, z up, m):
// deck top z 0.035, top sheet-metal plate z 0.093-0.094, rear wall x -0.10; the bay opens on the robot's sides.
// Owner 15:27: positions corrected from the manual's side view (p. 23): ports face the robot's right side. Bottom up:
//   STM32 ROS Robot Controller (RRC) on the deck, switch / battery terminal / charger to the right side; Jetson Orin
//   Nano dev kit on long M2.5 copper standoffs, port row to the right side (DC jack rearmost, 40-pin header at the
//   front end), fan under the top plate's opening; Hiwonder expansion board on the 40-pin header; Wi-Fi antenna
//   on two copper standoffs; then the top plate. The WonderEcho Pro sits on the top plate (four inner M4 holes). Both
//   are already in Hiwonder's body mesh, so they are split out of it (SPLIT) rather than drawn again.
// Sizes: Orin dev kit 100 x 79 mm, 21 mm high with feet (NVIDIA); RRC about 95 x 72 mm (scaled from the manual photo);
// expansion board and antenna sizes estimated from the manual pictures.
const PAYLOAD = {
  rrc: { size: [0.072, 0.095], at: [-0.045, 0.0, 0.035] },                 // on the deck; switch, terminal and charger to the right side
  orin: { size: [0.100, 0.079], at: [-0.040, -0.010, 0.0735] },            // carrier bottom on long standoffs, ports to the right
                                                                            // side, fan under the top-plate opening
  expansion: { size: [0.026, 0.056], at: [0.006, -0.0035, 0.0841] },        // on the 40-pin header at the Orin's front end
  antenna: { size: [0.012, 0.050], at: [-0.086, 0.012, 0.0885] },          // flat antenna on two standoffs at the rear end
};
// Body-mesh triangles that are really separate parts: the voice box above the top plate, and the top plate itself
const SPLIT = [
  ['wonderecho', (x, y, z) => z > 0.0945 && x < 0.02 && Math.abs(y) < 0.055],
  ['top_plate', (x, y, z) => z > 0.0885 && z <= 0.0945 && x < 0.02 && Math.abs(y) < 0.06],
];

// Bill of materials for the exploded view. Each Hiwonder URDF mesh is one part; matched by mesh/part name.
// Part numbers are Hephaestus item numbers (HEP-RSP-nnn); vendor identifiers are given where verified.
const BOM = [
  ['HEP-RSP-001', 'Body chassis: plates, body servos, deck and top plate (Hiwonder)', 1, /^base_link\./],
  ['HEP-RSP-010', 'Hip (coxa) bus servo with bracket (Hiwonder)', 6, /^coxa_/],
  ['HEP-RSP-011', 'Femur leg bracket assembly (Hiwonder)', 6, /^femur_/],
  ['HEP-RSP-012', 'Knee (tibia) bus servo section (Hiwonder)', 6, /^tibla_/],
  ['HEP-RSP-013', 'Lower leg with aluminium cover and foot (Hiwonder)', 6, /^end_/],
  ['HEP-RSP-020', 'Lidar (Hiwonder)', 1, /^lidar_link\./],
  ['HEP-RSP-021', 'IMU / lidar mount (Hiwonder imu_link)', 1, /^imu_link\./],
  ['HEP-RSP-030', 'Arm base turntable servo (Hiwonder link1)', 1, /^link1\./],
  ['HEP-RSP-031', 'Arm shoulder link (Hiwonder link2)', 1, /^link2\./],
  ['HEP-RSP-032', 'Arm elbow link (Hiwonder link3)', 1, /^link3\./],
  ['HEP-RSP-033', 'Arm wrist link (Hiwonder link4)', 1, /^link4\./],
  ['HEP-RSP-034', 'Arm wrist roll link (Hiwonder link5)', 1, /^link5\./],
  ['HEP-RSP-035', 'Gripper body (Hiwonder)', 1, /^gripper_link\./],
  ['HEP-RSP-036', 'Gripper finger (Hiwonder)', 2, /^[rl]_link\./],
  ['HEP-RSP-037', 'Gripper finger linkage (Hiwonder)', 4, /^[rl]_(in|out)_link\./],
  ['HEP-RSP-040', 'Depth camera bracket (Hiwonder)', 1, /^camera_connect_link\./],
  ['HEP-RSP-041', 'Depth camera (Hiwonder)', 1, /^depth_cam_link\./],
  ['HEP-RSP-050', 'NVIDIA Jetson Orin Nano 8GB Dev Kit Super, S/N 1421225031928 (bare, no case; NVIDIA CAD)', 1, 'orin'],
  ['HEP-RSP-057', 'Samsung 990 EVO Plus 2 TB NVMe SSD, M.2 2280, Orin Key M slot (underside); boot/root', 1, 'ssd'],
  ['HEP-RSP-051', 'Hiwonder expansion board on the Orin 40-pin header', 1, 'expansion'],
  ['HEP-RSP-052', 'Wi-Fi antenna, flat, on copper standoffs', 1, 'antenna'],
  ['HEP-RSP-053', 'Hiwonder STM32 robot controller (RRC), STM32F407VET6, about 95 x 72 mm', 1, 'rrc'],
  ['HEP-RSP-054', 'M2.5 single-pass copper standoff (Orin and antenna mounting)', 4, 'standoff'],
  ['HEP-RSP-055', 'Top sheet-metal plate over the controller bay (from Hiwonder body mesh)', 1, 'top_plate'],
  ['HEP-RSP-056', 'Hiwonder WonderEcho Pro AI voice box, on the top plate (from Hiwonder body mesh)', 1, 'wonderecho'],
].map(([pn, desc, qty, match], i) => ({ item: i + 1, pn, desc, qty, match }));
function bomFor(key) {
  return BOM.find((b) => (typeof b.match === 'string' ? b.match === key : b.match.test(key)));
}
function box(THREE_, w, d, h, mat, x = 0, y = 0, z = 0) {      // w along x, d along y, h up from z
  const m = new THREE_.Mesh(new THREE_.BoxGeometry(w, d, h), mat);
  m.position.set(x, y, z + h / 2);
  return m;
}
function post(THREE_, r, h, mat, x, y, z) {                     // vertical cylinder standing on z
  const m = new THREE_.Mesh(new THREE_.CylinderGeometry(r, r, h, 10), mat);
  m.rotation.x = Math.PI / 2; m.position.set(x, y, z + h / 2);
  return m;
}
function buildPayload(THREE_, mats, onTexture) {
  const g = new THREE_.Group(); g.name = 'hep_payload';
  const pcb = new THREE_.MeshStandardMaterial({ color: 0x14181c, metalness: 0.2, roughness: 0.6 });
  const chip = new THREE_.MeshStandardMaterial({ color: 0x0c0d0f, metalness: 0.3, roughness: 0.5 });
  const port = new THREE_.MeshStandardMaterial({ color: 0xc8ccd2, metalness: 0.9, roughness: 0.3 });
  const brass = new THREE_.MeshStandardMaterial({ color: 0xb8913a, metalness: 0.9, roughness: 0.35 });
  const led = new THREE_.MeshStandardMaterial({ color: 0x1e88ff, emissive: 0x1e88ff, emissiveIntensity: 1.2 });
  const part = (name, x, y, z) => { const p = new THREE_.Group(); p.name = name; p.position.set(x, y, z); g.add(p); return p; };
  // RRC (STM32) on the deck, on 5 mm standoffs: the photo-textured board (buildRrcBoard), turned so the power switch,
  // battery terminal and charger face the robot's right side (manual p. 23). Board top at z 0.0416.
  { const [x, y, z] = PAYLOAD.rrc.at, r = part('rrc', x, y, z + 0.0056);
    const board = buildRrcBoard(THREE_, onTexture, { labels: false }).group; board.rotation.z = Math.PI / 2; r.add(board);
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) r.add(post(THREE_, 0.0022, 0.0040, brass, sx * 0.028, sy * 0.040, -0.0056)); }
  // Long copper standoffs carrying the Orin (front corners; the rear corners take M2.5 screws), deck to carrier
  { const [x, y, z] = PAYLOAD.orin.at;
    for (const sy of [-1, 1]) {
      const s = part('standoff', x + 0.046, y + sy * 0.0355, 0.035);
      s.add(post(THREE_, 0.0025, z - 0.035, brass, 0, 0, 0));
    } }
  // Jetson Orin Nano dev kit, bare: NVIDIA's CAD (buildOrinCad), port row to the right side, 40-pin header at the front
  { const [x, y, z] = PAYLOAD.orin.at, o = part('orin', x, y, z);
    o.add(buildOrinCad(THREE_, onTexture, { labels: false, ssd: false }).group); }     // CAD port edge (-y) = robot right
  { const [x, y, z] = PAYLOAD.orin.at, d = part('ssd', x + SSD_AT[0], y + SSD_AT[1], z + SSD_AT[2]); d.add(buildSsd(THREE_)); }
  // Hiwonder expansion board on the 40-pin header (status LED1, keys)
  { const [w, d] = PAYLOAD.expansion.size, [x, y, z] = PAYLOAD.expansion.at, e = part('expansion', x, y, z);
    e.add(box(THREE_, w, d, 0.0016, pcb, 0, 0, 0));
    e.add(box(THREE_, 0.003, 0.003, 0.001, led, w / 2 - 0.006, -d / 2 + 0.004, 0.0016));
    for (const ex of [-0.012, 0.0]) e.add(box(THREE_, 0.006, 0.006, 0.003, chip, ex, -d / 2 + 0.006, 0.0016)); }
  // Flat Wi-Fi antenna on two copper standoffs (manual p. 12 step 2)
  { const [w, d] = PAYLOAD.antenna.size, [x, y, z] = PAYLOAD.antenna.at, a = part('antenna', x, y, z);
    a.add(box(THREE_, w, d, 0.0012, mats.black, 0, 0, 0)); }
  { const [x, y, z] = PAYLOAD.antenna.at;
    for (const sy of [-1, 1]) {
      const s = part('standoff', x, y + sy * 0.018, PAYLOAD.orin.at[2] + 0.0016);
      s.add(post(THREE_, 0.0025, z - PAYLOAD.orin.at[2] - 0.0016, brass, 0, 0, 0));
    } }
  for (const c of g.children) c.userData.bom = bomFor(c.name);
  return g;
}
// The voice box and top plate are part of Hiwonder's body mesh; split those triangles into their own meshes.
function splitBody(THREE_, geom, bodyMat, partMats) {
  const pos = geom.getAttribute('position'), nor = geom.getAttribute('normal');
  const keep = SPLIT.map(() => []).concat([[]]), keepN = keep.map(() => []);
  for (let t = 0; t < pos.count; t += 3) {
    let cx = 0, cy = 0, cz = 0;
    for (let k = 0; k < 3; k++) { cx += pos.getX(t + k); cy += pos.getY(t + k); cz += pos.getZ(t + k); }
    let i = SPLIT.findIndex(([, f]) => f(cx / 3, cy / 3, cz / 3)) + 1;   // 0 = body
    for (let k = 0; k < 3; k++) {
      keep[i].push(pos.getX(t + k), pos.getY(t + k), pos.getZ(t + k));
      if (nor) keepN[i].push(nor.getX(t + k), nor.getY(t + k), nor.getZ(t + k));
    }
  }
  const make = (i, mat, name) => {
    const gg = new THREE_.BufferGeometry();
    gg.setAttribute('position', new THREE_.Float32BufferAttribute(keep[i], 3));
    if (nor) gg.setAttribute('normal', new THREE_.Float32BufferAttribute(keepN[i], 3)); else gg.computeVertexNormals();
    const m = new THREE_.Mesh(gg, mat); m.name = name; m.userData.bom = bomFor(name); return m;
  };
  const grp = new THREE_.Group();
  grp.add(make(0, bodyMat, 'base_link.stl'), ...SPLIT.map(([name], k) => make(k + 1, partMats[k], name)));
  return grp;
}


// ---------------- PORTS view (owner 14:55): each controller on its own, iso view, rotate by hand, pick a port ----------
// Numbering ①-⑦ is Hiwonder's (ROSpider User Manual 1.2.2.2 Jetson Orin Nano p. 31, 1.2.2.4 STM32 controller p. 33).
// Orin specs: NVIDIA Jetson Orin Nano Developer Kit user guide / carrier board spec. STM32 link details: Hiwonder source
// (Build Docs .../07/STM32-RRC-REVIEW-20261205.md). Items marked VERIFY are not yet checked on our unit (delivery 12-08).
// Boards: Orin from NVIDIA's CAD (buildOrinCad); STM32 from the manual photo (buildRrcBoard). Units m.
const ORIN_PORTS = [
  ['①', 'DC power jack', ['5.5 x 2.5 mm barrel', '19 V supply with the dev kit; 20 V max', 'TALOS-01: fed from STM32 port ③ (VERIFY voltage first)']],
  ['②', 'DisplayPort', ['DisplayPort 1.2 (+MST); the only display output', 'TALOS-01: virtual display emulator (dummy plug) for remote desktop']],
  ['③', 'USB-A, upper left', ['USB 3.2 Gen2, 10 Gb/s', 'TALOS-01: depth camera (Aurora 930, USB 2.0, 5 V 1.5 A)']],
  ['④', 'USB-A, upper right', ['USB 3.2 Gen2, 10 Gb/s', 'TALOS-01: STM32 controller link (/dev/rrc, 1,000,000 baud)']],
  ['⑤', 'USB-A, lower left', ['USB 3.2 Gen2, 10 Gb/s', 'TALOS-01: custom expansion port (free)']],
  ['⑥', 'USB-A, lower right', ['USB 3.2 Gen2, 10 Gb/s', 'TALOS-01: microphone array / WonderEcho Pro (USB audio)']],
  ['⑦', 'Ethernet', ['Gigabit Ethernet, RJ45', 'Lab: 192.168.0.39 (enP8p1s0, reserved)']],
  ['', 'USB-C', ['USB 3.2 Type-C: host, device and recovery mode', 'No display output']],
  ['', '40-pin expansion header', ['UART, SPI, I2S, I2C, GPIO (3.3 V logic)', 'TALOS-01: Hiwonder expansion board (LED1, keys, LiDAR/I2C breakout)']],
  ['', 'MIPI CSI camera connectors (x2)', ['22-pin, 0.5 mm pitch, MIPI CSI-2', 'Not used on TALOS-01']],
  ['', 'microSD slot (module underside, back edge)', ['UHS-I, push-push', 'Ours: 461 GB exFAT card, label SDCARD (data, not boot)', 'Position along the edge approximate']],
  ['', 'M.2 Key M 2280: Samsung 990 EVO Plus 2 TB', ['PCIe 3.0 x4 NVMe slot on the underside (990 is PCIe 4.0, runs at 3.0 x4 here)', 'Boot and root (L4T R36.5)', 'Slot position approximate: NVIDIA publishes no coordinates']],
  ['', 'M.2 Key E 2230 (underside)', ['Wi-Fi/Bluetooth card (populated)', 'Ours: RTL8822CE; antennas needed off the bench']],
  ['', 'Fan + heatsink', ['Module thermal solution', 'Keep the intake clear under the top plate']],
];
const RRC_PORTS = [
  ['①', '5 V output (USB-C)', ['Powers a Jetson Nano or Raspberry Pi 5', 'Not used with the Orin Nano']],
  ['②', 'Controller communication (USB-C)', ['USB serial, WCH 1a86:55d4, enumerates as /dev/rrc (ttyACM0)', '1,000,000 baud 8N1; to Orin USB ④', 'VERIFY on our board (12-08)']],
  ['③', 'Orin power out + arm servo port', ['Jetson Orin Nano / Orin NX power and robotic-arm bus servo chain', 'Battery-level supply: VERIFY voltage, current and polarity before the Orin is connected']],
  ['④', 'Wireless controller receiver (USB)', ['Gamepad USB receiver, fitted at delivery', 'Reported as FUNC 8 GAMEPAD frames']],
  ['⑤', '12.6 V charger input', ['DC barrel', 'Charge with the robot OFF; about 2-3 h from 10 V']],
  ['⑥', 'Battery input (screw terminal)', ['11.1 V 6000 mAh Li-ion pack', 'Stop and recharge below 10 V']],
  ['⑦', 'Power switch', ['Only hardware disconnect in the manual', 'VERIFY whether it also cuts the Orin']],
  ['', 'STM32F407VET6 MCU', ['Low-level controller: bus servos, PWM servos, buzzer, LEDs, keys', 'RRC protocol over port ②']],
  ['', 'QMI8658 IMU', ['6-axis accelerometer + gyroscope', 'Published as ~/imu_raw at about 50 Hz']],
  ['', 'Buzzer', ['RRC FUNC 2', 'Pane: BEEP']],
  ['', 'Keys K1 / K2', ['Programmable buttons', 'Reported as FUNC 6 key events']],
  ['', 'OLED display (I2C header)', ['The display is on the front frame under the lidar; its cable plugs in here', 'Two lines of 20 characters, RRC FUNC 10; pane: ACT > OLED text', 'VERIFY which of the two headers it is fitted to (12-08)']],
];

function portLabelSprite(T, text) {
  const c = document.createElement('canvas'); c.width = c.height = 64;
  const x = c.getContext('2d');
  x.fillStyle = 'rgba(4,8,14,.85)'; x.beginPath(); x.arc(32, 32, 28, 0, Math.PI * 2); x.fill();
  x.strokeStyle = '#62dbff'; x.lineWidth = 3; x.stroke();
  x.fillStyle = '#ffffff'; x.font = 'bold 34px system-ui, sans-serif'; x.textAlign = 'center'; x.textBaseline = 'middle';
  x.fillText(text, 32, 34);
  const s = new T.Sprite(new T.SpriteMaterial({ map: new T.CanvasTexture(c), depthTest: false }));
  s.scale.set(0.009, 0.009, 1); s.renderOrder = 10;
  return s;
}
function portKit(T) {
  const M = (color, metal = 0.3, rough = 0.55, extra = {}) => new T.MeshStandardMaterial({ color, metalness: metal, roughness: rough, ...extra });
  return { black: M(0x17181b, 0.35, 0.45), chip: M(0x0c0d0f), metal: M(0xc8ccd2, 0.9, 0.3), white: M(0xe8e6df, 0.1, 0.6),
    term: M(0x1e63c9, 0.1, 0.5) };
}
// STM32 ROS robot controller, realistic: the PCB is the manual's top-down photo (p. 33; callouts removed, board cut out)
// on a 1.6 mm board, with the tall connectors in 3D at their photo positions. Photo crop 980 x 740 px; scale estimated
// from the board width (about 85 mm between the edge connectors) -> 0.097 mm/px. Board top at z 0, x right, y up.
const RRC_PX = 0.000097, RRC_W = 980, RRC_H = 740;
const rrcXY = (px, py) => [(px - RRC_W / 2) * RRC_PX, (RRC_H / 2 - py) * RRC_PX];
let rrcTexture = null;
// The OLED's picture: one canvas, repainted from /hep/state, shown on the robot's front frame (buildOled).
let oledCanvas = null, oledTexture = null, oledShown = null;
function paintOled(T, lines) {
  if (!oledCanvas) { oledCanvas = document.createElement('canvas'); oledCanvas.width = 256; oledCanvas.height = 64; }
  const key = lines ? lines.join('\n') : null;
  if (oledTexture && key === oledShown) return false;
  oledShown = key;
  const x = oledCanvas.getContext('2d');
  x.fillStyle = '#020405'; x.fillRect(0, 0, 256, 64);
  if (lines) {                                   // lit: white characters like the SSD1306; dark when there is no state
    x.fillStyle = '#e8f6ff'; x.font = '600 19px ui-monospace, Menlo, monospace'; x.textBaseline = 'middle';
    x.fillText((lines[0] || '').slice(0, 20), 6, 18); x.fillText((lines[1] || '').slice(0, 20), 6, 46);
  }
  if (!oledTexture && T) { oledTexture = new T.CanvasTexture(oledCanvas); oledTexture.colorSpace = T.SRGBColorSpace; oledTexture.anisotropy = 4; }
  if (oledTexture) oledTexture.needsUpdate = true;
  return true;
}
// The OLED in its window in the front frame, under the lidar (owner 2026-12-07 13:02). The window is the 34 x 11 mm
// recess in the body mesh's front plate, above its two holes: floor at x 0.11923 (the plate face is at 0.1207),
// y -0.017..0.017, z 0.0155..0.0265, measured from base_link.STL (its visual origin is the link's). Screen forward.
function buildOled(T) {
  paintOled(T, null);
  const o = new T.Group(); o.name = 'hep_oled';
  const face = new T.Matrix4().makeBasis(new T.Vector3(0, 1, 0), new T.Vector3(0, 0, 1), new T.Vector3(1, 0, 0));   // text runs left to right seen from the front
  const bezel = new T.Mesh(new T.PlaneGeometry(0.0336, 0.0106), new T.MeshStandardMaterial({ color: 0x05080b, metalness: 0.1, roughness: 0.35 }));
  const glass = new T.Mesh(new T.PlaneGeometry(0.032, 0.008), new T.MeshBasicMaterial({ map: oledTexture, toneMapped: false }));
  bezel.quaternion.setFromRotationMatrix(face); glass.quaternion.setFromRotationMatrix(face); glass.position.x = 0.0002;
  o.add(bezel, glass); o.position.set(0.11923 + 0.0003, 0, 0.021);
  return o;
}

function buildRrcBoard(T, onReady, { labels = true } = {}) {
  const k = portKit(T), g = new T.Group(), ports = [];
  if (!rrcTexture) { rrcTexture = new T.TextureLoader().load('/static/hephaestus/rrc_top.png?v=1', () => onReady?.()); rrcTexture.colorSpace = T.SRGBColorSpace; rrcTexture.anisotropy = 4; }
  else onReady?.();
  const W = RRC_W * RRC_PX, H = RRC_H * RRC_PX;
  const top = new T.MeshBasicMaterial({ map: rrcTexture, alphaTest: 0.5, toneMapped: false });      // a photo: shown as photographed
  const edge = new T.MeshBasicMaterial({ map: rrcTexture, color: 0x111111, alphaTest: 0.5, side: T.DoubleSide });
  const plane = (mat, z) => { const m = new T.Mesh(new T.PlaneGeometry(W, H), mat); m.position.z = z; return m; };
  g.add(plane(top, 0));
  for (let i = 1; i <= 4; i++) g.add(plane(edge, -0.0004 * i));                  // 1.6 mm board edge, layered
  const hit = new T.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false });   // pick areas over printed parts
  const add = (i, ...meshes) => { meshes.forEach((m) => { m.userData.port = RRC_PORTS[i]; g.add(m); ports.push(m); }); };
  const at = (mesh, px, py, z = 0) => { const [x, y] = rrcXY(px, py); mesh.position.x += x; mesh.position.y += y; mesh.position.z += z; return mesh; };
  const bx = (mat, w, d, h) => { const m = new T.Mesh(new T.BoxGeometry(w, d, h), mat); m.position.z = h / 2; return m; };
  const label = (i, px, py, z) => { if (!labels) return; const s = portLabelSprite(T, RRC_PORTS[i][0]); const [x, y] = rrcXY(px, py); s.position.set(x, y, z); s.userData.port = RRC_PORTS[i]; g.add(s); ports.push(s); };
  // ① ② USB-C receptacles on the right edge (opening to +x)
  const usbc = () => { const m = new T.Mesh(new T.CapsuleGeometry(0.0016, 0.0057, 4, 12), k.metal); m.position.z = 0.0016; return m; };
  add(0, at(usbc(), 955, 120)); label(0, 1010, 120, 0.006);
  add(1, at(usbc(), 955, 262)); label(1, 1010, 262, 0.006);
  // ③ four white 4-pin connectors, 2 x 2
  for (const [px, py] of [[748, 488], [800, 488], [748, 568], [800, 568]]) {
    const c = bx(k.white, 0.0046, 0.0072, 0.0058); add(2, at(c, px, py));
    const slot = bx(k.chip, 0.0030, 0.0060, 0.0004); add(2, at(slot, px, py, 0.0058));
  }
  label(2, 860, 528, 0.010);
  // ④ USB-A receptacle lying flat at the bottom edge (USB-OTG), opening to -y
  { const c = bx(k.metal, 0.0133, 0.0062, 0.0058); add(3, at(c, 770, 655)); const m = bx(k.chip, 0.0110, 0.0006, 0.0018); add(3, at(m, 770, 688, 0.0020)); label(3, 770, 720, 0.010); }
  // ⑤ DC barrel jack, opening to -x
  { const c = bx(k.black, 0.0140, 0.0090, 0.0108); add(4, at(c, 242, 654)); const h = new T.Mesh(new T.CylinderGeometry(0.0032, 0.0032, 0.001, 20), k.chip); h.rotation.z = Math.PI / 2; add(4, at(h, 168, 654, 0.0058)); label(4, 150, 654, 0.016); }
  // ⑥ blue two-way screw terminal
  { const c = bx(k.term, 0.0080, 0.0100, 0.0095); add(5, at(c, 262, 546)); for (const py of [522, 570]) { const s = new T.Mesh(new T.CylinderGeometry(0.0018, 0.0018, 0.0006, 16), k.metal); s.rotation.x = Math.PI / 2; add(5, at(s, 262, py, 0.0098)); } label(5, 205, 546, 0.016); }
  // ⑦ slide power switch on the left edge
  { const c = bx(k.metal, 0.0110, 0.0170, 0.0075); add(6, at(c, 62, 249)); const knob = bx(k.chip, 0.0040, 0.0035, 0.0040); add(6, at(knob, 0, 249, 0.0018)); label(6, 20, 160, 0.012); }
  // printed parts: STM32, IMU, buzzer, keys (pick areas only; the photo shows them)
  const area = (i, px, py, w, d) => { const m = at(bx(hit, w, d, 0.002), px, py); m.userData.hit = true; add(i, m); };
  area(7, 497, 151, 0.0135, 0.0130);
  area(8, 607, 346, 0.0040, 0.0040);
  { const bz = new T.Mesh(new T.CylinderGeometry(0.0046, 0.0046, 0.0040, 24), k.black); bz.rotation.x = Math.PI / 2; bz.position.z = 0.002; add(9, at(bz, 510, 617)); }
  area(10, 167, 345, 0.0060, 0.0035); area(10, 167, 382, 0.0060, 0.0035);
  // The OLED's I2C header (first SCL/SDA/GND/5V header at the top edge). The display itself is on the front frame
  // under the lidar (buildOled), on a cable from here.
  { const pins = new T.Mesh(new T.BoxGeometry(0.0102, 0.0025, 0.0025), k.black); pins.position.z = 0.00125;
    pins.userData.port = RRC_PORTS[11]; ports.push(pins); g.add(at(pins, 437, 15)); }
  return { group: g, ports, size: [W, H] };
}

// Jetson Orin Nano dev kit from NVIDIA's own 3D CAD (Jetson_OrinNano_simplified.step, Jetson Download Center, owner
// download 2026-12-05 15:10), converted locally to /static/hephaestus/orin_devkit.glb (rospider/tools/step2glb.py).
// The CAD comes in default colours, so finishes are set by its material; the plastic base (Board_Frame) is left out
// because on the ROSpider the board goes in bare. Ports are located from the CAD (glTF frame: x along the port edge,
// y up, z toward the port edge; carrier top at y 0.0016). The simplified CAD has no M.2 cards; those are marked areas.
const ORIN_FINISH = {
  mat_1: { color: 0x1a1c1f, metalness: 0.55, roughness: 0.45 },     // module, heatsink, fan
  mat_3: { color: 0x1d2522, metalness: 0.2, roughness: 0.6 },       // carrier PCB and parts
  mat_2: { color: 0xc5c9cf, metalness: 0.85, roughness: 0.3 },      // USB / DP shells
  mat_4: { color: 0x111214, metalness: 0.3, roughness: 0.5 },
  mat_5: { color: 0x8a1a1a, metalness: 0.1, roughness: 0.5 },
  mat_6: { color: 0xdedede, metalness: 0.1, roughness: 0.5 },
  mat_7: { color: 0xc9a24a, metalness: 0.9, roughness: 0.35 },      // header pins
};
// [port index in ORIN_PORTS, centre x, y, z, size x, y, z, label offset y]  (glTF metres)
const ORIN_CAD_PORTS = [
  [0, 0.0020, 0.0071, 0.0114, 0.0094, 0.0110, 0.0145, 0.012],     // ① DC jack
  [1, 0.0188, 0.0050, 0.0115, 0.0181, 0.0071, 0.0146, 0.010],     // ② DisplayPort
  [2, 0.0386, 0.0140, 0.0099, 0.0152, 0.0090, 0.0180, 0.010],     // ③ USB upper left
  [4, 0.0386, 0.0058, 0.0099, 0.0152, 0.0082, 0.0180, -0.010],    // ⑤ USB lower left
  [3, 0.0556, 0.0140, 0.0099, 0.0152, 0.0090, 0.0180, 0.010],     // ④ USB upper right
  [5, 0.0556, 0.0058, 0.0099, 0.0152, 0.0082, 0.0180, -0.010],    // ⑥ USB lower right
  [6, 0.0730, 0.0083, 0.0120, 0.0161, 0.0138, 0.0138, 0.012],     // ⑦ RJ45
  [7, 0.0880, 0.0033, 0.0133, 0.0094, 0.0037, 0.0106, 0.0],       // USB-C
  [8, 0.0920, 0.0061, -0.0290, 0.0052, 0.0090, 0.0510, 0.0],      // 40-pin header
  [9, 0.0000, 0.0025, -0.0165, 0.0090, 0.0030, 0.0180, 0.0],      // CSI connectors (left edge)
  [12, 0.0700, -0.0025, -0.0120, 0.0220, 0.0030, 0.0300, 0.0],    // M.2 Key E (underside)
];
// Realistic connectors for the Orin carrier (owner 15:27): NVIDIA's simplified CAD draws them as blocks, so those blocks
// are hidden (ORIN_CONN_ZONES) and connectors with real openings are drawn in their place. glTF frame of the CAD:
// x along the port edge, y up (carrier top 0.0016), openings face +z (front face z 0.0188). Extents from the CAD.
const ORIN_CONN_ZONES = [                       // [x0, x1, y0, y1, z0, z1]: CAD parts inside these boxes are replaced
  [-0.0030, 0.0070, 0.0010, 0.0130, 0.0030, 0.0200],     // DC jack
  [0.0094, 0.0281, 0.0010, 0.0090, 0.0030, 0.0200],      // DisplayPort
  [0.0305, 0.0636, 0.0010, 0.0190, 0.0000, 0.0200],      // 2 x 2 USB-A
  [0.0645, 0.0814, 0.0010, 0.0156, 0.0040, 0.0200],      // RJ45
  [0.0830, 0.0930, 0.0010, 0.0055, 0.0070, 0.0200],      // USB-C
  [0.0890, 0.0950, 0.0010, 0.0110, -0.0550, -0.0030],    // 40-pin header
];
function inZone(b) {
  const c = b.getCenter(new THREE.Vector3());
  return ORIN_CONN_ZONES.some(([x0, x1, y0, y1, z0, z1]) => c.x > x0 && c.x < x1 && c.y > y0 && c.y < y1 && c.z > z0 && c.z < z1);
}
function buildOrinConnectors(T) {
  const g = new T.Group();
  const M = (color, metalness, roughness, extra = {}) => new T.MeshStandardMaterial({ color, metalness, roughness, ...extra });
  const shell = M(0xcfd3d8, 0.9, 0.28), dark = M(0x070708, 0.1, 0.9), black = M(0x141517, 0.2, 0.6),
    blue = M(0x1d5fe0, 0.1, 0.45), gold = M(0xd4ae55, 0.95, 0.25), white = M(0xd9d9d6, 0.05, 0.6),
    green = M(0x29ff5a, 0, 0.4, { emissive: 0x18c040, emissiveIntensity: 0.9 }), amber = M(0xffb020, 0, 0.4, { emissive: 0xc07a00, emissiveIntensity: 0.9 });
  const bx = (mat, x0, x1, y0, y1, z0, z1) => { const m = new T.Mesh(new T.BoxGeometry(x1 - x0, y1 - y0, z1 - z0), mat); m.position.set((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2); g.add(m); return m; };
  // a receptacle: shell walls around an opening that faces +z, dark cavity behind it
  const receptacle = (x0, x1, y0, y1, zb, zf, ox0, ox1, oy0, oy1, mat = shell, depth = 0.009) => {
    bx(mat, x0, x1, y0, y1, zb, zf - depth);                                   // body behind the cavity
    bx(mat, x0, ox0, y0, y1, zf - depth, zf); bx(mat, ox1, x1, y0, y1, zf - depth, zf);   // side walls
    bx(mat, ox0, ox1, y0, oy0, zf - depth, zf); bx(mat, ox0, ox1, oy1, y1, zf - depth, zf); // floor / roof
    bx(dark, ox0, ox1, oy0, oy1, zf - depth, zf - depth + 0.0004);             // back of the cavity
  };
  const zf = 0.0188;
  // ① DC barrel jack: black body, round opening with centre pin
  bx(black, -0.0027, 0.0067, 0.0016, 0.0126, 0.0042, zf - 0.0006);
  { const ring = new T.Mesh(new T.CylinderGeometry(0.0032, 0.0032, 0.0008, 28), dark); ring.rotation.x = Math.PI / 2; ring.position.set(0.0020, 0.0078, zf - 0.0005); g.add(ring);
    const pin = new T.Mesh(new T.CylinderGeometry(0.0010, 0.0010, 0.006, 14), shell); pin.rotation.x = Math.PI / 2; pin.position.set(0.0020, 0.0078, zf - 0.003); g.add(pin); }
  // ② DisplayPort: shell with one chamfered corner, contact blade inside
  receptacle(0.0097, 0.0278, 0.0016, 0.0085, 0.0042, zf, 0.0108, 0.0267, 0.0026, 0.0075);
  { const ch = new T.Mesh(new T.BoxGeometry(0.0022, 0.0022, 0.009), shell); ch.rotation.z = Math.PI / 4; ch.position.set(0.0267, 0.0026, zf - 0.0045); g.add(ch); }
  bx(black, 0.0120, 0.0255, 0.0044, 0.0057, zf - 0.008, zf - 0.0015);
  // ③-⑥ USB 3.2 Type-A, two stacked pairs: shells, blue tongues (USB 3)
  for (const x0 of [0.0310, 0.0480]) {
    const x1 = x0 + 0.0152;
    bx(shell, x0, x1, 0.0016, 0.0185, 0.0009, zf - 0.0095);
    for (const [y0, y1] of [[0.0021, 0.0095], [0.0105, 0.0180]]) {
      receptacle(x0, x1, y0, y1, zf - 0.0095, zf, x0 + 0.0013, x1 - 0.0013, y0 + 0.0011, y1 - 0.0011);
      bx(blue, x0 + 0.0024, x1 - 0.0024, (y0 + y1) / 2 + 0.0002, (y0 + y1) / 2 + 0.0020, zf - 0.009, zf - 0.0012);
    }
    bx(shell, x0, x1, 0.0095, 0.0105, zf - 0.0095, zf);
  }
  // ⑦ RJ45: shielded jack, opening with latch notch, green/amber LEDs
  receptacle(0.0649, 0.0810, 0.0014, 0.0152, 0.0051, zf, 0.0671, 0.0788, 0.0030, 0.0110, shell, 0.012);
  bx(dark, 0.0712, 0.0747, 0.0110, 0.0128, zf - 0.012, zf - 0.0118); bx(shell, 0.0671, 0.0712, 0.0110, 0.0128, zf - 0.012, zf); bx(shell, 0.0747, 0.0788, 0.0110, 0.0128, zf - 0.012, zf);
  for (let i = 0; i < 8; i++) bx(gold, 0.0682 + i * 0.00125, 0.0688 + i * 0.00125, 0.0098, 0.0104, zf - 0.011, zf - 0.006);
  bx(green, 0.0654, 0.0666, 0.0136, 0.0146, zf, zf + 0.0004); bx(amber, 0.0793, 0.0805, 0.0136, 0.0146, zf, zf + 0.0004);
  // USB-C: stadium shell, dark opening, tongue
  { const stadium = (w, h, depth, mat, z) => {
      const r = h / 2, sh = new T.Shape();
      sh.absarc(-w / 2 + r, 0, r, Math.PI / 2, Math.PI * 1.5); sh.absarc(w / 2 - r, 0, r, -Math.PI / 2, Math.PI / 2);
      const m = new T.Mesh(new T.ExtrudeGeometry(sh, { depth, bevelEnabled: false, curveSegments: 10 }), mat);
      m.position.set(0.0880, 0.0033, z); g.add(m); return m; };
    stadium(0.00894, 0.00326, 0.0070, shell, zf - 0.0070);
    stadium(0.00834, 0.00256, 0.0002, dark, zf);
    bx(black, 0.0852, 0.0908, 0.0030, 0.0036, zf - 0.005, zf + 0.0001); }
  // microSD (owner 15:40): push-push socket on the module's underside at its back edge (module PCB bottom y 0.0067,
  // back edge z -0.0615), with our 461 GB card in it. Position along the edge approximate.
  { const sd = [bx(shell, 0.0385, 0.0505, 0.0048, 0.0067, -0.0612, -0.0480),          // socket shell
      bx(black, 0.0390, 0.0500, 0.0052, 0.0060, -0.0645, -0.0600),                   // card, 3 mm out past the edge
      bx(white, 0.0393, 0.0497, 0.00515, 0.00525, -0.0644, -0.0622)];               // card label edge
    const pick = bx(new T.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }), 0.0360, 0.0530, 0.0030, 0.0085, -0.0670, -0.0590);
    pick.userData.hit = true; sd.push(pick);
    sd.forEach((m) => { m.userData.portIndex = 10; }); }
  // 40-pin header: black base, 2 x 20 gold pins (2.54 mm pitch)
  bx(black, 0.0894, 0.0946, 0.0016, 0.0041, -0.0545, -0.0035);
  for (let i = 0; i < 20; i++) for (const px of [0.0907, 0.0933]) bx(gold, px - 0.0003, px + 0.0003, 0.0041, 0.0102, -0.0532 + i * 0.00254 - 0.0003, -0.0532 + i * 0.00254 + 0.0003);
  return g;
}
// Samsung 990 EVO Plus 2 TB (owner 15:39), M.2 2280 NVMe in the Orin's Key M x4 slot on the carrier's underside.
// Board-local z-up metres (carrier bottom at z 0), label side down. NVIDIA publishes no slot coordinates (carrier spec
// only names J10/J11/J24), so the slot position is approximate: card along the 100 mm side, in the half away from the port row.
const SSD_AT = [0.0, 0.0225, -0.0030];                       // card centre under the carrier (x along the port edge)
function buildSsd(T) {
  const g = new T.Group(); g.name = 'ssd';
  const M = (color, metalness, roughness) => new T.MeshStandardMaterial({ color, metalness, roughness });
  const pcb = M(0x14161a, 0.2, 0.6), black = M(0x0e0f11, 0.2, 0.6), gold = M(0xd4ae55, 0.95, 0.25);
  const c = document.createElement('canvas'); c.width = 1024; c.height = 280;
  const x = c.getContext('2d');
  x.fillStyle = '#121316'; x.fillRect(0, 0, 1024, 280);
  x.fillStyle = '#e9edf2'; x.font = 'bold 92px system-ui, sans-serif'; x.textBaseline = 'middle'; x.fillText('SAMSUNG', 60, 95);
  x.font = '600 58px system-ui, sans-serif'; x.fillText('SSD 990 EVO Plus', 60, 190);
  x.fillStyle = '#4fa3ff'; x.font = 'bold 58px system-ui, sans-serif'; x.fillText('2TB', 860, 190);
  x.fillStyle = '#9aa3ad'; x.font = '30px system-ui, sans-serif'; x.fillText('NVMe M.2', 760, 95);
  const tex = new T.CanvasTexture(c); tex.colorSpace = T.SRGBColorSpace; tex.anisotropy = 4;
  const label = new T.MeshStandardMaterial({ map: tex, metalness: 0.15, roughness: 0.55 });
  const box = (mat, w, d, h, px, py, pz) => { const m = new T.Mesh(new T.BoxGeometry(w, d, h), mat); m.position.set(px, py, pz); g.add(m); return m; };
  box(pcb, 0.080, 0.022, 0.0008, 0, 0, 0);                                                    // 22 x 80 mm card
  const lab = box([black, black, black, black, black, label], 0.070, 0.0205, 0.0013, 0.004, 0, -0.00105);   // chips + label, facing down
  lab.userData.label = true;
  for (let i = 0; i < 28; i++) box(gold, 0.0035, 0.00045, 0.00085, -0.03825, -0.0094 + i * 0.0007 + (i > 4 ? 0.0012 : 0), 0);   // edge contacts (M key)
  return g;
}
function buildSsdMount(T) {                                  // socket and standoff on the carrier, same frame as buildSsd
  const g = new T.Group();
  const black = new T.MeshStandardMaterial({ color: 0x0e0f11, metalness: 0.2, roughness: 0.6 });
  const steel = new T.MeshStandardMaterial({ color: 0xc8ccd2, metalness: 0.9, roughness: 0.3 });
  const sock = new T.Mesh(new T.BoxGeometry(0.0065, 0.0245, 0.0035), black); sock.position.set(SSD_AT[0] - 0.0425, SSD_AT[1], -0.00175); g.add(sock);
  const post = new T.Mesh(new T.CylinderGeometry(0.0028, 0.0028, 0.0026, 16), steel); post.rotation.x = Math.PI / 2; post.position.set(SSD_AT[0] + 0.0405, SSD_AT[1], -0.0013); g.add(post);
  const screw = new T.Mesh(new T.CylinderGeometry(0.0022, 0.0022, 0.0009, 16), steel); screw.rotation.x = Math.PI / 2; screw.position.set(SSD_AT[0] + 0.0405, SSD_AT[1], -0.0039); g.add(screw);
  return g;
}
let orinGltf = null, orinGltfWaiters = [];
function loadOrinGltf(T, cb) {
  if (orinGltf) return cb(orinGltf);
  orinGltfWaiters.push(cb);
  if (orinGltfWaiters.length > 1) return;
  new GLTFLoader().load('/static/hephaestus/orin_devkit.glb?v=1', (g) => {
    const mats = {};
    g.scene.traverse((o) => {
      if (/^Board_Frame/.test(o.name)) o.visible = false;
      if (!o.isMesh) return;
      const n = o.material?.name;
      if (ORIN_FINISH[n]) o.material = mats[n] || (mats[n] = new T.MeshStandardMaterial(ORIN_FINISH[n]));
    });
    g.scene.updateMatrixWorld(true);                       // CAD connector blocks -> replaced by buildOrinConnectors
    g.scene.traverse((o) => { if (o.isMesh && /^Main_Board/.test(o.name) && inZone(new T.Box3().setFromObject(o))) o.visible = false; });
    orinGltf = g.scene; orinGltfWaiters.splice(0).forEach((f) => f(orinGltf));
  });
}
// Returns { group, ports } in board-local z-up metres, port edge toward -y, carrier bottom at z 0.
function buildOrinCad(T, onReady, { labels = true, ssd = true } = {}) {
  const g = new T.Group(), inner = new T.Group(), ports = [];
  g.add(buildSsdMount(T));
  if (ssd) {                                              // PORTS view: the 990 is the Key M port's pick target
    const d = buildSsd(T); d.position.set(...SSD_AT); g.add(d);
    d.traverse((o) => { if (o.isMesh) { o.userData.port = ORIN_PORTS[11]; ports.push(o); } });
  }
  inner.rotation.x = Math.PI / 2;                         // glTF y-up -> z-up
  g.add(inner);
  const conn = buildOrinConnectors(T); inner.add(conn);
  conn.traverse((o) => { if (o.userData.portIndex != null) { o.userData.port = ORIN_PORTS[o.userData.portIndex]; ports.push(o); } });
  if (labels) { const s = portLabelSprite(T, 'SD'); s.position.set(0.0445, 0.0010, -0.0700); s.userData.port = ORIN_PORTS[10]; inner.add(s); ports.push(s); }
  const hit = new T.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false });
  for (const [i, x, y, z, sx, sy, sz, ly] of ORIN_CAD_PORTS) {
    const m = new T.Mesh(new T.BoxGeometry(sx, sy, sz), hit); m.position.set(x, y, z);
    m.userData.port = ORIN_PORTS[i]; m.userData.hit = true; inner.add(m); ports.push(m);
    if (labels && ORIN_PORTS[i][0]) {
      const s = portLabelSprite(T, ORIN_PORTS[i][0]); s.position.set(x, y + ly, z + sz / 2 + 0.004);
      s.userData.port = ORIN_PORTS[i]; inner.add(s); ports.push(s);
    }
  }
  loadOrinGltf(T, (scene) => {
    const cad = scene.clone(true); inner.add(cad);
    cad.traverse((o) => { if (o.isMesh && /^MODULE/.test(o.name || o.parent?.name || '')) { o.userData.port = ORIN_PORTS[13]; ports.push(o); } });
    onReady?.();
  });
  inner.position.set(-0.046, -0.0225, 0);                  // centre the 100 x 79 carrier on the group origin
  return { group: g, ports };
}

// Exploded-view spread, in base_link (m): parts move out along the line from the body centre, scaled, plus a lift
// for the stacked electronics so each layer separates.
const EXPLODE_K = 0.75;
const EXPLODE_CENTRE = [0.01, 0, 0.07];
const EXPLODE_LIFT = { rrc: 0.06, standoff: 0.1, ssd: 0.1, orin: 0.13, expansion: 0.16, antenna: 0.19, top_plate: 0.22, wonderecho: 0.27, link1: 0.02, link2: 0.03, link3: 0.04,
  link4: 0.05, link5: 0.06, gripper_link: 0.07, camera_connect_link: 0.06, depth_cam_link: 0.08 };
const EXPLODE_ZOOM = 1.7, EXPLODE_RAISE = 0.06;    // camera pull-back and target lift (three units, m)

function finishFor(path) {
  const f = path.split('/').pop().toLowerCase();
  if (f.startsWith('base_link')) return 'body';
  if (f.startsWith('coxa_')) return 'servo';
  if (f.startsWith('femur_') || f.startsWith('tibla_')) return 'alu';
  if (f.startsWith('end_')) return 'rubber';
  if (f.startsWith('lidar') || f.startsWith('imu')) return 'black';
  if (f.startsWith('depth_cam') || f.startsWith('camera_connect')) return 'camera';
  if (/^link[1-5]\./.test(f)) return 'alu';
  return 'black';                                   // gripper_link and the gripper fingers
}

const VIEW_BG = 0x6b7782;          // 3D view background: mid slate, so black servos and boards stand out
const DRIVE_MS = 100;              // /hep/drive stream while a drive button is held; robot stops 0.4 s after the last one
const VMAX = { vx: 0.12, vy: 0.10, wz: 0.6 };
const CAMERA_TOPIC = '/depth_cam/rgb/image_raw';
const SCAN_TOPIC = '/scan';         // LD19 through the laser filters (sensors.launch.py), 10 a second

function identity() {
  let id = '';
  try { id = sessionStorage.getItem('hepOperatorId') || ''; } catch (_) { /* private mode */ }
  if (!id) {
    id = 'rick-gui-' + Math.random().toString(36).slice(2, 6);
    try { sessionStorage.setItem('hepOperatorId', id); } catch (_) { /* ignore */ }
  }
  return id;
}

// ---------------- minimal rosbridge v2 client (same-origin relay) ----------------
class Bridge {
  constructor(onState) {
    this.onState = onState; this.ws = null; this.subs = new Map(); this.calls = new Map(); this.n = 0;
    this.advertised = new Set(); this.closed = false; this.retry = 0;
  }
  connect() {
    const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/hephaestus/bridge`;
    const ws = new WebSocket(url); this.ws = ws;
    ws.onopen = () => {
      this.retry = 0; this.advertised.clear(); this.onState(true);
      for (const [topic, s] of this.subs) this.raw({ op: 'subscribe', topic, type: s.type, throttle_rate: s.throttle || 0 });
    };
    ws.onmessage = (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch (_) { return; }
      if (m.op === 'publish') this.subs.get(m.topic)?.cb(m.msg);
      else if (m.op === 'service_response') { const c = this.calls.get(m.id); if (c) { this.calls.delete(m.id); c(m); } }
    };
    ws.onclose = () => {
      this.onState(false);
      for (const c of this.calls.values()) c({ result: false, values: { accepted: false, reason: 'bridge disconnected' } });
      this.calls.clear();
      if (!this.closed) setTimeout(() => this.connect(), Math.min(5000, 500 * 2 ** this.retry++));
    };
  }
  raw(o) { if (this.ws?.readyState === 1) { this.ws.send(JSON.stringify(o)); return true; } return false; }
  unsubscribe(topic) { if (this.subs.delete(topic)) this.raw({ op: 'unsubscribe', topic }); }
  subscribe(topic, type, cb, throttle = 0) { this.subs.set(topic, { type, cb, throttle }); this.raw({ op: 'subscribe', topic, type, throttle_rate: throttle }); }
  publish(topic, type, msg) {
    if (!this.advertised.has(topic) && this.raw({ op: 'advertise', topic, type })) this.advertised.add(topic);
    return this.raw({ op: 'publish', topic, msg });
  }
  call(service, type, args, timeoutMs = 3000) {
    return new Promise((resolve) => {
      const id = `c${++this.n}`;
      const t = setTimeout(() => { this.calls.delete(id); resolve({ accepted: false, reason: 'no answer from robot' }); }, timeoutMs);
      this.calls.set(id, (m) => { clearTimeout(t); resolve(m.result ? m.values : { accepted: false, reason: m.values || 'service failed' }); });
      if (!this.raw({ op: 'call_service', id, service, type, args })) { clearTimeout(t); this.calls.delete(id); resolve({ accepted: false, reason: 'bridge not connected' }); }
    });
  }
  close() { this.closed = true; try { this.ws?.close(); } catch (_) { /* ignore */ } }
}

// ---------------- DEMO (Rick 2026-12-15 11:25: "add a demo mode so we can demonstrate the GUI interface") ----------------
// With the robot's bridge down, the operator panel can still be shown. This stands in for the bridge: the supervisor's
// token, modes, STOP/RESET and permit, and the 3D model walking, posing and acting. Nothing here reaches Talos: it opens
// no connection and sends nothing. It ends by itself the moment the real bridge comes up.
const LEGS = ['LF', 'LM', 'LR', 'RF', 'RM', 'RR'];
const TRIPOD_A = new Set(['LF', 'RM', 'LR']);
class DemoBridge {
  constructor(me, real) {
    this.me = me; this.real = real; this.subs = new Map(); this.phase = 0; this.drv = [0, 0, 0]; this.drvAt = 0;
    this.pose = 'stand'; this.ticks = 0; this.arm = [0, 0, 0, 0, 0, 0]; this.body = [0, 0, 0, 0, 0, 0]; this.gait = [2, 1.0, 20]; this.flash = ''; this.flashUntil = 0; this.appHoldAt = 0; this.px = -0.5; this.py = 0; this.ph = 0; this.scanAt = 0;
    this.params = DemoBridge.demoParams(); this.armXyz = [0.167, 0, 0.3, 0]; this.action = ''; this.actionUntil = 0; this.crouch = 0;
    this.st = { mode: 'MONITOR', token_holder: '', stop_latched: false, motion_permitted: false, faults: [], warnings: [],
      link_state: 'UP', board_data_age: 0.05, operator_hb_age: 0.2, biggy_hb_age: -1, battery_v: 11.8, active_command: '',
      gamepad_enabled: false, gamepad_age: -1, phone_enabled: false, oled_lines: ['TALOS-01', 'DEMO'] };
    this.timer = setInterval(() => this.tick(), 100);
    setTimeout(() => this.emit(), 0);
  }
  connect() {}
  raw() { return false; }                       // never a frame on any wire
  subscribe(topic, type, cb, throttle) { this.subs.set(topic, { type, cb }); this.real?.subscribe(topic, type, cb, throttle); }
  unsubscribe(topic) { this.subs.delete(topic); this.real?.unsubscribe(topic); }
  publish(topic, type, msg) {
    if (topic === '/hep/app_hold' && msg?.identity === this.me && /^APP /.test(this.st.active_command)) { this.appHoldAt = performance.now(); return true; }
    if (topic === '/hep/drive' && msg?.identity === this.me && this.canMove()) { this.drv = [msg.vx || 0, msg.vy || 0, msg.wz || 0]; this.drvAt = performance.now(); }
    return true;
  }
  static act(name, leg, side, fore, order, now) {
    // A distinct look per action so each button shows something different on the model (not the robot's own motion).
    const t = now / 1000, w = (hz) => Math.sin(2 * Math.PI * hz * t);
    const front = fore === 1, rear = fore === -1;
    if (/wave/.test(name)) return leg === 'RF' ? [0.3 * w(1.5), -0.9, 0.3] : [0, 0.05, 0];
    if (/dance_1|^1$/.test(name)) return [0.15 * w(1) * side, 0.25 * w(2), -0.15 * w(2)];
    if (/dance_2|^2$/.test(name)) return [0.25 * w(0.8), 0.2 * w(1.6) * side, 0];
    if (/dance_3|^3$/.test(name)) return [0, 0.3 * Math.sin(2 * Math.PI * 1.5 * t + order), -0.2 * Math.sin(2 * Math.PI * 1.5 * t + order)];
    if (/^0$|stretch/.test(name)) return [0, -0.35 * (0.5 + 0.5 * w(0.5)), -0.4 * (0.5 + 0.5 * w(0.5))];
    if (/attack|fight/.test(name)) return front ? [0.2 * w(2) * side, -0.8 - 0.2 * w(3), 0.4] : [0, 0.25, -0.1];
    if (/kick/.test(name)) return leg === 'LF' ? [0.2, -0.5 + 0.5 * w(1.5), 0.6 * Math.max(0, w(1.5))] : [0, 0.1, 0];
    if (/step|mark/.test(name)) { const up = Math.max(0, Math.sin(2 * Math.PI * 1.2 * t + (TRIPOD_A.has(leg) ? 0 : Math.PI))); return [0, -0.4 * up, 0.3 * up]; }
    if (/twist/.test(name)) return [0.35 * w(0.7), 0.05, 0];
    if (/forward/.test(name)) return [0, (front ? 0.35 : rear ? -0.25 : 0.05) * (0.5 + 0.5 * w(1.5)), 0];
    if (/back/.test(name)) return [0, (front ? -0.25 : rear ? 0.35 : 0.05) * (0.5 + 0.5 * w(1.5)), 0];
    return [0.1 * w(1) * side, 0.15 * w(2), 0];
  }
  static room() {
    if (DemoBridge._segs) return DemoBridge._segs;
    const segs = [], box = (x0, y0, x1, y1, col) => {
      const p = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
      for (let i = 0; i < 4; i++) segs.push([...p[i], ...p[(i + 1) % 4], col]);
    };
    box(-2.5, -2, 3.5, 2, 0);                                     // the room, 6 x 4 m
    box(1.0, 0.5, 1.6, 0.9, 1); box(-1.4, -1.5, -0.7, -1.1, 2);  // a bench and a crate
    box(2.3, -1.2, 2.7, -0.8, 3); box(-0.2, 1.3, 0.4, 1.7, 1);   // a bin and a cabinet
    return (DemoBridge._segs = segs);
  }
  static ray(x, y, a) {
    const dx = Math.cos(a), dy = Math.sin(a); let best = { d: 12, col: -1 };
    for (const [x1, y1, x2, y2, col] of DemoBridge.room()) {
      const ex = x2 - x1, ey = y2 - y1, den = dx * ey - dy * ex;
      if (Math.abs(den) < 1e-9) continue;
      const t = ((x1 - x) * ey - (y1 - y) * ex) / den, u = ((x1 - x) * dy - (y1 - y) * dx) / den;
      if (t > 0 && u >= 0 && u <= 1 && t < best.d) best = { d: t, col };
    }
    return best;
  }
  static demoParams() {
    return {
      hep_supervisor: [{ name: 'operator_timeout_s', type: 'double', value: 1.0, description: 'Stop when the operator heartbeat is older' },
        { name: 'battery_stop_v', type: 'double', value: 10.0 }, { name: 'link_watchdog', type: 'bool', value: true }],
      hep_gait: [{ name: 'stride_mm', type: 'double', value: 30.0 }, { name: 'step_height_mm', type: 'double', value: 20.0 },
        { name: 'period_s', type: 'double', value: 1.0 }, { name: 'gait', type: 'string', value: 'tripod' }],
      hep_arm: [{ name: 'speed_pct', type: 'integer', value: 50 }, { name: 'rest_pose', type: 'double[]', value: [0.0, 0.0, 0.0, 0.0, 0.0] }],
      hep_camera: [{ name: 'fps', type: 'integer', value: 15 }, { name: 'width', type: 'integer', value: 640 }] };
  }
  software(a) {
    const s = this.st, mine = s.token_holder === a.identity, txt = a.text || '';
    const ok = (o) => ({ accepted: true, reason: JSON.stringify(o) });
    if (a.command === 'SW_NODES') return ok({ nodes: Object.keys(this.params).map((name) => ({ name })) });
    if (a.command === 'SW_SERVOS') {
      return ok({ servos: Array.from({ length: 24 }, (_, i) => ({ id: i + 1, offset: [0], position_limit: [0, 1000], voltage_limit_mv: [6500, 12600],
        max_temp_c: [85], temp_c: [31 + (i % 5)], voltage_mv: [Math.round(s.battery_v * 1000)] })) });
    }
    if (a.command === 'SW_PARAMS') return ok({ params: this.params[txt] || [], protected: false });
    if (a.command === 'SW_SET') {
      if (!(mine && s.mode === 'MANUAL')) return { accepted: false, reason: 'DEMO: needs the token and MANUAL' };
      let q; try { q = JSON.parse(txt); } catch (_) { return { accepted: false, reason: 'DEMO: bad request' }; }
      const p = (this.params[q.node] || []).find((x) => x.name === q.name);
      if (!p) return { accepted: false, reason: 'DEMO: no such parameter' };
      const old = p.value; p.value = q.value; this.event(true, a.identity, `SW_SET ${q.node}.${q.name}`);
      return ok({ old });
    }
    return { accepted: false, reason: 'DEMO: not available without the robot' };
  }
  static armIk(x, y, z, pDeg) {
    // Demo only: a planar 3-link reach (shoulder, elbow, wrist) about a base yaw, link lengths roughly the arm's.
    const L1 = 0.13, L2 = 0.13, L3 = 0.12, H = 0.10, p = (pDeg || 0) * Math.PI / 180;
    const r = Math.hypot(x, y), wr = r - L3 * Math.cos(p), wz = z - H - L3 * Math.sin(p), d = Math.hypot(wr, wz);
    if (![x, y, z].every(Number.isFinite) || d > L1 + L2 - 1e-3 || d < 0.02) return null;
    const c = Math.acos((L1 * L1 + d * d - L2 * L2) / (2 * L1 * d)), e = Math.acos((L1 * L1 + L2 * L2 - d * d) / (2 * L1 * L2));
    const sh = Math.atan2(wr, wz) - c, el = Math.PI - e, wrist = Math.PI / 2 - p - sh - el;
    const q = [Math.atan2(y, x), sh, el, wrist];
    return q.map((v, i) => (i ? Math.max(-2.09, Math.min(2.09, v)) : v));   // model joint limits
  }
  canMove() { const s = this.st; return s.motion_permitted && !s.stop_latched && (s.mode === 'MANUAL' || s.mode === 'SUPERVISED'); }
  emit() { this.subs.get('/hep/state')?.cb({ ...this.st, faults: [...this.st.faults], warnings: [...this.st.warnings] }); }
  event(ok, identity, detail) {
    const now = Date.now() / 1000;
    this.subs.get('/hep/event')?.cb({ ok, kind: 'COMMAND', identity, detail: detail + ' · DEMO', stamp: { sec: Math.floor(now) } });
  }
  async call(service, type, a) {
    if (service !== '/hep/command') return { accepted: false, reason: 'DEMO: not available without the robot' };
    if (/^SW_/.test(a.command)) return this.software(a);
    const s = this.st, who = a.identity, c = a.command, txt = a.text || '';
    const mine = s.token_holder === who, ok = (reason) => { this.event(true, who, `${c} ${txt}`.trim()); this.emit(); return { accepted: true, reason: 'DEMO: ' + reason }; };
    const no = (reason) => { this.event(false, who, `${c} refused: ${reason}`); return { accepted: false, reason: 'DEMO: ' + reason }; };
    const permit = () => { s.motion_permitted = !s.stop_latched && !s.faults.length && (s.mode === 'MANUAL' || s.mode === 'SUPERVISED'); };
    if (c === 'STOP') { s.stop_latched = true; s.motion_permitted = false; s.active_command = ''; this.drv = [0, 0, 0]; this.action = ''; return ok('STOP latched'); }
    if (c === 'TAKE_TOKEN') { if (s.token_holder && !mine) return no('token held by ' + s.token_holder); s.token_holder = who; return ok('token taken'); }
    if (c === 'RELEASE_TOKEN') { if (!mine) return no('not the token holder'); s.token_holder = ''; s.mode = 'MONITOR'; permit(); return ok('token released'); }
    if (who === 'biggy' && !(s.mode === 'SUPERVISED' && s.token_holder)) return no('Biggy commands only in SUPERVISED');
    if (who !== 'biggy' && !mine) return no('take the token first');
    if (c === 'SET_MODE') { if (!['MONITOR', 'MANUAL', 'SUPERVISED'].includes(txt)) return no('unknown mode'); s.mode = txt; permit(); return ok('mode ' + txt); }
    if (c === 'RESET') { s.stop_latched = false; s.faults = []; permit(); return ok('reset'); }
    const moves = ['STAND', 'POSE', 'REST', 'ACTION', 'ACTIONSET', 'BODY_POSE', 'WALK', 'ARM', 'ARM_XYZ', 'ARM_POSE', 'ARM_REST', 'APP_ENTER', 'APP_EXIT', 'APP_COLOR'];
    if (moves.includes(c) && !this.canMove()) return no(s.stop_latched ? 'STOP latched: RESET first' : 'motion not permitted in ' + s.mode);
    if (c === 'BODY_POSE') { this.body = (a.args || []).map((v) => Number(v) || 0).concat([0, 0, 0, 0, 0, 0]).slice(0, 6); this.pose = 'stand'; return ok('body pose'); }
    if (c === 'GAIT') { const [g, per, h] = a.args || []; this.gait = [g || 2, Math.max(0.3, per || 1), h || 20]; return ok('gait ' + ({ 1: 'ripple', 2: 'tripod', 3: 'wave' }[g] || g)); }
    if (c === 'LED' || c === 'BEEP') { this.flash = c; this.flashUntil = performance.now() + 1500; return ok(c === 'LED' ? 'LED flash (shown on the display)' : 'beep (shown on the display)'); }
    if (c === 'ARM') {             // servo 19-24 jog, ±10 units per step (Hiwonder 0-1000 over 240°)
      const [sid, d] = a.args || [], i = sid - 19;
      if (!(i >= 0 && i < 6)) return no('unknown arm servo');
      const lim = i === 0 ? 3.1 : i === 5 ? 0.66 : 2.0, k = i >= 4 ? 0.02 : 0.0084;   // twist and grip larger so they show
      this.arm[i] = Math.max(-lim, Math.min(lim, this.arm[i] + (d || 0) * k));
      return ok(`arm servo ${sid}`);
    }
    if (c === 'ARM_REST') { this.arm = [0, 0, 0, 0, 0, 0]; this.armXyz = [0.167, 0, 0.3, 0]; return ok('arm at rest'); }
    if (c === 'ARM_POSE') { const [x, y, z] = this.armXyz; return ok(`arm at ${x.toFixed(3)} ${y.toFixed(3)} ${z.toFixed(3)}`); }
    if (c === 'ARM_XYZ') {
      const [x, y, z, p] = (a.args || []).map(Number), q = DemoBridge.armIk(x, y, z, p);
      if (!q) return no('out of reach');
      this.arm = [q[0], q[1], q[2], q[3], this.arm[4], this.arm[5]]; this.armXyz = [x, y, z, p];
      return ok(`arm to ${x.toFixed(3)} ${y.toFixed(3)} ${z.toFixed(3)}`);
    }
    if (c === 'STAND') { this.pose = 'stand'; this.crouch = 0; this.action = ''; s.active_command = ''; return ok('standing'); }
    if (c === 'REST') { this.pose = 'rest'; this.action = ''; s.active_command = ''; return ok('resting'); }
    if (c === 'POSE') { this.pose = 'pose:' + txt; s.active_command = ''; return ok('pose ' + txt); }
    if (c === 'ACTION' || c === 'ACTIONSET') {
      if (txt === 'stop') { this.action = ''; s.active_command = ''; return ok('action stopped'); }
      this.action = txt || 'act'; this.actionUntil = performance.now() + 4000; s.active_command = `${c} ${this.action}`; return ok('action ' + this.action);
    }
    if (c === 'APP_ENTER') { s.active_command = 'APP ' + (txt || 'app'); return ok('app entered'); }
    if (c === 'APP_EXIT') { s.active_command = ''; return ok('app exited'); }
    if (c === 'GAMEPAD') { s.gamepad_enabled = !s.gamepad_enabled; return ok('gamepad ' + (s.gamepad_enabled ? 'on' : 'off')); }
    if (c === 'PHONE') { s.phone_enabled = !s.phone_enabled; return ok('phone ' + (s.phone_enabled ? 'on' : 'off')); }
    if (c === 'OLED') { s.oled_lines = [String(txt).slice(0, 16), 'DEMO']; return ok('display text'); }
    return ok(c.toLowerCase().replace(/_/g, ' '));     // gait, LED, beep, body pose, arm and app settings: shown, nothing moves
  }
  tick() {
    const now = performance.now(), s = this.st;
    const dt = Math.min(0.5, (now - (this.tickAt || now)) / 1000); this.tickAt = now;
    if (now - this.drvAt > 1200) this.drv = [0, 0, 0];            // stops soon after the last drive (slack for a slowed background tab)
    if (this.action && now > this.actionUntil) { this.action = ''; s.active_command = ''; this.emit(); }
    if (now - this.appHoldAt < 1200 && this.canMove()) { this.drv = [0.06, 0, 0]; this.drvAt = now; }
    const fl = now < this.flashUntil ? this.flash : '';
    if (fl !== this.flashShown) { this.flashShown = fl; this.st.oled_lines = [this.st.oled_lines[0], fl || 'DEMO']; this.emitAt = 0; }
    const [vx, vy, wz] = this.drv, speed = Math.hypot(vx, vy) + Math.abs(wz) * 0.15;
    const walking = speed > 1e-3 && this.canMove();
    if (walking) this.phase += (2 * Math.PI / this.gait[1]) * (0.6 + Math.min(1.4, speed * 10)) * dt;
    if (walking) {   // where the model would be in the demo room, for the LIDAR and CAMERA tabs
      const c = Math.cos(this.ph), sn = Math.sin(this.ph), k = 2.5;   // display speed-up so a short hold shows travel
      const dx = (vx * c - vy * sn) * dt * k, dy = (vx * sn + vy * c) * dt * k, mv = Math.hypot(dx, dy);
      if (mv < 1e-6 || DemoBridge.ray(this.px, this.py, Math.atan2(dy, dx)).d > mv + 0.3) { this.px += dx; this.py += dy; }
      this.ph += wz * dt * 1.5;
    }
    const scanSub = this.subs.get('/scan');
    if (scanSub && now - this.scanAt >= 100) {
      this.scanAt = now; const n = 360, ranges = [];
      for (let i = 0; i < n; i++) { const a = -Math.PI + i * 2 * Math.PI / n; const d = DemoBridge.ray(this.px, this.py, this.ph + a).d; ranges.push(d < 11.9 ? d + (Math.random() - 0.5) * 0.02 : null); }
      scanSub.cb({ angle_min: -Math.PI, angle_increment: 2 * Math.PI / n, range_min: 0.05, range_max: 12, ranges });
    }
    if (walking) s.active_command = `WALK ${vx.toFixed(2)} ${vy.toFixed(2)} ${wz.toFixed(2)}`;
    else if (/^WALK /.test(s.active_command)) { s.active_command = ''; this.emit(); }
    const target = this.pose === 'rest' ? 1 : 0;
    this.crouch += (target - this.crouch) * 0.2;
    const name = [], position = [];
    for (const leg of LEGS) {
      const order = ['LF', 'RM', 'LR', 'RF', 'LM', 'RR'].indexOf(leg);
      const ph = this.gait[0] === 2 ? this.phase + (TRIPOD_A.has(leg) ? 0 : Math.PI) : this.phase + order * Math.PI / 3;
      const side = leg[0] === 'L' ? 1 : -1, fore = leg[1] === 'F' ? 1 : leg[1] === 'R' ? -1 : 0;
      const [bx, by, bz, roll, pitch, yaw] = this.body;
      let coxa = yaw + (bx * 3 + by * 3 * side) * (fore === 0 ? 1 : 0.6),
        femur = -0.15 * this.crouch + bz * 6 + pitch * fore + roll * side,
        tibia = 0.6 * this.crouch - bz * 4;
      if (walking) {
        const swing = Math.sin(ph), lift = Math.max(0, Math.cos(ph));
        coxa = 0.28 * swing * (Math.sign(vx || vy) || 1) * (Math.abs(wz) > Math.hypot(vx, vy) * 4 ? side * Math.sign(wz) : 1);
        const lh = this.gait[2] / 20, duty = this.gait[0] === 2 ? 1 : 0.6;
        femur += -0.35 * lh * Math.max(0, (lift - (1 - duty)) / duty); tibia += 0.25 * lh * Math.max(0, (lift - (1 - duty)) / duty);
      } else if (this.action) {
        const [cx, fe, ti] = DemoBridge.act(this.action, leg, side, fore, order, now);
        coxa += cx; femur += fe; tibia += ti;
      } else if (this.pose.startsWith('pose:')) {
        femur += this.pose.includes('SHRINK') ? 0.35 : this.pose.includes('SLAM') ? -0.2 : 0.1;
        coxa = this.pose.includes('SIDE') ? 0.2 * side : 0;
      }
      name.push(`coxa_${leg}_joint`, `femur_${leg}_joint`, `tibla_${leg}_joint`); position.push(coxa, femur, tibia);
    }
    const g = this.arm[5];
    name.push('joint1', 'joint2', 'joint3', 'joint4', 'joint5', 'r_joint', 'l_joint', 'r_in_joint', 'l_in_joint', 'r_out_joint', 'l_out_joint');
    position.push(this.arm[0], DemoBridge.ARM_SIGN * this.arm[1], DemoBridge.ARM_SIGN * this.arm[2], DemoBridge.ARM_SIGN * this.arm[3], this.arm[4], g, -g, g, -g, -g, g);
    this.subs.get('/hep/joint_states')?.cb({ name, position });
    s.board_data_age = 0.05; s.operator_hb_age = 0.2;
    if (walking || this.action) s.battery_v = Math.max(10.9, s.battery_v - 0.0002);
    if (now - (this.emitAt || 0) >= 300) {
      this.emitAt = now; this.emit();
      // servo read-outs (1-18 legs in LF LM LR RF RM RR order, 19-24 arm): Hiwonder units, 500 centre, ~239 per radian
      const u = (r) => Math.round(500 + r * 238.7), pos = [];
      for (let i = 0; i < name.length && i < 18; i++) pos.push(u(position[i]));
      pos.push(...this.arm.map(u));
      const ids = pos.map((_, i) => i + 1);
      this.subs.get('/hep/telemetry')?.cb({ servo_ids: ids, servo_pos: pos, servo_temp: ids.map((i) => 31 + (i % 5)), servo_age: ids.map(() => 0.1) });
    }   // by the clock: timers slow down in a background tab, the pane goes stale at 1.5 s
  }
  close() { clearInterval(this.timer); this.subs.clear(); }
}

DemoBridge.ARM_SIGN = 1;

// ---------------- pane ----------------
let pane = null;

export function openRospiderPane(onClose) {
  if (pane) return pane.focus();
  pane = new RospiderPane(() => { pane = null; delete window.BiggyRospider; onClose?.(); });
  // Biggy's door to this pane (owner 2026-12-06 09:22: train Biggy on the Lab Equipment): views and read-outs, and
  // since 2026-12-07 11:15 ("give Biggy robot control based on my voice or text command") command(): one command
  // through the supervisor's door as identity "biggy". The supervisor accepts it only in SUPERVISED, which the owner
  // sets with TAKE and SUPV here; token, mode, RESET and torque stay refused for Biggy there.
  const VIEWS = ['model', 'camera', 'lidar', 'software', 'simulations', 'explode', 'ports'];
  window.BiggyRospider = {
    views: VIEWS,
    view(name) {
      const p = pane; if (!p || !VIEWS.includes(name)) return false;
      if (name === 'camera' || name === 'lidar') { p.showTab(name); return true; }
      p.showTab('model');
      p.setSoftware(name === 'software'); p.setSim(name === 'simulations'); p.setExploded(name === 'explode'); p.setPorts(name === 'ports');
      return true;
    },
    state() {
      const p = pane; if (!p) return null;
      const cam = !p.camWrap.hidden;
      const view = cam ? 'camera' : !p.lidarWrap.hidden ? 'lidar' : p.swOn ? 'software' : p.simOn ? 'simulations' : p.exploded ? 'explode' : p.portsOn ? 'ports' : 'model';
      const chips = [...document.querySelectorAll('#biggyFleetDesktop.hep-robot .hep-chip, #biggyFleetDesktop.hep-robot .bsc-chip')].map((c) => c.textContent.trim()).filter(Boolean).slice(0, 8);
      const s = p.simState || null;
      return { open: true, view, chips, robot: this.robot(), sim: s && { host: !!s.manager, starting: !!s.starting, running: s.running || null, selected: p.simSel || null,
        speed: s.rtf ?? null, camera: !!s.camera, room_camera: !!s.room_camera } };
    },
    simSelect(id) { const p = pane; if (!p || !p.simOn) return false; p.simSel = id; p.simListKey = ''; p.simPoll(); return true; },
    robot() {
      const s = pane?.state; if (!s) return null;
      return { mode: s.mode, token: s.token_holder ? (s.token_holder === pane.me ? 'this screen' : s.token_holder) : '', stop: !!s.stop_latched,
        permitted: !!s.motion_permitted, faults: s.faults || [], link: s.link_state, active: s.active_command || '' };
    },
    async command(command, args = [], text = '') {
      const p = pane; if (!p) return { accepted: false, reason: 'the Talos pane is not open' };
      p.biggyPresence();
      try {
        const r = await p.bridge.call('/hep/command', 'hephaestus_msgs/srv/HepCommand', { identity: 'biggy', command, args: args.map(Number), text }, 8000);
        p.reply.textContent = `BIGGY ${command}${text ? ' ' + text : ''}: ${r.reason || (r.accepted ? 'ok' : 'refused')}`;
        p.reply.classList.toggle('is-bad', !r.accepted);
        return { accepted: !!r.accepted, reason: String(r.reason || '') };
      } catch (e) { return { accepted: false, reason: 'the robot did not answer' }; }
    },
  };
}
export function closeRospiderPane() { return pane?.close(); }

class RospiderPane {
  constructor(onClosed) {
    this.onClosed = onClosed; this.me = identity(); this.state = null; this.timers = []; this.walkTimer = 0;
    this.build();
    this.bridge = new Bridge((up) => this.onBridge(up));
    this.bridge.subscribe('/hep/state', 'hephaestus_msgs/msg/HepState', (m) => this.onState(m));
    this.bridge.subscribe('/hep/telemetry', 'hephaestus_msgs/msg/HepTelemetry', (m) => this.onTelemetry(m), 200);
    this.bridge.subscribe('/hep/event', 'hephaestus_msgs/msg/HepEvent', (m) => this.onEvent(m));
    // What actually passed the interlock (not Hiwonder's requested positions). 10 Hz is plenty for a tablet.
    this.bridge.subscribe('/hep/joint_states', 'sensor_msgs/msg/JointState', (m) => this.onJoints(m), 100);
    this.bridge.connect();
    // Heartbeat and STOP go through a worker with its own connection (main-thread stalls on a tablet
    // rendering the model, or a slow service call, must not delay them).
    this.hb = new Worker('/static/hephaestus-heartbeat-worker.js?v=20261205b');
    this.hb.postMessage({ op: 'start', identity: this.me,
      url: `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/hephaestus/bridge` });
    this.biggyPresence();
    // A hold ends wherever the finger or mouse is lifted, not only over the button.
    this.onRelease = (e) => {
      this.jogging = false;
      this.appStop();
      if (this.walkTimer && (!e.pointerId || e.pointerId === this.holdPointer || e.type.startsWith('touch'))) this.walkStop(true);
    };
    for (const ev of ['pointerup', 'pointercancel', 'touchend', 'touchcancel']) document.addEventListener(ev, this.onRelease, true);
    this.onBlur = () => { this.jogging = false; this.appStop(); this.walkStop(true); };
    window.addEventListener('blur', this.onBlur);
    this.timers.push(setInterval(() => this.paintAges(), 250));
    // Keyboard (Hiwonder teleop_key): W/S forward/back, A/D strafe, Q/E turn, held; Space = STOP.
    const KEYS = { w: [1, 0, 0], s: [-1, 0, 0], a: [0, 1, 0], d: [0, -1, 0], q: [0, 0, 1], e: [0, 0, -1] };
    this.onKey = (e) => {
      if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); this.close(); return; }
      if (/^(INPUT|SELECT|TEXTAREA)$/.test(e.target?.tagName || '')) return;
      if (e.key === ' ') { e.preventDefault(); this.stop(); return; }
      const k = KEYS[e.key?.toLowerCase()];
      if (!k || e.repeat) return;
      e.preventDefault();
      if (!this.stick || this.stick.classList.contains('is-off')) return;
      this.walkStop();
      const send = () => { const v = this.velocity(); return this.drive(k[0] * v, k[1] * Math.min(VMAX.vy, v), k[2] * this.turnRate()); };
      this.holdKey = e.key.toLowerCase(); send(); this.walkTimer = setInterval(send, DRIVE_MS);
    };
    this.onKeyUp = (e) => { if (this.holdKey && e.key?.toLowerCase() === this.holdKey) { this.holdKey = null; this.walkStop(true); } };
    document.addEventListener('keydown', this.onKey);
    document.addEventListener('keyup', this.onKeyUp);
    this.onHide = () => { if (document.hidden) { this.walkStop(); this.appStop(); } };
    document.addEventListener('visibilitychange', this.onHide);
    this.initModel();
  }

  focus() { this.stopBtn?.focus(); }

  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  btn(label, cls, onClick) {
    const b = this.el('button', 'biggy-fleet-desktop-close hep-btn' + (cls ? ' ' + cls : ''), label); b.type = 'button';
    if (onClick) b.addEventListener('click', (e) => { e.preventDefault(); onClick(); });
    return b;
  }

  build() {
    document.querySelectorAll('#biggyFleetDesktop').forEach((n) => n.remove());
    const p = this.el('section', 'biggy-fleet-desktop hep-robot'); p.id = 'biggyFleetDesktop';
    p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', 'TALOS-01'); p.setAttribute('data-testid', 'hep-robot-pane');
    Object.assign(p.style, { top: '0px', bottom: '0px', left: '0px', right: '0px' });
    // bar: title, status chips, STOP, Close
    const bar = this.el('div', 'biggy-fleet-desktop-bar');
    const title = this.el('b', '', 'TALOS-01');
    const full = this.el('span', 'hep-name', 'Tactical Autonomous Locomotion and Observation System'); full.setAttribute('data-testid', 'hep-name');
    this.chips = {};
    const chips = this.el('div', 'hep-chips');
    for (const k of ['BRIDGE', 'LINK', 'MODE', 'TOKEN', 'BATT', 'PAD']) { const c = this.el('span', 'hep-chip', k); chips.append(c); this.chips[k] = c; }
    this.stopBtn = this.btn('STOP', 'hep-stop', () => this.stop());
    // DEMO (Rick 2026-12-15 11:25): only while the robot's bridge is down; nothing is sent to Talos
    this.demoBtn = this.btn('DEMO', 'hep-demo', () => this.setDemo(!this.demoOn));
    this.demoBtn.title = 'Show the controls on the 3D model while Talos is off. Nothing is sent to the robot.';
    const close = this.btn('Close', '', () => this.close());
    bar.append(title, full, chips, this.demoBtn, this.stopBtn, close);
    this.demoBanner = this.el('div', 'hep-demo-banner', 'DEMO · NOT CONNECTED TO TALOS · NOTHING IS SENT TO THE ROBOT');
    this.demoBanner.hidden = true;

    // body: view (model | camera) + control column
    const body = this.el('div', 'hep-body');
    const view = this.el('div', 'hep-view');
    const tabs = this.el('div', 'hep-tabs');
    this.tabModel = this.btn('MODEL', 'is-active', () => this.showTab('model'));
    this.tabCam = this.btn('CAMERA', '', () => this.showTab('camera'));
    this.tabLidar = this.btn('LIDAR', '', () => this.showTab('lidar'));
    this.swBtn = this.btn('SOFTWARE', 'hep-swbtn', () => this.setSoftware(!this.swOn));
    this.swBtn.title = 'Modules, tuning parameters and an AI dialog per module';
    this.simBtn = this.btn('SIMULATIONS', 'hep-simbtn', () => this.setSim(!this.simOn));
    this.simBtn.title = 'Simulated TALOS-01 on the HEPHAESTUS VM (Gazebo); never the real robot';
    this.explodeBtn = this.btn('EXPLODE', 'hep-explode', () => this.setExploded(!this.exploded));
    this.explodeBtn.title = 'Exploded view with parts list; select a part or a row';
    this.explodeBtn.disabled = true;
    this.portsBtn = this.btn('PORTS', 'hep-portsbtn', () => this.setPorts(!this.portsOn));
    this.portsBtn.title = 'Both controllers on their own; rotate by hand, select a port';
    tabs.append(this.tabModel, this.tabCam, this.tabLidar, this.swBtn, this.simBtn, this.explodeBtn, this.portsBtn);
    this.canvasWrap = this.el('div', 'hep-canvas');
    this.modelNote = this.el('div', 'hep-note', 'Loading model…');
    this.bomWrap = this.el('div', 'hep-bom'); this.bomWrap.hidden = true;
    const tbl = this.el('table'), head = this.el('tr');
    for (const h of ['ITEM', 'PART NO.', 'DESCRIPTION', 'QTY']) head.append(this.el('th', '', h));
    tbl.append(head); this.bomRows = new Map();
    for (const b of BOM) {
      const tr = this.el('tr');
      tr.append(this.el('td', '', String(b.item)), this.el('td', '', b.pn), this.el('td', '', b.desc), this.el('td', '', String(b.qty)));
      tr.addEventListener('click', () => this.selectPart(this.selected === b ? null : b));
      tbl.append(tr); this.bomRows.set(b, tr);
    }
    this.bomWrap.append(tbl);
    this.portsWrap = this.el('div', 'hep-ports'); this.portsWrap.hidden = true; this.portCells = [];
    for (const t of ['JETSON ORIN NANO DEV KIT', 'STM32 ROBOT CONTROLLER']) {
      const cell = this.el('div', 'hep-portcell'); cell.append(this.el('span', 'hep-porttitle', t));
      this.portsWrap.append(cell); this.portCells.push(cell);
    }
    this.portPop = this.el('div', 'hep-portpop'); this.portPop.hidden = true; this.portsWrap.append(this.portPop);
    // Hiwonder's exploded-view animation (github.com/Hiwonder/ROSpider sources/03.gif): plays in the upper left while EXPLODE is on; fixed, not part of the 3D scene.
    this.explodeGif = this.el('img', 'hep-explode-gif'); this.explodeGif.alt = 'Hiwonder ROSpider exploded-view animation'; this.explodeGif.hidden = true;
    this.explodeGif.setAttribute('data-testid', 'hep-explode-gif'); this.explodeGif.draggable = false;
    this.oledInset = this.el('div', 'hep-oled'); this.oledInset.setAttribute('data-testid', 'hep-oled'); this.oledInset.title = 'The robot\'s OLED display, as last written';
    this.oledInset.append(this.el('span'), this.el('span'));
    this.canvasWrap.append(this.modelNote, this.oledInset, this.explodeGif, this.bomWrap, this.portsWrap, this.buildSoftware(), this.buildSim());
    this.camWrap = this.el('div', 'hep-camera'); this.camWrap.hidden = true;
    this.camNote = this.el('div', 'hep-note', 'Camera offline');
    this.camImg = this.el('img'); this.camImg.alt = 'TALOS-01 camera'; this.camImg.hidden = true;
    this.camImg.addEventListener('error', () => { this.camImg.hidden = true; this.camNote.hidden = false; });
    this.camWrap.append(this.camNote, this.camImg);
    this.lidarWrap = this.el('div', 'hep-lidar'); this.lidarWrap.hidden = true; this.lidarWrap.setAttribute('data-testid', 'hep-lidar');
    this.lidarNote = this.el('div', 'hep-note', 'Lidar offline');
    this.lidarCanvas = document.createElement('canvas');
    // Mapping (2026-12-11): start/stop/save the map being built on the Jetson; the map replaces the scan rings while it runs.
    this.mapBar = this.el('div', 'hep-mapbar');
    this.mapStartBtn = this.btn('MAP START', '', () => this.mapCmd('start'));
    this.mapStopBtn = this.btn('MAP STOP', '', () => this.mapCmd('stop')); this.mapStopBtn.hidden = true;
    this.mapSaveBtn = this.btn('SAVE MAP', '', () => this.mapCmd('save')); this.mapSaveBtn.hidden = true;
    this.mapMsg = this.el('span', 'hep-mapmsg');
    this.mapBar.append(this.mapStartBtn, this.mapStopBtn, this.mapSaveBtn, this.mapMsg);
    this.lidarWrap.append(this.lidarCanvas, this.mapBar, this.lidarNote);
    view.append(tabs, this.canvasWrap, this.camWrap, this.lidarWrap);

    const side = this.el('div', 'hep-side');
    const row = (...kids) => { const r = this.el('div', 'hep-row'); r.append(...kids); return r; };
    this.tokenBtn = this.btn('TAKE', '', () => this.toggleToken());
    this.modeBtns = {};
    for (const m of ['MONITOR', 'MANUAL', 'SUPERVISED']) this.modeBtns[m] = this.btn(m.slice(0, 3) === 'SUP' ? 'SUPV' : m.slice(0, 3) === 'MAN' ? 'MAN' : 'MON', '', () => this.cmd('SET_MODE', [], m));
    this.resetBtn = this.btn('RESET', '', () => this.cmd('RESET'));
    this.padBtn = this.btn('PAD', '', () => this.cmd('GAMEPAD', [this.state?.gamepad_enabled ? 0 : 1]));
    this.padBtn.title = 'Gamepad receiver drive (MANUAL). Hold L1 to move, SELECT = STOP';
    this.phoneBtn = this.btn('PHONE', '', () => this.cmd('PHONE', [this.state?.phone_enabled ? 0 : 1]));
    this.phoneBtn.title = 'Hiwonder phone app drive (MANUAL). Off again on STOP, fault, mode change or token release';
    this.beepBtn = this.btn('BEEP', '', () => this.cmd('BEEP'));
    this.reply = this.el('div', 'hep-reply'); this.reply.setAttribute('role', 'status');
    this.faults = this.el('div', 'hep-faults');
    this.log = this.el('ol', 'hep-log');
    this.pttBtn = this.btn('PTT', 'hep-ptt'); this.pttBtn.setAttribute('data-testid', 'hep-ptt');
    this.pttBtn.title = 'Talk to Biggy: hold and talk, or tap, talk and tap again';
    { let downAt = 0, held = false, latched = false;
      const vm = () => window.__voicemodule;
      const down = (e) => {
        e.preventDefault(); e.stopPropagation();
        if (!vm()) return;
        if (latched) { latched = false; vm().pttUp(); return; }           // second tap: send
        held = true; downAt = Date.now(); vm().pttDown();
      };
      const up = (e) => {
        if (!held) return;
        held = false;
        if (e.type === 'pointerup' && Date.now() - downAt < 400) { latched = true; return; }   // a tap: keep listening
        vm()?.pttUp();
      };
      this.pttBtn.addEventListener('pointerdown', down);
      this.pttUp = up;
      for (const ev of ['pointerup', 'pointercancel']) document.addEventListener(ev, up, true);
      this.pttBtn.addEventListener('contextmenu', (e) => e.preventDefault()); }
    const pttRow = row(this.pttBtn); pttRow.classList.add('hep-pttrow');
    // Biggy's voice dialog docks here in this window (owner 2026-12-07 11:00), not over the model: the conversation
    // overlay (biggy-live-dialog.js) fills an element marked data-biggy-conversation-dock. Open only while it shows.
    this.voiceDock = this.el('div', 'hep-voice'); this.voiceDock.setAttribute('data-biggy-conversation-dock', ''); this.voiceDock.setAttribute('data-testid', 'hep-voice-dock');
    this.voiceWatch = new MutationObserver(() => this.syncVoiceDock());
    this.voiceWatch.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'hidden', 'style'] });

    // control deck (drive, gait, body) always in view; below it the groups ARM | ACT | APP
    const deck = this.buildDeck(row);
    const ctabs = this.el('div', 'hep-ctabs'); this.panels = {}; this.ctabBtns = {};
    const panel = (name, ...kids) => {
      const pnl = this.el('div', 'hep-panel'); pnl.append(...kids); pnl.hidden = name !== 'ACT';
      this.panels[name] = pnl;
      const b = this.btn(name, name === 'ACT' ? 'is-active' : '', () => this.showPanel(name)); this.ctabBtns[name] = b; ctabs.append(b);
      return pnl;
    };
    const actPanel = panel('ACT', ...this.buildAct(row));
    const appPanel = panel('APP', ...this.buildApp(row));
    const armPanel = panel('ARM', ...this.buildArm(row));
    side.append(row(this.tokenBtn, ...Object.values(this.modeBtns)), row(this.resetBtn, this.padBtn, this.phoneBtn, this.beepBtn),
      deck, ctabs, actPanel, appPanel, armPanel, this.reply, this.faults, this.log, this.voiceDock, pttRow);

    body.append(view, side);
    this.servos = this.el('div', 'hep-servos'); this.servoCells = {};
    for (let i = 1; i <= 24; i++) { const c = this.el('span', 'hep-servo'); c.innerHTML = `<b>${i}</b><i>—</i><small></small>`; this.servos.append(c); this.servoCells[i] = c; }
    p.append(bar, this.demoBanner, body, this.servos);
    document.body.append(p);
    document.body.classList.add('argus-fleet-desktop-active');
    this.root = p;
    this.paint();
    this.focus();
  }

  showPanel(name) {
    for (const [k, p] of Object.entries(this.panels)) { p.hidden = k !== name; this.ctabBtns[k].classList.toggle('is-active', k === name); }
  }

  // A labelled -/+ row: value shown between; each press calls onStep(sign).
  stepper(row, label, onStep, hold = false) {
    const minus = this.btn('−', 'hep-step'), plus = this.btn('+', 'hep-step');
    const out = this.el('span', 'hep-val', '—');
    if (hold) { this.bindJog(minus, () => onStep(-1)); this.bindJog(plus, () => onStep(1)); }
    else { minus.addEventListener('click', () => onStep(-1)); plus.addEventListener('click', () => onStep(1)); }
    const r = row(this.el('span', 'hep-lbl', label), minus, out, plus);
    r.classList.add('hep-steprow');
    return { row: r, out, minus, plus };
  }

  // CONTROL DECK (2026-12-07): our version of the Hiwonder phone app's Robot Control page, always in view at the
  // top of the control column. It replaces the DRIVE, BODY and GAIT tabs. The stick and the turn keys stream
  // /hep/drive while held (speed = stride / step period, as the app); everything else is one /hep/command.
  buildDeck(row) {
    this.gait = { g: 2, stride: 30, speed: 80, height: 20 };       // the phone app's own defaults
    this.body = { x: 0, y: 0, z: 0, roll: 0, pitch: 0, yaw: 0 };
    const LIM = { x: 50, y: 50, z: 50, roll: 17, pitch: 17, yaw: 17 };     // mm / deg (supervisor clamps 0.05 m, 0.3 rad)
    const STEP = { x: 10, y: 10, z: 10, roll: 2, pitch: 2, yaw: 2 };
    const deck = this.el('div', 'hep-deck'); deck.setAttribute('data-testid', 'hep-deck');
    const tid = (e, id) => { e.setAttribute('data-testid', id); return e; };
    const move = (label, cls, fn) => this.btn(label, 'hep-move' + (cls ? ' ' + cls : ''), fn);

    // turn left | ATTENTION | turn right
    this.turnL = tid(move('↺', 'hep-turn'), 'hep-turn-left'); this.turnL.title = 'Turn left while held (Q)';
    this.turnR = tid(move('↻', 'hep-turn'), 'hep-turn-right'); this.turnR.title = 'Turn right while held (E)';
    this.bindHold(this.turnL, () => [0, 0, this.turnRate()]);
    this.bindHold(this.turnR, () => [0, 0, -this.turnRate()]);
    this.standBtn = tid(move('ATTENTION', 'hep-attn', () => { this.resetBody(); this.cmd('STAND'); }), 'hep-attention');
    this.standBtn.title = 'Stand level at the standing height';

    // stick | height | tilt / shift pad
    this.stick = tid(this.el('div', 'hep-stick'), 'hep-stick'); this.stick.title = 'Drive while held: forward/back, strafe (W A S D)';
    this.knob = this.el('span', 'hep-knob'); this.stick.append(this.knob);
    this.bindStick(this.stick, this.knob);
    const send = () => {
      const b = this.body, r = (d) => d * Math.PI / 180;
      return this.cmd('BODY_POSE', [b.x / 1000, b.y / 1000, b.z / 1000, r(b.roll), r(b.pitch), r(b.yaw)]);
    };
    const bump = (k, sign) => { this.body[k] = Math.max(-LIM[k], Math.min(LIM[k], this.body[k] + sign * STEP[k])); this.paintBody(); return send(); };
    const lift = this.el('div', 'hep-lift');
    this.heightOut = this.el('span', 'hep-liftval', '0');
    lift.append(tid(move('▲', '', () => bump('z', 1)), 'hep-height-up'), this.heightOut, tid(move('▼', '', () => bump('z', -1)), 'hep-height-down'));
    lift.title = 'Body height, mm from standing';
    // Directions follow the phone app (Y+ up, X- left, Z- yaw left); to be confirmed on the robot.
    this.padMode = 'TILT';
    const P = { TILT: { up: ['pitch', -1], down: ['pitch', 1], left: ['roll', 1], right: ['roll', -1] },
      SHIFT: { up: ['x', 1], down: ['x', -1], left: ['y', 1], right: ['y', -1] } };
    const dir = (label, d) => tid(move(label, '', () => bump(...P[this.padMode][d])), 'hep-body-' + d);
    this.padModeBtn = tid(this.btn('TILT', 'hep-padmode', () => {
      this.padMode = this.padMode === 'TILT' ? 'SHIFT' : 'TILT'; this.padModeBtn.textContent = this.padMode;
    }), 'hep-body-mode');
    this.padModeBtn.title = 'Arrows tilt the body (pitch, roll) or shift it (forward, sideways)';
    const yawL = tid(move('⟲', '', () => bump('yaw', 1)), 'hep-yaw-left'), yawR = tid(move('⟳', '', () => bump('yaw', -1)), 'hep-yaw-right');
    yawL.title = 'Body yaw left'; yawR.title = 'Body yaw right';
    const bpad = this.el('div', 'hep-bpad');
    bpad.append(yawL, dir('▲', 'up'), yawR, dir('◀', 'left'), this.padModeBtn, dir('▶', 'right'), this.el('span'), dir('▼', 'down'), this.el('span'));
    const mid = this.el('div', 'hep-deckmid'); mid.append(this.stick, lift, bpad);
    this.bodyOut = tid(this.el('div', 'hep-bodyout'), 'hep-body-out');

    // stride | speed | step height, then the gait
    this.gaitSliders = [];
    const slider = (label, key, min, max, step, unit, onDone) => {
      const input = this.el('input', 'hep-slider'); Object.assign(input, { type: 'range', min: String(min), max: String(max), step: String(step), value: String(this.gait[key]) });
      tid(input, 'hep-' + key);
      const out = this.el('span', 'hep-val', '');
      const show = () => { out.textContent = `${input.value} ${unit}`; };
      input.addEventListener('input', () => { this.gait[key] = Number(input.value); show(); });
      if (onDone) input.addEventListener('change', onDone);
      show(); this.gaitSliders.push(input);
      const r = row(this.el('span', 'hep-lbl', label), input, out); r.classList.add('hep-sliderow');
      return r;
    };
    const sendGait = () => this.cmd('GAIT', [this.gait.g, this.period(), this.gait.height]);
    this.gaitBtns = [['TRIPOD', 2], ['RIPPLE', 1], ['GAIT 3', 3]].map(([label, g]) => {
      const b = tid(this.btn(label, '', () => { this.gait.g = g; this.paintGait(); sendGait(); }), 'hep-gait-' + g); b.dataset.gait = String(g); return b;
    });

    // built-in poses and REST
    this.poseSel = this.el('select', 'hep-select hep-move');
    for (const p of ['DEFAULT_POSE', 'DEFAULT_POSE_M', 'NARROW_POSE', 'SLAM_POSE', 'HOLE_POSE', 'SHRINK_POSE', 'SIDE_SHIFT_POSE']) {
      const o = this.el('option', '', p.replace('_POSE', '').replace(/_/g, ' ')); o.value = p; this.poseSel.append(o);
    }
    this.poseBtn = this.btn('POSE', '', () => { this.resetBody(); this.cmd('POSE', [], this.poseSel.value); });
    this.restBtn = this.btn('REST', '', () => { this.resetBody(); this.cmd('REST'); });
    this.restBtn.title = 'Standing pose, arm stowed (Hiwonder START)';

    deck.append(row(this.turnL, this.standBtn, this.turnR), mid, this.bodyOut,
      slider('STRIDE', 'stride', 10, 60, 1, 'mm'), slider('SPEED', 'speed', 10, 100, 5, '%', sendGait), slider('STEP H', 'height', 14, 60, 1, 'mm', sendGait),
      row(...this.gaitBtns), row(this.poseSel, this.poseBtn, this.restBtn));
    this.paintBody(); this.paintGait();
    return deck;
  }
  // SPEED 10..100 % = step period 3.0..0.8 s (the range the supervisor accepts); drive speed = stride / period.
  period() { return Math.round((3.0 - (this.gait.speed - 10) / 90 * 2.2) * 100) / 100; }
  velocity() { return Math.min(VMAX.vx, this.gait.stride / 1000 / this.period()); }
  turnRate() { return Math.min(VMAX.wz, 0.1884 / this.period()); }       // the app turns 0.1884 rad per step
  resetBody() { Object.keys(this.body).forEach((k) => { this.body[k] = 0; }); this.paintBody(); }
  paintBody() {
    const b = this.body, sg = (v) => (v > 0 ? '+' : '') + v;
    this.heightOut.textContent = sg(b.z);
    this.bodyOut.textContent = `PITCH ${sg(b.pitch)}°  ROLL ${sg(b.roll)}°  YAW ${sg(b.yaw)}°  SHIFT ${sg(b.x)} ${sg(b.y)}`;
  }
  paintGait() { this.gaitBtns.forEach((b) => b.classList.toggle('is-active', Number(b.dataset.gait) === this.gait.g)); }

  // ARM: Hiwonder joystick mode 1 jogs (servos 19-24, ±10 per step while held) + ARM REST.
  buildArm(row) {
    this.armRows = {};
    const J = [[19, 'BASE'], [20, 'SHOULDER'], [21, 'ELBOW'], [22, 'WRIST'], [23, 'TWIST'], [24, 'GRIP']];
    const rows = J.map(([sid, label]) => {
      const s = this.stepper(row, label, (sign) => this.cmd('ARM', [sid, sign * 10]), true);
      this.armRows[sid] = s; return s.row;
    });
    this.armRestBtn = this.btn('ARM REST', '', () => this.cmd('ARM_REST'));
    // Cartesian (Hiwonder arm_kinematics): gripper X/Y/Z in mm and pitch; READ syncs from the arm's actual pose
    this.armXyz = { x: 167, y: 0, z: 300, p: 0 };
    const go = () => this.cmd('ARM_XYZ', [this.armXyz.x / 1000, this.armXyz.y / 1000, this.armXyz.z / 1000, this.armXyz.p]);
    this.xyzRows = {};
    const xyz = [['ARM X', 'x', 10, 'mm'], ['ARM Y', 'y', 10, 'mm'], ['ARM Z', 'z', 10, 'mm'], ['ARM PITCH', 'p', 5, '°']].map(([label, k, step, unit]) => {
      const s = this.stepper(row, label, async (sign) => {
        const prev = this.armXyz[k];
        this.armXyz[k] += sign * step; this.paintXyz();
        const r = await go();
        if (!r.accepted) { this.armXyz[k] = prev; this.paintXyz(); }  // out of reach: keep the last good point
        return r;
      }, true);
      s.unit = unit; this.xyzRows[k] = s; return s.row;
    });
    this.armReadBtn = this.btn('READ', '', async () => {
      const r = await this.cmd('ARM_POSE');
      const m = /arm at (\S+) (\S+) (\S+)/.exec(r.reason || '');
      if (r.accepted && m) { this.armXyz.x = Math.round(+m[1] * 1000); this.armXyz.y = Math.round(+m[2] * 1000); this.armXyz.z = Math.round(+m[3] * 1000); this.paintXyz(); }
    });
    this.paintXyz();
    return [...rows, row(this.armRestBtn, this.armReadBtn), ...xyz];
  }
  paintXyz() { for (const [k, s] of Object.entries(this.xyzRows || {})) s.out.textContent = `${this.armXyz[k]} ${s.unit}`; }

  // ACT: Hiwonder action routines (perform_actions) and board peripherals (LED, OLED).
  buildAct(row) {
    this.actBtns = [['DANCE 1', 'dance_1'], ['DANCE 2', 'dance_2'], ['DANCE 3', 'dance_3']]
      .map(([label, name]) => this.btn(label, 'hep-act', () => this.cmd('ACTION', [], name)));
    // Hiwonder action sets: the phone app's Robot Performance page
    this.setBtns = [['STRETCH', '0'], ['FIGHT', 'attack'], ['KICK', 'kick'], ['MARK TIME', 'stepping'], ['ATK FWD', 'forward_flutter'], ['ATK BACK', 'back_flutter'], ['TWIST', 'twist'], ['WAVE', 'wave']]
      .map(([label, name]) => { const b = this.btn(label, 'hep-act', () => this.cmd('ACTIONSET', [], name)); b.setAttribute('data-testid', 'hep-set-' + name); return b; });
    this.actStop = this.btn('END ACTION', '', () => (/^ACTIONSET/.test(this.state?.active_command || '') ? this.cmd('ACTIONSET', [], 'stop') : this.cmd('ACTION', [], 'stop')));
    this.ledBtn = this.btn('LED', '', () => this.cmd('LED', [0.2, 0.2, 3]));
    this.oledIn = this.el('input', 'hep-text'); Object.assign(this.oledIn, { type: 'text', maxLength: 20, placeholder: 'OLED text' });
    this.oledBtn = this.btn('SHOW', '', () => this.cmd('OLED', [1], this.oledIn.value));
    return [row(...this.actBtns), row(...this.setBtns.slice(0, 4)), row(...this.setBtns.slice(4)), row(this.actStop), row(this.ledBtn, this.oledIn, this.oledBtn)];
  }

  // APP: Hiwonder app modes, attended (owner 14:08). ENTER an app, then it moves the robot only while RUN is held.
  buildApp(row) {
    this.appSel = this.el('select', 'hep-select hep-appsel');
    for (const [label, v] of [['LINE FOLLOW', 'line_following'], ['OBJECT TRACK', 'object_tracking'], ['KICK', 'intelligent_kick'],
      ['BALANCE', 'self_balancing'], ['GESTURE', 'hand_gesture'], ['HAND TRAJ', 'hand_trajectory'],
      ['LIDAR AVOID', 'lidar_controller:avoid'], ['LIDAR FOLLOW', 'lidar_controller:follow'], ['LIDAR GUARD', 'lidar_controller:guard']]) {
      const o = this.el('option', '', label); o.value = v; this.appSel.append(o);
    }
    this.appEnter = this.btn('ENTER', '', () => this.cmd('APP_ENTER', [], this.appSel.value));
    this.appExit = this.btn('EXIT', '', () => { this.appStop(); this.cmd('APP_EXIT'); });
    this.colorSel = this.el('select', 'hep-select hep-appsel');
    for (const c of ['red', 'green', 'blue', 'black']) { const o = this.el('option', '', c.toUpperCase()); o.value = c; this.colorSel.append(o); }
    this.colorBtn = this.btn('COLOR', '', () => this.cmd('APP_COLOR', [], this.colorSel.value));
    this.runBtn = this.btn('HOLD TO RUN', 'hep-run');
    const start = (e, pointerId) => {
      e.preventDefault();
      if (this.runBtn.disabled || this.appTimer) return;
      const send = () => this.bridge.publish('/hep/app_hold', 'hephaestus_msgs/msg/Heartbeat', { identity: this.me });
      this.appPointer = pointerId; send(); this.appTimer = setInterval(send, DRIVE_MS); this.runBtn.classList.add('is-active');
    };
    this.runBtn.addEventListener('touchstart', (e) => start(e, 0), { passive: false });
    this.runBtn.addEventListener('pointerdown', (e) => { if (e.pointerType !== 'touch') start(e, e.pointerId); });
    this.runBtn.addEventListener('contextmenu', (e) => e.preventDefault());
    return [row(this.appSel), row(this.appEnter, this.appExit), row(this.colorSel, this.colorBtn), this.runBtn];
  }
  appStop() {
    if (this.appTimer) { clearInterval(this.appTimer); this.appTimer = 0; }
    this.runBtn?.classList.remove('is-active');
  }

  // Hold-to-jog for arm servos: one command at a time (awaits each reply), so nothing can queue up.
  bindJog(b, step) {
    const start = async (e) => {
      e.preventDefault();
      if (b.disabled || this.jogging) return;
      this.jogging = true; b.classList.add('is-active');
      while (this.jogging && !b.disabled && this.root) {
        const r = await step();
        if (!r || !r.accepted) break;
        await new Promise((res) => setTimeout(res, 50));
      }
      this.jogging = false; b.classList.remove('is-active');
    };
    b.addEventListener('touchstart', (e) => start(e), { passive: false });
    b.addEventListener('pointerdown', (e) => { if (e.pointerType !== 'touch') start(e); });
    b.addEventListener('contextmenu', (e) => e.preventDefault());
  }

  showTab(t) {
    const cam = t === 'camera', lid = t === 'lidar', alt = cam || lid;
    this.tabModel.classList.toggle('is-active', !alt); this.tabCam.classList.toggle('is-active', cam); this.tabLidar.classList.toggle('is-active', lid);
    this.canvasWrap.hidden = alt; this.camWrap.hidden = !cam; this.lidarWrap.hidden = !lid;
    this.explodeBtn.hidden = alt; this.portsBtn.hidden = alt; this.swBtn.hidden = alt; this.simBtn.hidden = alt;
    if (alt) { this.setPorts(false); this.setSoftware(false); this.setSim(false); }
    this.setLidar(lid);
    this.demoCam(cam && this.demoOn);
    if (cam && this.demoOn) { this.camNote.hidden = true; this.camImg.hidden = true; }
    else if (cam) {
      fetch('/api/hephaestus/status', { credentials: 'same-origin', cache: 'no-store' }).then((r) => r.json()).then((s) => {
        if (s.camera && !this.camWrap.hidden) { this.camNote.hidden = true; this.camImg.hidden = false; this.camImg.src = `/api/hephaestus/camera?topic=${encodeURIComponent(CAMERA_TOPIC)}&t=${Date.now()}`; }
        else { this.camNote.textContent = 'Camera offline (no camera stream on the Jetson)'; this.camNote.hidden = false; }
      }).catch(() => { this.camNote.hidden = false; });
    } else { this.camImg.removeAttribute('src'); this.camImg.hidden = true; }
  }

  // DEMO camera: a view drawn from the demo room (the same room the demo LIDAR scans); never the robot's camera.
  demoCam(on) {
    if (!on) { clearInterval(this.demoCamTimer); this.demoCamTimer = 0; if (this.demoCamCv) this.demoCamCv.hidden = true; return; }
    if (!this.demoCamCv) { this.demoCamCv = document.createElement('canvas'); this.demoCamCv.className = 'hep-demo-cam'; this.camWrap.append(this.demoCamCv); }
    this.demoCamCv.hidden = false;
    if (!this.demoCamTimer) this.demoCamTimer = setInterval(() => this.drawDemoCam(), 100);
    this.drawDemoCam();
  }
  drawDemoCam() {
    const cv = this.demoCamCv, d = this.bridge; if (!cv || cv.hidden || !this.demoOn || d.ph === undefined) return;
    const dpr = window.devicePixelRatio || 1, w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
    if (!w || !h) return;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const g = cv.getContext('2d'), fov = 1.2, bob = /^WALK /.test(d.st.active_command) ? Math.sin(d.phase * 2) * 4 * dpr : 0, hz = h / 2 + bob;
    const sky = g.createLinearGradient(0, 0, 0, hz); sky.addColorStop(0, '#0b1018'); sky.addColorStop(1, '#1b2633');
    g.fillStyle = sky; g.fillRect(0, 0, w, hz);
    const fl = g.createLinearGradient(0, hz, 0, h); fl.addColorStop(0, '#2a2f36'); fl.addColorStop(1, '#4b525b');
    g.fillStyle = fl; g.fillRect(0, hz, w, h - hz);
    const cols = [[150, 160, 170], [176, 120, 64], [70, 120, 170], [90, 150, 90]], step = Math.max(1, Math.round(2 * dpr));
    for (let x = 0; x < w; x += step) {
      const off = (0.5 - x / w) * fov, r = DemoBridge.ray(d.px, d.py, d.ph + off), z = Math.max(0.05, r.d * Math.cos(off));
      const wallH = (r.col === 0 ? 1.0 : 0.45) * h * 0.9 / z, top = hz - (r.col === 0 ? wallH * 0.6 : wallH * 0.2), bot = hz + wallH * (r.col === 0 ? 0.4 : 0.8) * (r.col === 0 ? 1 : 1);
      const c = cols[Math.max(0, r.col)], f = Math.max(0.25, Math.min(1, 1.6 / (z + 0.6)));
      g.fillStyle = `rgb(${c[0] * f | 0},${c[1] * f | 0},${c[2] * f | 0})`; g.fillRect(x, top, step, bot - top);
    }
    g.font = `${12 * dpr}px ui-monospace,SFMono-Regular,Menlo,monospace`; g.fillStyle = '#ffd166';
    g.fillText('DEMO CAMERA · SIMULATED VIEW · NOT FROM TALOS', 12 * dpr, 20 * dpr);
    g.fillStyle = '#9fb3bf'; g.fillText(new Date().toLocaleTimeString([], { hour12: false }) + `   x ${d.px.toFixed(2)} m  y ${d.py.toFixed(2)} m  heading ${Math.round(d.ph * 180 / Math.PI)}°`, 12 * dpr, h - 12 * dpr);
    g.strokeStyle = 'rgba(98,219,255,.5)'; g.lineWidth = dpr; g.beginPath(); g.moveTo(w / 2 - 10 * dpr, h / 2); g.lineTo(w / 2 + 10 * dpr, h / 2); g.moveTo(w / 2, h / 2 - 10 * dpr); g.lineTo(w / 2, h / 2 + 10 * dpr); g.stroke();
  }

  // LIDAR tab: the scan seen from above, robot at the centre, forward up. Subscribed only while the tab is open.
  setLidar(on) {
    if (on === !!this.lidarOn) return;
    this.lidarOn = on;
    if (on) {
      this.scanT = Date.now(); this.lidarNote.textContent = 'Waiting for the lidar scan'; this.lidarNote.hidden = false;
      this.bridge.subscribe(SCAN_TOPIC, 'sensor_msgs/msg/LaserScan', (m) => this.onScan(m), 200);
      this.mapPose = null;
      this.bridge.subscribe('/hep/map', 'nav_msgs/msg/OccupancyGrid', (m) => this.onMap(m));
      this.bridge.subscribe('/hep/map_pose', 'geometry_msgs/msg/Pose2D', (m) => { this.mapPose = m; }, 200);
      this.mapPoll(); this.mapWatch = setInterval(() => this.mapPoll(), 5000);
      this.scanWatch = setInterval(() => {
        if (Date.now() - this.scanT > 3000) { this.lidarNote.textContent = 'Lidar offline (no scan from the Jetson)'; this.lidarNote.hidden = false; }
      }, 1000);
    } else { this.bridge.unsubscribe(SCAN_TOPIC); this.bridge.unsubscribe('/hep/map'); this.bridge.unsubscribe('/hep/map_pose'); clearInterval(this.scanWatch); clearInterval(this.mapWatch); }
  }
  onScan(m) {
    if (!this.lidarOn || !this.root) return;
    this.scanT = Date.now(); this.lidarNote.hidden = true;
    if (this.mapRunning && this.map && Date.now() - this.mapT < 10000) return this.drawMap(m);
    const cv = this.lidarCanvas, dpr = window.devicePixelRatio || 1;
    const w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
    if (!w || !h) return;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const g = cv.getContext('2d'), cx = w / 2, cy = h / 2, R = Math.min(w, h) / 2 - 26 * dpr;
    const pts = [];
    (m.ranges || []).forEach((r, i) => { if (r != null && r >= m.range_min && r <= m.range_max) pts.push([r, m.angle_min + i * m.angle_increment]); });
    const sorted = pts.map((p) => p[0]).sort((a, b) => a - b), far = sorted.length ? sorted[Math.floor(sorted.length * 0.9)] : 1;
    const span = [1, 2, 4, 6, 8, 12].find((v) => v >= far) || 12, k = R / span, step = span <= 2 ? 0.5 : span <= 6 ? 1 : 2;
    g.fillStyle = '#04050a'; g.fillRect(0, 0, w, h);
    g.font = `${10 * dpr}px ui-monospace,SFMono-Regular,Menlo,monospace`; g.lineWidth = dpr;
    for (let r = step; r <= span + 1e-6; r += step) {
      g.strokeStyle = 'rgba(98,219,255,.18)'; g.beginPath(); g.arc(cx, cy, r * k, 0, Math.PI * 2); g.stroke();
      g.fillStyle = '#9fb3bf'; g.fillText(`${r} m`, cx + 4 * dpr, cy - r * k - 3 * dpr);
    }
    g.strokeStyle = 'rgba(98,219,255,.12)'; g.beginPath(); g.moveTo(cx - R, cy); g.lineTo(cx + R, cy); g.moveTo(cx, cy - R); g.lineTo(cx, cy + R); g.stroke();
    g.fillStyle = '#62dbff';
    for (const [r, a] of pts) { if (r > span) continue; g.fillRect(cx - Math.sin(a) * r * k - dpr, cy - Math.cos(a) * r * k - dpr, 2 * dpr, 2 * dpr); }
    g.fillStyle = '#7ee0a0'; g.beginPath(); g.moveTo(cx, cy - 9 * dpr); g.lineTo(cx - 6 * dpr, cy + 6 * dpr); g.lineTo(cx + 6 * dpr, cy + 6 * dpr); g.closePath(); g.fill();
    g.fillStyle = '#9fb3bf';
    g.fillText(sorted.length ? `${pts.length} points   nearest ${sorted[0].toFixed(2)} m   ring ${step} m` : 'no returns in range', 12 * dpr, h - 10 * dpr);
  }
  // ----- mapping: /hep/map and /hep/map_pose from map_view.py on the Jetson (slam_toolbox behind it) -----
  async mapApi(what, post) {
    try {
      const r = await fetch(`/api/hephaestus/map/${what}`, post ? { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: '{}' }
        : { credentials: 'same-origin', cache: 'no-store' });
      return await r.json();
    } catch (e) { return { ok: false, reason: 'Biggy did not answer' }; }
  }
  mapShow(s) {
    if (!s || !s.ok) { this.mapMsg.textContent = (s && s.reason) || ''; return; }
    this.mapRunning = !!s.running;
    this.mapStartBtn.hidden = this.mapRunning; this.mapStopBtn.hidden = !this.mapRunning; this.mapSaveBtn.hidden = !this.mapRunning;
    if (!this.mapRunning) this.map = null;
  }
  async mapPoll() { if (this.demoOn) { this.mapMsg.textContent = 'DEMO: mapping needs Talos'; return; } if (!this.mapBusy) this.mapShow(await this.mapApi('status')); }
  async mapCmd(what) {
    if (this.demoOn) { this.mapMsg.textContent = 'DEMO: mapping needs Talos'; return; }
    if (this.mapBusy) return;
    this.mapBusy = true; this.mapMsg.textContent = what === 'save' ? 'Saving' : what === 'start' ? 'Starting' : 'Stopping';
    const s = await this.mapApi(what, true);
    this.mapBusy = false; this.mapMsg.textContent = s.ok ? (s.saved ? `Saved ${s.saved}` : '') : (s.reason || 'failed');
    if (s.ok) this.mapShow(s);
  }
  onMap(m) {
    const n = m.info.width * m.info.height;
    if (!n || !m.data || m.data.length < n) return;
    const img = document.createElement('canvas'); img.width = m.info.width; img.height = m.info.height;
    const g = img.getContext('2d'), px = g.createImageData(m.info.width, m.info.height);
    for (let r = 0; r < m.info.height; r++) for (let c = 0; c < m.info.width; c++) {
      const v = m.data[r * m.info.width + c], o = ((m.info.height - 1 - r) * m.info.width + c) * 4;   // row 0 is the south edge
      const rgb = v < 0 ? [10, 13, 20] : v >= 50 ? [215, 243, 255] : [30, 46, 60];
      px.data[o] = rgb[0]; px.data[o + 1] = rgb[1]; px.data[o + 2] = rgb[2]; px.data[o + 3] = 255;
    }
    g.putImageData(px, 0, 0);
    this.map = { info: m.info, img }; this.mapT = Date.now();
  }
  drawMap(scan) {
    const cv = this.lidarCanvas, dpr = window.devicePixelRatio || 1;
    const w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
    if (!w || !h) return;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const g = cv.getContext('2d'), inf = this.map.info, res = inf.resolution, ox = inf.origin.position.x, oy = inf.origin.position.y;
    const mw = inf.width * res, mh = inf.height * res, pad = 34 * dpr;
    const k = Math.min((w - 2 * pad) / Math.max(mw, 4), (h - 2 * pad) / Math.max(mh, 4));    // whole map in view, never closer than 4 m across
    const X = (x) => w / 2 + (x - ox - mw / 2) * k, Y = (y) => h / 2 - (y - oy - mh / 2) * k;
    g.fillStyle = '#04050a'; g.fillRect(0, 0, w, h);
    g.imageSmoothingEnabled = false; g.drawImage(this.map.img, X(ox), Y(oy + mh), mw * k, mh * k);
    g.font = `${10 * dpr}px ui-monospace,SFMono-Regular,Menlo,monospace`; g.lineWidth = dpr;
    const b = this.mapPose;
    let where = 'robot position not known yet';
    if (b) {
      const yaw = b.theta, x = b.x, y = b.y;
      const lx = x + Math.cos(yaw) * 0.10, ly = y + Math.sin(yaw) * 0.10;      // the lidar sits 0.10 m ahead of the body centre
      g.fillStyle = '#62dbff';
      (scan.ranges || []).forEach((r, i) => {
        if (r == null || r < scan.range_min || r > scan.range_max) return;
        const t = yaw + scan.angle_min + i * scan.angle_increment;
        g.fillRect(X(lx + Math.cos(t) * r) - dpr, Y(ly + Math.sin(t) * r) - dpr, 2 * dpr, 2 * dpr);
      });
      const P = (d, t) => [X(x + Math.cos(yaw + t) * d), Y(y + Math.sin(yaw + t) * d)], s = Math.max(0.18, 9 * dpr / k);
      g.fillStyle = '#7ee0a0'; g.beginPath(); g.moveTo(...P(s, 0)); g.lineTo(...P(s * 0.8, 2.5)); g.lineTo(...P(s * 0.8, -2.5)); g.closePath(); g.fill();
      where = `robot ${x.toFixed(2)}, ${y.toFixed(2)} m  heading ${Math.round(((yaw * 180 / Math.PI) % 360 + 360) % 360)} deg`;
    }
    g.strokeStyle = '#9fb3bf'; g.beginPath(); g.moveTo(12 * dpr, h - 26 * dpr); g.lineTo(12 * dpr + k, h - 26 * dpr); g.stroke();
    g.fillStyle = '#9fb3bf'; g.fillText('1 m', 16 * dpr + k, h - 23 * dpr);
    g.fillText(`map ${mw.toFixed(1)} x ${mh.toFixed(1)} m   ${where}`, 12 * dpr, h - 10 * dpr);
  }

  // Biggy's heartbeat for SUPERVISED (the supervisor drops to MANUAL without it). This pane is his command path
  // (window.BiggyRospider.command), so it carries his presence while the page has his voice service.
  biggyPresence() {
    if (this.hbBiggy || !window.__voicemodule) return;
    this.hbBiggy = new Worker('/static/hephaestus-heartbeat-worker.js?v=20261205b');
    this.hbBiggy.postMessage({ op: 'start', identity: 'biggy',
      url: `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/hephaestus/bridge` });
  }

  // ---------------- commands ----------------
  async cmd(command, args = [], text = '') {
    const r = await this.bridge.call('/hep/command', 'hephaestus_msgs/srv/HepCommand', { identity: this.me, command, args: args.map(Number), text });
    this.reply.textContent = `${command}${text ? ' ' + text : ''}: ${r.reason || (r.accepted ? 'ok' : 'refused')}`;
    this.reply.classList.toggle('is-bad', !r.accepted);
    return r;
  }
  stop() {
    // Two paths: the topic (no service round trip) and the command door (audited reply).
    this.walkStop();
    this.hb.postMessage({ op: 'stop', reason: `STOP by ${this.me} (GUI)` });
    this.cmd('STOP');
  }
  toggleToken() { return this.cmd(this.state?.token_holder === this.me ? 'RELEASE_TOKEN' : 'TAKE_TOKEN'); }
  drive(vx, vy, wz) {
    return this.bridge.publish('/hep/drive', 'hephaestus_msgs/msg/Drive', { identity: this.me, vx, vy, wz });
  }
  bindHold(b, vec) {
    // Hold-to-move: /hep/drive at 10 Hz while held (a topic, so nothing queues up behind a slow link).
    // Starts on touchstart (touch) or pointerdown (mouse/pen); ends on release anywhere in the document,
    // window blur, tab hidden or a state change that disables the deck. No pointer capture.
    const start = (e, pointerId) => {
      e.preventDefault();
      if (b.disabled || (this.walkTimer && this.holdButton === b)) return;
      this.walkStop();
      const send = () => this.drive(...vec());
      this.holdPointer = pointerId; this.holdButton = b;
      send(); this.walkTimer = setInterval(send, DRIVE_MS); b.classList.add('is-active');
    };
    b.addEventListener('touchstart', (e) => start(e, 0), { passive: false });
    b.addEventListener('pointerdown', (e) => { if (e.pointerType !== 'touch') start(e, e.pointerId); });
    b.addEventListener('contextmenu', (e) => e.preventDefault());
  }
  bindStick(el, knob) {
    // The stick: direction and deflection set vx/vy, streamed like a held button. Up = forward, left = strafe left.
    const set = (pt) => {
      const r = el.getBoundingClientRect(), reach = r.width / 2 - knob.offsetWidth / 2;
      let dx = pt.clientX - (r.left + r.width / 2), dy = pt.clientY - (r.top + r.height / 2);
      const m = Math.hypot(dx, dy);
      if (m > reach) { dx *= reach / m; dy *= reach / m; }
      knob.style.transform = `translate(${dx}px, ${dy}px)`;
      const k = Math.min(1, m / reach);
      this.stickVec = k < 0.2 ? [0, 0] : [-dy / reach, -dx / reach];
    };
    const start = (e, pt, pointerId) => {
      e.preventDefault();
      if (el.classList.contains('is-off') || (this.walkTimer && this.holdButton === el)) return;
      this.walkStop();
      set(pt);
      const send = () => { const v = this.velocity(); return this.drive(this.stickVec[0] * v, Math.max(-VMAX.vy, Math.min(VMAX.vy, this.stickVec[1] * v)), 0); };
      this.stickMove = (ev) => { const p = ev.touches ? ev.touches[0] : ev; if (p) set(p); };
      document.addEventListener('pointermove', this.stickMove, true);
      document.addEventListener('touchmove', this.stickMove, { capture: true, passive: true });
      this.holdPointer = pointerId; this.holdButton = el;
      send(); this.walkTimer = setInterval(send, DRIVE_MS); el.classList.add('is-active');
    };
    el.addEventListener('touchstart', (e) => start(e, e.touches[0], 0), { passive: false });
    el.addEventListener('pointerdown', (e) => { if (e.pointerType !== 'touch') start(e, e, e.pointerId); });
    el.addEventListener('contextmenu', (e) => e.preventDefault());
  }
  walkStop(sendZero = false) {
    const was = !!this.walkTimer;
    if (this.walkTimer) { clearInterval(this.walkTimer); this.walkTimer = 0; }
    sendZero = sendZero && was;
    if (this.stickMove) {
      document.removeEventListener('pointermove', this.stickMove, true);
      document.removeEventListener('touchmove', this.stickMove, { capture: true });
      this.stickMove = null;
    }
    if (this.knob) this.knob.style.transform = '';
    this.holdButton?.classList.remove('is-active');
    this.root?.querySelectorAll('.hep-pad .is-active').forEach((n) => n.classList.remove('is-active'));
    this.holdButton = null;
    if (sendZero) { this.drive(0, 0, 0); setTimeout(() => this.drive(0, 0, 0), 60); }
  }

  // ---------------- inputs ----------------
  onBridge(up) {
    this.bridgeUp = up;
    if (up && this.demoOn) { this.setDemo(false); this.reply.textContent = 'Talos bridge is up: DEMO ended.'; this.reply.classList.remove('is-bad'); }
    if (!up && !this.demoOn) this.walkStop();
    this.paint();
  }
  setDemo(on) {
    if (on === !!this.demoOn || (on && this.bridgeUp)) return;
    this.walkStop(); this.jogging = false;
    if (on) {
      this.realBridge = this.bridge;
      this.bridge = new DemoBridge(this.me, null);
      for (const [topic, sub] of this.realBridge.subs) this.bridge.subs.set(topic, { type: sub.type, cb: sub.cb });
      this.bridge.real = this.realBridge;       // later subscriptions are kept for the real bridge too
      this.demoOn = true;
      this.reply.textContent = 'DEMO on: TAKE, then MAN or SUPV, to show the controls on the model.'; this.reply.classList.remove('is-bad');
    } else {
      this.bridge.close();
      this.bridge = this.realBridge; this.realBridge = null;
      this.demoOn = false; this.state = null;
      // wipe what the demo drew so nothing simulated is left looking real
      const cv = this.lidarCanvas; cv.getContext('2d').clearRect(0, 0, cv.width, cv.height); this.mapMsg.textContent = '';
      if (this.lidarOn) { this.scanT = 0; this.lidarNote.textContent = 'Lidar offline (no scan from the Jetson)'; this.lidarNote.hidden = false; }
      const ids = Array.from({ length: 24 }, (_, i) => i + 1);
      this.onTelemetry({ servo_ids: ids, servo_pos: ids.map(() => 0), servo_temp: ids.map(() => -1), servo_age: ids.map(() => -1) });
      if (this.robot) { for (const n of Object.keys(this.robot.joints)) { if (/^(coxa|femur|tibla)_/.test(n)) this.robot.setJointValue(n, 0); } this.dirty = true; }
    }
    this.root?.classList.toggle('is-demo', this.demoOn);
    this.demoBanner.hidden = !this.demoOn;
    if (!this.camWrap.hidden) this.showTab('camera'); else this.demoCam(false);
    if (this.lidarOn) this.mapPoll();
    this.paint();
  }
  onState(m) { this.state = m; this.stateT = performance.now(); if (paintOled(null, m.oled_lines || ['', ''])) this.dirty = true; this.paint(); }
  paintOledInset() {
    const l = this.state?.oled_lines, [a, b] = this.oledInset.children;
    this.oledInset.classList.toggle('is-off', !l);
    a.textContent = l ? (l[0] || '') : ''; b.textContent = l ? (l[1] || '') : '';
  }
  onTelemetry(t) {
    const ids = t.servo_ids || [];
    ids.forEach((id, i) => {
      const c = this.servoCells[id]; if (!c) return;
      const pos = t.servo_pos[i], temp = t.servo_temp[i], age = t.servo_age[i];
      c.querySelector('i').textContent = age >= 0 ? pos : '—';   // a servo at its end stop can read a little below 0
      c.querySelector('small').textContent = temp >= 0 ? `${temp}°` : '';
      c.classList.toggle('is-hot', temp >= 70); c.classList.toggle('is-fault', temp >= 85);
      c.classList.toggle('is-stale', age < 0 || age > 5);
      if (this.armRows?.[id]) this.armRows[id].out.textContent = age >= 0 ? String(pos) : '—';
    });
  }
  onEvent(e) {
    // Hold-to-move repeats WALK every 0.3 s; accepted repeats stay in the robot's audit log, not in the pane.
    if (e.ok && e.kind === 'COMMAND' && /^(WALK|ARM|ARM_XYZ|ARM_POSE|BODY_POSE|GAIT|BEEP|LED|OLED|APP_PARAM|SW_NODES|SW_PARAMS|SW_SERVOS) /.test(e.detail)) return;
    const li = this.el('li', e.ok ? '' : 'is-bad');
    const t = new Date((e.stamp?.sec || 0) * 1000).toLocaleTimeString([], { hour12: false });
    li.textContent = `${t} ${e.kind} ${e.identity ? e.identity + ' ' : ''}${e.detail}`;
    this.log.prepend(li);
    while (this.log.children.length > 40) this.log.lastChild.remove();
  }
  onJoints(m) {
    if (!this.robot) return;
    if (this.exploded || this.anim) { this.heldJoints = m; return; }     // exploded view holds still
    (m.name || []).forEach((n, i) => { if (this.robot.joints[n]) this.robot.setJointValue(n, m.position[i]); });
    this.dirty = true;
  }

  // ---------------- painting ----------------
  chip(k, text, cls) { const c = this.chips[k]; c.textContent = text; c.className = 'hep-chip' + (cls ? ' ' + cls : ''); }
  paint() {
    if (!this.root) return;                       // late bridge/state callbacks after close
    this.paintOledInset();
    const s = this.state, mine = s && s.token_holder === this.me;
    this.chip('BRIDGE', this.demoOn ? 'DEMO' : this.bridgeUp ? 'BRIDGE' : 'BRIDGE DOWN', this.demoOn ? 'is-warn' : this.bridgeUp ? 'is-ok' : 'is-bad');
    if (this.demoBtn) { this.demoBtn.hidden = !!this.bridgeUp && !this.demoOn; this.demoBtn.classList.toggle('is-active', !!this.demoOn); }
    if (!s) { for (const k of ['LINK', 'MODE', 'TOKEN', 'BATT', 'PAD']) this.chip(k, k + ' —', ''); }
    else {
      this.chip('LINK', 'LINK ' + s.link_state, s.link_state === 'UP' ? 'is-ok' : 'is-bad');
      this.chip('MODE', s.stop_latched ? 'STOPPED' : s.mode, s.stop_latched ? 'is-bad' : s.motion_permitted ? 'is-live' : '');
      this.chip('TOKEN', s.token_holder ? (mine ? 'TOKEN: YOU' : 'TOKEN: ' + s.token_holder) : 'NO TOKEN', mine ? 'is-ok' : '');
      const v = s.battery_v;
      this.chip('BATT', v > 0 ? `${v.toFixed(2)} V` : 'BATT —', v > 0 && v < 10.0 ? 'is-bad' : v > 0 && v < 10.5 ? 'is-warn' : v > 0 ? 'is-ok' : '');
      this.chip('PAD', s.gamepad_enabled ? 'PAD ON' : s.gamepad_age >= 0 && s.gamepad_age < 1 ? 'PAD SEEN' : 'PAD —', s.gamepad_enabled ? 'is-live' : '');
    }
    const live = !!(s && (this.bridgeUp || this.demoOn));
    this.tokenBtn.textContent = mine ? 'RELEASE' : 'TAKE';
    this.tokenBtn.disabled = !live;
    for (const [m, b] of Object.entries(this.modeBtns)) { b.disabled = !mine; b.classList.toggle('is-active', !!s && s.mode === m); }
    this.resetBtn.disabled = !mine || !(s.stop_latched || s.faults.length);
    const canMove = !!(mine && s.motion_permitted && (s.mode === 'MANUAL' || s.mode === 'SUPERVISED'));
    this.padBtn.disabled = !(mine && (s.gamepad_enabled || (s.mode === 'MANUAL' && s.motion_permitted)));
    this.padBtn.classList.toggle('is-active', !!s?.gamepad_enabled);
    this.phoneBtn.disabled = !(mine && (s.phone_enabled || (s.mode === 'MANUAL' && s.motion_permitted)));
    this.phoneBtn.classList.toggle('is-active', !!s?.phone_enabled);
    this.root.querySelectorAll('.hep-deck .hep-move, .hep-panel .hep-step').forEach((b) => { b.disabled = !canMove; });
    this.stick.classList.toggle('is-off', !canMove);
    for (const b of [this.poseBtn, this.restBtn, this.armRestBtn, ...this.actBtns, ...this.setBtns, this.actStop]) b.disabled = !canMove;
    for (const b of [this.armReadBtn, this.ledBtn, this.oledBtn]) b.disabled = !live;
    const mayCommand = !!(mine && (s.mode === 'MANUAL' || s.mode === 'SUPERVISED'));
    // gait settings move nothing by themselves: token holder in MANUAL/SUPERVISED
    for (const b of [...this.gaitBtns, ...this.gaitSliders]) b.disabled = !mayCommand;
    this.beepBtn.disabled = !live;
    // app modes: ENTER needs MANUAL + permit; RUN only once an app is entered (supervisor reports it in active_command)
    const appIn = !!(s && /^APP /.test(s.active_command || ''));
    this.appEnter.disabled = !(mine && s.mode === 'MANUAL' && s.motion_permitted && !appIn);
    this.appSel.disabled = appIn || !mine;
    this.appExit.disabled = !(mine && appIn);
    this.colorBtn.disabled = this.colorSel.disabled = !(mine && appIn);
    this.runBtn.disabled = !(mine && appIn && s.mode === 'MANUAL' && !s.stop_latched && !s.faults.length);
    if (this.runBtn.disabled) this.appStop();
    if (appIn) { this.root.querySelectorAll('.hep-deck .hep-move, .hep-panel .hep-step').forEach((b) => { b.disabled = true; }); this.stick.classList.add('is-off'); }
    if (!canMove) { this.walkStop(); this.jogging = false; }
    const f = s ? [...s.faults.map((x) => ['is-bad', x]), ...s.warnings.map((x) => ['is-warn', x])] : [];
    this.faults.replaceChildren(...f.map(([c, x]) => this.el('span', 'hep-chip ' + c, x)));
    if (s?.active_command) this.faults.append(this.el('span', 'hep-chip is-live', s.active_command));
    const canSet = !!(mine && s.mode === 'MANUAL');
    this.swWrap?.querySelectorAll('.hep-sw-set').forEach((b) => { b.disabled = !canSet; });
  }
  syncVoiceDock() {
    const d = document.getElementById('biggyLiveDialog'), dock = this.voiceDock;
    if (!dock) return;
    const open = !!d && d.isConnected && !d.hidden && getComputedStyle(d).display !== 'none' && getComputedStyle(d).visibility !== 'hidden';
    const min = open && d.classList.contains('is-collapsed'), full = open && !min;
    if (dock.classList.contains('is-open') !== full) dock.classList.toggle('is-open', full);
    if (dock.classList.contains('is-min') !== min) dock.classList.toggle('is-min', min);
    // Short column: the dialog takes the event log's room while it is open (the log comes back when it closes).
    const room = this.log.hidden ? dock.clientHeight : this.log.clientHeight + dock.clientHeight;
    const yields = full && room < 260;
    if (this.log.hidden !== yields) this.log.hidden = yields;
    if (open) {                                       // the overlay places the dialog; nudge it if it is not on the dock yet
      const a = d.getBoundingClientRect(), b = dock.getBoundingClientRect(), now = performance.now();
      const off = Math.abs(a.top - b.top) > 1 || Math.abs(a.left - b.left) > 1 || (full && Math.abs(a.height - b.height) > 1);
      if (off && now - (this.voiceNudgeT || 0) > 150) { this.voiceNudgeT = now; window.dispatchEvent(new Event('resize')); }
    }
  }
  paintPtt() {
    const vm = window.__voicemodule, st = vm?.state?.() || {};
    const talking = st.mode === 'ptt' && st.state === 'listening';
    this.pttBtn.disabled = !vm;
    this.pttBtn.classList.toggle('is-talking', talking);
    this.pttBtn.setAttribute('aria-pressed', String(talking));
  }
  paintAges() {
    // The robot publishes state at 5 Hz; no state for 1.5 s means we are blind even if the socket is open.
    if (this.state && performance.now() - this.stateT > 1500) { this.state = null; if (paintOled(null, null)) this.dirty = true; this.paint(); }
    this.paintPtt(); this.syncVoiceDock();
  }

  // ---------------- 3D model ----------------
  initModel() {
    const w = this.canvasWrap;
    const renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });   // leg meshes have nested shells
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 0.85;
    w.append(renderer.domElement);
    const scene = new THREE.Scene(); scene.background = new THREE.Color(VIEW_BG);       // lighter for contrast (owner 15:13)
    // soft studio reflections so the aluminium reads as metal (generated locally, no image files)
    const pmrem = new THREE.PMREMGenerator(renderer);
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environmentIntensity = 0.55;
    const cam = new THREE.PerspectiveCamera(45, 1, 0.03, 20); cam.position.set(0.62, 0.48, 0.62);
    const controls = new OrbitControls(cam, renderer.domElement); controls.target.set(0, 0.1, 0); controls.update();
    controls.addEventListener('change', () => { this.dirty = true; });
    scene.add(new THREE.HemisphereLight(0xdfefff, 0x202530, 0.9));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.position.set(1, 2, 1); scene.add(sun);
    const fill = new THREE.DirectionalLight(0xbfd8ff, 0.8); fill.position.set(-1.2, 0.8, -0.6); scene.add(fill);
    const grid = new THREE.GridHelper(1, 20, 0xc3d2dc, 0x8d9aa5); scene.add(grid);
    const manager = new THREE.LoadingManager();
    const loader = new URDFLoader(manager);
    loader.workingPath = location.origin;       // mesh paths in the URDF are absolute (/api/hephaestus/model/meshes/...)
    const mats = Object.fromEntries(Object.entries(FINISH).map(([k, v]) => [k, new THREE.MeshStandardMaterial(v)]));
    const stl = new STLLoader(manager);
    loader.loadMeshCb = (path, mgr, _urdfMaterial, done) => {     // urdf-loader 0.13: (path, manager, material, done)
      stl.load(path, (geom) => {           // STL carries its own face normals
        const file = path.split('/').pop().toLowerCase();
        if (file.startsWith('base_link')) { done(splitBody(THREE, geom, mats.body, [mats.black, mats.body])); return; }
        const mesh = new THREE.Mesh(geom, mats[finishFor(path)]);
        mesh.name = file.replace(/\.stl$/, ''); mesh.userData.bom = bomFor(file);
        done(mesh);
      }, undefined, (err) => done(null, err));
    };
    this.three = { scene, cam, controls };
    this.hiMat = new THREE.MeshStandardMaterial({ color: 0x62dbff, emissive: 0x0b5f7a, emissiveIntensity: 0.9, metalness: 0.3, roughness: 0.4 });
    // part picking (exploded view): a click, not an orbit drag
    renderer.domElement.addEventListener('pointerdown', (e) => { this.downXY = [e.clientX, e.clientY]; });
    renderer.domElement.addEventListener('pointerup', (e) => {
      if (!this.exploded || !this.downXY || Math.hypot(e.clientX - this.downXY[0], e.clientY - this.downXY[1]) > 5) return;
      const r = renderer.domElement.getBoundingClientRect();
      const ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), cam);
      let o = ray.intersectObject(this.robot, true)[0]?.object;
      while (o && !o.userData.bom) o = o.parent;
      this.selectPart(o ? o.userData.bom : null);
    });
    loader.load('/api/hephaestus/model/rospider.urdf', (robot) => {
      robot.rotation.x = -Math.PI / 2;            // ROS Z-up -> three Y-up
      (robot.links.base_link || robot).add(buildPayload(THREE, mats, () => { this.dirty = true; }), buildOled(THREE));
      scene.add(robot); this.robot = robot; this.dirty = true;
    }, undefined, () => { this.modelNote.textContent = 'Model unavailable'; });
    manager.onLoad = () => {                      // meshes arrive after the URDF
      if (!this.modelNote.textContent.startsWith('Mesh missing')) this.modelNote.hidden = true;
      this.parts = [];
      this.robot?.traverse((o) => { if (o.userData.bom) this.parts.push(o); });
      this.explodeBtn.disabled = !this.parts.length;
      this.dirty = true;
    };
    manager.onError = (url) => { this.modelNote.hidden = false; this.modelNote.textContent = 'Mesh missing: ' + url.split('/').pop(); };
    const fit = () => {
      const r = w.getBoundingClientRect(); if (!r.width || !r.height) return;
      renderer.setSize(r.width, r.height, false); cam.aspect = r.width / r.height; this.viewOffset(); this.dirty = true;
    };
    this.ro = new ResizeObserver(fit); this.ro.observe(w); fit();
    const loop = () => {
      if (!this.root) return;
      if (this.anim) this.stepExplode();
      if (this.portsOn && !this.canvasWrap.hidden) this.renderPorts();
      else if (this.dirty && !this.canvasWrap.hidden && !this.swOn && !this.simOn) { this.dirty = false; renderer.render(scene, cam); }
      this.raf = requestAnimationFrame(loop);
    };
    loop();
    this.renderer = renderer;
  }

  // ---------------- exploded view + BOM ----------------
  setExploded(on) {
    if (!this.parts?.length || !!on === !!this.exploded) return;
    if (on && this.portsOn) this.setPorts(false);
    if (on && this.swOn) this.setSoftware(false);
    if (on && this.simOn) this.setSim(false);
    const base = this.robot.links.base_link || this.robot;
    this.robot.updateMatrixWorld(true);
    if (on) {
      const C = new THREE.Vector3(...EXPLODE_CENTRE), box = new THREE.Box3();
      for (const p of this.parts) {
        p.userData.home = p.userData.home || p.position.clone();
        if (p.userData.bom.pn === 'HEP-RSP-001') { p.userData.out = p.userData.home.clone(); continue; }
        const cw = box.setFromObject(p).getCenter(new THREE.Vector3());          // part centre, world
        const cb = base.worldToLocal(cw.clone());                                 // ... in base_link
        const off = cb.clone().sub(C).multiplyScalar(EXPLODE_K);
        off.z += EXPLODE_LIFT[p.name] ?? (p.name.startsWith('end_') ? -0.06 : 0);   // lower legs overlap the knee section
        if (p.name === 'antenna') off.x -= 0.04;
        const tw = base.localToWorld(cb.clone().add(off));                        // target centre, world
        const a = p.parent.worldToLocal(cw.clone()), b = p.parent.worldToLocal(tw);
        p.userData.out = p.userData.home.clone().add(b.sub(a));
      }
    }
    this.exploded = !!on;
    this.anim = { t0: performance.now(), from: this.parts.map((p) => p.position.clone()) };
    this.explodeBtn.classList.toggle('is-active', this.exploded);
    this.bomWrap.hidden = !this.exploded;
    if (this.exploded) this.explodeGif.src = '/static/hephaestus-rospider-explode.gif'; else this.explodeGif.removeAttribute('src');   // restarts from frame 1 each time
    this.explodeGif.hidden = !this.exploded;
    this.viewOffset();
    const { cam, controls } = this.three;                       // pull back so the spread fits, and back again
    cam.position.sub(controls.target).multiplyScalar(this.exploded ? EXPLODE_ZOOM : 1 / EXPLODE_ZOOM).add(controls.target);
    const lift = this.exploded ? EXPLODE_RAISE : -EXPLODE_RAISE;
    controls.target.y += lift; cam.position.y += lift; controls.update();
    if (!this.exploded) this.selectPart(null);
  }
  // With the parts list and the animation open, place the robot in the part of the view they do not cover.
  viewOffset() {
    const { cam } = this.three || {}; if (!cam) return;
    const r = this.canvasWrap.getBoundingClientRect();
    const bw = this.exploded ? this.bomWrap.getBoundingClientRect().width + 6 : 0;
    // The animation sits in the upper left: move the robot right just far enough that its raised parts clear it (owner 2026-12-06 07:36),
    // but never past the middle of the gap between the animation and the list.
    const gw = this.exploded ? this.explodeGif.getBoundingClientRect().width + 6 : 0;
    let cx = (r.width - bw) / 2;
    if (gw) cx = Math.max(cx, Math.min(gw + 0.13 * r.height, (gw + r.width - bw) / 2));
    if ((bw || gw) && r.width) cam.setViewOffset(r.width, r.height, r.width / 2 - cx, 0, r.width, r.height); else cam.clearViewOffset();
    cam.updateProjectionMatrix(); this.dirty = true;
  }
  stepExplode() {
    const k = Math.min(1, (performance.now() - this.anim.t0) / 450), e = k * k * (3 - 2 * k);
    this.parts.forEach((p, i) => p.position.lerpVectors(this.anim.from[i], this.exploded ? p.userData.out : p.userData.home, e));
    this.dirty = true;
    if (k >= 1) {
      this.anim = null;
      if (!this.exploded && this.heldJoints) { const m = this.heldJoints; this.heldJoints = null; this.onJoints(m); }
    }
  }
  selectPart(b) {
    this.selected = b || null;
    for (const p of this.parts || []) {
      const on = !!b && p.userData.bom === b;
      p.traverse((o) => {
        if (!o.isMesh || o.userData.hit) return;          // pick areas stay invisible
        if (on) { if (!o.userData.mat0) o.userData.mat0 = o.material; o.material = this.hiMat; }
        else if (o.userData.mat0) { o.material = o.userData.mat0; o.userData.mat0 = null; }
      });
    }
    for (const [row, tr] of this.bomRows) tr.classList.toggle('is-sel', row === this.selected);
    if (b) this.bomRows.get(b).scrollIntoView({ block: 'nearest' });
    this.dirty = true;
  }



  // ---------------- SOFTWARE view (owner 15:48): modules, live parameters, tuning, AI dialog ----------------
  // Reads and changes go through the robot supervisor (SW_NODES / SW_PARAMS / SW_SET / SW_SERVOS). The dialog talks to
  // the local model on Smedley (/api/hephaestus/ai); it advises only.
  buildSoftware() {
    const w = this.el('div', 'hep-sw'); w.hidden = true;
    const list = this.el('div', 'hep-sw-list');
    const head = this.el('div', 'hep-sw-listhead');
    head.append(this.el('span', 'hep-sw-title', 'MODULES'), this.btn('REFRESH', 'hep-sw-refresh', () => this.swLoadNodes()));
    this.swNodes = this.el('div', 'hep-sw-nodes');
    list.append(head, this.swNodes);
    const main = this.el('div', 'hep-sw-main');
    this.swHead = this.el('div', 'hep-sw-head');
    this.swBody = this.el('div', 'hep-sw-body');
    const chat = this.el('div', 'hep-sw-chat');
    this.swLog = this.el('div', 'hep-sw-log');
    this.swIn = this.el('textarea', 'hep-text hep-sw-in'); this.swIn.rows = 2; this.swIn.placeholder = 'Ask about this module…';
    this.swIn.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.swAsk(); } });
    this.swSend = this.btn('SEND', 'hep-sw-send', () => this.swAsk());
    const row = this.el('div', 'hep-row'); row.append(this.swIn, this.swSend);
    chat.append(this.swLog, row);
    main.append(this.swHead, this.swBody, chat);
    w.append(list, main);
    this.swWrap = w; this.swChats = {};
    return w;
  }
  setSoftware(on) {
    if (!!on === !!this.swOn) return;
    if (on) { if (this.exploded) this.setExploded(false); if (this.portsOn) this.setPorts(false); if (this.simOn) this.setSim(false); }
    this.swOn = !!on;
    this.swBtn.classList.toggle('is-active', this.swOn);
    this.swWrap.hidden = !this.swOn;
    if (this.swOn && !this.swModules) this.swLoadNodes();
    this.dirty = true;
  }
  swCall(command, text = '', timeout = 6000) {
    return this.bridge.call('/hep/command', 'hephaestus_msgs/srv/HepCommand', { identity: this.me, command, args: [], text }, timeout);
  }
  async swLoadNodes() {
    this.swNodes.replaceChildren(this.el('div', 'hep-sw-note', 'Reading modules…'));
    const r = await this.swCall('SW_NODES');
    if (!r.accepted) { this.swNodes.replaceChildren(this.el('div', 'hep-sw-note is-bad', r.reason || 'no answer from robot')); return; }
    const nodes = JSON.parse(r.reason).nodes;
    this.swModules = [{ name: 'stm32_board', label: 'STM32 BOARD', protected: true }, ...nodes.map((n) => ({ ...n, label: n.name }))];
    this.swNodes.replaceChildren(...this.swModules.map((m) => {
      const b = this.btn(m.label, 'hep-sw-node' + (m.protected ? ' is-ro' : ''), () => this.swOpen(m));
      b.title = m.protected ? 'Read-only here' : 'Parameters can be changed (token, MANUAL, robot idle)';
      m.btn = b; return b;
    }));
    // open the last module, else the first tunable one (the STM32 servo read takes ~8 s and holds the link: on demand only)
    this.swOpen((this.swSel && this.swModules.find((m) => m.name === this.swSel.name)) || this.swModules.find((m) => !m.protected) || this.swModules[0]);
  }
  async swOpen(m) {
    this.swSel = m; m.loading = true; this.swSend.disabled = true;
    for (const x of this.swModules || []) x.btn?.classList.toggle('is-active', x === m);
    this.swHead.replaceChildren(this.el('b', '', m.label), this.el('span', 'hep-sw-sub', m.protected ? 'read-only' : 'tunable'));
    this.swBody.replaceChildren(this.el('div', 'hep-sw-note', m.name === 'stm32_board' ? 'Reading 24 bus servos (about 8 s)…' : 'Reading parameters…'));
    this.swPaintChat();
    const mine = () => !!(this.state && this.state.token_holder === this.me && this.state.mode === 'MANUAL');
    if (m.name === 'stm32_board') {
      const r = await this.swCall('SW_SERVOS', '', 40000);
      if (this.swSel !== m) return;
      if (!r.accepted) { this.swBody.replaceChildren(this.el('div', 'hep-sw-note is-bad', r.reason)); this.swLoaded(m); return; }
      const rows = JSON.parse(r.reason).servos; m.data = rows;
      const t = this.el('table', 'hep-sw-table'), h = this.el('tr');
      for (const c of ['SERVO', 'OFFSET', 'ANGLE LIMIT', 'VOLT LIMIT (V)', 'MAX TEMP', 'TEMP', 'SUPPLY (V)']) h.append(this.el('th', '', c));
      t.append(h);
      const f = (a, k = 1) => (a ? a.map((v) => (k === 1 ? v : (v / k).toFixed(1))).join(' – ') : '—');
      for (const s of rows) {
        const tr = this.el('tr');
        for (const v of [s.id, f(s.offset), f(s.position_limit), f(s.voltage_limit_mv, 1000), s.max_temp_c ? s.max_temp_c[0] + ' °C' : '—', s.temp_c ? s.temp_c[0] + ' °C' : '—', f(s.voltage_mv, 1000)]) tr.append(this.el('td', '', String(v)));
        t.append(tr);
      }
      this.swBody.replaceChildren(this.el('div', 'hep-sw-note', 'Servo EEPROM settings: read-only in this build.'), t);
      this.swLoaded(m); return;
    }
    const r = await this.swCall('SW_PARAMS', m.name, 8000);
    if (this.swSel !== m) return;
    if (!r.accepted) { this.swBody.replaceChildren(this.el('div', 'hep-sw-note is-bad', r.reason)); this.swLoaded(m); return; }
    const d = JSON.parse(r.reason); m.data = d.params;
    if (!d.params.length) { this.swBody.replaceChildren(this.el('div', 'hep-sw-note', 'This module exposes no ROS parameters.')); this.swLoaded(m); return; }
    const t = this.el('table', 'hep-sw-table'), h = this.el('tr');
    for (const c of ['PARAMETER', 'TYPE', 'VALUE', 'NEW VALUE', '']) h.append(this.el('th', '', c));
    t.append(h);
    for (const p of d.params) {
      const tr = this.el('tr');
      const name = this.el('td', 'hep-sw-pname', p.name); if (p.description) name.title = p.description;
      const fmt = (v) => (p.type === 'double' && Number.isInteger(v) ? v.toFixed(1) : p.type === 'double[]' && Array.isArray(v) ? '[' + v.map((x) => (Number.isInteger(x) ? x.toFixed(1) : x)).join(', ') + ']' : JSON.stringify(v));
      const val = this.el('td', 'hep-sw-val', fmt(p.value));
      const edit = this.el('td'), act = this.el('td');
      const locked = d.protected || p.read_only || p.type === 'unset' || p.type === 'bytes';
      if (!locked) {
        let input;
        if (p.type === 'bool') { input = this.el('select', 'hep-select'); for (const v of ['true', 'false']) { const o = this.el('option', '', v); o.value = v; input.append(o); } input.value = String(p.value); }
        else { input = this.el('input', 'hep-text'); input.value = typeof p.value === 'string' ? p.value : fmt(p.value); }
        if (p.range) input.title = `range ${p.range[0]} to ${p.range[1]}`;
        const set = this.btn('SET', 'hep-sw-set', async () => {
          let v = input.value;
          if (p.type !== 'string') { try { v = JSON.parse(v); } catch (_) { this.reply.textContent = `${p.name}: not a valid ${p.type}`; this.reply.classList.add('is-bad'); return; } }
          const res = await this.swCall('SW_SET', JSON.stringify({ node: m.name, name: p.name, value: v }), 8000);
          this.reply.textContent = `SET ${m.name}.${p.name}: ` + (res.accepted ? `${JSON.stringify(JSON.parse(res.reason).old)} → ${JSON.stringify(v)}` : res.reason);
          this.reply.classList.toggle('is-bad', !res.accepted);
          if (res.accepted) this.swOpen(m);
        });
        set.disabled = !mine(); set.title = 'Needs the token and MANUAL; the robot must be idle';
        edit.append(input); act.append(set);
      } else edit.append(this.el('span', 'hep-sw-sub', d.protected ? 'safety layer' : 'read-only'));
      tr.append(name, this.el('td', 'hep-sw-type', p.type), val, edit, act);
      t.append(tr);
    }
    this.swBody.replaceChildren(t);
    this.swLoaded(m);
  }
  swLoaded(m) { m.loading = false; if (this.swSel === m && !this.swBusy) this.swSend.disabled = false; }
  swPaintChat() {
    const m = this.swSel; const msgs = (m && this.swChats[m.name]) || [];
    this.swLog.replaceChildren(...msgs.map((x) => {
      const d = this.el('div', 'hep-sw-msg ' + (x.role === 'user' ? 'is-you' : 'is-ai') + (x.pending ? ' is-pending' : ''), x.content);
      if (x.via) d.append(this.el('span', 'hep-sw-via', x.via));
      return d;
    }));
    this.swLog.scrollTop = this.swLog.scrollHeight;
  }
  async swAsk() {
    const m = this.swSel, q = this.swIn.value.trim();
    if (!m || !q || this.swBusy || m.loading) return;
    const msgs = (this.swChats[m.name] = this.swChats[m.name] || []);
    msgs.push({ role: 'user', content: q }); this.swIn.value = '';
    const wait = { role: 'assistant', content: 'Thinking (Strata)…', pending: true }; msgs.push(wait);
    this.swBusy = true; this.swSend.disabled = true; this.swPaintChat();
    let reply, via;
    try {
      const r = await fetch('/api/hephaestus/ai', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ module: m.name, params: m.data || [], messages: msgs.filter((x) => !x.pending).map(({ role, content }) => ({ role, content })) }) });
      const j = await r.json().catch(() => ({}));
      reply = j.ok ? j.reply.replace(/\*\*(.+?)\*\*/g, '$1').replace(/^#{1,4}\s+/gm, '') : `(${j.error || 'model unavailable'})`; via = j.ok ? j.model : '';
    } catch (_) { reply = '(model unavailable)'; }
    msgs.splice(msgs.indexOf(wait), 1, { role: 'assistant', content: reply, via });
    this.swBusy = false; this.swSend.disabled = !!this.swSel?.loading;
    if (this.swSel === m) this.swPaintChat();
  }

  // ---------------- SIMULATIONS view ----------------
  // Simulated ROSpider on the HEPHAESTUS VM (WSL2, ROS 2 Jazzy, Gazebo Harmonic, ENTECH's rospider_gazebo). It goes through
  // /api/hephaestus/sim/* only and never touches the robot bridge, the token or the supervisor.
  buildSim() {
    const w = this.el('div', 'hep-sim'); w.hidden = true; w.setAttribute('data-testid', 'hep-sim');
    const list = this.el('div', 'hep-sw-list'), head = this.el('div', 'hep-sw-listhead');
    this.simPower = this.btn('START HOST', 'hep-sw-refresh', () => this.simSetPower()); this.simPower.setAttribute('data-testid', 'hep-sim-power');
    head.append(this.el('span', 'hep-sw-title', 'SIMULATIONS'), this.simPower);
    this.simList = this.el('div', 'hep-sw-nodes');
    list.append(head, this.simList);
    const main = this.el('div', 'hep-sim-main'), body = this.el('div', 'hep-sim-body');
    this.simHead = this.el('div', 'hep-sw-head');
    this.simView = this.el('div', 'hep-sim-view');
    this.simImg = this.el('img', 'hep-sim-img'); this.simImg.alt = 'Simulated camera'; this.simImg.hidden = true; this.simImg.draggable = false;
    this.simImg.setAttribute('data-testid', 'hep-sim-img');
    this.simNote = this.el('div', 'hep-sw-note', 'Checking the simulation host…');
    this.simView.append(this.simImg, this.simNote);
    const side = this.el('div', 'hep-sim-side'), run = this.el('div', 'hep-row');
    this.simStart = this.btn('START', '', () => this.simRun(true)); this.simStart.setAttribute('data-testid', 'hep-sim-start');
    this.simStop = this.btn('STOP', '', () => this.simRun(false)); this.simStop.setAttribute('data-testid', 'hep-sim-stop');
    run.append(this.simStart, this.simStop);
    const pad = this.el('div', 'hep-pad'); this.simPadBtns = [];
    for (const [label, v] of [['↺', [0, 0, 1]], ['▲', [1, 0, 0]], ['↻', [0, 0, -1]], ['◀', [0, 1, 0]], ['■', null], ['▶', [0, -1, 0]], ['', null], ['▼', [-1, 0, 0]], ['', null]]) {
      if (!label) { pad.append(this.el('span')); continue; }
      const b = this.btn(label, label === '■' ? 'hep-hold-stop' : ''); b.setAttribute('data-testid', `hep-sim-pad-${v ? v.join('') : 'stop'}`);
      if (v) {
        b.addEventListener('pointerdown', (e) => { e.preventDefault(); b.setPointerCapture?.(e.pointerId); this.simDrive(v, b); });
        for (const ev of ['pointerup', 'pointercancel', 'lostpointercapture']) b.addEventListener(ev, () => this.simDrive(null));
      } else b.addEventListener('click', () => this.simDrive(null));
      pad.append(b); this.simPadBtns.push(b);
    }
    this.simStats = this.el('div', 'hep-sim-stats'); this.simStats.setAttribute('data-testid', 'hep-sim-stats');
    this.simLog = this.el('pre', 'hep-sim-log');
    side.append(run, pad, this.simStats, this.simLog);
    body.append(this.simView, side); main.append(this.simHead, body); w.append(list, main);
    this.simWrap = w; this.simSel = null; this.simState = null;
    return w;
  }
  setSim(on) {
    if (!!on === !!this.simOn) return;
    if (on) { if (this.exploded) this.setExploded(false); if (this.portsOn) this.setPorts(false); if (this.swOn) this.setSoftware(false); }
    this.simOn = !!on;
    this.simBtn.classList.toggle('is-active', this.simOn);
    this.simWrap.hidden = !this.simOn;
    if (this.simOn) { this.simPoll(); this.simTimer = setInterval(() => this.simPoll(), 2000); }
    else { clearInterval(this.simTimer); this.simTimer = 0; this.simDrive(null); this.simImg.removeAttribute('src'); this.simImg.hidden = true; this.simFrameBusy = false; }
    this.dirty = true;
  }
  async simApi(path, body) {
    try {
      const r = await fetch(`/api/hephaestus/sim/${path}`, body === undefined ? { credentials: 'same-origin', cache: 'no-store' }
        : { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      return await r.json();
    } catch (e) { return { ok: false, reason: 'Biggy did not answer' }; }
  }
  async simPoll() {
    const s = await this.simApi('status');
    if (!this.simOn) return;
    this.simState = s; this.simPaint();
  }
  simPaint() {
    const s = this.simState || {}, cat = s.catalog || [];
    this.simPower.disabled = !!s.starting || this.simBusy === 'power';
    this.simPower.textContent = s.manager ? 'STOP HOST' : s.starting ? 'STARTING…' : 'START HOST';
    if (!s.manager) {
      this.simList.replaceChildren(this.el('div', 'hep-sw-note', s.vm === false ? 'HEPHAESTUS VM is not answering.' : s.starting ? 'Simulation host is starting (about 30 s)…' : s.ok ? 'Simulation host is off.' : (s.reason || 'No answer.')));
      this.simHead.replaceChildren(this.el('b', '', 'SIMULATION HOST'), this.el('span', 'hep-sw-sub', s.vm === false ? 'VM down' : s.starting ? 'starting' : 'off'));
      this.simNote.textContent = 'Simulated robot only. START HOST brings up the simulator on the HEPHAESTUS VM.'; this.simNote.hidden = false; this.simImg.hidden = true;
      this.simStart.disabled = this.simStop.disabled = true; this.simPadBtns.forEach((b) => { b.disabled = true; });
      this.simStats.replaceChildren(); this.simLog.textContent = '';
      return;
    }
    if (!this.simSel || !cat.some((c) => c.id === this.simSel)) this.simSel = s.running || cat[0]?.id || null;
    const key = `${cat.map((c) => c.id).join()}|${this.simSel}|${s.running}`;
    if (key !== this.simListKey) {
      this.simListKey = key; const kids = []; let group = '';
      for (const c of cat) {
        if (c.group !== group) { group = c.group; kids.push(this.el('div', 'hep-sim-group', group.toUpperCase())); }
        const b = this.btn(c.label, 'hep-sw-node' + (c.id === this.simSel ? ' is-sel' : '') + (c.id === s.running ? ' is-run' : ''), () => { this.simSel = c.id; this.simPaint(); });
        b.setAttribute('data-testid', `hep-sim-item-${c.id}`); kids.push(b);
      }
      this.simList.replaceChildren(...kids);
    }
    const sel = cat.find((c) => c.id === this.simSel) || {}, running = s.running && cat.find((c) => c.id === s.running);
    this.simHead.replaceChildren(this.el('b', '', sel.label || ''), this.el('span', 'hep-sw-sub', running ? `running: ${running.label}` : s.exited ? `ended: ${s.exited}` : 'stopped'));
    const busy = !!this.simBusy;
    this.simStart.disabled = busy || !this.simSel || this.simSel === s.running;
    this.simStop.disabled = busy || !s.running;
    this.simPadBtns.forEach((b) => { b.disabled = !s.running; });
    const rows = [['SIM TIME', s.sim_time != null ? `${s.sim_time} s` : '—'], ['SPEED', s.rtf != null ? `${s.rtf} x real time` : '—'],
      ['POSITION', s.pose ? `${s.pose[0]}, ${s.pose[1]} m  ${s.pose[2]}°` : '—'], ['CAMERA', s.camera ? 'live' : 'none']];
    this.simStats.replaceChildren(...rows.flatMap(([k, v]) => [this.el('span', 'hep-sim-k', k), this.el('span', '', v)]));
    this.simLog.textContent = (s.log || []).slice(-4).join('\n');
    const showCam = !!s.running && s.camera && this.simSel === s.running;
    this.simNote.textContent = this.simBusy === 'start' ? 'Starting… Gazebo takes up to a minute to come up.' : showCam ? '' : (sel.note || '') + (s.running && this.simSel === s.running && !s.camera ? '  (No camera image yet.)' : '');
    this.simNote.hidden = showCam;
    if (showCam) this.simFrame(); else { this.simImg.hidden = true; }
  }
  simFrame() {
    if (this.simFrameBusy) return;
    this.simFrameBusy = true;
    const im = new Image();
    const done = (ok) => {
      if (ok && this.simOn) { this.simImg.src = im.src; this.simImg.hidden = false; }
      setTimeout(() => { this.simFrameBusy = false; const s = this.simState || {}; if (this.simOn && s.running && s.camera && this.simSel === s.running) this.simFrame(); }, ok ? 250 : 1500);
    };
    im.onload = () => done(true); im.onerror = () => done(false);
    im.src = `/api/hephaestus/sim/snapshot?t=${Date.now()}`;
  }
  async simSetPower() {
    const on = !(this.simState && this.simState.manager);
    this.simBusy = 'power'; this.simPaint();
    const r = await this.simApi('power', { on });
    this.simBusy = null;
    if (on && r.ok) this.simState = { ...(this.simState || {}), ok: true, manager: false, starting: true };
    await this.simPoll();
  }
  async simRun(start) {
    if (start && !this.simSel) return;
    this.simBusy = start ? 'start' : 'stop'; this.simPaint();
    const r = await this.simApi(start ? 'start' : 'stop', start ? { id: this.simSel } : {});
    this.simBusy = null;
    if (!r.ok) { this.simNote.textContent = r.reason || 'The simulation host refused.'; this.simNote.hidden = false; }
    await this.simPoll();
  }
  simDrive(v, b) {
    clearInterval(this.simDriveTimer); this.simDriveTimer = 0;
    this.simPadBtns?.forEach((x) => x.classList.remove('is-active'));
    if (!v) { if (this.simDriving) { this.simDriving = false; this.simApi('drive', { vx: 0, vy: 0, wz: 0 }); } return; }
    const lim = (this.simState && this.simState.limits) || { vx: 0.1, vy: 0.08, wz: 0.6 };
    const body = { vx: v[0] * lim.vx, vy: v[1] * lim.vy, wz: v[2] * lim.wz };
    this.simDriving = true; b?.classList.add('is-active');
    this.simApi('drive', body); this.simDriveTimer = setInterval(() => this.simApi('drive', body), 250);
  }

  // ---------------- PORTS view ----------------
  setPorts(on) {
    if (!!on === !!this.portsOn) return;
    if (on && this.exploded) this.setExploded(false);
    if (on && this.swOn) this.setSoftware(false);
    if (on && this.simOn) this.setSim(false);
    this.portsOn = !!on;
    this.portsBtn.classList.toggle('is-active', this.portsOn);
    this.portsWrap.hidden = !this.portsOn;
    if (this.portsOn && !this.portViews) {
      this.portViews = [this.portView(this.portCells[0], (T, ready) => buildOrinCad(T, ready)),
        this.portView(this.portCells[1], (T, ready) => buildRrcBoard(T, ready))];
    }
    this.hidePortPop();
    this.portViews?.forEach((v) => { v.dirty = true; });
    this.dirty = true;
  }
  portView(cell, make) {
    const renderer = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.9;
    cell.append(renderer.domElement);
    const scene = new THREE.Scene(); scene.background = new THREE.Color(VIEW_BG);
    scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environmentIntensity = 0.6;
    scene.add(new THREE.HemisphereLight(0xdfefff, 0x202530, 0.8));
    const sun = new THREE.DirectionalLight(0xffffff, 2.0); sun.position.set(1, 2, 1.5); scene.add(sun);
    let v = null;
    const board = make(THREE, () => v?.refit());                  // model parts (CAD, photo) arrive later: re-fit then
    const root = new THREE.Group(); root.rotation.x = -Math.PI / 2; root.add(board.group); scene.add(root);
    let c = new THREE.Vector3(), r = 0.1;
    const measure = () => {
      root.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(board.group); box.getCenter(c); r = box.getSize(new THREE.Vector3()).length();
    };
    measure();
    const cam = new THREE.PerspectiveCamera(32, 1, 0.0005, 5);
    cam.position.copy(c).add(new THREE.Vector3(0.75, 0.85, 1).normalize());               // iso, port edge toward the viewer
    const controls = new OrbitControls(cam, renderer.domElement); controls.target.copy(c); controls.update();
    // whole board in view whatever the pane's shape (keeps the user's rotation, resets the distance)
    const frame = () => {
      const d = (r * 0.62) / Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)) / Math.min(1, cam.aspect);
      cam.position.sub(controls.target).setLength(d).add(controls.target); controls.update();
    };
    v = { renderer, scene, cam, controls, board, cell, dirty: true, sel: [] };
    v.refit = () => { measure(); controls.target.copy(c); frame(); v.dirty = true; };
    v.hi = new THREE.MeshStandardMaterial({ color: 0x62dbff, emissive: 0x0b5f7a, emissiveIntensity: 1.0, metalness: 0.3, roughness: 0.4 });
    v.hiHit = new THREE.MeshBasicMaterial({ color: 0x62dbff, transparent: true, opacity: 0.45, depthWrite: false });
    controls.addEventListener('change', () => { v.dirty = true; this.hidePortPop(); });
    const fit = () => {
      const b = cell.getBoundingClientRect(); if (!b.width || !b.height) return;
      renderer.setSize(b.width, b.height, false); cam.aspect = b.width / b.height; cam.updateProjectionMatrix(); frame(); v.dirty = true;
    };
    v.ro = new ResizeObserver(fit); v.ro.observe(cell); fit();
    let down = null;
    renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
    renderer.domElement.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
      const b = renderer.domElement.getBoundingClientRect(), ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - b.left) / b.width) * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1), cam);
      const hit = ray.intersectObjects(board.ports, false)[0];
      this.selectPort(v, hit ? hit.object.userData.port : null, e.clientX, e.clientY);
    });
    return v;
  }
  selectPort(v, port, cx, cy) {
    for (const m of v.sel) { m.material = m.userData.mat0; m.userData.mat0 = null; }
    v.sel = [];
    if (port) for (const m of v.board.ports) {
      if (m.userData.port !== port || !m.isMesh) continue;
      m.userData.mat0 = m.material; m.material = m.material.opacity === 0 ? v.hiHit : v.hi; v.sel.push(m);
    }
    for (const o of this.portViews || []) if (o !== v && o.sel.length) this.selectPort(o, null);
    v.dirty = true;
    if (!port) { this.hidePortPop(); return; }
    const [num, name, specs] = port;
    const pop = this.portPop; pop.replaceChildren();
    const head = this.el('div', 'hep-portpop-head'); head.append(this.el('b', '', `${num ? num + ' ' : ''}${name}`));
    const x = this.btn('×', 'hep-portpop-x', () => this.selectPort(v, null)); head.append(x);
    pop.append(head);
    for (const s of specs) pop.append(this.el('div', /VERIFY/.test(s) ? 'is-warn' : '', s));
    pop.hidden = false;
    const wrap = this.portsWrap.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight;
    pop.style.left = Math.max(6, Math.min(wrap.width - pw - 6, cx - wrap.left + 14)) + 'px';
    pop.style.top = Math.max(6, Math.min(wrap.height - ph - 6, cy - wrap.top + 14)) + 'px';
  }
  hidePortPop() { if (this.portPop) this.portPop.hidden = true; }
  renderPorts() {
    for (const v of this.portViews || []) if (v.dirty) { v.dirty = false; v.renderer.render(v.scene, v.cam); }
  }
  disposePorts() {
    for (const v of this.portViews || []) { v.ro.disconnect(); try { v.renderer.dispose(); } catch (_) { /* ignore */ } }
    this.portViews = null;
  }

  // ---------------- close ----------------
  async close() {
    clearInterval(this.demoCamTimer);
    if (!this.root) return;
    this.walkStop();
    // Leaving with the token: hand it back first (halts motion, MONITOR) so heartbeat loss is not a fault.
    if (this.state && this.state.token_holder === this.me) { try { await this.cmd('RELEASE_TOKEN'); } catch (_) { /* ignore */ } }
    clearInterval(this.simTimer); clearInterval(this.simDriveTimer); this.simOn = false;      // the simulation itself keeps running on the VM until STOP
    this.timers.forEach(clearInterval); this.timers = [];
    try { this.hb.postMessage({ op: 'end' }); this.hbBiggy?.postMessage({ op: 'end' }); } catch (_) { /* ignore */ }
    for (const ev of ['pointerup', 'pointercancel', 'touchend', 'touchcancel']) document.removeEventListener(ev, this.onRelease, true);
    for (const ev of ['pointerup', 'pointercancel']) document.removeEventListener(ev, this.pttUp, true);
    this.voiceWatch?.disconnect(); this.voiceDock = null;
    window.removeEventListener('blur', this.onBlur);
    document.removeEventListener('keydown', this.onKey);
    document.removeEventListener('keyup', this.onKeyUp);
    document.removeEventListener('visibilitychange', this.onHide);
    cancelAnimationFrame(this.raf); this.ro?.disconnect();
    clearInterval(this.scanWatch); clearInterval(this.mapWatch);
    this.bridge.close(); this.realBridge?.close();
    this.camImg.removeAttribute('src');
    try { this.renderer.dispose(); } catch (_) { /* ignore */ }
    this.disposePorts();
    this.root.remove(); this.root = null;
    document.body.classList.remove('argus-fleet-desktop-active');
    this.onClosed();
  }
}
